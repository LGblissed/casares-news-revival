"""Summarize publisher incidents without preventing a valid partial deployment."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path


def main():
    state = json.loads(Path(".cache/edition.json").read_text(encoding="utf-8"))
    config = json.loads(Path("data/sources.json").read_text(encoding="utf-8"))
    lines = ["## Casares News source health", ""]
    now = datetime.now(timezone.utc)
    alert = False
    for source in config:
        key = source["id"]
        if source.get("acceptance") != "ACTIVE" or not source.get("reuseEvidence"):
            continue
        entry = state["sources"].get(key, {})
        when = entry.get("lastSuccess")
        stale = not when or now - datetime.fromisoformat(when) > timedelta(hours=24)
        latest = next((item["published"] for item in entry.get("articles", []) if item["via"] != item["url"]), None)
        lines.append(f"- {key}: {entry.get('status', 'pending')}. Last success: {when or 'none'}. "
                     f"Latest live article: {latest or 'none'}. Consecutive errors: {entry.get('failures', 0)}.")
        old_news = bool(latest and source.get("kind") != "notice"
                        and latest[:10] < (now - timedelta(days=14)).date().isoformat())
        if stale or old_news or entry.get("failures", 0) >= 3:
            alert = True
            print(f"::warning title=Casares News source health::{key} needs attention")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as output:
            output.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    if output_file := os.environ.get("GITHUB_OUTPUT"):
        with Path(output_file).open("a", encoding="utf-8") as output:
            output.write(f"alert={str(alert).lower()}\n")


if __name__ == "__main__":
    main()
