"""Durable publisher reservations. Only the production checkpoint writer can grant one."""

from datetime import datetime, timedelta, timezone
import re
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from edition import PublisherDeferred, SourceError, fetch, header_retry_after


KNOWN_FLOORS = {"casareshoy.com.ar": 3600, "casares.gob.ar": 1200}
KNOWN_WINDOWS = {"casares.gob.ar": (180, 720)}
CLOCK_MARGIN = timedelta(minutes=2)
# An open-ended hold (lost response, unreadable Retry-After, unknown policy)
# becomes an ordinary pause after this long, so no publisher stays parked
# until a person clears it. Six hours is longer than any Retry-After these
# publishers have sent and still allows recovery the same day.
MAX_HOLD = timedelta(hours=6)
SEND_WINDOW = timedelta(minutes=5)
STOP = datetime.max.replace(tzinfo=timezone.utc)
# Run 48968899385 logged two transport errors and one HTML response to
# robots.txt. Only these exact pre-instrumentation entries qualify for a probe.
LEGACY_ROBOTS = {
    "casareshoy.com.ar": ("2026-12-12T11:30:20.090023+00:00", True, 3600),
    "portaleltoro.com": ("2026-12-12T11:30:25.689081+00:00", True, 0),
    "casares.gob.ar": ("2026-12-12T11:30:29.901646+00:00", False, None),
}
HOST = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*\Z")
DIRECTIVES = {"allow", "disallow", "crawl-delay", "visit-time", "request-rate"}
RATE = re.compile(r"([1-9][0-9]{0,5})/([1-9][0-9]{0,5})([smh])?(?:[ \t]+([0-9]{4}-[0-9]{4}))?\Z")


def aware(value):
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("publisher pacing requires timezone-aware timestamps")
    return at.astimezone(timezone.utc)


def add(at, delay):
    return STOP if STOP - at < delay else at + delay


def pacing_rules(body):
    agents, seen_rule = set(), False
    for raw in body.decode("utf-8-sig", errors="replace").splitlines():
        field, _, value = raw.partition("#")[0].partition(":")
        field, value = field.strip().lower(), value.strip().lower()
        if field == "user-agent":
            if seen_rule:
                agents, seen_rule = set(), False
            agents.add(value)
        elif field in DIRECTIVES and agents:
            seen_rule = True
            if agents.intersection({"*", "casaresnews"}):
                yield field, value


def visit_window(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{4}", value):
        raise ValueError("invalid visit window")
    start, end = value.split("-")
    bounds = [(int(part[:2]), int(part[2:])) for part in (start, end)]
    if any(hour >= 24 or minute >= 60 for hour, minute in bounds):
        raise ValueError("invalid visit window")
    start, end = (hour * 60 + minute for hour, minute in bounds)
    if timedelta(minutes=(end - start) % 1440) <= 2 * CLOCK_MARGIN:
        raise ValueError("visit window has no safe opening")
    return start, end


def pacing_policy(body):
    """Apply conservative spacing across all applicable rate bands."""
    seconds, windows = 0, set()
    for field, value in pacing_rules(body):
        if field == "crawl-delay":
            if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,12})?", value):
                raise ValueError("invalid crawl delay")
            whole, _, fraction = value.partition(".")
            seconds = max(seconds, int(whole) + int(bool(fraction.strip("0"))))
        elif field == "visit-time":
            windows.add(visit_window(value))
        elif field == "request-rate":
            rate = RATE.fullmatch(value)
            if not rate:
                raise ValueError("invalid request rate")
            requests, duration, unit, band = rate.groups()
            if band:
                visit_window(band)
            interval = int(duration) * {None: 1, "s": 1, "m": 60, "h": 3600}[unit]
            seconds = max(seconds, (interval + int(requests) - 1) // int(requests))
    if len(windows) > 1:
        raise ValueError("conflicting visit windows")
    return seconds, next(iter(windows), None)


def visit_due(at, window):
    if window is None or at == STOP:
        return at
    start, end = window
    opening = at.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=start) + CLOCK_MARGIN
    duration = timedelta(minutes=(end - start) % 1440) - 2 * CLOCK_MARGIN
    day = timedelta(days=1)
    if at < opening:
        return at if at < opening - day + duration else opening
    return at if at < add(opening, duration) else add(opening, day)


def strict_delay(*values):
    return None if None in values else max(values)


def quiet_after(at, seconds):
    return STOP if seconds is None else add(at, timedelta(seconds=seconds) + (CLOCK_MARGIN if seconds else timedelta()))


def expire_holds(ledger, now):
    """Turn open-ended holds older than MAX_HOLD into ordinary, already elapsed pauses."""
    settled = {}
    for host, entry in ledger.items():
        if entry.get("until") == STOP.isoformat() and now - aware(entry["at"]) >= MAX_HOLD:
            delay = entry.get("delaySeconds")
            if delay is None:
                delay = entry.get("priorDelay")
            if delay is None:
                delay = KNOWN_FLOORS.get(host, 0)
            entry = {"reserved": False, "at": entry["at"], "until": add(aware(entry["at"]), MAX_HOLD).isoformat(),
                     "delaySeconds": delay, "expiredHold": True}
        settled[host] = entry
    return settled


def validate_ledger(ledger, now):
    if not isinstance(ledger, dict) or len(ledger) > 64:
        raise ValueError("invalid durable publisher pacing ledger")
    try:
        for host, entry in ledger.items():
            if not HOST.fullmatch(host) or not isinstance(entry, dict) or type(entry.get("reserved")) is not bool:
                raise ValueError("invalid publisher pacing entry")
            delay = entry["delaySeconds"]
            if delay is not None and (type(delay) is not int or not 0 <= delay <= 10**10):
                raise ValueError("invalid publisher delay")
            latest, due = aware(entry["at"]), aware(entry["until"])
            if due < latest or latest > now + CLOCK_MARGIN or (entry["reserved"] and due != STOP):
                raise ValueError("publisher pacing timestamp is inconsistent")
    except (TypeError, KeyError, OverflowError) as error:
        raise ValueError("invalid durable publisher pacing ledger") from error


class PublisherPacing:
    def __init__(self, sources, collectors, ledger, reserve, *, clock, timer=monotonic, request=fetch):
        self.clock, self.timer, self.request, self.reserve = clock, timer, request, reserve
        self.start, self.started = clock(), timer()
        validate_ledger(ledger, self.start)
        self.ledger = expire_holds(ledger, self.start)
        self.lock = Lock()
        self.delays, self.windows, self.legacy, self.retry_after, self.touched = {}, {}, {}, {}, {}
        self.active = set()
        self.probes = {}
        for source in sources:
            host = self.origin(source["url"])
            if host in self.delays:
                raise ValueError("publisher pacing requires a single approved collector per origin")
            previous = collectors.get(source["id"], {})
            record = self.ledger.get(host, {})
            known = record.get("delaySeconds", 0)
            legacy = (record.get("at"), record.get("reserved"), known)
            if (record.get("until") == STOP.isoformat()
                    and (LEGACY_ROBOTS.get(host) == legacy and previous.get("feed") == source.get("feed")
                         or record.get("robotsFault") is True)):
                # Do not mutate the durable hold until the normal reservation
                # write succeeds. Only a new policy check may pass this gate.
                self.probes[host] = add(aware(record["at"]), timedelta(days=1) + CLOCK_MARGIN)
                if record.get("retryUntil"):
                    self.probes[host] = max(self.probes[host], aware(record["retryUntil"]))
                known = known if known is not None else record.get("priorDelay", 0)
            rules = previous.get("robotsRules", "")
            if not isinstance(rules, str):
                raise ValueError("invalid durable publisher robots rules")
            self.set_policy(host, rules.encode(), known)
            prior = [aware(previous[k]) for k in ("lastAttempt", "lastFeedRequest", "robotsChecked") if previous.get(k)]
            if any(at > self.start + CLOCK_MARGIN for at in prior):
                raise ValueError("publisher attempt timestamp is in the future")
            self.legacy[host] = max(prior, default=None)
            deadlines = [aware(previous[k]) for k in ("retryAfter", "detailRetryAfter") if previous.get(k)]
            self.retry_after[host] = max(deadlines, default=None)

    @staticmethod
    def origin(url):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not HOST.fullmatch(parsed.netloc):
            raise ValueError("publisher pacing requires a configured HTTPS origin")
        return parsed.netloc

    def now(self):
        current, elapsed = self.clock(), timedelta(seconds=self.timer() - self.started)
        if elapsed < timedelta() or abs(current - self.start - elapsed) > CLOCK_MARGIN:
            raise ValueError("publisher clock moved outside its safety margin")
        return current, elapsed

    def set_policy(self, host, body, prior):
        try:
            delay, window = pacing_policy(body)
        except ValueError:
            delay, window = None, None
        self.delays[host] = strict_delay(KNOWN_FLOORS.get(host, 0), prior, delay)
        self.windows[host] = window or KNOWN_WINDOWS.get(host)

    def send(self, url, **kwargs):
        host = self.origin(url)
        robots = url == f"https://{host}/robots.txt"
        delay = self.delays[host]
        with self.lock:
            now, elapsed = self.now()
            reason = "policy-unknown" if delay is None else "origin-pacing"
            if elapsed >= SEND_WINDOW:
                raise RuntimeError("publisher request window closed")
            if host in self.active:
                if host not in self.touched:
                    raise RuntimeError("another publisher request is already in flight")
                due = aware(self.touched[host]["until"])
                if self.touched[host]["reserved"]:
                    reason = "origin-crash-hold"
            elif record := self.ledger.get(host):
                due = max(aware(record["until"]), quiet_after(aware(record["at"]), delay))
                if robots and host in self.probes:
                    due = max(self.probes[host], quiet_after(aware(record["at"]), delay))
                if record["reserved"] and delay is not None:
                    reason = "origin-crash-hold"
            elif self.legacy[host]:
                due = quiet_after(self.legacy[host], delay)
            else:
                due = STOP if delay is None else now
            if self.retry_after[host]:
                due = max(due, add(self.retry_after[host], CLOCK_MARGIN))
            if self.windows[host] is not None:
                due = visit_due(max(due, now), self.windows[host])
            if due == STOP and reason == "origin-pacing":
                reason = "policy-unknown"
            if now < due:
                raise PublisherDeferred(due.isoformat(), reason)
            if host not in self.active:
                # A lost response can contain a Retry-After with no documented upper bound.
                proposed = {**self.ledger, host: {"reserved": True, "at": now.isoformat(),
                                                 "until": STOP.isoformat(), "delaySeconds": delay}}
                self.reserve(proposed)  # any write error, including an ambiguous acknowledgement, forbids the HTTP request
                self.ledger = proposed
                self.active.add(host)
            current, elapsed = self.now()
            if elapsed >= SEND_WINDOW:
                raise RuntimeError("publisher request window closed before authorization could be used")
            if self.windows[host] is not None and (opening := visit_due(current, self.windows[host])) > current:
                # The reservation succeeded, but the window closed before any call was sent.
                self.touched[host] = {"reserved": False, "at": current.isoformat(),
                                      "until": opening.isoformat(), "delaySeconds": delay}
                raise PublisherDeferred(opening.isoformat(), "origin-pacing")
            self.touched.pop(host, None)
        retry = None
        settle_safe = False
        setup_failed = False
        robots_fault = False
        prior_delay = delay
        try:
            result = self.request(url, single_request=True, **kwargs)
            if urlsplit(url).path == "/robots.txt" and result[0] == 200:
                # An HTML page in place of robots.txt is a challenge or error page,
                # not a policy: keep the pacing learned from the last valid rules.
                if not result[2].lstrip().startswith(b"<"):
                    self.set_policy(host, result[2], delay)
                delay = self.delays[host]
            if deadline := header_retry_after(result[1], now=self.now()[0], strict=True):
                retry = aware(deadline)
            settle_safe = True
            return result
        except SourceError as error:
            if error.retry_after:
                retry = aware(error.retry_after)
            settle_safe = error.settle_safe
            setup_failed = (error.transport or {}).get("delivery") == "no-wire"
            if robots and not settle_safe and (error.transport or {}).get("phase") in {"connect", "send", "headers"}:
                robots_fault = True
            raise
        finally:
            record = self.ledger[host]
            if settle_safe:
                end, _ = self.now()
                due = quiet_after(end, delay)
                if setup_failed:
                    # A failed detail request must not send the next queued
                    # detail to the same origin during this collection window.
                    due = max(due, add(self.start, SEND_WINDOW + CLOCK_MARGIN))
                if retry and retry > end:
                    due = max(due, add(retry, CLOCK_MARGIN))
                record = {"reserved": False, "at": end.isoformat(), "until": due.isoformat(), "delaySeconds": delay}
            if robots_fault and retry != STOP:
                record = {**record, "robotsFault": True, "priorDelay": prior_delay}
                if retry:
                    record["retryUntil"] = add(retry, CLOCK_MARGIN).isoformat()
            with self.lock:
                self.touched[host] = record

    def delay_seconds(self, source):
        return self.delays[self.origin(source["url"])]

    def finish(self):
        return {**self.ledger, **self.touched}
