"""Check channel recovery, evidence boundaries and the offline observation report."""

from datetime import datetime, timedelta
import json
from pathlib import Path
import unittest

from edition import SourceError, acceptable_date, collect, read_json, refresh_source, seed_state
from scripts import observe_acquisition, production
from test_acquisition import NOW, ROOT, SOURCES, feed


FIXTURES = Path(__file__).parent / "fixtures"
PRIMARY = next(source for source in SOURCES if source["id"] == "casares-hoy")
MULTI = next(source for source in SOURCES if source["id"] == "casares-multimedios")


def row(source, slug, title, date="2026-12-04T13:00:00Z"):
    return {"url": source["url"] + slug + "/", "title": title, "published": date,
            "tags": [], "sampleContext": ""}


class ConsolidationTests(unittest.TestCase):
    def test_recovery_is_bounded_and_primary_wins_when_channels_overlap(self):
        here = row(PRIMARY, "cierre-en-el-club", "Cierre deportivo en Carlos Casares")
        extra = row(PRIMARY, "final-futbol", "Final de la Liga Casarense de Fútbol", "2026-11-24")
        duplicate = {**here, "title": "Carlos Casares: otra edición del mismo titular"}
        hits = []

        def request(url, **options):
            hits.append((url, options))
            if url.endswith("/robots.txt"):
                return 404, {}, b""
            if options["headers"].get("If-None-Match"):
                return 304, {}, b""
            if url == PRIMARY["feed"]:
                return 200, {"ETag": '"main"'}, feed([here])
            return 200, {"ETag": '"sports"'}, feed([duplicate, extra])

        first = refresh_source(PRIMARY, {"articles": []}, NOW, request)
        self.assertEqual(first["status"], "ok")
        self.assertEqual(len(first["articles"]), 2)
        self.assertEqual(first["articles"][0]["title"], here["title"])
        self.assertEqual(first["articles"][1]["via"], PRIMARY["recoveryFeed"])
        self.assertEqual(hits[-1][1]["limit"], 128 * 1024)
        self.assertEqual(first["recovery"]["status"], "ok")
        hits.clear()
        next_state = refresh_source(PRIMARY, first, NOW + timedelta(minutes=30), request)
        self.assertEqual([url for url, _ in hits], [PRIMARY["feed"]])
        self.assertEqual(next_state["status"], "unchanged")
        hits.clear()
        next_state = refresh_source(PRIMARY, next_state, NOW + timedelta(days=1), request)
        self.assertEqual(hits[-1][1]["headers"]["If-None-Match"], '"sports"')
        self.assertEqual(next_state["recovery"]["status"], "unchanged")
        saved = production.restore_collectors([PRIMARY], [PRIMARY], {"articles": []}, {},
                                              {"articles": first["articles"]})
        self.assertEqual(saved[PRIMARY["id"]]["articles"], first["articles"])

    def test_bad_or_blocked_secondary_preserves_primary_and_respects_retry_after(self):
        note = row(PRIMARY, "local", "Comunidad de Carlos Casares")
        for behavior in ("robots", "wrong-origin", "malformed", "retry"):
            with self.subTest(behavior=behavior):
                recovery = "https://wrong.invalid/feed/" if behavior == "wrong-origin" else PRIMARY["recoveryFeed"]
                source = {**PRIMARY, "recoveryFeed": recovery}
                hits = []
                retry = (NOW + timedelta(hours=48)).isoformat()

                def request(url, **options):
                    hits.append(url)
                    if url.endswith("/robots.txt"):
                        rules = b"User-agent: *\nDisallow: /category/deportes/" if behavior == "robots" else b""
                        return 200, {}, rules
                    if url == source["feed"]:
                        return 200, {}, feed([note])
                    if behavior == "retry":
                        raise SourceError("HTTP 429", "unavailable", retry)
                    self.assertEqual(behavior, "malformed")
                    return 200, {}, b"<!DOCTYPE rss><html/>"

                state = seed_state([source], {"articles": []})
                now = collect([source], state, NOW, request, scheduled=True)
                self.assertEqual([item["url"] for item in now[source["id"]]["articles"]], [note["url"]])
                self.assertEqual(now[source["id"]]["status"], "ok")
                if behavior in {"robots", "wrong-origin"}:
                    self.assertNotIn(recovery, hits)
                if behavior == "retry":
                    hits.clear()
                    self.assertEqual(collect([source], now, NOW + timedelta(days=1), request, scheduled=True), now)
                    self.assertEqual(hits, [])

    def test_scoped_feed_uses_opening_without_a_request_or_a_generic_school_alias(self):
        note = row(MULTI, "escuela-tecnica", "Acto oficial en la Escuela Técnica")
        outside = row(MULTI, "escuela-tecnica-junin", "Acto oficial en la Escuela Técnica en Junín")
        body = feed([note, outside]).replace(b"<rss>", b'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/">')
        body = body.replace(b"<description></description></item>", b"<description>Acto oficial</description>"
                            b"<content:encoded><![CDATA[<p>Participa Marcos Rosenzuaig en el distrito educativo.</p>]]>"
                            b"</content:encoded></item>", 1)
        calls = []

        def request(url, **options):
            calls.append((url, options))
            return (404, {}, b"") if url.endswith("/robots.txt") else (200, {"ETag": '"feed"'}, body)

        source = {**MULTI, "detailBudget": 0}
        initial = refresh_source(source, {"articles": []}, NOW, request)
        prior = {key: value for key, value in initial.items() if key != "feedContext"}
        result = refresh_source(source, prior, NOW + timedelta(hours=1), request)
        self.assertNotIn("If-None-Match", calls[-1][1]["headers"])
        self.assertEqual([item["url"] for item in result["articles"]], [note["url"]])
        self.assertEqual(result["observations"][outside["url"]]["decision"]["verdict"], "exclude")
        self.assertNotIn("distrito educativo", json.dumps(result))
        self.assertNotIn(note["url"], [url for url, _ in calls])

    def test_tomorrow_cannot_qualify_even_inside_timestamp_clock_slack(self):
        nearly_midnight = datetime.fromisoformat("2026-12-05T02:58:00Z")
        self.assertFalse(acceptable_date("2026-12-05", PRIMARY, nearly_midnight))
        self.assertFalse(acceptable_date("2026-12-05T03:00:00Z", PRIMARY, nearly_midnight))
        self.assertTrue(acceptable_date("2026-12-04", PRIMARY, nearly_midnight))

    def test_scheduler_uses_actual_primary_request_after_robots_delay(self):
        source = {key: value for key, value in PRIMARY.items() if key != "recoveryFeed"}
        now = NOW
        hits = []
        pauses = []

        def wait(seconds):
            nonlocal now
            pauses.append(seconds)
            now += timedelta(seconds=seconds)

        def request(url, **options):
            nonlocal now
            if url.endswith("/robots.txt"):
                now += timedelta(seconds=7)
                return 404, {}, b""
            hits.append(now)
            return 200, {}, feed([row(source, "local", "Información de Carlos Casares")])

        def cycle(previous):
            return collect([source], previous, now, request, scheduled=True, clock=lambda: now, wait=wait)

        initial = cycle(seed_state([source], {"articles": []}))
        now = NOW + timedelta(minutes=30)
        cycle(initial)
        self.assertEqual(pauses, [7.0])
        self.assertEqual(hits[1] - hits[0], timedelta(minutes=30))

    def test_fixture_windows_and_sample_join_remain_explicit(self):
        fixture = FIXTURES / "acquisition-observation-log.txt"
        rows, malformed = observe_acquisition.read_events([fixture, fixture])
        self.assertEqual(malformed, 0)
        self.assertEqual(len(rows), len(observe_acquisition.read_events([fixture])[0]))
        sample = read_json(FIXTURES / "acquisition-observation-example.json")
        summary = observe_acquisition.compare_sample(sample, rows, NOW + timedelta(hours=2))
        self.assertEqual(summary["published"], 1)
        self.assertEqual(summary["relevant"], 5)
        self.assertEqual(summary["windows"], {"reviewed": 4, "unverified": 1})
        self.assertEqual(summary["statuses"], {"published": 1, "uncertain": 1, "indeterminate": 1,
                                               "not-discovered": 1, "acquired-not-observed-public": 1})
        stats = observe_acquisition.aggregate(rows, list(observe_acquisition.editions(rows)))
        self.assertEqual(stats["sources"]["ruta5"]["originalToAcquisition"]["n"], 1)
        self.assertEqual(stats["sources"]["ruta5"]["originalToPublicObservation"]["n"], 1)


if __name__ == "__main__":
    unittest.main()
