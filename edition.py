"""Build and refresh the Casares News static edition with the Python standard library."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, time as clock_time, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.parser import HTMLParser
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import NamedTemporaryFile
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
UTC = timezone.utc
try:
    CASARES = ZoneInfo("America/Argentina/Buenos_Aires")
except ZoneInfoNotFoundError:
    CASARES = timezone(timedelta(hours=-3))
AGENT = "CasaresNews/1.0 (headline index)"
LIMIT = 2 * 1024 * 1024
KEEP = 60
ATOM = "{http://www.w3.org/2005/Atom}"
DC = "{http://purl.org/dc/elements/1.1/}"
TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"}
CATEGORIES = {
    "Comunidad": {"sociales", "comunidad", "instituciones locales", "sociedad", "discapacidad",
                  "bomberos", "niñez y adolescencia"},
    "Deportes": {"deportes", "deporte", "futbol"},
    "Cultura": {"cultura", "espectaculos", "fiesta nacional del girasol"},
    "Municipio": {"municipio", "municipal", "municipales", "politica", "obras publicas", "informacion legislativa"},
    "Educación": {"educacion", "escuelas"},
    "Salud": {"salud", "hospital"},
    "Campo": {"agro", "campo", "rural", "agropecuarias", "agricultura", "agropecuaria"},
    "Economía": {"economia", "pymes", "comercio"},
    "Ambiente": {"medio ambiente", "ambiente", "ambiente y desarrollo sustentable"},
    "Localidades": {"localidades", "delegaciones"},
}
HEALTHY = {"ok", "unchanged"}
EVENT_STATUS = {
    "EventScheduled": "scheduled", "EventCancelled": "cancelled",
    "EventRescheduled": "rescheduled", "EventPostponed": "postponed",
}
ISO_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ](?:[01]\d|2[0-3]):[0-5]\d"
    r"(?::[0-5]\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?"
)


class SourceError(Exception):
    """A source response cannot safely update the edition."""

    def __init__(self, message, status="unavailable", retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                            delete=False) as output:
        temp = Path(output.name)
        output.write(content)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def edition_lock(path):
    """Serialize refresh/build and release the lock if the process exits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def plain(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^<>]*>", " ", value)
    value = "".join(char for char in value
                    if unicodedata.category(char) not in {"Cc", "Cf", "Cs"} or char.isspace())
    return unicodedata.normalize("NFC", " ".join(value.split()))[:320]


def category(tags):
    normalized = {
        "".join(c for c in unicodedata.normalize("NFD", plain(tag).lower())
                if unicodedata.category(c) != "Mn")
        for tag in tags
    }
    return next((name for name, terms in CATEGORIES.items() if terms & normalized), "General")


def canonical_url(value, source):
    value = (value or "").strip()
    if re.search(r'[\s\x00-\x1f\x7f<>"{}|^\\`]', value) or len(value) > 2048:
        raise ValueError("invalid article URL")
    parsed = urlsplit(urljoin(source["url"], value))
    host = (parsed.hostname or "").removeprefix("www.")
    if (parsed.scheme not in {"http", "https"} or host != urlsplit(source["url"]).hostname.removeprefix("www.")
            or parsed.username is not None or parsed.port not in (None, 80, 443)):
        raise ValueError("article must link to its publisher")
    query = urlencode(sorted((key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
                             if not key.lower().startswith("utm_") and key.lower() not in TRACKING))
    path = "/" + parsed.path.strip("/")
    path = re.sub(r"%([a-fA-F0-9]{2})", decode_rule_octet, path)
    path = quote(path, safe="/%:@!$&'()*+,;=-._~")
    path = urlsplit(urljoin("https://example.invalid/", path)).path
    if path == "/" and not query:
        raise ValueError("article cannot link to the publication homepage")
    if path != "/":
        path += "/" if source.get("trailingSlash") else ""
    return urlunsplit(("https", urlsplit(source["url"]).hostname, path, query, ""))


def normalize_date(value):
    value = (value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value).isoformat()
    if re.match(r"^\d{4}", value) and not ISO_TIME.fullmatch(value):
        raise ValueError("invalid ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        parsed = parsedate_to_datetime(value)
    if parsed.tzinfo is None:
        if parsed.year < 2010 and not value.endswith(" -0000"):
            raise ValueError("historical timestamp requires an explicit offset")
        parsed = parsed.replace(tzinfo=UTC if value.endswith(" -0000") else CASARES)
    return parsed.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def sort_time(published):
    if len(published) == 10:
        return datetime.fromisoformat(published).replace(tzinfo=CASARES)
    return datetime.fromisoformat(published)


def article(source, title, url, published, tags, via=None):
    link = canonical_url(url, source)
    headline = plain(title)
    if not headline:
        raise ValueError("missing headline")
    return {
        "id": hashlib.sha256(link.encode()).hexdigest(),
        "title": headline,
        "url": link,
        "published": normalize_date(published),
        "category": category(tags),
        "source": source["id"],
        "via": via or link,
        "kind": source.get("kind", "news"),
    }


def parse_feed(body, source, now):
    # Feeds have no need for doctypes. Reject entity declarations before parsing,
    # including documents with null-padded UTF-16/32 markup.
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)\b", body.replace(b"\0", b""), re.I):
        raise SourceError("unsupported XML declarations", "invalid")
    try:
        root = ET.fromstring(body)
    except (ET.ParseError, LookupError, ValueError) as error:
        raise SourceError("invalid feed XML", "invalid") from error
    if root.tag == "rss":
        entries = root.findall("./channel/item")
    elif root.tag == ATOM + "feed":
        entries = root.findall(ATOM + "entry")
    else:
        raise SourceError("expected an RSS or Atom feed", "invalid")
    articles = []
    valid_entries = 0
    geography = source.get("localKeywords")
    for entry in entries[:250]:
        if root.tag == "rss":
            title = entry.findtext("title")
            link = entry.findtext("link")
            published = entry.findtext("pubDate") or entry.findtext(DC + "date")
            tags = [tag.text for tag in entry.findall("category")]
        else:
            title_node = entry.find(ATOM + "title")
            title = "".join(title_node.itertext()) if title_node is not None else ""
            link = next((node.get("href") for node in entry.findall(ATOM + "link")
                         if node.get("rel", "alternate") == "alternate"), None)
            published = entry.findtext(ATOM + "published")
            tags = [tag.get("term") for tag in entry.findall(ATOM + "category")]
        try:
            if not (title and link and published):
                continue
            item = article(source, title, link, published, tags, source["feed"])
            if sort_time(item["published"]) > now + timedelta(days=1):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        valid_entries += 1
        if geography:
            content = fold_text(" ".join([title, *filter(None, tags)]))
            if not any(re.search(r"(?<!\w)" + re.escape(fold_text(term)) + r"(?!\w)", content) for term in geography):
                continue
        if source.get("reuseMode") == "municipal-index":
            headline = fold_text(title)
            item["title"] = ("Registro de oposición municipal" if "registro de oposicion" in headline
                             else "Licitación municipal" if "licitacion" in headline
                             else "Comunicado municipal")
        articles.append(item)
    if not valid_entries:
        raise SourceError("feed contains no usable articles", "invalid")
    return articles


def fold_text(value):
    return "".join(c for c in unicodedata.normalize("NFD", plain(value).lower())
                   if unicodedata.category(c) != "Mn")


def local_day(value):
    if len(value) == 10:
        return value
    return sort_time(value).astimezone(CASARES).date().isoformat()


def event_record(record):
    origin = urlsplit(record["url"])
    if (origin.scheme != "https" or not origin.hostname or origin.netloc != origin.hostname
            or re.search(r'[\s<>"{}|^\\`]', record["url"])):
        raise ValueError("unsafe event URL")
    for key in ("title", "category", "source"):
        if not plain(record.get(key)):
            raise ValueError(f"missing event {key}")
    start = normalize_date(record["start"])
    end = normalize_date(record["end"]) if record.get("end") else None
    status = record.get("status", "scheduled")
    if status not in EVENT_STATUS.values() or (end and (len(start) != len(end) or sort_time(end) < sort_time(start))):
        raise ValueError("invalid event timing or status")
    verified = date.fromisoformat(record["verified"]).isoformat()
    url = canonical_url(record["url"], {"url": f"https://{origin.hostname}/", "trailingSlash": True})
    result = {"id": hashlib.sha256(url.encode()).hexdigest(), "url": url, "start": start,
              "end": end, "day": local_day(start), "until": local_day(end or start),
              "verified": verified, "status": status}
    for key in ("title", "category", "source", "place", "organizer", "access", "price"):
        if record.get(key):
            result[key] = plain(record[key])
    if record.get("officialUrl"):
        official = urlsplit(record["officialUrl"])
        if official.scheme != "https" or not official.hostname or official.netloc != official.hostname:
            raise ValueError("unsafe official event URL")
        result["officialUrl"] = record["officialUrl"]
    return result


class EventMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.current = None
        self.cards = []
        self.card = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "application/ld+json":
            self.current = []
        if tag == "a" and (href := attributes.get("href")):
            if re.fullmatch(r"(?:https://si-cc\.org)?/actividad/\d+/?", href):
                self.card = (href, [])

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)
        if self.card is not None:
            self.card[1].append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.current is not None:
            self.scripts.append("".join(self.current))
            self.current = None
        if tag == "a" and self.card is not None:
            self.cards.append(self.card)
            self.card = None


def structured_nodes(value):
    if isinstance(value, list):
        for item in value:
            yield from structured_nodes(item)
    elif isinstance(value, dict):
        yield value
        yield from structured_nodes(value.get("@graph"))


def parse_events(body, source, now):
    parser = EventMarkup()
    parser.feed(body.decode("utf-8-sig", errors="replace"))
    events = {}
    for script in parser.scripts:
        try:
            nodes = list(structured_nodes(json.loads(script)))
        except (ValueError, RecursionError):
            continue
        for item in nodes:
            types = item.get("@type", [])
            types = [types] if isinstance(types, str) else types
            if not isinstance(types, list) or not any(isinstance(value, str) and value.split("/")[-1] in
                    {"Event", "MusicEvent", "SportsEvent", "TheaterEvent", "EducationEvent", "Festival"}
                    for value in types):
                continue
            try:
                url = canonical_url(item.get("url"), source)
                place = item.get("location")
                organizer = item.get("organizer")
                raw_status = item.get("eventStatus", "EventScheduled")
                if not isinstance(raw_status, str) or raw_status.split("/")[-1] not in EVENT_STATUS:
                    continue
                event = event_record({
                    "url": url, "title": item["name"], "start": item["startDate"], "end": item.get("endDate"),
                    "source": source["name"], "category": source.get("category", "Cultura"),
                    "place": place.get("name") if isinstance(place, dict) else place,
                    "organizer": organizer.get("name") if isinstance(organizer, dict) else organizer,
                    "status": EVENT_STATUS[raw_status.split("/")[-1]],
                    "price": "Gratuito" if item.get("isAccessibleForFree") is True else None,
                    "verified": now.astimezone(CASARES).date().isoformat(),
                })
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                continue
            events[event["url"]] = event
    if source.get("format") == "sicc-cards":
        for href, fragments in parser.cards:
            schedule = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\s+(\d{2}):(\d{2})(?!\d)", plain(" ".join(fragments)))
            if not schedule:
                continue
            day, month, year, hour, minute = schedule.groups()
            try:
                url = canonical_url(href, source)
                candidate = event_record({
                    "url": url, "title": "Actividad de la Sociedad Israelita",
                    "start": f"{year}-{month}-{day}T{hour}:{minute}:00",
                    "source": source["name"], "category": source["category"],
                    "verified": now.astimezone(CASARES).date().isoformat(),
                })
            except (ValueError, OverflowError):
                continue
            events.setdefault(url, candidate)
    if not events:
        raise SourceError("calendar has no usable dated events", "invalid")
    return list(events.values())


class SameOriginRedirect(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original, target = urlsplit(req.full_url), urlsplit(newurl)
        if (target.scheme != "https" or target.netloc != original.netloc
                or (target.path, target.query) != (original.path, original.query)):
            raise SourceError("redirect requires reviewing the feed configuration")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, headers=None, limit=LIMIT, *, method="GET"):
    opener = build_opener(SameOriginRedirect())
    request = Request(url, method=method,
                      headers={"User-Agent": AGENT, "Accept-Encoding": "identity", **(headers or {})})
    for attempt in range(2):
        delay = 1
        try:
            deadline = time.monotonic() + 12
            with opener.open(request, timeout=6) as response:
                chunks = bytearray()
                while True:
                    block = response.read1(65536)
                    if not block:
                        return response.status, response.headers, bytes(chunks)
                    chunks.extend(block)
                    if len(chunks) > limit or time.monotonic() >= deadline:
                        raise SourceError("response exceeded size or time budget")
        except HTTPError as error:
            with error:
                status = error.code
                if status in {304, 404, 410}:
                    return status, error.headers, b""
                retry_after = error.headers.get("Retry-After")
            if status not in {429, 500, 502, 503, 504} or retry_after not in {None, "0", "1", "2"}:
                retry_at = retry_time(retry_after)
                raise SourceError(f"HTTP {status}", "blocked" if status in {401, 403, 451} else "unavailable",
                                  retry_at) from error
            failure = f"HTTP {status}"
            if retry_after is not None:
                delay = int(retry_after)
        except (URLError, OSError, HTTPException) as error:
            failure = type(error).__name__
        except ValueError as error:
            raise SourceError("malformed HTTP response or redirect", "invalid") from error
        if attempt == 0:
            time.sleep(delay)
    raise SourceError(failure)


def retry_time(value):
    if not value:
        return None
    now = datetime.now(UTC)
    try:
        until = now + timedelta(seconds=min(int(value), 86400)) if value.isdecimal() else parsedate_to_datetime(value)
        return min(until.astimezone(UTC), now + timedelta(days=1)).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError):
        return None


def robots_allows(body, url):
    """Evaluate applicable robots groups for the configured ASCII feed path."""
    groups = {}
    agents = []
    seen_rule = False
    for raw in body.decode("utf-8-sig", errors="replace").splitlines():
        field, _, value = raw.partition("#")[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if seen_rule:
                agents = []
                seen_rule = False
            if value:
                agents.append(value.lower())
                groups.setdefault(value.lower(), [])
        elif field in {"allow", "disallow"} and agents:
            seen_rule = True
            if value.startswith("/"):
                for agent in agents:
                    groups[agent].append((value, field == "allow"))
    parsed = urlsplit(url)
    path = parsed.path + ("?" + parsed.query if parsed.query else "")
    matches = [(0, True)]
    for pattern, allowed in groups.get("casaresnews", groups.get("*", [])):
        # Decode escapes for ASCII unreserved characters only.
        pattern = re.sub(r"%([a-fA-F0-9]{2})", decode_rule_octet, pattern)
        anchored = pattern.endswith("$")
        pattern = pattern.removesuffix("$")
        # Each component is matched in order. Avoid a regex with multiple
        # unbounded wildcards supplied by the remote server.
        prefix, *parts = pattern.split("*")
        if not path.startswith(prefix):
            continue
        rest = path[len(prefix):]
        if anchored and not parts and rest:
            continue
        if anchored and parts:
            suffix = parts.pop()
            if not rest.endswith(suffix):
                continue
            if suffix:
                rest = rest[:-len(suffix)]
        for part in parts:
            _, found, rest = rest.partition(part) if part else ("", "*", rest)
            if not found:
                break
        else:
            matches.append((len(pattern.encode()), allowed))
    return max(matches)[1]


def decode_rule_octet(match):
    char = chr(int(match[1], 16))
    return char if re.fullmatch(r"[A-Za-z0-9._~-]", char) else match[0].upper()


def refresh_source(source, previous, now, request=fetch):
    origin, feed = urlsplit(source["url"]), urlsplit(source["feed"])
    if (origin.scheme != "https" or feed.scheme != "https" or not origin.hostname
            or feed.netloc != origin.hostname):
        raise SourceError("feed configuration must use its publisher's HTTPS origin", "blocked")
    checked = now.isoformat(timespec="seconds")
    same_feed = previous.get("feed") == source["feed"]
    robots_checked = previous.get("robotsChecked") if same_feed else None
    if not robots_checked or now - datetime.fromisoformat(robots_checked) >= timedelta(minutes=source.get("robotsMinutes", 0)):
        try:
            status, _, body = request(urljoin(source["url"], "/robots.txt"), limit=256_000)
        except SourceError as error:
            raise SourceError(f"robots check: {error}", error.status, error.retry_after) from error
        if status == 200:
            if body.lstrip().startswith(b"<"):
                raise SourceError("invalid robots response", "invalid")
            if not robots_allows(body, source["feed"]):
                raise SourceError("feed access disallowed by robots.txt", "blocked")
        elif status not in {404, 410}:
            raise SourceError(f"robots returned HTTP {status}")
        robots_checked = checked
    validators = previous.get("validators", {}) if same_feed else {}
    calendar = source.get("format") in {"events-html", "sicc-cards"}
    headers = {"Accept": "text/html" if calendar else "application/rss+xml, application/atom+xml, application/xml, text/xml",
               **validators}
    try:
        status, response, body = request(source["feed"], headers=headers)
    except SourceError as error:
        raise SourceError(f"feed request: {error}", error.status, error.retry_after) from error
    if status == 304 and validators and previous.get("lastSuccess"):
        return {**previous, "lastSuccess": checked, "status": "unchanged", "robotsChecked": robots_checked}
    if status != 200:
        raise SourceError(f"feed returned HTTP {status}", "blocked" if status == 410 else "unavailable")
    incoming = parse_events(body, source, now) if calendar else parse_feed(body, source, now)
    key = "events" if calendar else "articles"
    old_records = previous.get(key, [])
    records = {item["url"]: item for item in old_records}
    changed = False
    for item in reversed(incoming):
        older = records.get(item["url"])
        if not calendar and older and len(item["published"]) == 10 and len(older["published"]) > 10:
            if sort_time(older["published"]).astimezone(CASARES).date().isoformat() == item["published"]:
                item["published"] = older["published"]
        fields = {name: value for name, value in item.items() if name != "verified"}
        changed |= not older or fields != {name: value for name, value in older.items() if name != "verified"}
        records[item["url"]] = item
    if calendar:
        today = now.astimezone(CASARES).date()
        cutoff = (today - timedelta(days=90)).isoformat()
        retained = sorted((item for item in records.values() if item["until"] >= cutoff),
                          key=lambda item: abs((date.fromisoformat(item["day"]) - today).days))[:KEEP]
    else:
        retained = ordered(records.values())[:KEEP]
    return {
        **previous, key: retained,
        "feed": source["feed"],
        "robotsChecked": robots_checked,
        "status": "ok" if changed else "unchanged",
        "lastSuccess": checked,
        "validators": {header: response[key] for header, key in
                       [("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified")]
                       if key in response and len(response[key]) <= 512
                       and not re.search(r"[\r\n]", response[key])},
    }


def ordered(articles):
    return sorted(articles, key=lambda item: (sort_time(item["published"]), item["id"]), reverse=True)


def collect(sources, previous, now, request=fetch, *, scheduled=False):
    def worker(source):
        prior = previous[source["id"]]
        if not source.get("feed"):
            return prior
        if scheduled and prior.get("feed", source["feed"]) == source["feed"] and prior.get("lastAttempt"):
            delay = source.get("minutes", 30)
            delay = min(1440, delay * (2 ** min(prior.get("failures", 0), 3)))
            if (now - datetime.fromisoformat(prior["lastAttempt"]) < timedelta(minutes=delay)
                    or (prior.get("retryAfter") and now < datetime.fromisoformat(prior["retryAfter"]))):
                return prior
        metrics = {"requests": 0, "bytes": 0}
        started = time.monotonic()

        def measured(url, **kwargs):
            metrics["requests"] += 1
            response = request(url, **kwargs)
            metrics["bytes"] += len(response[2])
            return response

        try:
            result = refresh_source(source, prior, now, measured)
            result["failures"] = 0
            result.pop("retryAfter", None)
        except SourceError as error:
            result = {**prior, "status": error.status, "failures": prior.get("failures", 0) + 1}
            if error.retry_after:
                result["retryAfter"] = error.retry_after
            metrics["error"] = str(error)
        result["lastAttempt"] = now.isoformat(timespec="seconds")
        metrics["seconds"] = round(time.monotonic() - started, 3)
        new_items = [item for item in result["articles"] if item["via"] != item["url"]]
        metrics["latestPublication"] = new_items[0]["published"] if new_items else None
        if new_items:
            metrics["newestAgeMinutes"] = round((now - sort_time(new_items[0]["published"])).total_seconds() / 60, 1)
        metrics["lastSuccess"] = result["lastSuccess"]
        metrics["failures"] = result["failures"]
        print(json.dumps({"source": source["id"], "status": result["status"], **metrics}), file=sys.stderr)
        return result

    if not sources:
        return {}
    with ThreadPoolExecutor(max_workers=min(4, len(sources))) as pool:
        return dict(zip((source["id"] for source in sources), pool.map(worker, sources)))


def seed_state(sources, seed):
    state = {source["id"]: {"status": "seed", "articles": [], "lastSuccess": None}
             for source in sources}
    for record in seed["articles"]:
        source = next((entry for entry in sources if entry["id"] == record["source"]), None)
        if source:
            state[source["id"]]["articles"].append(
                article(source, record["title"], record["url"], record["published"], [record["category"]])
            )
    return state


def authorized_sources(sources):
    return [source for source in sources
            if source.get("acceptance") == "ACTIVE" and source.get("feed") and source.get("reuseEvidence")]


def public_edition(sources, state, seed_date, attempt):
    articles = {}
    events = {}
    for source in sources:
        for item in state[source["id"]]["articles"]:
            url = canonical_url(item["url"], source)
            articles.setdefault(url, {**item, "url": url, "id": hashlib.sha256(url.encode()).hexdigest()})
        for item in state[source["id"]].get("events", []):
            events[item["url"]] = item
    result = {
        "version": 1, "seedDate": seed_date, "lastAttempt": attempt,
        "sources": [{"id": source["id"], "name": source["name"], "url": source["url"],
                     "status": state[source["id"]]["status"],
                     "lastSuccess": state[source["id"]]["lastSuccess"],
                     "acceptance": source.get("acceptance", "PENDING")} for source in sources],
        "articles": ordered(articles.values()),
        "events": list(events.values()),
    }
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if re.fullmatch(r"[-A-Za-z0-9]+/[.\w-]+", repository, re.ASCII):
        result["reportUrl"] = f"https://github.com/{repository}/issues/new"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "refresh"))
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--state", type=Path, default=ROOT / ".cache" / "edition.json")
    parser.add_argument("--authorized", action="store_true", help="Refresh only sources with recorded approval")
    args = parser.parse_args()
    sources = read_json(ROOT / "data" / "sources.json")
    seed = read_json(ROOT / "data" / "seed.json")
    agenda = ROOT / "data" / "agenda.json"
    demo_events = [event_record(record) for record in read_json(agenda)] if agenda.is_file() else []
    to_collect = authorized_sources(sources) if args.authorized else sources
    if args.authorized and not to_collect:
        parser.error("no configured source has verified acquisition and recorded reuse evidence")
    with edition_lock(args.state.with_suffix(".lock")):
        state = seed_state(sources, seed)
        attempt = None
        if args.state.exists():
            saved = read_json(args.state)
            state.update({source["id"]: saved["sources"][source["id"]] for source in to_collect
                          if source["id"] in saved["sources"]})
            attempt = saved["lastAttempt"]
        if args.command == "refresh":
            now = datetime.now(UTC)
            state.update(collect(to_collect, state, now, scheduled=True) if args.authorized
                         else collect(to_collect, state, now))
            attempt = now.isoformat(timespec="seconds")
            write_json(args.state, {"lastAttempt": attempt, "sources": state})
        shutil.copytree(ROOT / "site", args.out, dirs_exist_ok=True)
        edition = public_edition(sources, state, seed["date"], attempt)
        edition["events"] = list({item["url"]: item for item in [*demo_events, *edition["events"]]}.values())
        write_json(args.out / "news.json", edition)
        print(f'{len(edition["articles"])} articles in {args.out.resolve()}')
        if args.command == "refresh" and not any(source["status"] in HEALTHY for source in edition["sources"]):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
