"""Independent, read-only monitoring for CloudWatch/SNS with bounded probes."""
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


STATE = "https://raw.githubusercontent.com/LGblissed/casares-news-revival/casares-state/health.json"
BACKUP = STATE.removesuffix("health.json") + "lkg.zip"
MANIFEST = "https://lgblissed.github.io/casares-news-revival/release-manifest.json"
PERIOD = 1_800_000
ANCHOR = 780_000
HALF = PERIOD // 2
NAMESPACE = "CasaresNews"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read(url, limit):
    request = Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "Casares-independent-monitor"})
    with build_opener(NoRedirect()).open(request, timeout=4) as reply:
        if reply.status != 200:
            raise ValueError("probe failed")
        content = reply.read(limit + 1)
    if len(content) > limit:
        raise ValueError("probe response exceeded its limit")
    return content


def millis(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return int(stamp.timestamp() * 1000)
    except (ValueError, OverflowError):
        pass
    return None


def score(history, first_boundary, end_boundary):
    """Measure full slot coverage and completion cadence in one half-open interval."""
    if end_boundary <= first_boundary or any((t - ANCHOR + HALF) % PERIOD for t in (first_boundary, end_boundary)):
        raise ValueError("use aligned slot boundaries")
    if not isinstance(history, list) or len(history) > 1500:
        raise ValueError("invalid cycle history")
    slots, completions = set(), set()
    for row in history:
        if not isinstance(row, list) or len(row) != 2 or any(type(t) is not int for t in row):
            raise ValueError("invalid cycle timestamp pair")
        start, end = row
        if start > end:
            raise ValueError("cycle ends before it starts")
        if first_boundary <= end < end_boundary:
            completions.add(end)
        if first_boundary <= start <= end < end_boundary:
            a, b = ((t - first_boundary) // PERIOD for t in (start, end))
            if a == b:
                slots.add(a)
    times = sorted(completions)
    gaps = sorted(b - a for a, b in zip(times, times[1:]))
    end_gaps = [times[0] - first_boundary, end_boundary - times[-1]] if times else [end_boundary - first_boundary]
    def pct(fraction):
        return gaps[math.ceil(len(gaps) * fraction) - 1] / 60_000 if gaps else None
    nominal = (end_boundary - first_boundary) // PERIOD
    return {"slots": len(slots), "nominal": nominal, "coverage": len(slots) / nominal,
            "p95Minutes": pct(.95), "p99Minutes": pct(.99),
            "maxStaleMinutes": max([*gaps, *end_gaps]) / 60_000}


def observe(clock, worker_origin, activation=None, fetch=read, mirror=None):
    remote = urlsplit(worker_origin)
    if (remote.scheme != "https" or not remote.hostname or remote.netloc != remote.hostname
            or remote.path not in {"", "/"} or remote.query or remote.fragment
            or not remote.hostname.endswith(".workers.dev")):
        raise ValueError("configure the approved Workers HTTPS origin")
    measures = dict(CollectionHealthy=0, SourceHealthy=0, ControllerHealthy=0, ReleaseHealthy=0)
    if mirror is not None:
        measures["MirrorHealthy"] = 0
    try:
        control = json.loads(fetch(worker_origin.rstrip("/") + "/healthz", 1024))
        checked = millis(control.get("checkedAt"))
        measures["ControllerHealthy"] = int(control.get("healthy") is True and checked is not None
                                            and 0 <= clock - checked < 20 * 60_000)
    except (URLError, OSError, ValueError, AttributeError):
        pass
    try:
        state = json.loads(fetch(STATE, 1024 * 1024))
        latest = state.get("latestPublishedBySource")
        if isinstance(latest, dict):
            stamps = [at for value in latest.values() if (at := millis(value)) is not None and at <= clock]
            if stamps:
                measures["LatestStoryAgeMinutes"] = (clock - max(stamps)) / 60_000
        cycle = state.get("lastEffectiveCycle") or {}
        stamp = millis(cycle.get("at"))
        measures["CollectionHealthy"] = int(cycle.get("verification") == "exact-bundle" and stamp is not None
                                            and 0 <= clock - stamp < 60 * 60_000)
        incidents = state.get("incidents", [])
        holds = state.get("publisherHolds", {})
        # In-flight reservations are normal. A reservation beyond the five-minute
        # send window is actionable even when no later collector run records it.
        if (isinstance(incidents, list) and all(incident == "portal" for incident in incidents)
                and isinstance(holds, dict)
                and all((held := millis(at)) is not None and -120_000 <= clock - held < 300_000
                        for at in holds.values())):
            measures["SourceHealthy"] = 1
        release = state.get("confirmedRelease") or {}
        pending = state.get("pendingRelease")
        staged = millis(pending.get("stagedAt")) if isinstance(pending, dict) else None
        publishing_healthy = pending is None or (staged is not None and 0 <= clock - staged < 90 * 60_000)
        manifest = release.get("manifestSha256")
        evidence = release.get("browserVerification") or {}
        if (isinstance(manifest, str) and re.fullmatch("[a-f0-9]{64}", manifest)
                and re.fullmatch("[a-f0-9]{64}", release.get("backupSha256", ""))
                and evidence.get("artifact") == f"github-pages-{release['run']}-{release['attempt']}"):
            if mirror is not None:
                measures["MirrorHealthy"] = int(mirror(release))
            body = fetch(MANIFEST, 65_536)
            if publishing_healthy and hashlib.sha256(body).hexdigest() == manifest:
                expected = json.loads(body)["files"]
                sample = ("news.json", "index.html", "assets/app.mjs")[clock // (5 * 60_000) % 3]
                url = MANIFEST.removesuffix("release-manifest.json") + ("" if sample == "index.html" else sample)
                measures["ReleaseHealthy"] = int(hashlib.sha256(fetch(url, 2 * 1024 * 1024)).hexdigest() == expected[sample])
        edge = ((clock - ANCHOR + HALF) // PERIOD) * PERIOD + ANCHOR - HALF
        first = edge - 1440 * PERIOD
        if activation is not None and first >= activation:
            result = score(state.get("cycleHistory", []), first, edge)
            measures.update(SlotCoverage=result["coverage"], MaximumStaleness=result["maxStaleMinutes"])
            for name in ("p95Minutes", "p99Minutes"):
                if result[name] is not None:
                    measures[name] = result[name]
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return measures


def mirror_release(s3, bucket, release, *, fetch=read):
    """Version a single current key and verify transport independently of Git blobs."""
    from base64 import b64encode
    from botocore.exceptions import BotoCoreError, ClientError
    key = "verified/lkg.zip"
    expected = release["backupSha256"]
    confirmed = millis(release.get("confirmedAt"))
    if confirmed is None:
        return False
    try:
        try:
            obj = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
        except ClientError as error:
            if error.response["Error"]["Code"] not in {"404", "NotFound", "NoSuchKey"}:
                return False
            condition = {"IfNoneMatch": "*"}
        else:
            previous = obj.get("Metadata", {}).get("confirmed-millis", "")
            if not previous.isdecimal():
                return False
            if int(previous) >= confirmed:
                return obj.get("ChecksumSHA256") == b64encode(bytes.fromhex(expected)).decode("ascii")
            condition = {"IfMatch": obj["ETag"]}
        bundle = fetch(BACKUP, 2 * 1024 * 1024)
        if hashlib.sha256(bundle).hexdigest() != expected:
            return False
        commit, digest = release["commit"], release["digest"]
        if not re.fullmatch("[a-f0-9]{40}", commit) or not re.fullmatch("[a-f0-9]{64}", digest):
            return False
        checksum = b64encode(bytes.fromhex(expected)).decode("ascii")
        s3.put_object(Bucket=bucket, Key=key, Body=bundle, ContentType="application/zip", ChecksumSHA256=checksum,
                      Metadata={"manifest": release["manifestSha256"], "commit": commit, "digest": digest,
                                "confirmed-millis": str(confirmed)}, **condition)
        return s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED").get("ChecksumSHA256") == checksum
    except (BotoCoreError, ClientError, ValueError, KeyError, OSError, TypeError):
        return False


def handler(event, context):
    import boto3
    from botocore.config import Config
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    activation = millis(os.environ.get("ACTIVATION_UTC"))
    config = Config(connect_timeout=3, read_timeout=3, retries={"total_max_attempts": 1})
    s3 = boto3.client("s3", config=config)
    bucket = os.environ["MIRROR_BUCKET"]
    metrics = observe(now, os.environ["WATCHDOG_ORIGIN"], activation, mirror=lambda release: mirror_release(s3, bucket, release))
    boto3.client("cloudwatch", config=config).put_metric_data(
        Namespace=NAMESPACE, MetricData=[{"MetricName": key, "Value": val} for key, val in metrics.items()])
    return metrics
