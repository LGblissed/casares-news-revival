"""Durable publisher reservations. Only the production checkpoint writer can grant one."""

from datetime import datetime, timedelta, timezone
import re
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from edition import PublisherDeferred, SourceError, fetch, header_retry_after


KNOWN_FLOORS = {"casareshoy.com.ar": 3600}
CLOCK_MARGIN = timedelta(minutes=2)
SEND_WINDOW = timedelta(minutes=5)
STOP = datetime.max.replace(tzinfo=timezone.utc)
HOST = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*\Z")


def aware(value):
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("publisher pacing requires timezone-aware timestamps")
    return at.astimezone(timezone.utc)


def add(at, delay):
    return STOP if STOP - at < delay else at + delay


def crawl_delay(body):
    """Conservatively use the highest seconds in applicable wildcard/named groups."""
    agents, seen_rule, seconds = set(), False, 0
    for raw in body.decode("utf-8-sig", errors="replace").splitlines():
        field, _, value = raw.partition("#")[0].partition(":")
        field, value = field.strip().lower(), value.strip().lower()
        if field == "user-agent":
            if seen_rule:
                agents, seen_rule = set(), False
            agents.add(value)
        elif field in {"allow", "disallow", "crawl-delay"} and agents:
            seen_rule = True
            if field != "crawl-delay" or not agents.intersection({"*", "casaresnews"}):
                continue
            if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,12})?", value):
                return None
            whole, _, fraction = value.partition(".")
            seconds = max(seconds, int(whole) + int(bool(fraction.strip("0"))))
    return seconds


def strict_delay(*values):
    return None if None in values else max(values)


def quiet_after(at, seconds):
    return STOP if seconds is None else add(at, timedelta(seconds=seconds) + (CLOCK_MARGIN if seconds else timedelta()))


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
        self.ledger = dict(ledger)
        self.lock = Lock()
        self.delays, self.legacy, self.retry_after, self.touched, self.active = {}, {}, {}, {}, set()
        for source in sources:
            host = self.origin(source["url"])
            if host in self.delays:
                raise ValueError("publisher pacing requires a single approved collector per origin")
            previous = collectors.get(source["id"], {})
            known = self.ledger.get(host, {}).get("delaySeconds", 0)
            rules = previous.get("robotsRules", "")
            if not isinstance(rules, str):
                raise ValueError("invalid durable publisher robots rules")
            self.delays[host] = strict_delay(KNOWN_FLOORS.get(host, 0), known, crawl_delay(rules.encode()))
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

    def send(self, url, **kwargs):
        host = self.origin(url)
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
                if record["reserved"] and delay is not None:
                    reason = "origin-crash-hold"
            elif self.legacy[host]:
                due = quiet_after(self.legacy[host], delay)
            else:
                due = STOP if delay is None else now
            if self.retry_after[host]:
                due = max(due, add(self.retry_after[host], CLOCK_MARGIN))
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
            _, elapsed = self.now()
            if elapsed >= SEND_WINDOW:
                raise RuntimeError("publisher request window closed before authorization could be used")
            self.touched.pop(host, None)
        retry = None
        settle_safe = False
        try:
            result = self.request(url, single_request=True, **kwargs)
            if urlsplit(url).path == "/robots.txt" and result[0] == 200:
                rules = None if result[2].lstrip().startswith(b"<") else crawl_delay(result[2])
                delay = self.delays[host] = strict_delay(delay, rules)
            if deadline := header_retry_after(result[1], now=self.now()[0], strict=True):
                retry = aware(deadline)
            settle_safe = True
            return result
        except SourceError as error:
            if error.retry_after:
                retry = aware(error.retry_after)
            settle_safe = error.settle_safe
            raise
        finally:
            record = self.ledger[host]
            if settle_safe:
                end, _ = self.now()
                due = quiet_after(end, delay)
                if retry and retry > end:
                    due = max(due, add(retry, CLOCK_MARGIN))
                record = {"reserved": False, "at": end.isoformat(), "until": due.isoformat(), "delaySeconds": delay}
            with self.lock:
                self.touched[host] = record

    def delay_seconds(self, source):
        return self.delays[self.origin(source["url"])]

    def finish(self):
        return {**self.ledger, **self.touched}
