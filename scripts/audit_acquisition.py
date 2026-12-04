"""Compare the production index or a direct source probe with the dated audit sample."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from edition import (UTC, HEALTHY, SourceError, authorized_sources, canonical_url, collect,
                     local_day, normalize_date, plain, read_json, seed_state, sort_time, write_json)
from scripts.production import fetch_public


def compare(sources, sample, records, states=None):
    result = {}
    for source in sources:
        key = source["id"]
        reference = [item for item in sample["records"] if item["source"] == key]
        if not reference:
            continue
        visible = [item for item in records if item["source"] == key]
        counts = Counter(canonical_url(item["url"], source) for item in visible)
        by_url = {canonical_url(item["url"], source): item for item in visible}
        state = (states or {}).get(key, {})
        observations = state.get("observations", {})
        delays = []
        report = {
            "probeStatus": state.get("status"),
            "lastFeedSelection": state.get("selection"),
            "territorialDecisions": dict(Counter(entry["decision"]["verdict"] for entry in observations.values())),
            "articleDetailRequests": state.get("detailRequests"),
            "sampleLocal": sum(item["eligible"] for item in reference),
            "sampleControls": sum(not item["eligible"] for item in reference),
            "acquired": 0, "curatedOnly": 0, "incorrectInclusions": 0, "duplicates": sum(count - 1 for count in counts.values()),
            "exactTitle": 0, "exactLocalDate": 0, "exactKnownTime": 0, "knownTimeCompared": 0,
            "exactCanonicalUrl": 0, "omissions": [], "mismatches": [], "incorrectLinks": [],
            "acquiredInWindow": sum(item["via"] != item["url"] and
                                    sample["start"] <= local_day(item["published"]) <= sample["end"]
                                    for item in visible),
        }
        for expected in reference:
            url = canonical_url(expected["url"], source)
            item = by_url.get(url)
            if not expected["eligible"]:
                if item:
                    report["incorrectInclusions"] += 1
                    report["incorrectLinks"].append(url)
                continue
            if not item or item["via"] == item["url"]:
                report["curatedOnly"] += bool(item)
                decision = observations.get(url, {}).get("decision")
                reason = "curated reference only" if item else (
                    f"source {state['status']}" if state.get("status") and state["status"] not in HEALTHY
                    else decision["verdict"] if decision and decision["verdict"] != "include"
                    else "absent from the acquired snapshot; feed inclusion unknown")
                report["omissions"].append({"url": url, "reason": reason, "territorialEvidence": decision})
                continue
            report["acquired"] += 1
            date = normalize_date(expected["published"])
            checks = {
                "exactTitle": plain(expected["title"]) == item["title"],
                "exactLocalDate": local_day(date) == local_day(item["published"]),
                "exactCanonicalUrl": url == item["url"],
            }
            if len(date) > 10:
                report["knownTimeCompared"] += 1
                checks["exactKnownTime"] = date == item["published"]
            report["mismatches"].extend({"url": url, "field": field} for field, match in checks.items() if not match)
            for field, match in checks.items():
                report[field] += match
            seen = state.get("firstSeen", {}).get(url)
            if seen and len(item["published"]) > 10:
                delays.append(round((sort_time(seen) - sort_time(item["published"])).total_seconds() / 60, 1))
        report["observationDelayMinutes"] = {"count": len(delays), "median": median(delays), "max": max(delays)} if delays else None
        result[key] = report
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    probe = parser.add_mutually_exclusive_group(required=True)
    probe.add_argument("--live", action="store_true", help="One bounded probe of authorized source endpoints")
    probe.add_argument("--public", action="store_true", help="Validate and compare GitHub Pages news.json")
    probe.add_argument("--snapshot", type=Path, help="Compare a saved snapshot")
    parser.add_argument("--sample", type=Path, default=ROOT / "tests/fixtures/acquisition-sample.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    sources = read_json(ROOT / "data/sources.json")
    sample = read_json(args.sample)
    states = None
    try:
        if args.live:
            active = authorized_sources(sources)
            states = collect(active, seed_state(sources, {"articles": []}), datetime.now(UTC))
            articles = [item for state in states.values() for item in state["articles"]]
        else:
            articles = (fetch_public() if args.public else read_json(args.snapshot))["articles"]
    except (SourceError, OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Acquisition audit unavailable: {error}\n")
    report = {
        "observedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "live" if args.live else "public" if args.public else "saved snapshot",
        "window": [sample["start"], sample["end"]],
        "sources": compare(sources, sample, articles, states),
    }
    if args.out:
        write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(args.live and not any(state["status"] in HEALTHY for state in states.values()))


if __name__ == "__main__":
    raise SystemExit(main())
