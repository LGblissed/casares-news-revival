"""Read exported Pages workflow logs and compare them with optional manual samples."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median

if __package__:
    from .observation_log import PREFIX
else:
    from observation_log import PREFIX


COMMIT = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"[a-f0-9]{64}")


def time_of(value):
    if not isinstance(value, str) or len(value) <= 10:
        return None
    value = datetime.fromisoformat(value)
    return value if value.tzinfo else None


def text(value):
    return isinstance(value, str) and bool(value)


def strings(values):
    return isinstance(values, list) and all(text(value) for value in values)


def count(value):
    return type(value) is int and value >= 0


def hex_value(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def valid_event(event):
    """Check fields the reporter consumes, allowing other v1 metadata."""
    if not text(event.get("kind")) or not hex_value(COMMIT, event.get("commit")):
        return False
    if any(event.get(key) is not None and not text(event[key]) for key in ("run", "attempt")):
        return False
    kind = event["kind"]
    if kind in {"source-poll", "source-records", "source-deferred"} and not text(event.get("source")):
        return False
    if kind in {"source-poll", "source-records"}:
        decisions = event.get("decisions", [])
        if (not isinstance(decisions, list)
                or any(not isinstance(entry, dict) or not text(entry.get("url"))
                       or any(key in entry and not text(entry[key]) for key in ("verdict", "channel"))
                       for entry in decisions)
                or any(not strings(event.get(key, [])) for key in ("discoveredWithoutDecision", "newAcquisitionURLs"))):
            return False
        for entry in decisions:
            published = entry.get("published")
            if published is not None and (
                    not isinstance(published, str)
                    or (len(published) != 10 and time_of(published) is None)):
                return False
    if kind == "source-poll":
        seconds = event.get("seconds")
        http = event.get("http")
        recovery = event.get("recovery")
        return (all(count(event.get(key)) for key in ("requests", "bytes"))
                and type(seconds) in {int, float} and math.isfinite(seconds) and seconds >= 0
                and isinstance(http, dict) and all(count(value) for value in http.values())
                and all(text(event.get(key)) for key in ("status", "outcome"))
                and (recovery is None or (isinstance(recovery, dict) and text(recovery.get("status")))))
    if kind == "source-deferred":
        return text(event.get("reason")) and count(event.get("requests", 0))
    if kind == "cycle-prepared":
        return (all(strings(event.get(key, [])) for key in ("newIncidents", "recoveredIncidents"))
                and ("checkpointSaved" not in event or type(event["checkpointSaved"]) is bool)
                and ("checkpointOutcome" not in event or text(event["checkpointOutcome"])))
    if kind == "edition-articles":
        ids = event.get("ids")
        return (hex_value(DIGEST, event.get("digest")) and count(event.get("offset"))
                and isinstance(ids, list) and bool(ids) and all(hex_value(DIGEST, value) for value in ids))
    if kind == "edition-observed":
        return (hex_value(DIGEST, event.get("digest")) and count(event.get("articleCount"))
                and hex_value(COMMIT, event.get("publicCommit"))
                and ("indexed" not in event or type(event["indexed"]) is bool))
    if kind in {"release-observed", "release-confirmed"}:
        return (hex_value(COMMIT, event.get("publicCommit"))
                and all(hex_value(DIGEST, event.get(key)) for key in ("digest", "manifestSha256"))
                and (kind == "release-observed" or hex_value(COMMIT, event.get("checkpointCommit"))))
    return True


def read_events(paths):
    events, malformed = {}, 0
    for path in paths:
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if PREFIX not in line:
                continue
            try:
                event = json.loads(line.split(PREFIX, 1)[1])
                if not isinstance(event, dict) or type(event.get("version")) is not int:
                    raise ValueError("record lacks a version")
                if event["version"] != 1:
                    continue
                at = time_of(event.get("at") or event.get("lastAttempt"))
                if at is None or not valid_event(event):
                    raise ValueError("invalid observation")
            except (ValueError, TypeError, OverflowError):
                malformed += 1
                continue
            events[json.dumps(event, sort_keys=True)] = (at, event)
    return sorted(events.values(), key=lambda row: row[0]), malformed


def run_identity(event):
    if event.get("run") and event.get("attempt"):
        return event["commit"], event["run"], event["attempt"]
    return None


def index_identity(at, event):
    return at, event["digest"], event["commit"], event.get("run"), event.get("attempt")


def complete_index(parts, count):
    ids = []
    for offset, values in sorted(parts.items()):
        if len(ids) != offset:
            return None
        ids.extend(values)
    return tuple(ids) if len(ids) == len(set(ids)) == count else None


def editions(rows):
    chunks, snapshots, conflicting_chunks = defaultdict(dict), [], set()
    for at, event in rows:
        if event["kind"] == "edition-articles":
            key = index_identity(at, event)
            previous = chunks[key].setdefault(event["offset"], event["ids"])
            if previous != event["ids"]:
                conflicting_chunks.add(key)
        elif event["kind"] == "edition-observed":
            snapshots.append((at, event))
    decoded, content, conflicting_digests = [], {}, set()
    for at, event in snapshots:
        key = index_identity(at, event)
        ids = None if key in conflicting_chunks else complete_index(chunks.get(key, {}), event["articleCount"])
        decoded.append((at, event, key, ids))
        digest = event["digest"]
        if ids is not None and content.setdefault(digest, ids) != ids:
            conflicting_digests.add(digest)
    known = {}
    for at, event, key, ids in decoded:
        digest = event["digest"]
        if digest in conflicting_digests or key in conflicting_chunks:
            yield at, event, None
            continue
        if ids is not None:
            known[digest] = ids
        elif key not in chunks and not event.get("indexed"):
            # A digest can reuse an earlier complete index. Incomplete chunks
            # from different observations cannot create a new complete index.
            ids = known.get(digest)
        yield at, event, set(ids) if ids is not None and len(ids) == event["articleCount"] else None


def delay_summary(values):
    return {"n": len(values), "medianMinutes": round(median(values), 2) if values else None,
            "maxMinutes": round(max(values), 2) if values else None}


def delay(first, last):
    return (last - first).total_seconds() / 60 if first is not None and last >= first else None


def records(rows):
    items = {}
    prepared = defaultdict(list)
    for at, event in rows:
        if event["kind"] == "cycle-prepared" and (cycle := run_identity(event)) is not None:
            prepared[cycle].append((at, event))
    for at, event in rows:
        if event["kind"] not in {"source-poll", "source-records"}:
            continue
        for entry in event.get("decisions", []):
            record = items.setdefault((event["source"], entry["url"]), {"firstObserved": at})
            # Decision metadata must not overwrite evidence established by
            # the run and checkpoint join.
            record.update({key: entry[key] for key in ("url", "published", "via", "channel", "verdict", "reasons")
                           if key in entry})
        for url in event.get("discoveredWithoutDecision", []):
            items.setdefault((event["source"], url), {"firstObserved": at})
        for url in event.get("newAcquisitionURLs", []):
            record = items.setdefault((event["source"], url), {"firstObserved": at})
            if (event["kind"] != "source-poll" or event["requests"] == 0
                    or event["status"] not in {"ok", "unchanged", "partial"}):
                continue
            proofs = prepared.get(run_identity(event), [])
            if len(proofs) != 1 or proofs[0][0] < at:
                continue
            _, proof = proofs[0]
            if proof.get("checkpointSaved") is not True:
                continue
            if proof.get("checkpointOutcome") == "saved" and hex_value(COMMIT, proof.get("checkpointCommit")):
                evidence = "checkpoint-commit"
            elif "checkpointOutcome" not in proof:
                # Older emitters claimed a save even if state was unchanged.
                evidence = "legacy-checkpoint-claim"
            else:
                continue
            if "firstAcquired" not in record:
                record["firstAcquired"] = at
                record["firstAcquisitionEvidence"] = evidence
    return items


def article_id(url):
    return hashlib.sha256(url.encode()).hexdigest()


def aggregate(rows, published):
    reports, schedules, prepared = {}, [], 0
    incidents, recoveries = Counter(), Counter()
    polled, requested, deferred = set(), set(), set()
    last_scheduled = last_release = last_confirmation = None
    for at, event in rows:
        if event["kind"] == "cycle-start" and event.get("trigger") == "schedule":
            schedules.append(at)
            last_scheduled = {"at": at.isoformat(), **{key: event[key] for key in
                              ("run", "attempt", "commit", "workflowSha", "eventHeadSha", "ciRun", "ciAttempt")
                              if key in event}}
        if event["kind"] == "cycle-prepared":
            prepared += 1
            incidents.update(event.get("newIncidents", []))
            recoveries.update(event.get("recoveredIncidents", []))
        if event["kind"] in {"release-observed", "release-confirmed"}:
            last_release = event
        if event["kind"] == "release-confirmed":
            last_confirmation = event
        if event["kind"] not in {"source-poll", "source-deferred"}:
            continue
        source = reports.setdefault(event["source"], {"attempts": 0, "valid": 0, "requests": 0, "bytes": 0,
                                                      "seconds": 0, "outcomes": Counter(), "http": Counter(),
                                                      "deferred": Counter(), "recovery": Counter()})
        if event["kind"] == "source-deferred":
            source["deferred"][event["reason"]] += 1
            requests = event.get("requests", 0)
            source["requests"] += requests
            if (cycle := run_identity(event)) is not None:
                deferred.add(cycle)
                if requests:
                    requested.add(cycle)
            continue
        if (cycle := run_identity(event)) is not None:
            polled.add(cycle)
            if event["requests"] > 0:
                requested.add(cycle)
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
        source["firstAcquisitionEvidence"] = Counter(item["firstAcquisitionEvidence"] for _, item in acquired)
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
            "lastScheduledStartObserved": last_scheduled,
            "cyclesWithRequestsObserved": len(requested), "cyclesOnlyDeferredObserved": len(deferred - polled - requested),
            "scheduleGapsOver30m": [round(delay(left, right), 2) for left, right in zip(schedules, schedules[1:])
                                   if right - left > timedelta(minutes=30)],
            "publicProbesObserved": len(published), "lastPublicObservation": last,
            "publicIndicesUnavailable": sum(ids is None for _, _, ids in published),
            "lastExactReleaseObserved": last_release,
            "lastDurableConfirmationObserved": last_confirmation,
            "confirmationFailures": sum(event["kind"] == "release-confirmation-failed" for _, event in rows),
            "supersededReleases": sum(event["kind"] == "release-superseded" for _, event in rows),
            "collectionOutcomes": Counter(event["collectionOutcome"] for _, event in rows
                                          if event["kind"] == "cycle-prepared" and text(event.get("collectionOutcome"))),
            "releaseProbeFailures": sum(event["kind"] == "release-probe-failed" for _, event in rows),
            "unobservedPendingReleases": sum(event["kind"] == "release-pending-not-observed" for _, event in rows),
            "publisherReservationFailures": sum(event["kind"] == "publisher-reservation-failed" for _, event in rows),
            "checkpointWriteFailures": sum(event["kind"] == "checkpoint-write-failed" for _, event in rows),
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
                            **({"acquisitionEvidence": item["firstAcquisitionEvidence"]} if "firstAcquired" in item else {}),
                            "firstPublicObservation": publication.isoformat() if publication else None})
            by_source[key[0]][status] += 1
    statuses = Counter(item["status"] for item in results)
    return {"windows": reviewed, "published": statuses["published"], "relevant": len(results),
            "reviewedEmptyWindows": sum(window["status"] == "reviewed" and not window["notes"] for window in windows),
            "statuses": statuses, "bySource": {key: {"published": values["published"], "relevant": sum(values.values()),
                                                     "statuses": values} for key, values in by_source.items()},
            "notes": results}


def schedule_inventory(inventory, events, start, end, *, complete=False):
    """Measure Pages schedule starts from an exported run inventory, across commits."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("schedule window requires time zones")
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    if start >= end:
        raise ValueError("schedule window must have positive duration")
    runs = {}
    first_attempts = {}
    rows = inventory["workflow_runs"]
    total = inventory.get("total_count")
    if complete and total is not None and total != len({row["id"] for row in rows}):
        raise ValueError("inventory total_count differs from the number of distinct exported runs")
    for row in rows:
        if row.get("event") != "schedule" or row.get("head_branch", "main") != "main":
            continue
        run = str(row["id"])
        attempt = row["run_attempt"]
        created = time_of(row["created_at"])
        started = time_of(row.get("run_started_at"))
        if created is None or type(attempt) is not int or attempt < 1 or (started and started < created):
            raise ValueError(f"invalid timestamps or attempt for scheduled run {run}")
        if run in runs and runs[run] != created:
            raise ValueError(f"conflicting creation timestamps for scheduled run {run}")
        runs[run] = created
        if attempt != 1:
            continue
        if run in first_attempts and first_attempts[run] != started:
            raise ValueError(f"conflicting first attempt records for scheduled run {run}")
        first_attempts[run] = started

    registered = {run for run, at in runs.items() if start <= at < end}
    starts = {run: at for run, at in first_attempts.items() if at and start <= at < end}
    times = sorted(starts.values())
    gaps = [(right - left).total_seconds() for left, right in zip(times, times[1:])]
    missing = sorted(run for run in registered if not first_attempts.get(run))
    # A pre-window run with an unknown first start can also affect the left edge.
    complete_starts = complete and not any(not first_attempts.get(run) for run, at in runs.items() if at < end)
    minutes = timedelta(minutes=30)
    tick = start.replace(minute=13, second=0, microsecond=0)
    while tick > start:
        tick -= minutes
    ticks = max(0, math.ceil((end - tick) / minutes) - int(tick < start))

    cycles = defaultdict(set)
    for at, event in events:
        run = event.get("run")
        if (event["kind"] == "cycle-start" and event.get("mode") == "live" and event.get("trigger") == "schedule"
                and event.get("attempt") == "1" and run in starts and starts[run] <= at < end):
            cycles[run].add(at)
    usable = {run: next(iter(observations)) for run, observations in cycles.items() if len(observations) == 1}
    last_cycle = max(usable.values(), default=None)
    windows = int((end - start) // minutes)
    occupied = {int((at - start) // minutes) for at in usable.values() if at < start + windows * minutes}

    return {"startUtc": start.isoformat(), "endUtc": end.isoformat(), "inventoryComplete": complete,
            "firstStartCoverageComplete": complete_starts, "nominalTicks": ticks,
            "registeredRunsCreatedInWindow": len(registered), "firstStartsInWindow": len(times),
            "registeredToTickCountRatio": len(registered) / ticks if ticks and complete else None,
            "registeredRunsWithoutKnownFirstStart": missing,
            "firstStartsWithoutUnambiguousLiveCycleLog": sorted(starts.keys() - usable.keys()),
            "liveCyclesObserved": len(usable), "lastLiveCycleUtc": last_cycle.isoformat() if last_cycle else None,
            "lastObservedLiveCycleAgeSeconds": (end - last_cycle).total_seconds() if last_cycle else None,
            "completeHalfHourWindows": windows, "windowsWithObservedLiveCycle": len(occupied),
            "internalGapSeconds": gaps, "gapP50Seconds": median(gaps) if gaps else None,
            "gapP95Seconds": sorted(gaps)[math.ceil(.95 * len(gaps)) - 1] if gaps else None,
            "gapMaxSeconds": max(gaps, default=None),
            "leftCensoredSeconds": (times[0] - start).total_seconds() if times else None,
            "rightCensoredSeconds": (end - times[-1]).total_seconds() if times else None,
            "emptyWindowSeconds": (end - start).total_seconds() if not times else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="*", help="UTF-8 Actions logs or directories containing .log files")
    parser.add_argument("--end", type=datetime.fromisoformat, default=datetime.now(timezone.utc))
    parser.add_argument("--sample", type=Path, help="Independently annotated sample JSON")
    parser.add_argument("--schedule-inventory", type=Path, help="Exported Pages schedule runs across all revisions")
    parser.add_argument("--start", type=datetime.fromisoformat, help="Start of the schedule observation window")
    parser.add_argument("--inventory-complete", action="store_true", help="Assert complete pagination for the window")
    args = parser.parse_args()
    if args.end.tzinfo is None:
        parser.error("--end must include the time zone")
    if args.schedule_inventory and (args.start is None or args.start.tzinfo is None or args.start >= args.end):
        parser.error("--schedule-inventory requires --start before --end with both time zones")
    if not args.logs and not args.schedule_inventory:
        parser.error("provide logs or a schedule inventory")
    paths = [file for path in args.logs for file in (sorted(path.glob("*.log")) if path.is_dir() else [path])]
    events, malformed = read_events(paths)
    output = {"logsRead": len(paths), "malformedRecords": malformed, "end": args.end.isoformat(), "revisions": {}}
    if args.schedule_inventory:
        inventory = json.loads(args.schedule_inventory.read_text(encoding="utf-8-sig"))
        output["schedule"] = schedule_inventory(inventory, events, args.start, args.end, complete=args.inventory_complete)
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
