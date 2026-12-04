"""Evaluate original-publication labels against a saved HTTP capture, entirely offline."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Manifest capture.json beside its body-*.bin files")
    parser.add_argument("--engine", type=Path, default=ROOT, help="Checkout supplying edition.py and data/sources.json")
    parser.add_argument("--sample", type=Path, default=ROOT / "tests/fixtures/acquisition-review.json")
    parser.add_argument("--out", type=Path, help="Write the report as UTF-8 JSON")
    args = parser.parse_args()
    engine = args.engine.resolve()
    sys.path.insert(0, str(engine))
    from edition import SourceError, authorized_sources, collect, local_day, read_json, seed_state

    capture = read_json(args.capture)
    sample = read_json(args.sample)
    sources = authorized_sources(read_json(engine / "data/sources.json"))
    requests, transferred, missing = Counter(), Counter(), set()
    lock = Lock()

    def request(url, **options):
        host = url.split("/", 3)[2]
        with lock:
            requests[host] += 1
        response = capture["responses"].get(url)
        if not response:
            with lock:
                missing.add(url)
            raise SourceError("request absent from the capture")
        if "message" in response:
            raise SourceError(response["message"], response["status"], response.get("retryAfter"))
        filename = response["file"]
        if not re.fullmatch(r"body-[a-f0-9]{16}\.bin", filename):
            raise ValueError("invalid recorded response filename")
        with (args.capture.parent / filename).open("rb") as stream:
            limit = options.get("limit", 2 * 1024 * 1024)
            body = stream.read(limit + 1)
        if len(body) > limit or len(body) != response["bytes"]:
            raise SourceError("recorded response exceeded the request budget or was truncated")
        with lock:
            transferred[host] += len(body)
        return response["status"], response["headers"], body

    states = collect(sources, seed_state(sources, {"articles": []}), datetime.fromisoformat(capture["observedAt"]), request)
    articles = [article for state in states.values() for article in state["articles"]]
    by_url = {article["url"]: article for article in articles}
    counts = Counter(article["url"] for article in articles)
    groups, events = {}, {}
    for row in sample["records"]:
        group = groups.setdefault(row["set"], dict(relevant=0, found=0, falsePositives=0, dateMismatches=0, omissions=[]))
        article = by_url.get(row["url"])
        if row["eligible"]:
            group["relevant"] += 1
            if article:
                group["found"] += 1
                group["dateMismatches"] += bool(row.get("date") and local_day(article["published"]) != row["date"])
                events.setdefault(row["event"], set()).add(row["source"])
            else:
                group["omissions"].append(row["url"])
        else:
            group["falsePositives"] += bool(article)
    report = dict(window=sample["window"], sampleSize=len(sample["records"]), groups=groups,
                  requests=sum(requests.values()), bytes=sum(transferred.values()), unavailableRecordedRequests=sorted(missing),
                  acquired=len(articles), duplicateURLs=sum(count - 1 for count in counts.values()),
                  knownCrossPublisherEvents=sum(len(sources) > 1 for sources in events.values()),
                  ruta5OnlyEvents=sorted(key for key, publishers in events.items() if publishers == {"ruta5"}),
                  byPublisher={host: {"requests": count, "bytes": transferred[host]} for host, count in requests.items()})
    content = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(content + "\n", encoding="utf-8")
    print(content)


if __name__ == "__main__":
    main()
