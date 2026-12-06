"""Persist collection checkpoints and prepare Pages artifacts only when needed."""

import argparse
from datetime import datetime, timedelta
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from edition import (HEALTHY, KEEP, UTC, SourceError, acceptable_date, authorized_sources, canonical_url, collect,
                     current_article, event_record, fetch, ordered, public_edition, read_json, seed_state, sort_time,
                     write_json)
from scripts.observation_log import emit_observation
from scripts.release_integrity import MAX_FILE_BYTES, verify_local, verify_manifest


STATE_REF = "refs/heads/casares-state"
PUBLIC_URL = "https://lgblissed.github.io/casares-news-revival/"
RELEASE_KEYS = ("commit", "digest", "manifestSha256", "run", "attempt")


def public_source(source):
    return {key: source[key] for key in ("id", "name", "url", "publisherUrl") if key in source}


def public_hash(snapshot):
    sources = [public_source(source) for source in snapshot["sources"]]
    events = [{key: value for key, value in event.items() if key != "verified"}
              for event in sorted(snapshot.get("events", []), key=lambda event: event["url"])]
    public = [snapshot["seedDate"], sources, snapshot["articles"], events, snapshot.get("reportUrl")]
    return hashlib.sha256(json.dumps(public, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def validate_snapshot(snapshot):
    if snapshot.get("version") != 1 or not snapshot.get("articles"):
        raise ValueError("empty or unsupported snapshot")
    script = """
      import { readFileSync } from 'node:fs';
      import { verifyEdition } from './site/assets/model.mjs';
      verifyEdition(JSON.parse(readFileSync(0, 'utf8')));
    """
    subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(snapshot),
                   text=True, encoding="utf-8", cwd=ROOT, check=True, capture_output=True)
    deployment = snapshot.get("deployment")
    if deployment and (deployment.get("digest") != public_hash(snapshot)
                       or not re.fullmatch(r"[a-f0-9]{40}", deployment.get("commit", ""))):
        raise ValueError("snapshot integrity check failed")


def fetch_public():
    status, _, _ = fetch(PUBLIC_URL, method="HEAD")
    if not 200 <= status < 300:
        raise SourceError(f"portal returned HTTP {status}")
    status, _, body = fetch(PUBLIC_URL + "news.json", {"Cache-Control": "no-cache"})
    if status != 200:
        raise SourceError(f"published snapshot returned HTTP {status}")
    snapshot = json.loads(body)
    validate_snapshot(snapshot)
    return snapshot


def git(*args, input_text=None, missing=None):
    process = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True,
                             input=input_text.encode("utf-8") if input_text is not None else None)
    if process.returncode == missing:
        return None
    process.check_returncode()
    return process.stdout.decode("utf-8").strip()


def load_checkpoint():
    if git("ls-remote", "--exit-code", "origin", STATE_REF, missing=2) is None:
        return None, {}
    git("fetch", "--no-tags", "--depth=1", "origin", STATE_REF)
    ref = git("rev-parse", "FETCH_HEAD")
    saved = json.loads(git("show", f"{ref}:state.json"))
    if (not isinstance(saved, dict) or saved.get("version") != 1
            or not isinstance(saved.get("collectors"), dict)
            or any(not isinstance(state, dict) or not isinstance(state.get("articles"), list)
                   for state in saved["collectors"].values())
            or not isinstance(saved.get("incidents"), list)
            or not isinstance(saved.get("portalFailures"), int)):
        raise ValueError("invalid durable checkpoint; inspect casares-state before retrying")
    return ref, saved


def save_checkpoint(parent, state):
    blob = git("hash-object", "-w", "--stdin", input_text=json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n")
    tree = git("mktree", input_text=f"100644 blob {blob}\tstate.json\n")
    parents = ["-p", parent] if parent else []
    commit = git("-c", "user.name=github-actions[bot]", "-c",
                 "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                 "commit-tree", tree, *parents, "-m", "Checkpoint Casares News")
    git("-c", "push.followTags=false", "push", "origin", f"{commit}:{STATE_REF}")
    return commit


def restore_collectors(sources, active, seed, saved, baseline):
    states = seed_state(sources, seed)
    baseline = baseline or {}
    public_sources = {item["id"]: item for item in baseline.get("sources", [])}
    for source in active:
        key = source["id"]
        state = states[key]
        prior = saved.get(key, {})
        visible = public_sources.get(key, {})
        if not prior and visible.get("lastSuccess"):
            state.update(status=visible["status"], lastSuccess=visible["lastSuccess"])
        state.update(prior)
        # Recover rolling metadata from the delivered snapshot if the state ref
        # was lost. Curated references are merged independently below.
        channels = {source["feed"], source.get("recoveryFeed")}
        previous_items = (item for item in baseline.get("articles", []) if item["source"] == key
                          and item["via"] in channels and canonical_url(item["url"], source) == item["url"]
                          and prior.get("observations", {}).get(item["url"], {}).get("decision", {}).get("verdict")
                          not in {"exclude", "uncertain"})
        delivered = {item["url"]: item for item in previous_items}
        articles = {item["url"]: item for item in state["articles"]}
        # A known newer delivered version of the same record outranks stale rolling metadata.
        # Keep checkpoint-only records for retrying an interrupted publication.
        published_at = (baseline.get("deployment") or {}).get("publishedAt")
        attempted_at = prior.get("lastAttempt")
        if published_at and (not attempted_at or datetime.fromisoformat(published_at) > datetime.fromisoformat(attempted_at)):
            articles.update(delivered)
            if observations := prior.get("observations"):
                state["observations"] = {
                    url: {**entry, "article": delivered[url]} if url in delivered else entry
                    for url, entry in observations.items()
                }
        else:
            articles = {**delivered, **articles}
        state["articles"] = ordered(articles.values())[:KEEP]
        events = {item["url"]: item for item in baseline.get("events", []) if item["source"] == source["name"]}
        events.update({item["url"]: item for item in state.get("events", [])})
        if events:
            state["events"] = list(events.values())
    return states


def build_candidate(sources, active, seed, agenda, states, now):
    curated = seed_state(sources, seed)
    for source in active:
        key = source["id"]
        rejected = {url for url, entry in states[key].get("observations", {}).items()
                    if entry["decision"]["verdict"] == "exclude"}
        articles = {item["url"]: item for item in curated[key]["articles"]
                    if item["url"] not in rejected and
                    (source.get("kind") != "notice" or current_article(item, source, now))}
        for item in states[key]["articles"]:
            url = item["url"]
            if url in rejected or item["via"] == url or not current_article(item, source, now):
                continue
            previous = articles.get(url)
            if previous and item["category"] == "General" and previous["category"] != "General":
                # Retain an explicit curated topic when collection only supplies the fallback.
                item = {**item, "category": previous["category"]}
            articles[url] = item
        curated[key] = {**states[key], "articles": list(articles.values())}
    candidate = public_edition(sources, curated, seed["date"], None)
    candidate["sources"] = [public_source(source) for source in candidate["sources"]]
    events = {item["url"]: item for item in map(event_record, agenda)}
    events.update({item["url"]: item for item in candidate["events"]})
    candidate["events"] = list(events.values())
    return candidate


def health(active, states, portal_failures, now):
    incidents = set()
    lines = ["## Casares News production", "", f"Consecutive public probe failures: {portal_failures}."]
    if portal_failures >= 2:
        incidents.add("portal")
    for source in active:
        key = source["id"]
        state = states[key]
        last = state.get("lastSuccess")
        elapsed = now - datetime.fromisoformat(last) if last else None
        age = f"{elapsed.total_seconds() / 3600:.1f}h" if elapsed is not None else "no recorded success"
        count = state.get("failures", 0)
        limit = timedelta(minutes=max(24 * 60, source.get("minutes", 30) * 3))
        if count >= 3 or (elapsed is not None and elapsed > limit):
            incidents.add(key)
        lines.append(f"- {key}: {state['status']}, last attempt {state.get('lastAttempt') or 'none'}, "
                     f"last valid or partial response {last or 'none'} ({age}), "
                     f"latest retained dynamic publication {state.get('latestPublication') or 'unknown'}, "
                     f"consecutive errors {count}.")
    return incidents, lines


def candidate_article_delta(baseline, candidate, active, now):
    before = {item["id"]: item for item in baseline["articles"]}
    after = {item["id"]: item for item in candidate["articles"]}
    policies = {source["id"]: source for source in active}
    removed = before.keys() - after.keys()
    outside_window = []
    for key in sorted(removed):
        item = before[key]
        source = policies.get(item["source"], {})
        if item["via"] == item["url"] and source.get("kind") != "notice":
            continue
        if (source.get("recentDays") and sort_time(item["published"]) <= now
                and not acceptable_date(item["published"], source, now)):
            outside_window.append(key)
    return {"added": len(after.keys() - before.keys()), "removed": len(removed),
            "updated": sum(before[key] != after[key] for key in before.keys() & after.keys()),
            "removedPriorVersionOutsideWindow": outside_window}


def prepare(sources, seed, agenda, saved, current, now, commit, *, live, request=fetch, clock=None, wait=time.sleep,
            observe=None, release_probe=None):
    active = authorized_sources(sources)
    previous = saved.get("edition")
    baseline = current or previous
    states = restore_collectors(sources, active, seed, saved.get("collectors", {}), baseline)
    polled = {}
    if live:
        updated = collect(active, states, now, request, scheduled=True, clock=clock, wait=wait, observe=observe)
        polled = {key: state["status"] for key, state in updated.items() if state is not states[key]}
        states.update(updated)
    publishable = build_candidate(sources, active, seed, agenda, states, now)
    digest = public_hash(publishable)
    has_live = (any(item["via"] != item["url"] for item in publishable["articles"])
                or any(states[source["id"]].get("events") for source in active))
    publishable["deployment"] = {
        "commit": commit, "digest": digest, "publishedAt": now.isoformat(timespec="seconds"), "hasLive": has_live,
    }
    portal_failures = 0 if current else saved.get("portalFailures", 0) + 1
    incidents, lines = health(active, states, portal_failures, now)
    degraded = sorted(source["id"] for source in active if source["id"] in incidents
                      or states[source["id"]]["status"] not in {"ok", "unchanged", "seed"})
    general_failure = bool(polled) and not any(status in HEALTHY for status in polled.values())
    public = (current or {}).get("deployment") or {}
    # A validated news.json can still belong to an incomplete Pages publication.
    changed = (not current or public.get("commit") != commit or public_hash(current) != digest
               or public.get("hasLive") != has_live or release_probe == "mismatch")
    acquired = has_live or any(states[source["id"]]["status"] in HEALTHY for source in active)
    # If the delivered baseline cannot be validated, only repair from a durable
    # copy after two failed probes. An empty runner may never replace the site.
    should_publish = changed and (current is not None or (previous is not None and portal_failures >= 2))
    if general_failure or (live and active and not acquired):
        should_publish = False
    # Preserve the durable baseline when the observed snapshot belongs to a
    # pending release whose resources have not yet been checked.
    confirmed = saved.get("confirmedRelease") or saved.get("lastVerifiedPublication") or {}
    sealed = "pendingRelease" in saved or "confirmedRelease" in saved
    same_confirmed = all(public.get(key) and public[key] == confirmed.get(key) for key in ("commit", "digest"))
    retained = previous if sealed else current or previous
    state = {
        "version": 1, "collectors": {source["id"]: states[source["id"]] for source in active},
        "edition": retained, "portalFailures": portal_failures, "incidents": sorted(incidents),
    }
    for key in ("pendingRelease", "confirmedRelease"):
        if key in saved:
            state[key] = saved[key]
    last_published = {key: public[key] for key in ("commit", "digest", "publishedAt") if key in public}
    if saved.get("lastVerifiedPublication"):
        state["lastVerifiedPublication"] = saved["lastVerifiedPublication"]
    elif last_published and not sealed:
        # Adopt the independent snapshot baseline for installations predating manifests.
        state["lastVerifiedPublication"] = last_published
    already_published = bool(current) and not changed and release_probe != "unavailable"
    if not live:
        collection_outcome = "not-requested"
    elif not polled:
        collection_outcome = "deferred"
    elif all(status in {"ok", "unchanged"} for status in polled.values()):
        collection_outcome = "valid"
    elif any(status in HEALTHY for status in polled.values()):
        collection_outcome = "partial"
    else:
        collection_outcome = "failed"
    outcome = {
        "commit": commit, "digest": digest,
        "publication": "required" if should_publish else "verified" if already_published else "unverified",
        "acquisition": "failed" if general_failure else "degraded" if degraded else "healthy",
        "degradedSources": degraded,
        "polledSources": polled,
        "deferredSources": sorted(source["id"] for source in active if live and source["id"] not in polled),
        "collectionRequested": live,
        "collectionOutcome": collection_outcome,
        "verificationScope": "exact-bundle" if release_probe == "confirmed" else "json-only" if current else "none",
        "lastExactBundleCheckAt": confirmed.get("confirmedAt"),
        "lastExactBundleManifestSha256": confirmed.get("manifestSha256"),
        "candidateArticleDelta": candidate_article_delta(baseline, publishable, active, now) if baseline else None,
        "artifactVerification": release_probe or (
            "previously-confirmed" if same_confirmed and "confirmedRelease" in saved else
            "pending" if "pendingRelease" in saved else "not-checked"
        ),
    }
    new_incidents = incidents - set(saved.get("incidents", []))
    lines += ["", f"Commit: `{commit}`. Public hash: `{digest}`. Publish required: {should_publish}."]
    if last_published:
        lines.append("Last observed Pages JSON: " + json.dumps(last_published, separators=(",", ":")))
    lines.append("Casares outcome: " + json.dumps(outcome, separators=(",", ":")))
    if new_incidents:
        lines.append("New persistent incidents: " + ", ".join(sorted(new_incidents)) + ".")
    # Operational status stays out of the published snapshot and its digest.
    return state, publishable if should_publish else None, new_incidents, lines


def github_outputs(values, summary):
    print("\n".join(summary))
    for key, content in (("GITHUB_OUTPUT", "\n".join(f"{name}={value}" for name, value in values.items())),
                         ("GITHUB_STEP_SUMMARY", "\n".join(summary))):
        if path := os.environ.get(key):
            with open(path, "a", encoding="utf-8") as stream:
                stream.write(content + "\n")


def observe_public(observe, snapshot, at, *, index=False):
    identity = snapshot.get("deployment") or {}
    if not identity:
        return
    observe("edition-observed", at=at, publicCommit=identity["commit"], digest=identity["digest"],
            publishedAt=identity.get("publishedAt"), articleCount=len(snapshot["articles"]), indexed=index)
    if index:
        for start in range(0, len(snapshot["articles"]), KEEP):
            observe("edition-articles", at=at, digest=identity["digest"], offset=start,
                    ids=[item["id"] for item in snapshot["articles"][start:start + KEEP]])


def expect_edition(snapshot, commit, digest):
    validate_snapshot(snapshot)
    identity = snapshot.get("deployment") or {}
    if identity.get("commit") != commit or identity.get("digest") != digest:
        raise ValueError("public SHA or digest does not match the expected edition")
    return snapshot


def verify_public_bundle(commit, digest, manifest_sha256):
    def read(name):
        url = PUBLIC_URL if name == "index.html" else PUBLIC_URL + name
        status, _, content = fetch(url, {"Cache-Control": "no-cache"}, limit=MAX_FILE_BYTES)
        if status in {404, 410}:
            raise ValueError(f"Public release resource is missing (HTTP {status}): {name}")
        if status != 200:
            raise SourceError(f"Public release resource returned HTTP {status}: {name}")
        return content

    snapshot = json.loads(verify_manifest(read, manifest_sha256, commit, digest))
    return expect_edition(snapshot, commit, digest)


def verify_public(commit, digest, *, manifest_sha256=None, observe=None):
    attempts = 6 if manifest_sha256 else 12
    last_error = None
    for attempt in range(attempts):
        try:
            if manifest_sha256:
                snapshot = verify_public_bundle(commit, digest, manifest_sha256)
                print(f"Verified exact Pages release {manifest_sha256} for {commit}, edition {digest}.")
                if observe:
                    at = datetime.now(UTC).isoformat()
                    observe("release-observed", at=at, publicCommit=commit, digest=digest,
                            manifestSha256=manifest_sha256)
                    observe_public(observe, snapshot, at, index=True)
                return
            snapshot = fetch_public()
            identity = snapshot.get("deployment", {})
            status, _, body = fetch(PUBLIC_URL, {"Cache-Control": "no-cache"}, limit=128_000)
            if (identity.get("commit") == commit and identity.get("digest") == digest
                    and status == 200 and b"<title>Casares News" in body):
                print(f"Verified Pages snapshot {commit}, edition {digest}. Release bytes were not checked.")
                if observe:
                    observe_public(observe, snapshot, datetime.now(UTC).isoformat(), index=True)
                return
        except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError, TypeError) as error:
            last_error = error
        if attempt + 1 < attempts:
            time.sleep(5)
    raise RuntimeError("Pages has not confirmed the expected site and validated edition") from last_error


def verify_snapshot(path, commit, digest):
    expect_edition(read_json(path), commit, digest)
    print(f"Verified Pages snapshot {commit}, edition {digest}. Release bytes were not checked.")


def register_release(root, expected_parent, commit, digest, manifest_sha256, *, observe=None):
    expect_edition(json.loads(verify_local(root, manifest_sha256, commit, digest)), commit, digest)
    parent, saved = load_checkpoint()
    if not parent or parent != expected_parent:
        raise ValueError("Checkpoint moved since collection. Prepare a new candidate.")
    staged_at = datetime.now(UTC).isoformat()
    receipt = {
        "commit": commit, "digest": digest, "manifestSha256": manifest_sha256, "checkpoint": parent,
        "run": os.environ.get("GITHUB_RUN_ID"), "attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "stagedAt": staged_at,
    }
    checkpoint = save_checkpoint(parent, {**saved, "pendingRelease": receipt})
    if observe and isinstance(previous := saved.get("pendingRelease"), dict):
        identity = {key: previous[key] for key in RELEASE_KEYS if key in previous}
        observe("release-superseded", at=staged_at, previous=identity,
                previousCheckpoint=parent, checkpointCommit=checkpoint)
    return checkpoint


def confirmed_checkpoint(saved, snapshot, at, **evidence):
    state = {key: value for key, value in saved.items() if key != "pendingRelease"}
    state["edition"] = snapshot
    state["confirmedRelease"] = {**saved["pendingRelease"], "confirmedAt": at, **evidence}
    identity = snapshot["deployment"]
    state["lastVerifiedPublication"] = {key: identity[key] for key in ("commit", "digest", "publishedAt")
                                        if key in identity}
    return state


def confirm_release(commit, digest, manifest, receipt, observe):
    run, attempt = (os.environ.get(key, "") for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    for value, pattern in ((commit, r"[a-f0-9]{40}"), (digest, r"[a-f0-9]{64}"), (manifest, r"[a-f0-9]{64}"),
                           (run, r"[1-9][0-9]*"), (attempt, r"[1-9][0-9]*")):
        if not re.fullmatch(pattern, value or ""):
            raise ValueError("Invalid release or Actions attempt identity")
    artifact = f"github-pages-{run}-{attempt}"
    if receipt != f"{artifact}:{commit}:{digest}:{manifest}":
        raise ValueError("Public smoke receipt does not match this release and Actions attempt")
    expected = dict(zip(RELEASE_KEYS, (commit, digest, manifest, run, attempt)))

    def matches(record):
        return isinstance(record, dict) and all(record.get(key) == value for key, value in expected.items())

    parent, saved = load_checkpoint()
    if "pendingRelease" not in saved and matches(saved.get("confirmedRelease")):
        print("Release already durably confirmed. Existing verification evidence is unchanged.")
        return parent
    if not parent or not matches(saved.get("pendingRelease")):
        raise ValueError("No matching pending release in the current checkpoint")
    snapshot = verify_public_bundle(commit, digest, manifest)
    published_at = snapshot["deployment"].get("publishedAt")
    if not published_at or datetime.fromisoformat(published_at).tzinfo is None:
        raise ValueError("Verified snapshot lacks a publication timestamp")
    at = datetime.now(UTC).isoformat()
    state = confirmed_checkpoint(saved, snapshot, at, browserVerification={"artifact": artifact})
    checkpoint = save_checkpoint(parent, state)
    observe("release-confirmed", at=at, publicCommit=commit, digest=digest, manifestSha256=manifest, artifact=artifact,
            previousCheckpoint=parent, checkpointCommit=checkpoint, verificationScope="exact-bundle-and-browser")
    return checkpoint


def reconcile_release(saved, current, observe):
    pending = saved.get("pendingRelease")
    identity = (current or {}).get("deployment") or {}
    if not isinstance(pending, dict) or any(identity.get(key) != pending.get(key) for key in ("commit", "digest")):
        return saved, current, None
    try:
        current = verify_public_bundle(pending["commit"], pending["digest"], pending["manifestSha256"])
    except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError, TypeError) as error:
        verdict = "mismatch" if isinstance(error, ValueError) else "unavailable"
        observe("release-probe-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__, outcome=verdict)
        return saved, current, verdict
    confirmed_at = datetime.now(UTC).isoformat()
    identity = current["deployment"]
    state = confirmed_checkpoint(saved, current, confirmed_at)
    observe("release-observed", at=confirmed_at, publicCommit=identity["commit"], digest=identity["digest"],
            manifestSha256=pending["manifestSha256"])
    return state, current, "confirmed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["code", "live", "verify", "register-release", "confirm-release"])
    parser.add_argument("--commit", required=True)
    parser.add_argument("--digest")
    parser.add_argument("--snapshot", type=Path, help="Verify a previously downloaded public snapshot")
    parser.add_argument("--manifest-sha256", help="Trusted SHA-256 of the staged release manifest")
    parser.add_argument("--artifact", type=Path, help="Verify the existing staged public directory")
    parser.add_argument("--checkpoint", help="Parent written or observed by the collection step")
    parser.add_argument("--smoke-receipt", help="Successful public smoke output from this Actions attempt")
    args = parser.parse_args()
    observe = partial(emit_observation, commit=args.commit, run=os.environ.get("GITHUB_RUN_ID"),
                      attempt=os.environ.get("GITHUB_RUN_ATTEMPT"), trigger=os.environ.get("GITHUB_EVENT_NAME"),
                      workflowSha=os.environ.get("GITHUB_WORKFLOW_SHA"), eventHeadSha=os.environ.get("EVENT_HEAD_SHA"),
                      ciRun=os.environ.get("VERIFIED_CI_RUN"), ciAttempt=os.environ.get("VERIFIED_CI_ATTEMPT"))
    if args.mode == "confirm-release":
        if args.snapshot or args.artifact or args.checkpoint:
            parser.error("confirm-release uses the public bundle and the current durable checkpoint")
        try:
            confirm_release(args.commit, args.digest, args.manifest_sha256, args.smoke_receipt, observe)
        except (ValueError, SourceError, subprocess.CalledProcessError, TypeError, KeyError) as error:
            observe("release-confirmation-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__)
            raise
        return
    if args.smoke_receipt is not None:
        parser.error("--smoke-receipt requires confirm-release")
    if args.mode in {"verify", "register-release"}:
        if not re.fullmatch(r"[a-f0-9]{64}", args.digest or ""):
            parser.error("verify requires the expected public digest")
        if args.snapshot and (args.artifact or args.manifest_sha256 or args.mode != "verify"):
            parser.error("--snapshot verifies JSON alone; use the manifest to verify a whole artifact")
        if args.mode == "register-release":
            if not args.artifact or not re.fullmatch(r"[a-f0-9]{40}", args.checkpoint or ""):
                parser.error("register-release requires --artifact and the expected --checkpoint")
            checkpoint = register_release(args.artifact, args.checkpoint, args.commit, args.digest, args.manifest_sha256,
                                          observe=observe)
            observe("release-staged", at=datetime.now(UTC).isoformat(), digest=args.digest,
                    manifestSha256=args.manifest_sha256, checkpointCommit=checkpoint)
            return
        if args.snapshot:
            verify_snapshot(args.snapshot, args.commit, args.digest)
        elif args.artifact:
            expect_edition(json.loads(verify_local(args.artifact, args.manifest_sha256, args.commit, args.digest)),
                           args.commit, args.digest)
            print(f"Verified local release {args.manifest_sha256}.")
        else:
            verify_public(args.commit, args.digest, manifest_sha256=args.manifest_sha256, observe=observe)
        return
    if args.snapshot or args.artifact or args.manifest_sha256 or args.checkpoint:
        parser.error("Release verification options are only available in verify and register-release modes")
    observe("cycle-start", mode=args.mode, at=datetime.now(UTC).isoformat())
    parent, saved = load_checkpoint()
    try:
        current = fetch_public()
    except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError) as error:
        print(f"Public edition probe failed: {type(error).__name__}")
        observe("edition-probe-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__)
        current = None
    reconciled, current, release_probe = reconcile_release(saved, current, observe)
    if current:
        last = saved.get("lastVerifiedPublication") or {}
        observe_public(observe, current, datetime.now(UTC).isoformat(),
                       index=last.get("digest") != (current.get("deployment") or {}).get("digest"))
    if saved.get("edition"):
        validate_snapshot(saved["edition"])
    config = [read_json(ROOT / "data" / name) for name in ("sources.json", "seed.json", "agenda.json")]
    state, edition, incidents, lines = prepare(*config, reconciled, current, datetime.now(UTC), args.commit,
                                               live=args.mode == "live", clock=lambda: datetime.now(UTC), observe=observe,
                                               release_probe=release_probe)
    if edition:
        validate_snapshot(edition)
        shutil.copytree(ROOT / "site", ROOT / "dist", dirs_exist_ok=True)
        write_json(ROOT / "dist" / "news.json", edition)
    checkpoint = parent
    written = state != saved
    if written:
        try:
            checkpoint = save_checkpoint(parent, state)
        except (subprocess.CalledProcessError, RuntimeError) as error:
            observe("checkpoint-write-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__)
            raise
    github_outputs({"publish": str(edition is not None).lower(), "alert": str(bool(incidents)).lower(),
                    "digest": edition["deployment"]["digest"] if edition else "", "checkpoint": checkpoint or ""}, lines)
    outcome = json.loads(next(line.removeprefix("Casares outcome: ") for line in lines if line.startswith("Casares outcome: ")))
    observe("cycle-prepared", at=datetime.now(UTC).isoformat(), checkpointSaved=written,
            checkpointOutcome="saved" if written else "unchanged", checkpointCommit=checkpoint,
            newIncidents=sorted(incidents),
            recoveredIncidents=sorted(set(saved.get("incidents", [])) - set(state.get("incidents", []))),
            **{key: value for key, value in outcome.items() if key != "commit"})
    if outcome["acquisition"] == "failed":
        raise RuntimeError("general acquisition failure; the public edition was preserved")
    if outcome["publication"] == "unverified":
        raise RuntimeError("no artifact was published and Pages did not verify the expected SHA and digest")


if __name__ == "__main__":
    main()
