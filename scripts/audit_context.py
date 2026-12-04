"""Replay an independent metadata sample against this and a trusted previous checkout."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from edition import observation, read_json, write_json


PREVIOUS = """
import json, sys, time
import edition
sources = {item["id"]: item for item in edition.read_json(edition.ROOT / "data/sources.json")}
settings = json.load(sys.stdin)
def classify():
    return [{"verdict": ("include" if edition.locality(sources[row["source"]], row["title"], row["tags"], row["context"])
                         else "exclude")} for row in settings["records"]]
started = time.perf_counter()
for _ in range(settings["repetitions"]):
    decisions = classify()
print(json.dumps({"decisions": decisions, "meanBatchMs":
                   1000 * (time.perf_counter() - started) / settings["repetitions"]}))
"""


def metrics(records, decisions):
    def included(decision):
        return decision["verdict"] == "include"

    tp = sum(row["relevant"] and included(choice) for row, choice in zip(records, decisions, strict=True))
    fp = sum(not row["relevant"] and included(choice) for row, choice in zip(records, decisions, strict=True))
    fn = sum(row["relevant"] and not included(choice) for row, choice in zip(records, decisions, strict=True))
    tn = len(records) - tp - fp - fn
    return {
        "correctIncludes": tp, "falseIncludes": fp, "omissions": fn, "correctNonIncludes": tn,
        "uncertain": sum(item["verdict"] == "uncertain" for item in decisions),
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "omittedLinks": [row["url"] for row, choice in zip(records, decisions, strict=True)
                         if row["relevant"] and not included(choice)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=Path, help="Trusted checkout of the previously deployed engine")
    parser.add_argument("--sample", type=Path, default=ROOT / "tests/fixtures/context-sample.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    records = read_json(args.sample)["records"]
    sources = {item["id"]: item for item in read_json(ROOT / "data/sources.json")}
    repetitions = 200
    previous = subprocess.run(
        [sys.executable, "-c", PREVIOUS], input=json.dumps({"records": records, "repetitions": repetitions}),
        cwd=args.previous.resolve(), encoding="utf-8", capture_output=True, check=True,
    )
    baseline = json.loads(previous.stdout)
    start = perf_counter()
    for _ in range(repetitions):
        current = [observation(sources[row["source"]], {"title": row["title"]},
                               row["tags"], row["context"])["decision"] for row in records]
    current_ms = round(1000 * (perf_counter() - start) / repetitions, 4)
    report = {
        "sampleSize": len(records), "repetitions": repetitions, "networkRequests": 0,
        "scope": "Selection given the transcribed metadata. Archival, not a live discovery or latency measurement.",
        "previous": {**metrics(records, baseline["decisions"]), "meanBatchMs": round(baseline["meanBatchMs"], 4)},
        "contextual": {**metrics(records, current), "meanBatchMs": current_ms},
        "outsidePrimaryDiscovery": [row["url"] for row in records if row["outsidePrimaryDiscovery"]],
        "cases": [{"url": row["url"], "relevant": row["relevant"], "published": row["published"],
                   "old": old["verdict"], "new": new}
                  for row, old, new in zip(records, baseline["decisions"], current, strict=True)],
    }
    if args.out:
        write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
