"""Build and refresh the Casares News static edition with the Python standard library."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, time as clock_time, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
import hashlib
import html
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
from tempfile import NamedTemporaryFile
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPHandler, HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener, getproxies
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from scripts import territorial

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
RSS_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
FEED_CONTEXT_VERSION = 2
TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"}
CATEGORIES = {
    "Comunidad": {"sociales", "comunidad", "instituciones locales", "sociedad", "discapacidad",
                  "bomberos", "ninez y adolescencia"},
    "Deportes": {"deportes", "deporte", "futbol"},
    "Cultura": {"cultura", "espectaculos", "fiesta nacional del girasol"},
    "Municipio": {"municipio", "municipal", "municipales", "politica", "obras publicas", "informacion legislativa"},
    "Educación": {"educacion", "escuelas", "programa puentes"},
    "Salud": {"salud", "hospital"},
    "Campo": {"agro", "campo", "rural", "agropecuarias", "agricultura", "agropecuaria"},
    "Economía": {"economia", "pymes", "comercio"},
    "Ambiente": {"medio ambiente", "ambiente", "ambiente y desarrollo sustentable"},
    "Localidades": {"localidades", "delegaciones"},
}
HEALTHY = {"ok", "unchanged", "partial"}
OBSERVATION_LIMIT = KEEP * 2
DETAIL_ATTEMPTS = 2
GENERIC_NOTICES = {"comunicado", "comunicado municipal", "informacion municipal", "noticias", "aviso",
                   "licitacion", "licitacion publica", "registro de oposicion", "registro de oposicion municipal"}
TOPIC_TERMS = (
    ("Cultura", ("taller navideno", "talleres de cultura", "fiesta nacional del girasol")),
    ("Educación", ("cec", "cept", "formacion docente", "escuela primaria", "escuela secundaria")),
    ("Deportes", ("futbol", "patin", "rugby", "liga casarense", "hockey", "basquet")),
    ("Salud", ("hospital", "unidad de terapia intensiva", "centro de salud")),
    ("Comunidad", ("accudi", "bomberos voluntarios", "programa muna")),
)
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

    def __init__(self, message, status="unavailable", retry_after=None, *, progress=None, settle_safe=False, transport=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.progress = progress or {}
        self.settle_safe = settle_safe
        self.transport = transport


class PublisherDeferred(Exception):
    """A publisher request was deferred before sending, with optional safe local progress."""

    def __init__(self, due, reason="origin-pacing"):
        self.due = due
        self.reason = reason
        self.progress = {}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                delete=False) as output:
            temp = Path(output.name)
            output.write(content)
        temp.replace(path)
    finally:
        if temp is not None:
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


def plain(value, limit=320):
    value = html.unescape(value or "")
    value = re.sub(r"<[^<>]*>", " ", value)
    value = "".join(char for char in value
                    if unicodedata.category(char) not in {"Cc", "Cf", "Cs"} or char.isspace())
    return unicodedata.normalize("NFC", " ".join(value.split()))[:limit]


def category(tags, title=""):
    normalized = {words(tag) for tag in tags}
    matched = next((name for name, terms in CATEGORIES.items() if terms & normalized), None)
    if matched:
        return matched
    return next((name for name, terms in TOPIC_TERMS if contains_terms(words(title), terms)), "General")


def words(value, limit=320):
    return territorial.tokens(plain(value, limit))


@lru_cache(maxsize=32)
def term_pattern(terms):
    return re.compile(r"(?:^| )(?:" + "|".join(re.escape(words(term)) for term in terms) + r")(?: |$)")


def contains_terms(content, terms):
    return bool(terms and term_pattern(terms).search(content))


def observation(source, item, tags, description="", cached=None, *, local_dateline=False):
    tags = [plain(tag, 96) for tag in tags[:12] if isinstance(tag, str)]
    summary = re.split(r"(?i)\bla entrada\b.*?\bse public[oó] primero\b", description or "", maxsplit=1)[0]
    lead = plain(summary, 1500)
    fingerprint = hashlib.sha256(lead.encode()).hexdigest() if lead else None
    if (cached and cached["article"]["title"] == item["title"] and cached["tags"] == tags
            and cached.get("leadFingerprint") == fingerprint and cached.get("localDateline", False) == local_dateline):
        return {**cached, "article": item}
    decision = territorial.assess(source, item["title"], tags, lead, local_dateline=local_dateline)
    return {"article": item, "tags": tags, "leadFingerprint": fingerprint, "decision": decision, "detailAttempts": 0,
            **({"localDateline": True} if local_dateline else {})}


def selected_record(entry):
    if entry["decision"]["verdict"] != "include":
        return None
    item = entry["article"]
    if any(reason.startswith("educacion:") for reason in entry["decision"]["reasons"]):
        return {**item, "category": "Educación"}
    return item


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
        "category": category(tags, headline),
        "source": source["id"],
        "via": via or link,
        "kind": source.get("kind", "news"),
    }


def acceptable_date(published, source, now):
    today = now.astimezone(CASARES).date()
    day = date.fromisoformat(local_day(published))
    if day > today or sort_time(published) > now:
        return False
    days = source.get("recentDays")
    return days is None or day >= today - timedelta(days=days - 1)


def current_article(item, source, now):
    if not acceptable_date(item["published"], source, now):
        return False
    return item.get("kind", source.get("kind")) != "notice" or words(item["title"]) not in GENERIC_NOTICES


def html_page(body):
    """True for an HTML document, such as a firewall challenge served in place of a feed or robots.txt."""
    head = body[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith((b"<!doctype html", b"<html")) or (head.startswith(b"<") and b"<html" in head)


def parse_feed(body, source, now, selection=None, observations=None, *, via=None, channel_only=False, seen=None):
    # A firewall or challenge page is a temporary refusal, not a malformed feed.
    if html_page(body):
        raise SourceError("publisher returned an HTML page instead of the feed", "unavailable", settle_safe=True,
                          transport={"delivery": "completed", "phase": "body", "reason": "html-instead-of-feed",
                                     "bytes": len(body)})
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
        empty_feed = not entries and all(plain(root.findtext(f"./channel/{tag}"))
                                         for tag in ("title", "link", "description"))
    elif root.tag == ATOM + "feed":
        entries = root.findall(ATOM + "entry")
        empty_feed = not entries and all(plain(root.findtext(ATOM + tag))
                                         for tag in ("title", "id", "updated"))
    else:
        raise SourceError("expected an RSS or Atom feed", "invalid")
    articles = []
    valid_entries = 0
    if selection is None:
        selection = {}
    selection.update(seen=min(len(entries), 250), invalid=0, outOfWindow=0, filtered=0, uncertain=0, selected=0)
    for entry in entries[:250]:
        if root.tag == "rss":
            title = entry.findtext("title")
            link = entry.findtext("link")
            published = entry.findtext("pubDate") or entry.findtext(DC + "date")
            tags = [tag.text for tag in entry.findall("category")]
            description = entry.findtext("description")
            content = entry.findtext(RSS_CONTENT)
        else:
            title_node = entry.find(ATOM + "title")
            title = "".join(title_node.itertext()) if title_node is not None else ""
            link = next((node.get("href") for node in entry.findall(ATOM + "link")
                         if node.get("rel", "alternate") == "alternate"), None)
            published = entry.findtext(ATOM + "published")
            tags = [tag.get("term") for tag in entry.findall(ATOM + "category")]
            summary = entry.find(ATOM + "summary")
            description = "".join(summary.itertext()) if summary is not None else ""
            node = entry.find(ATOM + "content")
            content = "".join(node.itertext()) if node is not None else None
        try:
            if link and seen is not None:
                seen.add(canonical_url(link, source))
            if not (title and link and published):
                raise ValueError("missing publication field")
            item = article(source, title, link, published, tags, via or source["feed"])
        except (TypeError, ValueError, OverflowError):
            selection["invalid"] += 1
            continue
        valid_entries += 1
        if not acceptable_date(item["published"], source, now):
            selection["outOfWindow"] += 1
            if sort_time(item["published"]) > now:
                selection["future"] = selection.get("future", 0) + 1
            continue
        if source.get("kind") == "notice" and words(item["title"]) in GENERIC_NOTICES:
            selection["filtered"] += 1
            continue
        cached = observations.get(item["url"]) if observations is not None else None
        if channel_only and cached and cached["article"]["via"] == source["feed"]:
            continue
        # Read only the opening, never the related links or publisher footer.
        # Fingerprint both inputs together so a repeated feed keeps its detail verdict.
        if content and source.get("localScope") in {"section", "mixed"}:
            opening = re.split(r"(?i)<(?:aside|footer|nav|script)\b", content[:8192], maxsplit=1)[0]
            description = plain(opening, 1100) + " " + plain(description, 400)
        entry = observation(source, item, tags, description, cached)
        if observations is not None:
            observations[item["url"]] = entry
        if (record := selected_record(entry)) is not None:
            articles.append(record)
            selection["selected"] += 1
        elif entry["decision"]["verdict"] == "uncertain":
            selection["uncertain"] += 1
        else:
            selection["filtered"] += 1
    if not valid_entries and not empty_feed:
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


RUTA5_ARTICLE = re.compile(r"/nota/[1-9][0-9]*/[^/]+/?")
RUTA5_LIST_LIMIT = 250
RUTA5_DETAIL_BUDGET = 12
MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


class NewsMarkup(HTMLParser):
    """Read public heading and publication metadata without collecting article text."""

    def __init__(self):
        super().__init__()
        self.links = []
        self.headings = {}
        self.metadata = {}
        self.scripts = []
        self.link = None
        self.heading = None
        self.script = None
        self.ancillary = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"aside", "footer"}:
            self.ancillary += 1
        if tag == "a" and not self.ancillary:
            href = attrs.get("href") or ""
            # Ruta5 declares its own origin as <base>; only normalize its known article paths.
            if href.startswith(("./nota/", "nota/")):
                href = "/" + href.removeprefix("./")
            if RUTA5_ARTICLE.fullmatch(href.split("?", 1)[0].removeprefix("https://noticiasruta5.com")):
                self.link = (href, [])
        if tag in {"title", "h1", "h2", "h3", "h4"}:
            self.heading = (tag, [])
        if tag == "meta" and (key := attrs.get("property") or attrs.get("itemprop") or attrs.get("name")):
            self.metadata[key] = attrs.get("content")
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.script = []

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)
            return
        if self.heading:
            self.heading[1].append(data)

    def handle_endtag(self, tag):
        if tag in {"aside", "footer"} and self.ancillary:
            self.ancillary -= 1
        if tag == "script" and self.script is not None:
            self.scripts.append("".join(self.script))
            self.script = None
        if tag == "a" and self.link:
            self.links.append(self.link)
            self.link = None
        if self.heading and tag == self.heading[0]:
            text = plain(" ".join(self.heading[1]))
            self.headings.setdefault(tag, []).append(text)
            if tag == "h2" and self.link:
                self.link[1].append(text)
            self.heading = None


def news_metadata(body):
    page = NewsMarkup()
    try:
        page.feed(body.decode("utf-8-sig", errors="replace"))
    except (ValueError, AssertionError) as error:
        raise SourceError("invalid article markup", "invalid") from error
    title = next(iter(page.headings.get("h1", [])), None)
    published = page.metadata.get("article:published_time") or page.metadata.get("datePublished")
    tags = [page.metadata.get("article:section")]
    lead = page.metadata.get("og:description") or page.metadata.get("description")
    for script in page.scripts:
        try:
            nodes = list(structured_nodes(json.loads(script)))
        except (ValueError, RecursionError):
            continue
        for node in nodes:
            kind = node.get("@type")
            if kind in ("NewsArticle", "Article", "https://schema.org/NewsArticle"):
                title = title or node.get("headline")
                published = published or node.get("datePublished")
                if isinstance(node.get("description"), str):
                    lead = lead or node["description"]
                if isinstance(node.get("articleSection"), str):
                    tags.append(node["articleSection"])
                if (isinstance(node.get("articleBody"), str) and isinstance(node.get("headline"), str)
                        and isinstance(title, str) and words(node["headline"]) == words(title)):
                    page.opening = plain(node["articleBody"][:8192], 1100)
    return page, title, published, tags, lead


def ruta5_publication(body, source, url):
    page, title, published, tags, lead = news_metadata(body)
    deck = next((heading for heading in page.headings.get("h2", [])
                 if re.match(r"^[0-2]\d:[0-5]\d\s*\|", heading)), "")
    # Ruta5's structured dates can reflect later edits. Its visible dateline supplies the original date.
    # The first article dateline precedes recommendations. Never use “Ayer” or a listing time as its date.
    label = next(iter(page.headings.get("h4", [])), "")
    dateline = re.fullmatch(r"(.+) (\d{1,2}) ([a-z]{3}) (\d{4})", words(label))
    if dateline and dateline[3] in MONTHS:
        _, day, month, year = dateline.groups()
        published = f"{year}-{MONTHS.index(month) + 1:02d}-{int(day):02d}"
        if deck:
            published += "T" + deck[:5]
    if not title or not published:
        raise SourceError("Ruta5 article has no explicit headline and publication date", "invalid")
    try:
        return article(source, title, url, published, tags, source["feed"]), tags, lead or deck, bool(
            dateline and dateline[1] == "carlos casares" and dateline[3] in MONTHS)
    except (ValueError, TypeError, AttributeError, OverflowError) as error:
        raise SourceError("invalid Ruta5 publication metadata", "invalid") from error


def ruta5_id(url):
    path = urlsplit(url).path
    return path.split("/")[2] if RUTA5_ARTICLE.fullmatch(path) else None


def ruta5_listing(body, source, seen):
    parser = NewsMarkup()
    try:
        parser.feed(body.decode("utf-8-sig", errors="replace"))
    except (ValueError, AssertionError) as error:
        raise SourceError("invalid Ruta5 listing markup", "invalid") from error
    links = {}
    for href, headlines in parser.links:
        try:
            url = canonical_url(href, source)
        except ValueError:
            continue
        if key := ruta5_id(url):
            links.setdefault(key, {"url": url, "headline": next(iter(headlines), "")})
        if len(links) >= RUTA5_LIST_LIMIT:
            break
    if seen is not None:
        seen.update(candidate["url"] for candidate in links.values())
    if not links:
        section = set(parser.headings.get("title", [])) | {parser.metadata.get("og:title")}
        headings = {words(heading) for tag in ("h1", "h2", "h3") for heading in parser.headings.get(tag, [])}
        if "Carlos Casares - Noticias Ruta5" in section and headings & {"no hay noticias", "no hay noticias para mostrar"}:
            return {}
        raise SourceError("Ruta5 listing has no recognizable article cards or explicit empty state", "invalid")
    return links


def parse_ruta5(body, source, now, previous, request, robots, observations, *, seen=None, detail_budget=RUTA5_DETAIL_BUDGET):
    known_urls = list(previous.get("observations", {}))
    known_urls.extend(item["url"] for item in previous.get("articles", []) if item["via"] != item["url"])
    known = {key: url for url in known_urls if (key := ruta5_id(url))}
    reviewed = set(previous.get("reviewed", []))
    pending = {}
    saved_pending = previous.get("sectionPending", [])
    for candidate in saved_pending[:RUTA5_LIST_LIMIT] if isinstance(saved_pending, list) else ():
        if not isinstance(candidate, dict) or not isinstance(url := candidate.get("url"), str):
            continue
        try:
            if canonical_url(url, source) != url:
                continue
        except ValueError:
            continue
        if (key := ruta5_id(url)) and robots_allows(robots, url):
            headline = candidate.get("headline")
            pending[key] = {"url": url, "headline": headline[:320] if isinstance(headline, str) else ""}
    listing_at_limit = bool(previous.get("sectionListingAtLimit"))
    if body is not None:
        links = ruta5_listing(body, source, seen)
        listing_at_limit = len(links) == RUTA5_LIST_LIMIT
        allowed = {key: candidate for key, candidate in links.items() if robots_allows(robots, candidate["url"])}
        if links and not allowed:
            raise SourceError("Ruta5 detail pages are disallowed by robots.txt", "blocked")
        if not links:
            pending.clear()
        for key, candidate in allowed.items():
            url, headline = candidate["url"], candidate["headline"]
            entry = observations.get(url)
            listed_before = entry.get("listingHeadline") if entry else None
            known_url = known.get(key)
            if known_url == url and entry and headline and not listed_before:
                # Establish the comparison baseline for observations saved by older revisions.
                entry["listingHeadline"] = headline
            correction = known_url == url and headline and listed_before and headline != listed_before
            if correction or (known_url is None and url not in reviewed):
                pending[key] = candidate
            else:
                pending.pop(key, None)
    queue_overflow = len(pending) > RUTA5_LIST_LIMIT
    pending = dict(list(pending.items())[:RUTA5_LIST_LIMIT])
    last_error = None
    usable = 0
    requested = 0
    for key, candidate in list(pending.items())[:detail_budget]:
        url = candidate["url"]
        del pending[key]
        requested += 1
        try:
            status, _, body = request(url, headers={"Accept": "text/html"}, limit=1024 * 1024)
            if status != 200:
                raise SourceError(f"Ruta5 article returned HTTP {status}")
            item, tags, lead, local_dateline = ruta5_publication(body, source, url)
            usable += 1
            if acceptable_date(item["published"], source, now):
                entry = observation(source, item, tags, lead, observations.get(url), local_dateline=local_dateline)
                if headline := candidate["headline"]:
                    entry["listingHeadline"] = headline
                observations[url] = entry
            elif sort_time(item["published"]) <= now:
                reviewed.add(url)
            else:
                pending[key] = candidate
        except PublisherDeferred:
            if detail_budget == 1:
                raise
            pending[key] = candidate
            requested -= 1
            break
        except SourceError as error:
            pending[key] = candidate
            last_error = error
            if error.retry_after or error.status == "blocked":
                break
    state = {"reviewed": sorted(reviewed)[-60:], "sectionDetailRequests": requested,
             "sectionPending": list(pending.values()), "sectionListingAtLimit": listing_at_limit,
             "sectionQueueOverflow": queue_overflow}
    if last_error and not usable:
        raise SourceError(str(last_error), last_error.status, last_error.retry_after, progress=state) from last_error
    if last_error and last_error.retry_after:
        state["retryAfter"] = last_error.retry_after
    return state, last_error is not None


def review_observations(source, previous, now, recheck):
    cached = previous.get("observations", {})
    if recheck:
        cached = dict(cached)
        for item in previous.get("articles", []):
            if item["via"] != item["url"]:
                cached.setdefault(item["url"], {"article": item, "tags": [item["category"]]})
    return {url: observation(source, entry["article"], entry["tags"], local_dateline=entry.get("localDateline", False))
            if recheck else dict(entry)
            for url, entry in cached.items() if current_article(entry["article"], source, now)}


def eligible_details(source, observations):
    return [entry for entry in observations.values()
            if entry["decision"]["verdict"] == "uncertain" and not entry.get("detailsChecked")
            and entry["article"]["via"] in (source["feed"], source.get("recoveryFeed"))
            and entry["detailAttempts"] < DETAIL_ATTEMPTS]


def enrich_observations(source, observations, robots, request, now, retry_after, *, restricted=False):
    budget = min(3, source.get("detailBudget", 0))
    if retry_after and datetime.fromisoformat(retry_after) > now:
        return 0, retry_after
    if not budget:
        return 0, None
    candidates = sorted(eligible_details(source, observations),
                        key=lambda entry: sort_time(entry["article"]["published"]), reverse=True)
    used = 0
    for entry in candidates:
        item = entry["article"]
        url = canonical_url(item["url"], source)
        if not robots_allows(robots, url):
            entry["detailStatus"] = "robots-denied"
            continue
        entry["detailAttempts"] += 1
        used += 1
        try:
            status, _, body = request(url, headers={"Accept": "text/html"}, limit=768 * 1024)
            if status != 200:
                raise SourceError(f"article details returned HTTP {status}")
            page, heading, _, tags, lead = news_metadata(body)
            if isinstance(heading, str) and words(heading) == words(item["title"]) and getattr(page, "opening", None):
                lead = page.opening + " " + plain(lead, 400)
            decision = territorial.assess(source, item["title"], [*entry["tags"], *tags], plain(lead, 1500))
            entry["decision"] = decision
            entry["detailsChecked"] = True
            entry["detailStatus"] = "read"
        except PublisherDeferred:
            entry["detailAttempts"] -= 1
            if restricted:
                raise
            return used - 1, None
        except SourceError as error:
            entry["detailStatus"] = error.status
            if error.retry_after:
                return used, error.retry_after
            if error.status == "blocked":
                return used, (now + timedelta(hours=6)).isoformat(timespec="seconds")
        if used == budget:
            break
    return used, None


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

    def __init__(self, *, single_request=False):
        self.single_request = single_request

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original, target = urlsplit(req.full_url), urlsplit(newurl)
        retry_after = header_retry_after(headers, strict=self.single_request)
        transport = {"delivery": "redirect", "phase": "headers", "reason": f"http-{code}", "proxy": req.has_proxy()}
        if (target.scheme == original.scheme == "https" and target.netloc == original.netloc
                and target.path.startswith("/suspended.page/")):
            if fp is not None:
                fp.close()
            raise SourceError(f"publisher hosting suspension page (HTTP {code} redirect)",
                              retry_after=retry_after, settle_safe=True, transport=transport)
        if (target.scheme != "https" or target.netloc != original.netloc
                or (target.path, target.query) != (original.path, original.query)):
            if fp is not None:
                fp.close()
            raise SourceError("redirect requires reviewing the feed configuration",
                              retry_after=retry_after, settle_safe=True, transport=transport)
        if self.single_request:
            if fp is not None:
                fp.close()
            raise SourceError("publisher redirect was stopped by the single-request policy",
                              retry_after=retry_after, settle_safe=True, transport=transport)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _install_phase_tracking(opener, state):
    def tracked_http(base, phase_state):
        class _TrackedHTTP(base):
            def connect(self):
                phase_state["phase"] = "connect"
                if self._tunnel_host:
                    phase_state["tunnel"] = True
                # Only the socket factory can prove that no connection was
                # returned. connect() itself also includes TLS and proxy setup.
                factory = getattr(self, "_create_connection", None)
                if factory is None:
                    return super().connect()

                def open_socket(*args, **kwargs):
                    try:
                        return factory(*args, **kwargs)
                    except OSError as error:
                        phase_state["setup_error"] = error
                        raise

                self._create_connection = open_socket
                try:
                    super().connect()
                finally:
                    self._create_connection = factory

            def send(self, data):
                # HTTPConnection.send normally connects lazily. Separate that
                # step so a direct DNS failure precedes any possible write.
                if self.sock is None and self.auto_open:
                    self.connect()
                phase_state["wire_touched"] = True
                phase_state["phase"] = "send"
                return super().send(data)

            def getresponse(self, *args, **kwargs):
                phase_state["phase"] = "headers"
                return super().getresponse(*args, **kwargs)
        return _TrackedHTTP

    class _TrackedHTTPSHandler(HTTPSHandler):
        def https_open(self, req):
            state["tracked"] = True
            if req.has_proxy():
                state["tunnel"] = True
            return self.do_open(tracked_http(HTTPSConnection, state), req, context=self._context)

    class _TrackedHTTPHandler(HTTPHandler):
        def http_open(self, req):
            state["tracked"] = True
            if req.has_proxy():
                state["tunnel"] = True
            return self.do_open(tracked_http(HTTPConnection, state), req)

    for index, handler in enumerate(opener.handlers):
        if type(handler) is HTTPSHandler:
            replacement = _TrackedHTTPSHandler(debuglevel=getattr(handler, "_debuglevel", 0), context=handler._context)
            proto = "https"
        elif type(handler) is HTTPHandler:
            replacement = _TrackedHTTPHandler(debuglevel=getattr(handler, "_debuglevel", 0))
            proto = "http"
        else:
            continue
        replacement.add_parent(opener)
        opener.handlers[index] = replacement
        for mapping in (opener.handle_open, opener.process_request):
            if proto in mapping:
                mapping[proto] = [replacement if h is handler else h for h in mapping[proto]]


def fetch(url, headers=None, limit=LIMIT, *, method="GET", single_request=False):
    opener = build_opener(SameOriginRedirect(single_request=single_request))
    state = {"tracked": False, "phase": "pre-open", "wire_touched": False, "tunnel": False}
    _install_phase_tracking(opener, state)
    proxy_handlers = [h for h in opener.handlers if isinstance(h, ProxyHandler)]
    proxy_configured = any(bool(getattr(h, "proxies", None)) for h in proxy_handlers) or (
        not proxy_handlers and bool(getproxies())
    )
    request = Request(url, method=method,
                      headers={"User-Agent": AGENT, "Accept-Encoding": "identity", **(headers or {})})
    for attempt in range(1 if single_request else 2):
        delay = 1
        state.update(tracked=False, phase="pre-open", wire_touched=False, tunnel=False, setup_error=None)
        try:
            deadline = time.monotonic() + 12
            with opener.open(request, timeout=6) as response:
                state["phase"] = "body"
                chunks = bytearray()
                while True:
                    block = response.read1(65536)
                    if not block:
                        if single_request and (getattr(response, "length", 0) or 0) > 0:
                            raise SourceError("response ended before its declared length",
                                              transport={"delivery": "uncertain", "phase": "body",
                                                         "reason": "incomplete-body",
                                                         "proxy": proxy_configured or state["tunnel"] or request.has_proxy()})
                        return response.status, response.headers, bytes(chunks)
                    chunks.extend(block)
                    if len(chunks) > limit or time.monotonic() >= deadline:
                        raise SourceError("response exceeded size or time budget",
                                          transport={"delivery": "uncertain", "phase": "body",
                                                     "reason": "budget-exceeded",
                                                     "proxy": proxy_configured or state["tunnel"] or request.has_proxy()})
        except HTTPError as error:
            with error:
                status = error.code
                if status in {304, 404, 410}:
                    return status, error.headers, b""
                retry_after = error.headers.get("Retry-After")
            if single_request or status not in {429, 500, 502, 503, 504} or retry_after not in {None, "0", "1", "2"}:
                retry_at = header_retry_after(error.headers, strict=single_request)
                raise SourceError(f"HTTP {status}", "blocked" if status in {401, 403, 451} else "unavailable",
                                  retry_at, settle_safe=True,
                                  transport={"delivery": "completed", "phase": "headers", "reason": f"http-{status}",
                                             "proxy": proxy_configured or state["tunnel"] or request.has_proxy()}) from error
            failure = f"HTTP {status}"
            transport = {"delivery": "completed", "phase": "headers", "reason": f"http-{status}",
                         "proxy": proxy_configured or state["tunnel"] or request.has_proxy()}
            if retry_after is not None:
                delay = int(retry_after)
        except (URLError, OSError, HTTPException) as error:
            cause = getattr(error, "reason", error)
            cause_name = type(cause).__name__
            proxy_used = proxy_configured or state["tunnel"] or request.has_proxy()
            phase = state["phase"] if state["tracked"] else "unknown"
            if (single_request and state["tracked"] and not state["wire_touched"]
                    and phase == "connect" and not proxy_used and isinstance(cause, OSError)
                    and cause is state["setup_error"]):
                dns = isinstance(cause, socket.gaierror)
                raise SourceError(
                    "publisher DNS resolution failed" if dns else "publisher socket setup failed",
                    settle_safe=True,
                    transport={"delivery": "no-wire", "phase": "dns" if dns else "tcp",
                               "reason": cause_name, "proxy": False},
                ) from error
            transport = {"delivery": "uncertain", "phase": phase, "reason": cause_name, "proxy": proxy_used}
            if isinstance(getattr(cause, "errno", None), int):
                transport["errno"] = cause.errno
            failure = (f"{type(error).__name__} ({cause_name}, phase={phase})" if cause is not error
                       else f"{type(error).__name__} (phase={phase})")
        except ValueError as error:
            raise SourceError("malformed HTTP response or redirect", "invalid",
                              transport={"delivery": "uncertain",
                                         "phase": state["phase"] if state["tracked"] else "unknown",
                                         "reason": "ValueError",
                                         "proxy": proxy_configured or state["tunnel"] or request.has_proxy()}) from error
        if not single_request and attempt == 0:
            time.sleep(delay)
    raise SourceError(failure, transport=transport)


def retry_time(value, *, now=None, strict=False):
    if not value:
        return None
    now = now or datetime.now(UTC)
    try:
        until = now + timedelta(seconds=int(value)) if value.isascii() and value.isdecimal() else parsedate_to_datetime(value)
        return (until if until.tzinfo else until.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
    except OverflowError:
        return datetime.max.replace(tzinfo=UTC).isoformat()
    except (ValueError, TypeError):
        return datetime.max.replace(tzinfo=UTC).isoformat() if strict else None


def header_retry_after(headers, *, now=None, strict=False):
    values = headers.get_all("Retry-After", []) if hasattr(headers, "get_all") else (
        [headers["Retry-After"]] if "Retry-After" in headers else [])
    if strict and values and (len(values) != 1 or not values[0]):
        return datetime.max.replace(tzinfo=UTC).isoformat()
    return retry_time(values[0], now=now, strict=strict) if values else None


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


def collector_policy(source):
    settings = {key: value for key, value in source.items()
                if key not in {"minutes", "robotsMinutes", "recoveryFeed"}}
    if territorial.applies(source):
        settings["territorialRevision"] = territorial.REVISION
    if source.get("format") == "ruta5-section":
        settings["ruta5Adapter"] = 2
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:16]


def response_validators(headers):
    return {header: headers[key] for header, key in
            [("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified")]
            if key in headers and len(headers[key]) <= 512 and not re.search(r"[\r\n]", headers[key])}


def recovery_feed(source, previous, now, robots, request, observations, seen, *, required=False):
    url = source["recoveryFeed"]
    old = previous.get("recovery", {})
    if old.get("url") != url:
        old = {}
    last = old.get("lastAttempt")
    if last and now - datetime.fromisoformat(last) < timedelta(days=1):
        return old, None
    state = {**old, "url": url, "lastAttempt": now.isoformat()}
    origin, target = map(urlsplit, (source["feed"], url))
    if target.scheme != origin.scheme or target.netloc != origin.netloc or not robots_allows(robots, url):
        return {**state, "status": "blocked"}, None
    validators = old.get("validators", {}) if old.get("policy") == collector_policy(source) else {}
    try:
        status, headers, body = request(url, headers={"Accept": "application/rss+xml, application/atom+xml, text/xml",
                                                       **validators}, limit=128 * 1024)
        if status == 200:
            # Stage observations until the response is validated. The primary copy wins on overlap.
            extra = dict(observations)
            selection = {}
            parse_feed(body, source, now, selection, observations=extra, via=url, channel_only=True, seen=seen)
            observations.update(extra)
            validators = {} if selection.get("future") else response_validators(headers)
        elif status != 304 or not validators or not old.get("lastSuccess"):
            raise SourceError(f"recovery feed returned HTTP {status}")
    except PublisherDeferred:
        if required:
            raise
        return old or {"url": url, "status": "deferred"}, None
    except SourceError as error:
        return {**state, "status": error.status, "error": str(error)}, error.retry_after
    state.pop("error", None)
    return {**state, "status": "unchanged" if status == 304 else "ok", "lastSuccess": now.isoformat(),
            "policy": collector_policy(source), "validators": validators}, None


PUBLISHER_LANES = ("main", "recovery", "details")


def publisher_lane(source, previous, now, robots, observations):
    eligible = {"main"}
    recovery = source.get("recoveryFeed")
    if recovery and urlsplit(recovery).netloc == urlsplit(source["feed"]).netloc and urlsplit(recovery).scheme == "https":
        old = previous.get("recovery", {})
        last = old.get("lastAttempt") if old.get("url") == recovery else None
        if robots_allows(robots, recovery) and (not last or now - datetime.fromisoformat(last) >= timedelta(days=1)):
            eligible.add("recovery")
    retry = previous.get("detailRetryAfter")
    if not retry or now >= datetime.fromisoformat(retry):
        if (source.get("format") == "ruta5-section" and previous.get("sectionPending")) or (
                source.get("detailBudget") and any(
                    robots_allows(robots, canonical_url(entry["article"]["url"], source))
                    for entry in eligible_details(source, observations))):
            eligible.add("details")
    last = previous.get("publisherLane")
    start = PUBLISHER_LANES.index(last) + 1 if last in PUBLISHER_LANES else 0
    return next(lane for lane in (PUBLISHER_LANES[start:] + PUBLISHER_LANES[:start]) if lane in eligible)


def refresh_source(source, previous, now, request=fetch, *, seen=None, publisher_delay=None):
    origin, feed = urlsplit(source["url"]), urlsplit(source["feed"])
    if (origin.scheme != "https" or feed.scheme != "https" or not origin.hostname
            or feed.netloc != origin.hostname):
        raise SourceError("feed configuration must use its publisher's HTTPS origin", "blocked")
    checked = now.isoformat()
    policy = collector_policy(source)
    same_feed = previous.get("feed") == source["feed"]
    ruta5 = source.get("format") == "ruta5-section"
    contextual = territorial.applies(source)
    recheck = contextual and previous.get("policy") != policy
    needs_robots_rules = ruta5 or bool(source.get("detailBudget")) or bool(source.get("recoveryFeed"))
    robots = previous.get("robotsRules", "").encode() if same_feed else b""
    robots_checked = previous.get("robotsChecked") if same_feed else None
    robots_due = (not robots_checked or (needs_robots_rules and "robotsRules" not in previous)
                  or now - datetime.fromisoformat(robots_checked) >= timedelta(minutes=source.get("robotsMinutes", 0)))
    if robots_due:
        # RFC 9309 lets a crawler keep its last valid robots.txt while the file
        # cannot be read. Without one, the refusal is reported and retried later.
        cached_rules = same_feed and isinstance(previous.get("robotsRules"), str)
        refusal = None
        try:
            status, _, body = request(urljoin(source["url"], "/robots.txt"), limit=256_000)
        except SourceError as error:
            if not cached_rules or error.status == "blocked":
                raise SourceError(f"robots check: {error}", error.status, error.retry_after,
                                  settle_safe=error.settle_safe, transport=error.transport) from error
            refusal = str(error)
        else:
            if status == 200 and html_page(body):
                refusal = "HTML page"
                if not cached_rules:
                    raise SourceError("robots check: publisher returned an HTML page", "unavailable", settle_safe=True,
                                      transport={"delivery": "completed", "phase": "body",
                                                 "reason": "invalid-robots-html", "bytes": len(body)})
            elif status not in {200, 404, 410}:
                refusal = f"HTTP {status}"
                if not cached_rules:
                    raise SourceError(f"robots returned HTTP {status}", settle_safe=True,
                                      transport={"delivery": "completed", "phase": "headers", "reason": f"http-{status}"})
        if refusal is None:
            robots_checked = checked
            robots = body if status == 200 else b""
    if not robots_allows(robots, source["feed"]):
        raise SourceError("feed access disallowed by robots.txt", "blocked", progress={
            "feed": source["feed"], "robotsChecked": robots_checked,
            "robotsRules": robots.decode("utf-8-sig", errors="replace")})
    calendar = source.get("format") in {"events-html", "sicc-cards"}
    if ruta5:
        current_context = isinstance(previous.get("sectionPending"), list)
    else:
        current_context = (source.get("localScope") not in {"section", "mixed"} or calendar
                           or previous.get("feedContext") == FEED_CONTEXT_VERSION)
    validators = previous.get("validators", {}) if same_feed and previous.get("policy") == policy and current_context else {}
    headers = {"Accept": "text/html" if calendar or ruta5 else "application/rss+xml, application/atom+xml, application/xml, text/xml",
               **validators}
    observations = review_observations(source, previous, now, recheck) if contextual else {}
    restricted = publisher_delay is not None and publisher_delay(source) != 0
    lane = "main"
    if restricted and same_feed and not robots_due and previous.get("policy") == policy and current_context and previous.get("lastSuccess"):
        lane = publisher_lane(source, previous, now, robots, observations)
    auxiliary = lane != "main"
    if auxiliary:
        cached_response = True
    else:
        try:
            status, response, body = request(source["feed"], headers=headers)
        except PublisherDeferred as error:
            error.progress = {"feed": source["feed"], "robotsChecked": robots_checked,
                              "robotsRules": robots.decode("utf-8-sig", errors="replace"),
                              "validators": previous.get("validators", {}) if same_feed else {}}
            raise
        except SourceError as error:
            progress = dict(error.progress)
            if robots_due:
                progress.update({
                    "feed": source["feed"],
                    "robotsChecked": robots_checked,
                    "robotsRules": robots.decode("utf-8-sig", errors="replace"),
                    "validators": previous.get("validators", {}) if same_feed else {},
                })
            raise SourceError(f"feed request: {error}", error.status, error.retry_after,
                              progress=progress or None, settle_safe=error.settle_safe,
                              transport=error.transport) from error
        cached_response = (status == 304 and same_feed and current_context and previous.get("lastSuccess")
                           and (validators or (not ruta5 and recheck and previous.get("validators"))))
        if status != 200 and not cached_response:
            progress = {
                "feed": source["feed"],
                "robotsChecked": robots_checked,
                "robotsRules": robots.decode("utf-8-sig", errors="replace"),
                "validators": previous.get("validators", {}) if same_feed else {},
            } if robots_due else None
            raise SourceError(f"feed returned HTTP {status}", "blocked" if status == 410 else "unavailable",
                              progress=progress, settle_safe=True,
                              transport={"delivery": "completed", "phase": "headers", "reason": f"http-{status}"})
    if cached_response and not contextual and not ruta5:
        result = {**previous, "lastSuccess": checked, "status": "unchanged", "robotsChecked": robots_checked,
                  "robotsRules": robots.decode("utf-8-sig", errors="replace")}
        return result
    section_state = {"detailRetryAfter": previous.get("detailRetryAfter")} if restricted else {}
    if ruta5:
        # A context revision reopens the old listing, including its rejected URLs.
        try:
            section_state, partial = parse_ruta5(None if cached_response else body, source, now,
                                                {} if recheck or not same_feed else previous,
                                                request, robots, observations, seen=seen,
                                                detail_budget=(int(lane == "details") if restricted else RUTA5_DETAIL_BUDGET))
        except SourceError as error:
            if error.progress:
                error.progress.update(feed=source["feed"], policy=policy, robotsChecked=robots_checked,
                                      robotsRules=robots.decode("utf-8-sig", errors="replace"),
                                      validators=validators if cached_response else {})
            raise
        if not contextual:
            incoming = [record for entry in observations.values() if (record := selected_record(entry))]
    elif cached_response:
        incoming = []
        partial = False
    elif calendar:
        incoming = parse_events(body, source, now)
        partial = False
    else:
        selection = {}
        incoming = parse_feed(body, source, now, selection, observations if contextual else None, seen=seen)
        section_state = {"selection": selection, "feedContext": FEED_CONTEXT_VERSION}
        partial = False
    section_state["robotsRules"] = robots.decode("utf-8-sig", errors="replace")
    if contextual:
        retry_after = None
        if source.get("recoveryFeed") and not ruta5 and not calendar and (not restricted or lane == "recovery"):
            recovery, retry_after = recovery_feed(source, previous, now, robots, request, observations, seen,
                                                   required=auxiliary)
            section_state["recovery"] = recovery
            section_state["retryAfter"] = retry_after
            if auxiliary and recovery["status"] not in {"ok", "unchanged"}:
                partial = True
        newest = ordered(entry["article"] for entry in observations.values())[:OBSERVATION_LIMIT]
        observations = {item["url"]: observations[item["url"]] for item in newest}
        details, detail_retry = 0, previous.get("detailRetryAfter") if restricted else None
        if not ruta5 and (not restricted or lane == "details"):
            details, detail_retry = enrich_observations(
                source, observations, robots, request, now, retry_after or previous.get("detailRetryAfter"),
                restricted=restricted)
        incoming = [record for entry in observations.values() if (record := selected_record(entry))]
        section_state.update(observations=observations, detailRequests=details, contextRechecked=recheck,
                             detailRetryAfter=detail_retry)
    key = "events" if calendar else "articles"
    old_records = previous.get(key, [])
    records = {item["url"]: item for item in old_records}
    first_seen = dict(previous.get("firstSeen", {}))
    changed = False
    for url, entry in observations.items():
        if entry["decision"]["verdict"] != "include" and url in records and records[url]["via"] != url:
            del records[url]
            changed = True
    for item in reversed(incoming):
        older = records.get(item["url"])
        if not calendar and older and len(item["published"]) == 10 and len(older["published"]) > 10:
            if sort_time(older["published"]).astimezone(CASARES).date().isoformat() == item["published"]:
                item["published"] = older["published"]
        if (not calendar and not ruta5 and older and older["via"] != older["url"]
                and sort_time(older["published"]) < sort_time(item["published"])
                and (len(older["published"]) > 10 or local_day(older["published"]) != local_day(item["published"]))):
            item["published"] = older["published"]
        if not calendar and (not older or older["via"] == older["url"]):
            first_seen.setdefault(item["url"], checked)
        fields = {name: value for name, value in item.items() if name != "verified"}
        changed |= not older or fields != {name: value for name, value in older.items() if name != "verified"}
        records[item["url"]] = item
    if calendar:
        today = now.astimezone(CASARES).date()
        cutoff = (today - timedelta(days=90)).isoformat()
        retained = sorted((item for item in records.values() if item["until"] >= cutoff),
                          key=lambda item: abs((date.fromisoformat(item["day"]) - today).days))[:KEEP]
    else:
        retained = ordered(item for item in records.values()
                           if not contextual or current_article(item, source, now) or item["via"] == item["url"])[:KEEP]
    first_seen = {item["url"]: first_seen[item["url"]] for item in retained if item["url"] in first_seen}
    return {
        **previous, key: retained,
        **section_state, "firstSeen": first_seen, "policy": policy,
        "feed": source["feed"],
        "robotsChecked": robots_checked,
        "status": "partial" if partial else "ok" if changed else "unchanged",
        "lastSuccess": previous["lastSuccess"] if auxiliary else checked,
        "validators": validators if cached_response else {header: response[key] for header, key in
                       [("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified")]
                       if not partial and not section_state.get("sectionQueueOverflow")
                       and not section_state.get("selection", {}).get("future")
                       and key in response and len(response[key]) <= 512
                       and not re.search(r"[\r\n]", response[key])},
    }


def ordered(articles):
    return sorted(articles, key=lambda item: (sort_time(item["published"]), item["id"]), reverse=True)


def collect(sources, previous, now, request=fetch, *, scheduled=False, clock=None, wait=time.sleep, observe=None,
            publisher_delay=None):
    def worker(source):
        prior = previous[source["id"]]
        if not source.get("feed"):
            return prior
        attempted_at = clock() if clock else now
        same_feed = prior.get("feed", source["feed"]) == source["feed"]

        def deferred(reason, due, progress=None, requests=0):
            if observe:
                observe("source-deferred", source=source["id"], reason=reason, due=due,
                        at=attempted_at.isoformat(), requests=requests)
            return {**prior, **progress} if progress else prior

        # A policy edit cannot shorten a publisher's Retry-After or its request interval.
        if same_feed and prior.get("retryAfter") and attempted_at < datetime.fromisoformat(prior["retryAfter"]):
            return deferred("retry-after", prior["retryAfter"])
        policy = collector_policy(source)
        if scheduled and same_feed and prior.get("lastAttempt"):
            minimum = source.get("minutes", 30)
            failures = prior.get("failures", 0)
            minutes = max(minimum, min(1440, minimum * (2 ** min(failures, 3))))
            last_attempt = datetime.fromisoformat(prior["lastAttempt"])
            if last_feed := prior.get("lastFeedRequest"):
                last_attempt = max(last_attempt, datetime.fromisoformat(last_feed))
            due = last_attempt + timedelta(minutes=minutes)
            remaining = (due - attempted_at).total_seconds()
            if remaining > 0:
                # Spend at most one minute of the job budget absorbing clock jitter, without polling early.
                if failures or remaining > 60:
                    return deferred("backoff" if failures else "minimum-interval", due.isoformat())
                wait(remaining)
                attempted_at = clock() if clock else due
                if attempted_at < due:
                    return deferred("minimum-interval", due.isoformat())
        metrics = {"requests": 0, "bytes": 0, "http": {}}
        started = time.monotonic()
        seen = set() if observe else None
        last_feed = None
        lane = None

        def measured(url, **kwargs):
            nonlocal last_feed, lane
            is_feed = url == source["feed"]
            request_lane = "main" if is_feed else "recovery" if url == source.get("recoveryFeed") else "details"
            if is_feed:
                last_feed = (clock() if clock else attempted_at).isoformat()
            metrics["requests"] += 1
            try:
                response = request(url, **kwargs)
            except PublisherDeferred:
                metrics["requests"] -= 1
                if is_feed:
                    last_feed = None
                raise
            except SourceError as error:
                if urlsplit(url).path != "/robots.txt":
                    lane = request_lane
                status = re.match(r"HTTP (\d{3})\b", str(error))
                key = status[1] if status else error.status
                metrics["http"][key] = metrics["http"].get(key, 0) + 1
                raise
            if urlsplit(url).path != "/robots.txt":
                lane = request_lane
            key = str(response[0])
            metrics["http"][key] = metrics["http"].get(key, 0) + 1
            metrics["bytes"] += len(response[2])
            return response

        try:
            result = refresh_source(source, {k: v for k, v in prior.items() if k != "retryAfter"},
                                    attempted_at, measured, seen=seen, publisher_delay=publisher_delay)
            result["failures"] = prior.get("failures", 0) + 1 if result["status"] == "partial" else 0
            if result.get("retryAfter") is None:
                result.pop("retryAfter", None)
        except PublisherDeferred as error:
            return deferred(error.reason, error.due, error.progress if metrics["requests"] else None,
                            metrics["requests"])
        except SourceError as error:
            result = {**prior, **error.progress, "status": error.status, "failures": prior.get("failures", 0) + 1}
            if error.retry_after:
                result["retryAfter"] = error.retry_after
            metrics["error"] = str(error)
            if error.transport:
                metrics["transport"] = error.transport
            metrics["settleSafe"] = error.settle_safe
        result["lastAttempt"] = attempted_at.isoformat()
        if lane and publisher_delay is not None and publisher_delay(source) != 0:
            result["publisherLane"] = lane
            metrics["publisherLane"] = lane
        if last_feed is not None:
            result["lastFeedRequest"] = last_feed
            metrics["lastFeedRequest"] = last_feed
        result["lastPolicy"] = policy
        metrics["seconds"] = round(time.monotonic() - started, 3)
        new_items = [item for item in result["articles"] if item["via"] != item["url"]]
        result["latestPublication"] = new_items[0]["published"] if new_items else None
        metrics["latestPublication"] = result["latestPublication"]
        metrics["lastAttempt"] = result["lastAttempt"]
        metrics["outcome"] = {"unchanged": "no-news", "ok": "updated", "invalid": "unrecognized-extraction",
                              "unavailable": "request-failed", "blocked": "access-blocked",
                              "partial": "partial-extraction"}[result["status"]]
        if new_items:
            metrics["newestAgeMinutes"] = round((attempted_at - sort_time(new_items[0]["published"])).total_seconds() / 60, 1)
        first_seen = result.get("firstSeen", {})
        metrics["newAcquisitions"] = sum(at == result["lastAttempt"] for at in first_seen.values())
        metrics["firstSeenDelayMinutes"] = [
            round((attempted_at - sort_time(item["published"])).total_seconds() / 60, 1)
            for item in new_items if first_seen.get(item["url"]) == result["lastAttempt"]
            and len(item["published"]) > 10 and sort_time(item["published"]) <= attempted_at
        ]
        metrics["lastSuccess"] = result["lastSuccess"]
        metrics["failures"] = result["failures"]
        if "sectionPending" in result:
            metrics["pendingSectionDetails"] = len(result["sectionPending"])
            metrics["sectionListingAtLimit"] = result.get("sectionListingAtLimit", False)
            metrics["sectionQueueOverflow"] = result.get("sectionQueueOverflow", False)
        if "selection" in result and result["status"] in HEALTHY:
            metrics["lastFeedSelection"] = result["selection"]
        if "observations" in result:
            verdicts = {}
            for entry in result["observations"].values():
                verdict = entry["decision"]["verdict"]
                verdicts[verdict] = verdicts.get(verdict, 0) + 1
            metrics["territorialDecisions"] = verdicts
            metrics["detailRequests"] = (result.get("detailRequests", 0) + result.get("sectionDetailRequests", 0)
                                         if result["status"] in HEALTHY else 0)
            metrics["pendingTerritorialReview"] = verdicts.get("uncertain", 0)
        if observe:
            observed_at = (clock() if clock else attempted_at).isoformat()
            old = prior.get("observations", {})
            current = result.get("observations", {})
            decisions = [
                {"url": url, "published": entry["article"]["published"], "via": entry["article"]["via"],
                 "channel": "primary" if entry["article"]["via"] == source["feed"] else "recovery",
                 "verdict": entry["decision"]["verdict"], "reasons": entry["decision"]["reasons"]}
                for url, entry in current.items()
                if (entry["decision"], entry["article"]) != (old.get(url, {}).get("decision"),
                                                             old.get(url, {}).get("article"))
            ]
            discoveries = sorted(seen - old.keys() - current.keys())
            for chunk in range(0, len(decisions), 12):
                observe("source-records", source=source["id"], at=observed_at, decisions=decisions[chunk:chunk + 12])
            for chunk in range(0, len(discoveries), 12):
                observe("source-records", source=source["id"], at=observed_at,
                        discoveredWithoutDecision=discoveries[chunk:chunk + 12])
            metrics["newAcquisitionURLs"] = [url for url, at in first_seen.items() if at == result["lastAttempt"]]
            if result.get("recovery") != prior.get("recovery"):
                metrics["recovery"] = {k: v for k, v in result["recovery"].items() if k != "validators"}
            observe("source-poll", source=source["id"], at=observed_at, status=result["status"], **metrics)
        else:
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
                      "acceptance": source.get("acceptance", "PENDING"),
                      **({"publisherUrl": source["publisherUrl"]} if "publisherUrl" in source else {})}
                     for source in sources],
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
    parser.add_argument("--authorized", action="store_true", help="Apply the scheduled intervals for approved sources")
    args = parser.parse_args()
    sources = read_json(ROOT / "data" / "sources.json")
    seed = read_json(ROOT / "data" / "seed.json")
    agenda = ROOT / "data" / "agenda.json"
    demo_events = [event_record(record) for record in read_json(agenda)] if agenda.is_file() else []
    to_collect = authorized_sources(sources)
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
