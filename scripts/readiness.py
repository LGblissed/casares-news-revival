"""Run release checks and record results on Windows or a connected runner."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from edition import CASARES, authorized_sources, local_day

PYTHON = sys.executable
NPM = shutil.which("npm.cmd" if os.name == "nt" else "npm")
NODE = shutil.which("node")


class Run:
    def __init__(self, directory):
        self.directory = directory
        self.results = {}
        self.directory.mkdir(parents=True)

    def record(self, name, status, executed=False, **evidence):
        self.results[name] = {"status": status, "executed": executed, **evidence}
        (self.directory / "report.json").write_text(
            json.dumps(self.results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"{status.upper():7} {name}", flush=True)

    def command(self, name, args, *, env=None, timeout=60, network=False, browser=False):
        if not args[0]:
            self.record(name, "blocked", reason="Command is unavailable")
            return False
        log = self.directory / f"{name}.log"
        started = monotonic()
        try:
            with log.open("wb") as output:
                result = subprocess.run(args, cwd=ROOT, env=env, stdout=output,
                                        stderr=subprocess.STDOUT, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            self.record(name, "failed", executed=True, reason="Timed out", log=log.name)
            return False
        except OSError as error:
            self.record(name, "blocked", reason=str(error), log=log.name)
            return False
        output = log.read_text(encoding="utf-8", errors="replace")
        status = "passed" if result.returncode == 0 else "failed"
        if result.returncode and network:
            indicators = ("ECONNREFUSED", "ENOTFOUND", "ENOTCACHED", "ProxyError", "URLError",
                          "from versions: none", "ConnectTimeout", "getaddrinfo", "ETIMEDOUT")
            if any(indicator in output for indicator in indicators):
                status = "blocked"
        if result.returncode and browser and "Chromium started:" not in output:
            unavailable = ("Cannot find package 'playwright'", "Cannot find module 'axe-core",
                           "Executable doesn't exist", "Access is denied", "spawn EPERM",
                           "Target page, context or browser has been closed")
            if any(indicator in output for indicator in unavailable):
                status = "blocked"
        self.record(name, status, executed=True, exitCode=result.returncode,
                    seconds=round(monotonic() - started, 2), log=log.name)
        return status == "passed"


def source_evidence(edition, now, approved):
    day = now.astimezone(CASARES).date()
    today = day.isoformat()
    cutoff = (day - timedelta(days=13)).isoformat()
    evidence = {
        source["id"]: {
            "status": source.get("status"),
            "lastSuccess": source.get("lastSuccess"),
            "feedItems": 0,
            "recentFeedItems": 0,
        }
        for source in edition["sources"] if source["id"] in approved
    }
    for item in edition["articles"]:
        source = evidence.get(item["source"])
        if source is None or item["via"] == item["url"]:
            continue
        source["feedItems"] += 1
        source["recentFeedItems"] += cutoff <= local_day(item["published"]) <= today
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Skip network steps and use installed test tools")
    parser.add_argument("--skip-install", action="store_true", help="Use preinstalled Python and Node test tools")
    parser.add_argument("--browser-channel", choices=("chrome", "msedge"), help="Use an installed Chromium channel")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    output = ROOT / ".preview" / "readiness" / now.strftime("%Y%m%dT%H%M%S%fZ")
    run = Run(output)
    print(output, flush=True)
    built = run.command("fallback-build", [PYTHON, "edition.py", "build", "--state",
                        str(output / "fallback-state.json")])
    run.command("collector-and-http-recovery", [PYTHON, "-m", "unittest", "discover", "-s", "tests", "-v"])
    if built:
        run.command("browser-model", [NODE, "tests/site.test.mjs"])
    else:
        run.record("browser-model", "blocked", reason="Fallback build unavailable")

    live_dir = output / "live"
    live_evidence = False
    source_config = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    approved = [item["id"] for item in authorized_sources(source_config)]
    run.record("publication-source-approval", "passed" if approved else "blocked", executed=True, approved=approved)
    if args.offline:
        run.record("live-collector", "skipped", reason="Offline mode")
        run.record("live-freshness", "skipped", reason="Offline mode")
    elif not approved:
        run.record("live-collector", "blocked", reason="No approved acquisition sources")
        run.record("live-freshness", "blocked", reason="No approved acquisition sources")
    else:
        run.command("live-collector", [PYTHON, "edition.py", "refresh", "--authorized", "--state",
                    str(output / "live-state.json"), "--out", str(live_dir)], network=True, timeout=100)
        live_snapshot = live_dir / "news.json"
        if live_snapshot.is_file():
            evidence = source_evidence(json.loads(live_snapshot.read_text(encoding="utf-8")), now, approved)
            live_evidence = any(source["status"] in {"ok", "unchanged"} and source["recentFeedItems"] for source in evidence.values())
            if live_evidence:
                run.record("live-freshness", "passed", executed=True, sources=evidence)
            else:
                available = any(source["status"] in {"ok", "unchanged"} for source in evidence.values())
                run.record("live-freshness", "failed" if available else "blocked", executed=True,
                           reason="No successful source supplied a publication in the last 14 local calendar days",
                           sources=evidence)
        else:
            run.record("live-freshness", "blocked", reason="No live snapshot produced")

    env = {**os.environ, "CASARES_SCREENSHOTS": str(output / "browser")}
    # Do not inherit an older acquisition or download result from another run.
    env.pop("CASARES_DOWNLOADS", None)
    env.pop("CASARES_LIVE_DIST", None)
    if live_evidence:
        env["CASARES_LIVE_DIST"] = str(live_dir)
    if args.browser_channel:
        env["CASARES_BROWSER_CHANNEL"] = args.browser_channel
    if not (args.offline or args.skip_install):
        python_packages = output / "python-packages"
        if run.command("install-python-test-tools", [PYTHON, "-m", "pip", "install", "--disable-pip-version-check",
                       "--retries", "0", "--timeout", "12", "--target", str(python_packages),
                       "-r", "tests/requirements.txt", "pip-audit==2.10.1"], network=True, timeout=220):
            env["PYTHONPATH"] = str(python_packages)
        npm_ok = run.command("install-browser-test-tools", [NPM, "install", "--ignore-scripts", "--omit=optional",
                             "--no-audit", "--no-fund", "--fetch-retries=0", "--fetch-timeout=12000"],
                             network=True, timeout=140)
        if npm_ok and not env.get("CASARES_BROWSER_CHANNEL"):
            run.command("install-chromium", [NODE, "node_modules/playwright/cli.js", "install", "chromium"],
                        network=True, timeout=260)

    rdf_available = run.command("load-rdflib", [PYTHON, "-c", "import rdflib; print(rdflib.__version__)"], env=env)
    if rdf_available and built:
        run.command("rdf-fixture-roundtrip", [PYTHON, "tests/rdf_roundtrip.py"], env=env)
    else:
        run.record("rdf-fixture-roundtrip", "blocked", reason="RDFLib or fallback build unavailable")

    if built:
        chromium_ok = run.command("chromium-desktop-mobile-accessibility-performance",
                                  [NODE, "tests/browser.mjs"], env=env, timeout=240, browser=True)
        if chromium_ok and live_evidence:
            run.record("live-chromium-presentation", "passed", executed=True,
                       log="chromium-desktop-mobile-accessibility-performance.log")
        else:
            run.record("live-chromium-presentation", "blocked",
                       reason="A passing Chromium run and fresh acquired headlines are needed")
        downloaded = output / "browser" / "downloads"
        if rdf_available and downloaded.is_dir() and len(list(downloaded.glob("casares-news.*"))) == 5:
            run.command("rdf-chromium-downloads", [PYTHON, "tests/rdf_roundtrip.py"],
                        env={**env, "CASARES_DOWNLOADS": str(downloaded)})
        else:
            run.record("rdf-chromium-downloads", "blocked", reason="RDFLib or five browser downloads unavailable")
        run.command("static-release-package", [PYTHON, "scripts/package_release.py", "--out", str(output / "release")])

    if args.offline:
        run.record("npm-advisories", "skipped", reason="Offline mode")
        run.record("python-advisories", "skipped", reason="Offline mode")
    else:
        if (ROOT / "package-lock.json").is_file():
            run.command("npm-advisories", [NPM, "audit", "--omit=optional", "--json",
                        "--fetch-retries=0", "--fetch-timeout=12000"], network=True)
        else:
            run.record("npm-advisories", "blocked", reason="npm install has not resolved a lockfile")
        if rdf_available:
            run.command("python-advisories", [PYTHON, "-m", "pip_audit", "-r", "tests/requirements.txt",
                        "--progress-spinner", "off", "--format", "json"], env=env, network=True, timeout=150)
        else:
            run.record("python-advisories", "blocked", reason="Python verification dependencies unavailable")

    required = ["fallback-build", "collector-and-http-recovery", "browser-model", "rdf-fixture-roundtrip",
                "chromium-desktop-mobile-accessibility-performance", "rdf-chromium-downloads", "static-release-package"]
    if not args.offline:
        required.extend(["live-collector", "live-freshness", "live-chromium-presentation",
                         "publication-source-approval", "npm-advisories", "python-advisories"])
    print(f"Report: {output / 'report.json'}")
    return int(any(run.results.get(name, {}).get("status") != "passed" for name in required))


if __name__ == "__main__":
    raise SystemExit(main())
