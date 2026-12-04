"""Persist collection checkpoints and prepare Pages artifacts only when needed."""

import argparse
from datetime import datetime, timedelta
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

from edition import (HEALTHY, KEEP, UTC, SourceError, authorized_sources, canonical_url, collect,
                     event_record, fetch, ordered, public_edition, read_json, seed_state, write_json)
from scripts.weather import refresh_weather


STATE_REF = "refs/heads/casares-state"
PUBLIC_URL = "https://lgblissed.github.io/casares-news-revival/"


def public_hash(snapshot):
    sources = [{key: source[key] for key in ("id", "name", "url")} for source in snapshot["sources"]]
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
    if saved.get("version") != 1:
        raise ValueError("unsupported durable checkpoint")
    return ref, saved


def save_checkpoint(parent, state):
    blob = git("hash-object", "-w", "--stdin", input_text=json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n")
    entries = f"100644 blob {blob}\tstate.json\n"
    if (weather := state["weather"].get("data")):
        forecast = git("hash-object", "-w", "--stdin", input_text=json.dumps(weather, ensure_ascii=False) + "\n")
        entries += f"100644 blob {forecast}\tweather.json\n"
    tree = git("mktree", input_text=entries)
    parents = ["-p", parent] if parent else []
    commit = git("-c", "user.name=github-actions[bot]", "-c",
                 "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                 "commit-tree", tree, *parents, "-m", "Checkpoint Casares News")
    git("-c", "push.followTags=false", "push", "origin", f"{commit}:{STATE_REF}")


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
        previous_items = (item for item in baseline.get("articles", []) if item["source"] == key
                          and item["via"] == source["feed"] and canonical_url(item["url"], source) == item["url"])
        articles = {item["url"]: item for item in previous_items}
        articles.update({item["url"]: item for item in state["articles"]})
        state["articles"] = ordered(articles.values())[:KEEP]
        events = {item["url"]: item for item in baseline.get("events", []) if item["source"] == source["name"]}
        events.update({item["url"]: item for item in state.get("events", [])})
        if events:
            state["events"] = list(events.values())
    return states


def build_candidate(sources, active, seed, agenda, states):
    curated = seed_state(sources, seed)
    for source in active:
        key = source["id"]
        articles = {item["url"]: item for item in curated[key]["articles"]}
        articles.update({item["url"]: item for item in states[key]["articles"]})
        curated[key] = {**states[key], "articles": list(articles.values())}
    candidate = public_edition(sources, curated, seed["date"], None)
    candidate["sources"] = [{key: source[key] for key in ("id", "name", "url")} for source in candidate["sources"]]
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
        age = f"{elapsed.total_seconds() / 3600:.1f}h" if elapsed is not None else "unknown"
        count = state.get("failures", 0)
        limit = timedelta(minutes=max(24 * 60, source.get("minutes", 30) * 3))
        if count >= 3 or (elapsed is not None and elapsed > limit):
            incidents.add(key)
        lines.append(f"- {key}: {state['status']}, latest valid acquisition {last or 'none'} ({age}), "
                     f"consecutive errors {count}.")
    return incidents, lines


def prepare(sources, seed, agenda, saved, current, now, commit, *, live, request=fetch):
    active = authorized_sources(sources)
    previous = saved.get("edition")
    baseline = current or previous
    states = restore_collectors(sources, active, seed, saved.get("collectors", {}), baseline)
    if live:
        states.update(collect(active, states, now, request, scheduled=True))
    weather = refresh_weather(saved.get("weather", {}), now, request) if live else saved.get("weather", {})
    publishable = build_candidate(sources, active, seed, agenda, states)
    digest = public_hash(publishable)
    has_live = (any(item["via"] != item["url"] for item in publishable["articles"])
                or any(states[source["id"]].get("events") for source in active))
    publishable["deployment"] = {
        "commit": commit, "digest": digest, "publishedAt": now.isoformat(timespec="seconds"), "hasLive": has_live,
    }
    portal_failures = 0 if current else saved.get("portalFailures", 0) + 1
    incidents, lines = health(active, states, portal_failures, now)
    if weather.get("failures", 0) >= 3:
        incidents.add("weather")
    lines.append(f"- Weather: latest valid refresh {weather.get('lastSuccess', 'none')}, "
                 f"consecutive errors {weather.get('failures', 0)}.")
    changed = not current or current.get("deployment", {}).get("commit") != commit or public_hash(current) != digest
    acquired = has_live or any(states[source["id"]]["status"] in HEALTHY for source in active)
    # If the delivered baseline cannot be validated, only repair from a durable
    # copy after two failed probes. An empty runner may never replace the site.
    should_publish = changed and (current is not None or (previous is not None and portal_failures >= 2))
    if live and active and not acquired:
        should_publish = False
    if should_publish:
        retained = publishable
    else:
        retained = previous or current
    state = {
        "version": 1, "collectors": {source["id"]: states[source["id"]] for source in active},
        "edition": retained, "portalFailures": portal_failures, "incidents": sorted(incidents),
        "weather": weather,
    }
    new_incidents = incidents - set(saved.get("incidents", []))
    lines += ["", f"Commit: `{commit}`. Public hash: `{digest}`. Publish required: {should_publish}."]
    if new_incidents:
        lines.append("New persistent incidents: " + ", ".join(sorted(new_incidents)) + ".")
    return state, publishable if should_publish else None, new_incidents, lines


def github_outputs(values, summary):
    print("\n".join(summary))
    for key, content in (("GITHUB_OUTPUT", "\n".join(f"{name}={value}" for name, value in values.items())),
                         ("GITHUB_STEP_SUMMARY", "\n".join(summary))):
        if path := os.environ.get(key):
            with open(path, "a", encoding="utf-8") as stream:
                stream.write(content + "\n")


def verify_public(commit, digest):
    for _ in range(12):
        try:
            snapshot = fetch_public()
            identity = snapshot.get("deployment", {})
            status, _, body = fetch(PUBLIC_URL, {"Cache-Control": "no-cache"}, limit=128_000)
            if (identity.get("commit") == commit and identity.get("digest") == digest
                    and status == 200 and b"<title>Casares News" in body):
                print(f"Verified Pages commit {commit}, edition {digest}.")
                return
        except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError):
            pass
        time.sleep(5)
    raise RuntimeError("Pages has not confirmed the expected site and validated edition")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["code", "live", "verify"])
    parser.add_argument("--commit", required=True)
    parser.add_argument("--digest")
    args = parser.parse_args()
    if args.mode == "verify":
        verify_public(args.commit, args.digest)
        return
    parent, saved = load_checkpoint()
    try:
        current = fetch_public()
    except (SourceError, ValueError, subprocess.CalledProcessError, AttributeError, KeyError) as error:
        print(f"Public edition probe failed: {type(error).__name__}")
        current = None
    if saved.get("edition"):
        validate_snapshot(saved["edition"])
    config = [read_json(ROOT / "data" / name) for name in ("sources.json", "seed.json", "agenda.json")]
    state, edition, incidents, lines = prepare(*config, saved, current, datetime.now(UTC), args.commit,
                                               live=args.mode == "live")
    if edition:
        validate_snapshot(edition)
        shutil.copytree(ROOT / "site", ROOT / "dist", dirs_exist_ok=True)
        write_json(ROOT / "dist" / "news.json", edition)
    if state != saved:
        save_checkpoint(parent, state)
    github_outputs({"publish": str(edition is not None).lower(), "alert": str(bool(incidents)).lower(),
                    "digest": edition["deployment"]["digest"] if edition else ""}, lines)


if __name__ == "__main__":
    main()
