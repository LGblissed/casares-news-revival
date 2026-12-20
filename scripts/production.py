"""Persist collection checkpoints and prepare Pages artifacts only when needed."""

import argparse
from copy import deepcopy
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
from uuid import uuid4
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from edition import (HEALTHY, KEEP, UTC, SourceError, acceptable_date, authorized_sources, canonical_url, collect,
                     current_article, event_record, fetch, ordered, public_edition, read_json, seed_state, sort_time,
                     write_json)
from scripts.observation_log import emit_observation
from scripts.acquisition_pacing import PublisherPacing
from scripts.effective_cycle import prepared as effective_prepared, finish as effective_finish
from scripts.slot_admission import claim as claim_slot
from scripts.release_integrity import MAX_FILE_BYTES, verify_local, verify_manifest


STATE_REF = "refs/heads/casares-state"
PUBLIC_URL = "https://lgblissed.github.io/casares-news-revival/"
RELEASE_FIELDS = {"commit": r"[a-f0-9]{40}", "digest": r"[a-f0-9]{64}", "manifestSha256": r"[a-f0-9]{64}",
                  "run": r"[1-9][0-9]*", "attempt": r"[1-9][0-9]*", "checkpoint": r"[a-f0-9]{40}"}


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


def git(*args, input_text=None, missing=None, env=None):
    process = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True,
                             input=input_text.encode("utf-8") if input_text is not None else None, env=env)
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
    for field in ("confirmedRelease", "pendingRelease"):
        record = saved.get(field)
        if isinstance(record, dict) and type(record.get("attempt")) is int and record["attempt"] > 0:
            record["attempt"] = str(record["attempt"])
    return ref, saved


def _health_projection(state):
    health = {key: state[key] for key in ("version", "lastEffectiveCycle", "lastAcquisitionSlot", "incidents",
                                        "confirmedRelease", "pendingRelease", "cycleHistory") if key in state}
    # Count only original timestamps from the confirmed public edition.
    # A rebuild, a new seed date, or a successful poll cannot reset this clock.
    edition = state.get("edition") or {}
    release = state.get("confirmedRelease") or {}
    if release.get("digest") and release["digest"] == (edition.get("deployment") or {}).get("digest"):
        latest = {}
        for story in edition.get("articles", []):
            published = story["published"]
            if story.get("via") == story["url"] or len(published) == 10:
                continue
            source = story["source"]
            if source not in latest or sort_time(published) > sort_time(latest[source]):
                latest[source] = published
        health["latestPublishedBySource"] = latest
    pacing = state.get("publisherPacing", {})
    health["publisherHolds"] = {
        origin: entry["at"] for origin, entry in pacing.items()
        if entry["reserved"] or entry["until"].startswith("9999-")
    }
    collectors = state.get("collectors", {})
    source_health = {}
    attempts = []  # A reservation alone does not prove a collector attempt.
    for source_id, collector in collectors.items():
        if isinstance(collector.get("lastAttempt"), str):
            attempts.append(collector["lastAttempt"])
        item = {
            "status": collector.get("status"),
            "lastAttempt": collector.get("lastAttempt"),
            "lastSuccess": collector.get("lastSuccess"),
            "latestPublication": collector.get("latestPublication"),
            "failures": collector.get("failures", 0),
        }
        origin = urlsplit(collector.get("feed") or "").netloc
        if origin and (entry := pacing.get(origin)):
            if entry["reserved"] and entry["delaySeconds"] is not None:
                item["holdReason"] = "origin-crash-hold"
                item["heldAt"] = entry["at"]
            elif entry["delaySeconds"] is None or entry["until"].startswith("9999-"):
                item["holdReason"] = "policy-unknown"
                item["heldAt"] = entry["at"]
            elif entry.get("until"):
                item["pacingUntil"] = entry["until"]
        source_health[source_id] = item
    if source_health:
        health["sourceHealth"] = source_health
    valid_attempts = []
    for stamp in attempts:
        try:
            parsed = datetime.fromisoformat(stamp)
            if parsed.tzinfo is not None:
                valid_attempts.append((parsed, stamp))
        except ValueError:
            pass
    if valid_attempts:
        health["lastAttempt"] = max(valid_attempts, key=lambda pair: pair[0])[1]
    return health


def save_checkpoint(parent, state, *, backup=None):
    if parent is not None and not re.fullmatch(r"[0-9a-f]{40}", parent):
        raise ValueError("invalid checkpoint parent")
    blob = git("hash-object", "-w", "--stdin", input_text=json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n")
    entries = f"100644 blob {blob}\tstate.json\n"
    health = _health_projection(state)
    heartbeat_blob = git("hash-object", "-w", "--stdin", input_text=json.dumps(health, separators=(",", ":")) + "\n")
    entries += f"100644 blob {heartbeat_blob}\thealth.json\n"
    old_backup = git("ls-tree", parent, "lkg.zip") if parent else ""
    if backup is not None:
        backup_id = subprocess.check_output(["git", "-C", str(ROOT), "hash-object", "-w", "--stdin"],
                                            input=backup).decode("ascii").strip()
        entries += f"100644 blob {backup_id}\tlkg.zip\n"
    elif old_backup:
        if not re.fullmatch(r"100644 blob [0-9a-f]{40}\tlkg\.zip", old_backup):
            raise ValueError("Invalid release backup entry")
        entries += old_backup + "\n"
    tree = git("mktree", input_text=entries)
    parents = ["-p", parent] if parent else []
    commit = git("-c", "user.name=github-actions[bot]", "-c",
                 "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                 "commit-tree", tree, *parents, "-m", "Checkpoint Casares News")
    # Git's pre-push hook sees the tip negotiated for this push, rather than a
    # separate ls-remote snapshot. receive-pack checks that tip when updating.
    python = Path(sys.executable).as_posix()
    if any(char.isspace() for char in python):
        raise RuntimeError("checkpoint guard requires a Python executable path without whitespace")
    scratch = ROOT / ".cache"
    scratch.mkdir(exist_ok=True)
    guard = Path(__file__).with_name("state_push_guard.py").read_bytes()
    hook_dir = scratch / f"state-guard-{uuid4().hex}"
    hook_dir.mkdir(mode=0o700 if os.name != "nt" else 0o777)
    hook = hook_dir / "pre-push"
    try:
        hook.write_bytes(f"#!{python}\n".encode() + guard)
        if os.name != "nt":
            hook.chmod(0o700)
        env = {**os.environ, "CASARES_STATE_PARENT": parent or "0" * 40, "CASARES_STATE_CHILD": commit}
        git("-c", "push.followTags=false", "-c", f"core.hooksPath={hook_dir.as_posix()}",
            "push", "origin", f"{commit}:{STATE_REF}", env=env)
    finally:
        hook.unlink(missing_ok=True)
        hook_dir.rmdir()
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
        # Recover rolling metadata from the selected recovery baseline.
        # Curated references are merged independently below.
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
        # Publishers refuse some GitHub runners and not others, so refusals are
        # routine: they become an incident after two dark days or eight failures in
        # a row (about two days of real runs). A response the parser cannot read
        # ("invalid") means the publisher changed its layout and needs a person
        # sooner, after three.
        limit = timedelta(minutes=max(48 * 60, source.get("minutes", 30) * 3))
        if (count >= 8 or (state["status"] == "invalid" and count >= 3)
                or (elapsed is not None and elapsed > limit)):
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
            observe=None, release_probe=None, require_exact_recovery=False, publisher_pacing=None):
    active = authorized_sources(sources)
    previous = saved.get("edition")
    sealed = "pendingRelease" in saved or "confirmedRelease" in saved
    # The decoded Pages snapshot is useful for comparison, but only an anchored
    # bundle can supply editorial records to a production recovery.
    trusted_current = current if release_probe == "confirmed" or not (sealed or require_exact_recovery) else None
    baseline = trusted_current or previous
    states = restore_collectors(sources, active, seed, saved.get("collectors", {}), baseline)
    polled = {}
    pacing_incidents = {incident for incident in saved.get("incidents", []) if incident.startswith("publisher-pacing-")}
    if live:
        if publisher_pacing:
            for source in active:
                if urlsplit(source["url"]).netloc in publisher_pacing.probes:
                    states[source["id"]].pop("robotsChecked", None)
        held = {origin for origin, entry in saved.get("publisherPacing", {}).items()
                if entry["reserved"] or entry["until"].startswith("9999-")}
        pacing_incidents = {"publisher-pacing-" + source["id"] for source in active
                            if urlsplit(source["url"]).netloc in held}

        def record_source(kind, **fields):
            if kind == "source-poll":
                polled[fields["source"]] = fields["status"]
            if kind == "source-deferred" and fields["reason"] in {"origin-crash-hold", "policy-unknown"}:
                pacing_incidents.add("publisher-pacing-" + fields["source"])
            if observe:
                observe(kind, **fields)

        updated = collect(active, states, now, request, scheduled=True, clock=clock, wait=wait, observe=record_source,
                          publisher_delay=publisher_pacing.delay_seconds if publisher_pacing else None)
        states.update(updated)
        if publisher_pacing:
            pacing_incidents.clear()
            final_pacing = publisher_pacing.finish()
            for source in active:
                entry = final_pacing.get(urlsplit(source["url"]).netloc)
                if entry and (entry["reserved"] or entry["until"].startswith("9999-")):
                    pacing_incidents.add("publisher-pacing-" + source["id"])
    publishable = build_candidate(sources, active, seed, agenda, states, now)
    digest = public_hash(publishable)
    has_live = (any(item["via"] != item["url"] for item in publishable["articles"])
                or any(states[source["id"]].get("events") for source in active))
    publishable["deployment"] = {
        "commit": commit, "digest": digest, "publishedAt": now.isoformat(timespec="seconds"), "hasLive": has_live,
    }
    portal_verified = bool(current) and (not require_exact_recovery or release_probe == "confirmed")
    portal_failures = 0 if portal_verified else saved.get("portalFailures", 0) + 1
    incidents, lines = health(active, states, portal_failures, now)
    incidents.update(pacing_incidents)
    degraded = sorted(source["id"] for source in active if source["id"] in incidents
                      or "publisher-pacing-" + source["id"] in pacing_incidents
                      or states[source["id"]]["status"] not in {"ok", "unchanged", "seed"})
    general_failure = bool(polled) and not any(status in HEALTHY for status in polled.values())
    public = (current or {}).get("deployment") or {}
    # A validated news.json can still belong to an incomplete Pages publication.
    changed = (not current or public.get("commit") != commit or public_hash(current) != digest
               or public.get("hasLive") != has_live or release_probe == "mismatch")
    acquired = has_live or any(states[source["id"]]["status"] in HEALTHY for source in active)
    # If the delivered baseline cannot be validated, only repair from a durable
    # copy after two failed probes. An empty runner may never replace the site.
    should_publish = changed and baseline is not None and (current is not None or portal_failures >= 2)
    if require_exact_recovery and release_probe != "confirmed":
        should_publish = False
    if general_failure or (live and active and not acquired):
        should_publish = False
    # Preserve the durable baseline when the observed snapshot belongs to a
    # pending release whose resources have not yet been checked.
    confirmed = saved.get("confirmedRelease") or saved.get("lastVerifiedPublication") or {}
    same_confirmed = all(public.get(key) and public[key] == confirmed.get(key) for key in ("commit", "digest"))
    retained = previous if sealed else baseline
    state = {
        "version": 1, "collectors": {source["id"]: states[source["id"]] for source in active},
        "edition": retained, "portalFailures": portal_failures, "incidents": sorted(incidents),
    }
    for key in ("pendingRelease", "confirmedRelease", "lastEffectiveCycle", "publisherPacing", "lastAcquisitionSlot",
                "releaseRecovery", "cycleHistory", "pacingReconciliations"):
        if key in saved:
            state[key] = saved[key]
    last_published = {key: public[key] for key in ("commit", "digest", "publishedAt") if key in public}
    if saved.get("lastVerifiedPublication"):
        state["lastVerifiedPublication"] = saved["lastVerifiedPublication"]
    elif last_published and not sealed and trusted_current is not None:
        # Adopt the independent snapshot baseline for installations predating manifests.
        state["lastVerifiedPublication"] = last_published
    already_published = (bool(current) and not changed and release_probe != "unavailable"
                         and (not require_exact_recovery or release_probe == "confirmed"))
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
        "lastExactBundleCheckAt": now.isoformat() if release_probe == "confirmed" else confirmed.get("confirmedAt"),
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


def verify_public_bundle(commit, digest, manifest_sha256, *, output=None):
    files = {}
    size = 0

    def read(name):
        nonlocal size
        url = PUBLIC_URL if name == "index.html" else PUBLIC_URL + name
        status, _, content = fetch(url, {"Cache-Control": "no-cache"}, limit=MAX_FILE_BYTES)
        if status in {404, 410}:
            raise ValueError(f"Public release resource is missing (HTTP {status}): {name}")
        if status != 200:
            raise SourceError(f"Public release resource returned HTTP {status}: {name}")
        if output is not None:
            size += len(content)
            if size > MAX_FILE_BYTES:
                raise ValueError("Public bundle is too large to recover")
            files[name] = content
        return content

    snapshot = json.loads(verify_manifest(read, manifest_sha256, commit, digest))
    expect_edition(snapshot, commit, digest)
    if output is not None:
        output.mkdir(parents=True)
        for name, content in files.items():
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    return snapshot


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


def valid_release(record):
    return isinstance(record, dict) and all(
        isinstance(record.get(key), str) and re.fullmatch(pattern, record[key])
        for key, pattern in RELEASE_FIELDS.items()
    )


def register_release(root, expected_parent, commit, digest, manifest_sha256, *, observe=None, purpose="publish"):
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
    if purpose != "publish":
        receipt["purpose"] = purpose
    if not valid_release(receipt):
        raise ValueError("Invalid staged release identity")
    if "pendingRelease" in saved and not valid_release(saved["pendingRelease"]):
        raise ValueError("Invalid pending release identity")
    if purpose != "publish":
        anchor = (saved.get("confirmedRelease"),) if purpose == "restore" else (
            saved.get("confirmedRelease"), saved.get("pendingRelease"))
        if not any(valid_release(item) and (item["commit"], item["digest"], item["manifestSha256"])
                   == (commit, digest, manifest_sha256) for item in anchor):
            raise ValueError("Recovery artifact lacks its checkpoint anchor")
        if purpose == "restore" and not browser_confirmed(anchor[0]):
            raise ValueError("Restoration requires browser-verified provenance")
    cycle = saved.get("preparedEffectiveCycle")
    if isinstance(cycle, dict) and all(cycle.get(k) == receipt.get(k) for k in ("commit", "digest", "run", "attempt")):
        receipt["effectiveCycle"] = cycle
    state = {key: value for key, value in saved.items() if key != "preparedEffectiveCycle"}
    checkpoint = save_checkpoint(parent, {**state, "pendingRelease": receipt})
    if observe and isinstance(previous := saved.get("pendingRelease"), dict):
        identity = {key: previous[key] for key in RELEASE_FIELDS}
        observe("release-superseded", at=staged_at, previous=identity,
                previousCheckpoint=parent, checkpointCommit=checkpoint)
    return checkpoint


def confirmed_checkpoint(saved, snapshot, at, *, browserVerification, **evidence):
    identity = snapshot["deployment"]
    published_at = identity.get("publishedAt")
    if not isinstance(published_at, str) or datetime.fromisoformat(published_at).tzinfo is None:
        raise ValueError("Verified snapshot lacks a publication timestamp")
    state = {key: value for key, value in saved.items() if key != "pendingRelease"}
    state["edition"] = snapshot
    state["confirmedRelease"] = {**saved["pendingRelease"], "confirmedAt": at,
                                 "browserVerification": browserVerification, **evidence}
    state["lastVerifiedPublication"] = {key: identity[key] for key in ("commit", "digest", "publishedAt")}
    return state


def confirm_release(commit, digest, manifest, receipt, observe, *, expected_checkpoint, artifact_root=None):
    run, attempt = (os.environ.get(key, "") for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    expected = dict(commit=commit, digest=digest, manifestSha256=manifest,
                    run=run, attempt=attempt, checkpoint=expected_checkpoint)
    if not valid_release(expected):
        raise ValueError("Invalid release or Actions attempt identity")
    artifact = f"github-pages-{run}-{attempt}"
    if receipt != f"{artifact}:{commit}:{digest}:{manifest}:{expected_checkpoint}":
        raise ValueError("Public smoke receipt does not match this release and Actions attempt")

    def matches(record):
        return valid_release(record) and all(record.get(key) == value for key, value in expected.items())

    parent, saved = load_checkpoint()
    if ("pendingRelease" not in saved and matches(saved.get("confirmedRelease"))
            and browser_confirmed(saved["confirmedRelease"])):
        print("Release already durably confirmed. Existing verification evidence is unchanged.")
        return parent
    if not parent or not matches(saved.get("pendingRelease")):
        raise ValueError("No matching pending release in the current checkpoint")
    snapshot = verify_public_bundle(commit, digest, manifest)
    at = datetime.now(UTC).isoformat()
    backup = None
    evidence = {}
    if artifact_root is not None:
        from scripts.release_backup import Anchor, capture
        _, backup = capture(Path(artifact_root), Anchor(manifest, commit, digest))
        evidence["backupSha256"] = hashlib.sha256(backup).hexdigest()
    state = confirmed_checkpoint(saved, snapshot, at, browserVerification={"artifact": artifact}, **evidence)
    cycle = saved["pendingRelease"].get("effectiveCycle")
    if isinstance(cycle, dict) and all(cycle.get(k) == expected[k] for k in ("commit", "digest", "run", "attempt")):
        state = effective_finish(state, cycle, saved["pendingRelease"], at)
    checkpoint = save_checkpoint(parent, state, backup=backup) if backup is not None else save_checkpoint(parent, state)
    observe("release-confirmed", at=at, publicCommit=commit, digest=digest, manifestSha256=manifest, artifact=artifact,
            previousCheckpoint=parent, checkpointCommit=checkpoint, verificationScope="exact-bundle-and-browser")
    report_effective(saved, state, checkpoint, observe)
    return checkpoint


def report_effective(before, after, checkpoint, observe):
    cycle = after.get("lastEffectiveCycle")
    if cycle and cycle != before.get("lastEffectiveCycle"):
        observe("cycle-effective", at=datetime.now(UTC).isoformat(), checkpointCommit=checkpoint,
                startedAt=cycle.get("startedAt"), verifiedAt=cycle["at"],
                manifestSha256=cycle["manifestSha256"], collectionOutcome=cycle["collectionOutcome"],
                polledSources=cycle.get("polledSources", {}), deferredSources=cycle.get("deferredSources", []))


def browser_confirmed(release):
    return valid_release(release) and release.get("browserVerification") == {
        "artifact": f"github-pages-{release['run']}-{release['attempt']}"}


def reconcile_release(saved, current, observe):
    pending = saved.get("pendingRelease")
    identity = (current or {}).get("deployment") or {}
    if "pendingRelease" not in saved:
        return saved, current, None
    if not valid_release(pending):
        observe("release-probe-failed", at=datetime.now(UTC).isoformat(), error="invalid-pending", outcome="unavailable")
        return saved, current, "unavailable"
    if any(identity.get(key) != pending[key] for key in ("commit", "digest")):
        return saved, current, None
    try:
        exact = verify_public_bundle(pending["commit"], pending["digest"], pending["manifestSha256"])
        confirmed_at = datetime.now(UTC).isoformat()
    except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError, TypeError) as error:
        verdict = "mismatch" if isinstance(error, ValueError) else "unavailable"
        observe("release-probe-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__, outcome=verdict)
        return saved, current, verdict
    identity = exact["deployment"]
    observe("release-observed", at=confirmed_at, publicCommit=identity["commit"], digest=identity["digest"],
            manifestSha256=pending["manifestSha256"])
    return saved, exact, "observed"


def probe_current_release(saved, current, observe):
    state, current, probe = reconcile_release(saved, current, observe)
    if probe in {"observed", "unavailable"}:
        return state, current, probe

    pending = saved.get("pendingRelease")
    confirmed = saved.get("confirmedRelease")
    identity = (current or {}).get("deployment") or {}
    if (not valid_release(confirmed)
            or (current and any(confirmed.get(key) != identity.get(key) for key in ("commit", "digest")))):
        return state, current, probe or ("unanchored" if current else "unavailable")
    if probe == "mismatch" and pending["manifestSha256"] == confirmed["manifestSha256"]:
        return state, current, probe

    try:
        current = verify_public_bundle(confirmed["commit"], confirmed["digest"], confirmed["manifestSha256"])
    except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError, TypeError) as error:
        verdict = "mismatch" if isinstance(error, ValueError) else "unavailable"
        observe("release-probe-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__, outcome=verdict)
        return state, current, verdict
    at = datetime.now(UTC).isoformat()
    observe("release-observed", at=at, publicCommit=confirmed["commit"], digest=confirmed["digest"],
            manifestSha256=confirmed["manifestSha256"])
    if isinstance(pending, dict):
        # A canceled deployment may complete later. Preserve the intent while
        # recording that the independently confirmed bundle is still served.
        observe("release-pending-not-observed", at=at, pendingRun=pending.get("run"),
                pendingAttempt=pending.get("attempt"), pendingManifestSha256=pending.get("manifestSha256"))
    return state, current, "confirmed" if browser_confirmed(confirmed) else "legacy-observed"


def prepare_recovery(state, probe, parent, work, now, observe):
    from scripts.pages_recovery import plan
    from scripts.release_backup import Anchor, MAX_BUNDLE_BYTES, materialize
    operation, release, reason = plan(state, probe, valid=valid_release, approved=browser_confirmed, now=now)
    observe("release-recovery", at=now.isoformat(), operation=operation, reason=reason)
    previous = state.get("releaseRecovery", {})
    if operation in {"normal", "clear"}:
        if operation == "clear":
            state.pop("pendingRelease", None)
        state["releaseRecovery"] = {key: value for key, value in previous.items() if key not in {"suspect", "suspectAt"}}
        return "publish", None
    if operation == "observe":
        state["releaseRecovery"] = {**previous, "suspect": release, "suspectAt": now.isoformat()}
    if operation == "recheck":
        verify_public_bundle(release["commit"], release["digest"], release["manifestSha256"], output=work)
        return operation, release
    if operation == "restore":
        ref = f"{parent}:lkg.zip"
        if int(git("cat-file", "-s", ref)) > MAX_BUNDLE_BYTES:
            raise ValueError("Verified backup blob exceeds its limit")
        blob = subprocess.check_output(["git", "-C", str(ROOT), "show", ref])
        if hashlib.sha256(blob).hexdigest() != release["backupSha256"]:
            raise ValueError("Last known good backup bytes do not match checkpoint")
        materialize(blob, work, Anchor(release["manifestSha256"], release["commit"], release["digest"]))
        stamps = [stamp for stamp in previous.get("restores", [])
                  if now - datetime.fromisoformat(stamp) < timedelta(hours=24)]
        state["releaseRecovery"] = {**previous, "restores": [*stamps, now.isoformat()]}
        if (pending := state.get("pendingRelease")) and pending["manifestSha256"] != release["manifestSha256"]:
            state["releaseRecovery"].update(blockedCommit=pending["commit"], blockedDigest=pending["digest"])
        return operation, release
    return "hold", None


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
    parser.add_argument("--purpose", choices=("publish", "recheck", "restore"), default="publish")
    parser.add_argument("--recovery-dir", type=Path)
    args = parser.parse_args()
    observe = partial(emit_observation, commit=args.commit, run=os.environ.get("GITHUB_RUN_ID"),
                      attempt=os.environ.get("GITHUB_RUN_ATTEMPT"), trigger=os.environ.get("GITHUB_EVENT_NAME"),
                      workflowSha=os.environ.get("GITHUB_WORKFLOW_SHA"), eventHeadSha=os.environ.get("EVENT_HEAD_SHA"),
                      ciRun=os.environ.get("VERIFIED_CI_RUN"), ciAttempt=os.environ.get("VERIFIED_CI_ATTEMPT"))
    if args.mode == "confirm-release":
        if args.snapshot or not args.artifact or not args.checkpoint:
            parser.error("confirm-release requires the expected --checkpoint and the exact local artifact")
        try:
            confirm_release(args.commit, args.digest, args.manifest_sha256, args.smoke_receipt, observe,
                            expected_checkpoint=args.checkpoint, artifact_root=args.artifact)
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
                                          observe=observe, purpose=args.purpose)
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
    cycle_started = datetime.now(UTC).isoformat()
    observe("cycle-start", mode=args.mode, at=cycle_started)
    parent, saved = load_checkpoint()
    if not parent:
        observe("checkpoint-required", at=datetime.now(UTC).isoformat())
        raise RuntimeError("production requires a verified durable checkpoint")
    live = args.mode == "live"
    if live:
        watchdog_id = os.environ.get("CASARES_WATCHDOG_ID", "")
        requested_slot = os.environ.get("CASARES_WATCHDOG_SLOT", "")
        if bool(watchdog_id) != bool(requested_slot):
            raise ValueError("watchdog dispatch requires both correlation ID and slot")
        admitted_at = datetime.now(UTC)
        slot, claimed, reason = claim_slot(saved, admitted_at, requested_slot or None)
        if claimed is None:
            observe("cycle-admission-skipped", at=admitted_at.isoformat(), slot=slot, reason=reason)
            github_outputs({"publish": "false", "alert": "false", "digest": "", "checkpoint": parent}, [])
            return
        parent = save_checkpoint(parent, claimed)
        saved = claimed
        cycle_started = admitted_at.isoformat()
        observe("cycle-admitted", at=cycle_started, slot=slot, checkpointCommit=parent)
    try:
        current = fetch_public()
    except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError) as error:
        print(f"Public edition probe failed: {type(error).__name__}")
        observe("edition-probe-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__)
        current = None
    reconciled, current, release_probe = probe_current_release(saved, current, observe)
    if current:
        last = saved.get("lastVerifiedPublication") or {}
        observe_public(observe, current, datetime.now(UTC).isoformat(),
                       index=last.get("digest") != (current.get("deployment") or {}).get("digest"))
    if saved.get("edition"):
        validate_snapshot(saved["edition"])
    config = [read_json(ROOT / "data" / name) for name in ("sources.json", "seed.json", "agenda.json")]
    persisted = saved
    clock = lambda: datetime.now(UTC)
    pacer = None
    if live:
        before_collection = deepcopy(reconciled)

        def reserve_publishers(ledger):
            nonlocal parent, persisted
            staged = {**before_collection, "publisherPacing": ledger}
            try:
                parent = save_checkpoint(parent, staged)
            except (subprocess.CalledProcessError, RuntimeError) as error:
                observe("publisher-reservation-failed", at=clock().isoformat(), error=type(error).__name__)
                raise
            persisted = staged

        pacer = PublisherPacing(authorized_sources(config[0]), reconciled["collectors"],
                                reconciled.get("publisherPacing", {}), reserve_publishers, clock=clock)
    deferrals = {}

    def record_observation(kind, **fields):
        if kind == "source-deferred":
            deferrals[fields["source"]] = fields
        observe(kind, **fields)

    state, edition, incidents, lines = prepare(*config, reconciled, current, clock(), args.commit,
                                               live=live, request=pacer.send if pacer else fetch, clock=clock, observe=record_observation,
                                               release_probe=release_probe, require_exact_recovery=True,
                                               publisher_pacing=pacer)
    if pacer:
        state["publisherPacing"] = pacer.finish()
    report_line = next((line for line in lines if line.startswith("Casares outcome: ")), None)
    if report_line:
        outcome = json.loads(report_line.removeprefix("Casares outcome: "))
        at = datetime.now(UTC).isoformat()
        active_sources = authorized_sources(config[0])
        active_origins = {urlsplit(source["url"]).netloc for source in active_sources}
        uncertain = any(origin in active_origins and (entry["reserved"] or entry["until"].startswith("9999-"))
                        for origin, entry in state.get("publisherPacing", {}).items())
        cycle = None if uncertain else effective_prepared(
            outcome, [source["id"] for source in active_sources],
            os.environ.get("GITHUB_RUN_ID"), os.environ.get("GITHUB_RUN_ATTEMPT"), at, deferrals, started_at=cycle_started)
        if cycle and edition:
            state["preparedEffectiveCycle"] = cycle
        elif cycle and release_probe == "confirmed" and outcome["publication"] == "verified":
            state = effective_finish(state, cycle, state.get("confirmedRelease"), at)
    checkpoint = parent
    written = state != persisted
    if written:
        try:
            checkpoint = save_checkpoint(parent, state)
        except (subprocess.CalledProcessError, RuntimeError) as error:
            observe("checkpoint-write-failed", at=datetime.now(UTC).isoformat(), error=type(error).__name__)
            raise
        report_effective(saved, state, checkpoint, observe)
    operation, recovery = "publish", None
    if args.recovery_dir:
        before = deepcopy(state.get("releaseRecovery"))
        pending = state.get("pendingRelease")
        operation, recovery = prepare_recovery(state, release_probe, checkpoint, args.recovery_dir, clock(), observe)
        if state.get("releaseRecovery") != before or state.get("pendingRelease") != pending:
            checkpoint = save_checkpoint(checkpoint, state)
        blocked = state.get("releaseRecovery", {})
        if edition and (blocked.get("blockedCommit"), blocked.get("blockedDigest")) == (args.commit, edition["deployment"]["digest"]):
            edition = None
    elif "pendingRelease" in state:
        operation = "hold"
    if operation != "publish":
        edition = None
    if edition:
        validate_snapshot(edition)
        shutil.copytree(ROOT / "site", ROOT / "dist", dirs_exist_ok=True)
        write_json(ROOT / "dist" / "news.json", edition)
    release = recovery or ((edition or {}).get("deployment") or {})
    github_outputs({"publish": str(bool(release)).lower(), "alert": str(bool(incidents)).lower(),
                    "operation": operation, "release_commit": release.get("commit", ""),
                    "manifest": release.get("manifestSha256", ""), "digest": release.get("digest", ""),
                    "checkpoint": checkpoint or ""}, lines)
    outcome = json.loads(next(line.removeprefix("Casares outcome: ") for line in lines if line.startswith("Casares outcome: ")))
    observe("cycle-prepared", at=datetime.now(UTC).isoformat(), checkpointSaved=written,
            checkpointOutcome="saved" if written else "unchanged", checkpointCommit=checkpoint,
            newIncidents=sorted(incidents),
            recoveredIncidents=sorted(set(saved.get("incidents", [])) - set(state.get("incidents", []))),
            **{key: value for key, value in outcome.items() if key != "commit"})
    if outcome["acquisition"] == "failed" and not recovery:
        raise RuntimeError("general acquisition failure; the public edition was preserved")
    if outcome["publication"] == "unverified" and not recovery:
        raise RuntimeError("no artifact was published and Pages did not verify the expected SHA and digest")


if __name__ == "__main__":
    main()
