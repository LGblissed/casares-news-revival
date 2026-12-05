from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import unittest
from uuid import uuid4

from edition import (
    SourceError, article, collect, event_record, fetch, normalize_date, parse_events, parse_feed, public_edition,
    read_json, refresh_source, robots_allows, seed_state, sort_time, write_json,
)

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = {
    "id": "example", "name": "Pruebas", "url": "https://example.test/",
    "feed": "https://example.test/feed/", "trailingSlash": True,
}
OTHER = {
    "id": "other", "name": "Otra fuente", "url": "https://other.test/",
    "feed": "https://other.test/feed/", "trailingSlash": True,
}
NOW = datetime(2026, 12, 3, 4, tzinfo=timezone.utc)
RSS = (FIXTURES / "feed.xml").read_bytes()


class EditionTests(unittest.TestCase):
    def test_rss_and_atom_normalize_provenance(self):
        received = parse_feed(RSS, SOURCE, NOW)
        self.assertEqual(len(received), 2)
        self.assertEqual(received[0]["id"], received[1]["id"])
        self.assertEqual(received[0]["title"], "Árboles & cultura")
        self.assertEqual(received[0]["published"], "2026-12-03T02:45:00Z")
        self.assertEqual(received[0]["via"], SOURCE["feed"])
        self.assertNotIn("description", received[0])
        entry, = parse_feed((FIXTURES / "atom.xml").read_bytes(), SOURCE, NOW)
        self.assertEqual(entry["url"], "https://example.test/biblioteca/")
        self.assertEqual(entry["published"], "2026-12-02")
        self.assertEqual(entry["category"], "Educación")

    def test_dates_and_local_midnight(self):
        self.assertEqual(normalize_date("2026-12-02T23:45:00"), "2026-12-03T02:45:00Z")
        self.assertEqual(normalize_date("Wed, 02 Dec 2026 10:00:00 -0000"), "2026-12-02T10:00:00Z")
        self.assertLess(sort_time("2026-12-03T02:59:00Z"), sort_time("2026-12-03"))
        for invalid in ("yesterday", "2026-02-29", "2009-01-01T08:30:00", "2026-12-03T10:30:00-00:91"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_date(invalid)

    def test_stable_identity_and_url_validation(self):
        before = article(SOURCE, "Inicial", "/club?a=7&fbclid=1", "2026-12-02", [])
        after = article(SOURCE, "Corregido", "/club/?a=7&utm_medium=rss", "2026-12-03", [])
        self.assertEqual(before["id"], after["id"])
        self.assertEqual(before["id"], article(SOURCE, "Otra revisión", "/%63lub?a=7", "2026-12-03", [])["id"])
        self.assertNotEqual(before["id"], article(SOURCE, "Inicial", "/club/?a=9", "2026-12-02", [])["id"])
        for invalid in ("javascript:alert(1)", "https://other.test/", "//example.test@other.test/club",
                        "https://example.test:9999/club", "/"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                article(SOURCE, "Título", invalid, "2026-12-02", [])

    def test_invalid_and_unusable_xml(self):
        for invalid in (b"<html />", b"<broken", b"<rss><channel/></rss>",
                        '<!DOCTYPE rss [<!ENTITY junk "x">]><rss/>'.encode("utf-16")):
            with self.subTest(body=invalid), self.assertRaises(SourceError):
                parse_feed(invalid, SOURCE, NOW)

    def test_empty_feed_requires_recognizable_channel_metadata(self):
        sources = (
            b"<rss><channel><title>Medio</title><link>https://example.test/</link>"
            b"<description>Noticias locales</description></channel></rss>",
            b'<feed xmlns="http://www.w3.org/2005/Atom"><title>Medio</title><id>urn:medium</id>'
            b"<updated>2026-12-03T07:00:00Z</updated></feed>",
        )
        for feed in sources:
            with self.subTest(feed=feed):
                selection = {}
                self.assertEqual(parse_feed(feed, SOURCE, NOW, selection), [])
                self.assertEqual(selection["seen"], 0)

    def test_calendar_revision_and_cancellation_keep_the_same_identity(self):
        calendar = {**SOURCE, "format": "events-html", "category": "Cultura"}
        def markup(start, status, url="/festival/"):
            return (f'<script type="application/ld+json">{{"@graph":[{{"@type":"MusicEvent",'
                    f'"name":"Música local","url":"{url}","startDate":"{start}",'
                    f'"eventStatus":"https://schema.org/{status}","location":{{"name":"Auditorio"}}}}]}}</script>').encode()

        first, = parse_events(markup("2026-12-03T22:15:00-03:00", "EventScheduled"), calendar, NOW)
        revised, = parse_events(markup("2026-12-05", "EventRescheduled"), calendar, NOW)
        cancelled, = parse_events(markup("2026-12-05", "EventCancelled"), calendar, NOW)
        self.assertEqual(first["id"], revised["id"])
        self.assertEqual(revised["id"], cancelled["id"])
        self.assertEqual(first["start"], "2026-12-04T01:15:00Z")
        self.assertEqual(first["day"], "2026-12-03")
        self.assertEqual(revised["status"], "rescheduled")
        self.assertEqual(cancelled["status"], "cancelled")
        with self.assertRaises(SourceError):
            parse_events(markup("2026-12-05", "EventScheduled", "https://foreign.test/event/"), calendar, NOW)
        with self.assertRaises(ValueError):
            event_record({**first, "start": "2026-11-31"})

    def test_explicit_geographic_filter(self):
        regional = {**SOURCE, "localKeywords": ["Carlos Casares", "Moctezuma"]}
        body = RSS.replace(b"cultura</b>", b"cultura en Moctezuma, partido de Carlos Casares</b>")
        matches = parse_feed(body, regional, NOW)
        self.assertEqual(len(matches), 1)
        self.assertIn("Moctezuma", matches[0]["title"])

    def test_scheduled_refresh_backs_off_and_recovers(self):
        source = {**SOURCE, "minutes": 30}
        prior = {"example": {"articles": [], "lastSuccess": None, "status": "unavailable",
                             "lastAttempt": NOW.isoformat(), "failures": 2}}
        requests = []

        def request(url, **kwargs):
            requests.append(url)
            return (404, {}, b"") if url.endswith("/robots.txt") else (200, {}, RSS)

        early = collect([source], prior, NOW + timedelta(minutes=119), request, scheduled=True)
        self.assertEqual(early, prior)
        self.assertEqual(requests, [])
        recovered = collect([source], prior, NOW + timedelta(hours=2), request, scheduled=True)
        self.assertEqual(len(requests), 2)
        self.assertEqual(recovered["example"]["status"], "ok")
        self.assertEqual(recovered["example"]["failures"], 0)

    def test_robots_specific_groups_and_wildcards(self):
        self.assertFalse(robots_allows(b"User-agent: *\nDisallow: /*feed/$", SOURCE["feed"]))
        self.assertFalse(robots_allows(b"User-agent: CasaresNews\nDisallow: /%66eed/", SOURCE["feed"]))
        self.assertTrue(robots_allows(b"User-agent: *\nDisallow: /\nAllow: /feed/", SOURCE["feed"]))
        self.assertTrue(robots_allows(b"User-agent: *\nDisallow: /\nUser-agent: CasaresNews\nAllow: /",
                                      SOURCE["feed"]))

    def test_partial_and_total_failure_preserve_valid_entries(self):
        seed = {"articles": [{"source": "other", "title": "Local", "url": "/local/",
                              "published": "2026-12-02", "category": "Cultura"}]}
        previous = seed_state([SOURCE, OTHER], seed)
        def request(url, **kwargs):
            if url.startswith(OTHER["url"]):
                raise SourceError("fixture outage")
            if url.endswith("/robots.txt"):
                return 200, {}, b"User-agent: *\nDisallow: /private/"
            return 200, {"ETag": '"abc"'}, RSS
        updated = collect([SOURCE, OTHER], previous, NOW, request)
        self.assertEqual(updated["example"]["status"], "ok")
        self.assertEqual(len(updated["example"]["articles"]), 1)
        self.assertEqual(updated["other"]["status"], "unavailable")
        self.assertEqual(updated["other"]["articles"], previous["other"]["articles"])
        def unavailable(url, **kwargs):
            raise SourceError("fixture outage")
        failed = collect([SOURCE, OTHER], updated, NOW, unavailable)
        public = public_edition([SOURCE, OTHER], failed, "2026-12-03", NOW.isoformat())
        self.assertEqual(len(public["articles"]), 2)
        self.assertNotIn("validators", public["sources"][0])
        directory = Path(__file__).resolve().parents[1] / ".cache" / f"test-{uuid4().hex}"
        directory.mkdir(parents=True)
        out = directory / "news.json"
        try:
            write_json(out, public)
            self.assertEqual(read_json(out), public)
        finally:
            out.unlink(missing_ok=True)
            directory.rmdir()

    def test_conditional_update_and_robots_denial(self):
        previous = {"articles": []}
        def first(url, **kwargs):
            return (404, {}, b"") if url.endswith("robots.txt") else (200, {"ETag": '"abc"'}, RSS)
        valid = refresh_source(SOURCE, previous, NOW, first)
        def conditional(url, **kwargs):
            if url.endswith("robots.txt"):
                return 404, {}, b""
            self.assertEqual(kwargs["headers"]["If-None-Match"], '"abc"')
            return 304, {}, b""
        refreshed = refresh_source(SOURCE, valid, NOW.replace(hour=5), conditional)
        self.assertEqual(refreshed["articles"], valid["articles"])
        self.assertNotEqual(refreshed["lastSuccess"], valid["lastSuccess"])
        def deny(url, **kwargs):
            self.assertTrue(url.endswith("robots.txt"))
            return 200, {}, b"User-agent: *\nDisallow: /feed/"
        with self.assertRaisesRegex(SourceError, "disallowed"):
            refresh_source(SOURCE, valid, NOW, deny)

    def test_real_local_http_retry_and_size_limit(self):
        class Handler(BaseHTTPRequestHandler):
            requests = 0

            def log_message(self, *_args):
                pass

            def do_GET(self):
                Handler.requests += 1
                if Handler.requests == 1:
                    self.send_response(503)
                    self.send_header("Retry-After", "0")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.send_header("ETag", '"fixture"')
                    self.end_headers()
                    self.wfile.write(RSS)
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/feed/"
                status, headers, body = fetch(url)
                self.assertEqual((status, headers["ETag"], body), (200, '"fixture"', RSS))
                self.assertEqual(Handler.requests, 2)
                with self.assertRaisesRegex(SourceError, "size"):
                    fetch(url, limit=10)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
