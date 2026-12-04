"""Read exported Pages workflow logs and compare them with optional manual samples."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from statistics import median

if __package__:
    from .observation_log import PREFIX
else:
    from observation_log import PREFIX


def time_of(value):
    if not isinstance(value, str) or len(value) <= 10:
        return None
    value = datetime.fromisoformat(value)
    return value if value.tzinfo else None


def read_events(paths):
    events, malformed = {}, 0
    for path in paths:
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if PREFIX not in line:
                continue
            try:
                event = json.loads(line.split(PREFIX, 1)[1])
                if event["version"] != 1:
                    continue
                at = time_of(event.get("at") or event.get("lastAttempt"))
                if at is None:
                    raise ValueError("record lacks a timestamp with offset")
            except (ValueError, KeyError, TypeError):
                malformed += 1
                continue
            events[json.dumps(event, sort_keys=True)] = (at, event)
    return sorted(events.values(), key=lambda row: row[0]), malformed


def editions(rows):
    chunks, snapshots = defaultdict(dict), []
    for at, event in rows:
        if event["kind"] == "edition-articles":
            chunks[event["digest"]][event["offset"]] = event["ids"]
        elif event["kind"] == "edition-observed":
            snapshots.append((at, event))
    for at, event in snapshots:
        parts = sorted(chunks[event["digest"]].items())
        ids = set()
        size = 0
        for offset, values in parts:
            if size != offset:
                break
            size += len(values)
            ids.update(values)
        yield at, event, ids if size == len(ids) == event["articleCount"] else None


def delay_summary(values):
    return {"n": len(values), "medianMinutes": round(median(values), 2) if values else None,
            "maxMinutes": round(max(values), 2) if values else None}


def delay(first, last):
    return (last - first).total_seconds() / 60 if first is not None and last >= first else None


def records(rows):
    items = {}
    prepared = {(event["run"], event["attempt"]) for _, event in rows if event["kind"] == "cycle-prepared"}
    for at, event in rows:
        if event["kind"] not in {"source-poll", "source-records"}:
            continue
        for entry in event.get("decisions", []):
            record = items.setdefault((event["source"], entry["url"]), {"firstObserved": at})
            record.update(entry)
        for url in event.get("discoveredWithoutDecision", []):
            items.setdefault((event["source"], url), {"firstObserved": at})
        for url in event.get("newAcquisitionURLs", []):
            record = items.setdefault((event["source"], url), {"firstObserved": at})
            if (event["run"], event["attempt"]) in prepared:
                record.setdefault("firstAcquired", at)
    return items


def article_id(url):
    return hashlib.sha256(url.encode()).hexdigest()


def aggregate(rows, published):
    reports, schedules, prepared = {}, [], 0
    incidents, recoveries = Counter(), Counter()
    for at, event in rows:
        if event["kind"] == "cycle-start" and event.get("trigger") == "schedule":
            schedules.append(at)
        if event["kind"] == "cycle-prepared":
            prepared += 1
            incidents.update(event.get("newIncidents", []))
            recoveries.update(event.get("recoveredIncidents", []))
        if event["kind"] not in {"source-poll", "source-deferred"}:
            continue
        source = reports.setdefault(event["source"], {"attempts": 0, "valid": 0, "requests": 0, "bytes": 0,
                                                      "seconds": 0, "outcomes": Counter(), "http": Counter(),
                                                      "deferred": Counter(), "recovery": Counter()})
        if event["kind"] == "source-deferred":
            source["deferred"][event["reason"]] += 1
            continue
        source["attempts"] += 1
        source["valid"] += event["status"] in {"ok", "unchanged"}
        for field in ("lastAttempt", "lastSuccess", "latestPublication", "failures"):
            source[field] = event.get(field)
        for field in ("requests", "bytes", "seconds"):
            source[field] += event[field]
        source["http"].update(event["http"])
        source["outcomes"][event["outcome"]] += 1
        if recovery := event.get("recovery"):
            source["recovery"][recovery["status"]] += 1

    first_public = {}
    for at, _, ids in published:
        for item in ids or ():
            first_public.setdefault(item, at)
    discoveries = records(rows)
    for key, source in reports.items():
        items = {url: item for (owner, url), item in discoveries.items() if owner == key}
        source["observedVerdicts"] = Counter(item.get("verdict", "undetermined") for item in items.values())
        recovered = [item for item in items.values() if item.get("channel") == "recovery"]
        source["recoveryAdmissions"] = sum("firstAcquired" in item for item in recovered)
        acquired = [(url, item) for url, item in items.items() if "firstAcquired" in item]
        source["firstAcquisitionsObserved"] = len(acquired)
        source["firstDetectionsObserved"] = len(items)
        acquisition_delays, publication_delays, distribution_delays = [], [], []
        for url, item in acquired:
            original = time_of(item.get("published"))
            if (minutes := delay(original, item["firstAcquired"])) is not None:
                acquisition_delays.append(minutes)
            if public := first_public.get(article_id(url)):
                if (minutes := delay(original, public)) is not None:
                    publication_delays.append(minutes)
                if (minutes := delay(item["firstAcquired"], public)) is not None:
                    distribution_delays.append(minutes)
        source["originalToAcquisition"] = delay_summary(acquisition_delays)
        source["originalToPublicObservation"] = delay_summary(publication_delays)
        source["acquisitionToPublicObservation"] = delay_summary(distribution_delays)
    last = published[-1][1] if published else None
    return {"scheduledStartsObserved": len(schedules), "preparedCyclesObserved": prepared,
            "scheduleGapsOver30m": [round(delay(left, right), 2) for left, right in zip(schedules, schedules[1:])
                                   if right - left > timedelta(minutes=30)],
            "publicProbesObserved": len(published), "lastPublicObservation": last,
            "publicProbeFailures": sum(event["kind"] == "edition-probe-failed" for _, event in rows),
            "incidents": incidents, "recoveries": recoveries, "sources": reports}


def compare_sample(sample, rows, end):
    windows = sample["windows"]
    records_by_url, results = records(rows), []
    published = list(editions(rows))
    reviewed = Counter(window["status"] for window in windows)
    counted = set()
    by_source = defaultdict(Counter)
    for window in windows:
        if window["status"] != "reviewed":
            continue
        for note in window["notes"]:
            key = (window["source"], note["url"])
            if key in counted:
                continue
            counted.add(key)
            item = records_by_url.get(key, {})
            publication = next((at for at, _, ids in published if ids is not None and article_id(key[1]) in ids), None)
            last_index = max((at for at, _, ids in published if ids is not None and at <= end), default=None)
            if publication:
                status = "published"
            elif (acquired := item.get("firstAcquired")) and last_index and last_index >= acquired:
                status = "acquired-not-observed-public"
            elif item.get("verdict") in {"exclude", "uncertain"}:
                status = item["verdict"]
            elif not item and window.get("discoveryEvidenceComplete") is True:
                status = "not-discovered"
            else:
                status = "indeterminate"
            results.append({**note, "source": key[0], "status": status,
                            "firstPublicObservation": publication.isoformat() if publication else None})
            by_source[key[0]][status] += 1
    statuses = Counter(item["status"] for item in results)
    return {"windows": reviewed, "published": statuses["published"], "relevant": len(results),
            "reviewedEmptyWindows": sum(window["status"] == "reviewed" and not window["notes"] for window in windows),
            "statuses": statuses, "bySource": {key: {"published": values["published"], "relevant": sum(values.values()),
                                                     "statuses": values} for key, values in by_source.items()},
            "notes": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+", help="UTF-8 Actions logs or directories containing .log files")
    parser.add_argument("--end", type=datetime.fromisoformat, default=datetime.now(timezone.utc))
    parser.add_argument("--sample", type=Path, help="Independently annotated sample JSON")
    args = parser.parse_args()
    if args.end.tzinfo is None:
        parser.error("--end must include the time zone")
    paths = [file for path in args.logs for file in (sorted(path.glob("*.log")) if path.is_dir() else [path])]
    events, malformed = read_events(paths)
    output = {"logsRead": len(paths), "malformedRecords": malformed, "end": args.end.isoformat(), "revisions": {}}
    for commit in sorted({event["commit"] for _, event in events}):
        rows = [(at, event) for at, event in events if event["commit"] == commit and at <= args.end]
        publications = [row for row in editions(rows) if row[1]["publicCommit"] == commit]
        output["revisions"][commit] = {
            label: aggregate([row for row in rows if row[0] > args.end - timedelta(days=days)],
                             [row for row in publications if row[0] > args.end - timedelta(days=days)])
            for label, days in (("24h", 1), ("7d", 7), ("30d", 30))
        }
    if args.sample:
        sample = json.loads(args.sample.read_text(encoding="utf-8-sig"))
        start = time_of(sample["start"])
        if start is None:
            parser.error("sample start must include the time zone")
        rows = [(at, event) for at, event in events if start <= at <= args.end and event["commit"] == sample["commit"]
                and event.get("publicCommit", sample["commit"]) == sample["commit"]]
        if sample.get("mode") == "production" and not any(
                at == start and event["kind"] == "cycle-start" and event["trigger"] == "schedule"
                and event.get("run") == str(sample["firstScheduledRun"]) for at, event in rows):
            parser.error("production sample start must match the verified SHA's scheduled cycle in the logs")
        output["sample"] = {"commit": sample["commit"], "start": start.isoformat(),
                            **compare_sample(sample, rows, args.end)}
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
