"""Choose a bounded recovery action using public bytes and previous job evidence."""
from datetime import datetime, timedelta
import json
import os
import re
import subprocess


SUBMIT = "Submit sealed Pages release"
PUBLIC_SMOKE = "Read the published edition in Chromium and compare sealed resources"
TERMINAL = {"succeed", "deployment_failed", "deployment_perms_error", "deployment_content_failed", "deployment_cancelled"}
CREATED = re.compile(rb"^\S+ Created deployment for ([a-f0-9]{40}), ID: ([0-9]{1,20}|[a-f0-9]{40})\r?$", re.MULTILINE)


def github(path):
    return subprocess.run(["gh", "api", "-H", "X-GitHub-Api-Version: 2026-03-10", path],
                          capture_output=True, check=True, timeout=8).stdout


def settled_by_id(base, job):
    if type(job.get("id")) is not int or job["id"] <= 0:
        return False
    log = github(f"{base}/actions/jobs/{job['id']}/logs")
    if len(log) > 512 * 1024:
        return False
    identity = {(sha.decode(), number.decode()) for sha, number in CREATED.findall(log)}
    if len(identity) != 1:
        return False
    build, deployment = identity.pop()
    return (build == job.get("head_sha") and deployment != build
            and json.loads(github(f"{base}/pages/deployments/{deployment}"))["status"] in TERMINAL)


def interrupted_recheck(jobs):
    smoke = [job for job in jobs if job["name"] == "public-smoke"]
    finalize = [job for job in jobs if job["name"] == "finalize-release"]
    return (
        len(smoke) == len(finalize) == 1
        and smoke[0]["status"] == finalize[0]["status"] == "completed"
        and smoke[0]["conclusion"] == "success"
        and finalize[0]["conclusion"] == "skipped"
        and any(step["name"] == PUBLIC_SMOKE and step["conclusion"] == "success" for step in smoke[0]["steps"])
    )


def deployment_outcome(release):
    """Classify the exact attempt's deployment and any interrupted recheck."""
    run, attempt = release["run"], release["attempt"]
    repository = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GH_TOKEN")
    if repository != "LGblissed/casares-news-revival" or not token:
        return "unknown"
    base = f"repos/{repository}"
    path = f"{base}/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100"
    try:
        result = json.loads(github(path))
        jobs = result["jobs"]
        if result["total_count"] != len(jobs) or any(str(job["run_id"]) != run for job in jobs):
            return "unknown"
        deployments = [job for job in jobs if job["name"] == "deploy"]
        if len(deployments) != 1 or deployments[0]["status"] != "completed":
            return "unknown"
        job = deployments[0]
        if job["conclusion"] == "skipped":
            if release.get("purpose") == "recheck" and interrupted_recheck(jobs):
                return "recheck-verified"
            return "never"
        steps = [step for step in job["steps"] if step["name"] in {SUBMIT, "Run actions/deploy-pages@v4"}]
        if len(steps) == 1:
            outcome = steps[0]["conclusion"]
            if outcome == "success":
                return "settled"
            if outcome == "skipped":
                return "never"
            if outcome in {"failure", "cancelled", "timed_out"} and settled_by_id(base, job):
                return "settled"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return "unknown"
    return "unknown"


def plan(state, probe, *, valid, approved, now, deploy=deployment_outcome):
    """Return an operation, its immutable release identity, and the reason."""
    pending = state.get("pendingRelease")
    lkg = state.get("confirmedRelease")
    previous = state.get("releaseRecovery", {})
    if pending is not None:
        if not valid(pending):
            return "hold", None, "invalid-pending"
        terminal = deploy(pending)
        if terminal == "unknown":
            return "hold", None, "unsettled-deployment"
        if probe == "observed" and pending.get("purpose") != "recheck":
            return "recheck", pending, "missing-browser-evidence"
        if probe == "observed" and terminal == "recheck-verified":
            return "recheck", pending, "verified-recheck-not-finalized"
        if probe == "confirmed":
            return "clear", pending, "verified-lkg-is-public"
        if probe == "legacy-observed":
            return "recheck", lkg, "legacy-lkg-needs-browser"
        if terminal == "never" and probe == "observed" and pending.get("purpose") == "recheck":
            # An exact prior public candidate failed or lost its browser job.
            pass
        else:
            try:
                staged = datetime.fromisoformat(pending["stagedAt"])
                if now - staged < timedelta(minutes=10):
                    return "hold", None, "propagation-window"
            except (TypeError, ValueError, KeyError):
                return "hold", None, "unknown-propagation-window"
    elif probe in {"confirmed", "legacy-observed"}:
        if probe == "legacy-observed" or not lkg.get("backupSha256"):
            return "recheck", lkg, "bootstrap-verified-backup"
        return "normal", None, "public-lkg-verified"

    if probe == "unavailable":
        return "hold", None, "public-probe-unavailable"
    if not approved(lkg) or not lkg.get("backupSha256"):
        return "hold", None, "no-browser-verified-backup"
    # Wait for repeat drift evidence. A single regional CDN view is insufficient.
    fingerprint = (pending or {}).get("manifestSha256", lkg["manifestSha256"])
    if previous.get("suspect") != fingerprint:
        return "observe", fingerprint, "first-drift-evidence"
    try:
        since = datetime.fromisoformat(previous["suspectAt"])
        if now - since < timedelta(minutes=5):
            return "hold", None, "confirm-drift"
        attempts = [stamp for stamp in previous.get("restores", [])
                    if now - datetime.fromisoformat(stamp) < timedelta(hours=24)]
    except (KeyError, ValueError, TypeError):
        return "hold", None, "invalid-recovery-budget"
    if len(attempts) >= 2:
        return "hold", None, "restore-budget-exhausted"
    return "restore", lkg, "verified-backup"
