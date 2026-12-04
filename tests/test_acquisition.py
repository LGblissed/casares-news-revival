"""Replay metadata from the independently reviewed December publications."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from unittest import TestCase
from urllib.parse import urlsplit

from edition import (SourceError, authorized_sources, local_day, parse_feed, public_edition,
                     read_json, refresh_source, seed_state)
from scripts.audit_acquisition import compare
from scripts.production import prepare, validate_snapshot


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)
COMMIT = "b" * 40
SOURCES = read_json(ROOT / "data/sources.json")
SAMPLE = read_json(ROOT / "tests/fixtures/acquisition-sample.json")


def feed(rows, extra=""):
    items = []
    for row in rows:
        tags = "".join(f"<category>{escape(tag)}</category>" for tag in row["tags"])
        items.append(
            f'<item><title>{escape(row["title"])}</title><link>{escape(row["url"])}</link>'
            f'<pubDate>{row["published"]}</pubDate>{tags}<description>{escape(row["sampleContext"])}</description></item>'
        )
    return ("<rss><channel>" + "".join(items) + extra + "</channel></rss>").encode()


class AcquisitionTests(TestCase):
    def test_ruta5_scoped_discovery_and_article_selection_from_empty_state(self):
        ruta = next(source for source in SOURCES if source["id"] == "ruta5")
        fixtures = ROOT / "tests/fixtures"
        local = "https://noticiasruta5.com/nota/8173/inscripciones-para-las-carreras-del-instituto-superior-de-formacion-docente/"
        regional = "https://noticiasruta5.com/nota/8137/la-escuela-municipal-de-musica-abrio-la-inscripcion-para-los-talleres-de-verano/"
        for filename, expected_calls in (("ruta5-list.html", [local]), ("ruta5-changed.html", [local, regional])):
            with self.subTest(listing=filename):
                calls = []
                def request(url, **kwargs):
                    if url.endswith("robots.txt"):
                        return 200, {}, b"User-agent: *\nDisallow: /beta/\n"
                    if url == ruta["feed"]:
                        return 200, {"ETag": '"listing"'}, (fixtures / filename).read_bytes()
                    calls.append(url)
                    return 200, {}, (fixtures / {local: "ruta5-8173.html", regional: "ruta5-nonlocal.html"}[url]).read_bytes()

                result = refresh_source(ruta, {"articles": []}, NOW, request)
                self.assertEqual(calls, expected_calls)
                self.assertEqual([item["url"] for item in result["articles"]], [local])
                self.assertEqual(result["articles"][0]["published"], "2026-12-04T14:44:00Z")
                self.assertEqual(result["articles"][0]["category"], "Educación")
                if filename == "ruta5-changed.html":
                    rejected = result["observations"][regional]
                    self.assertEqual(rejected["decision"]["verdict"], "exclude")
                    self.assertEqual(rejected["article"]["published"], "2026-12-01")

    def test_ruta5_explicit_empty_listing_is_distinct_from_broken_markup(self):
        ruta = next(source for source in SOURCES if source["id"] == "ruta5")
        def request_for(body):
            return lambda url, **kwargs: (404, {}, b"") if url.endswith("/robots.txt") else (200, {}, body)
        empty = (ROOT / "tests/fixtures/ruta5-empty.html").read_bytes()
        result = refresh_source(ruta, {"articles": []}, NOW, request_for(empty))
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(result["sectionDetailRequests"], 0)
        with self.assertRaisesRegex(SourceError, "no recognizable article cards"):
            refresh_source(ruta, {"articles": []}, NOW, request_for(b"<title>Access denied</title>"))

    def test_sample_replays_through_full_production_cycle(self):
        seed = read_json(ROOT / "data/seed.json")
        agenda = read_json(ROOT / "data/agenda.json")
        baseline = public_edition(SOURCES, seed_state(SOURCES, seed), seed["date"], None)
        rows = {source["id"]: [row for row in SAMPLE["records"] if row["source"] == source["id"]] for source in SOURCES}
        responses = {source["feed"]: feed(rows[source["id"]]) for source in authorized_sources(SOURCES)
                     if source["id"] != "ruta5"}
        ruta = next(source for source in SOURCES if source["id"] == "ruta5")
        responses[ruta["feed"]] = "".join(
            f'<a href="{row["url"]}"><span>Carlos Casares Ayer</span><h2>{escape(row["title"])}</h2></a>'
            for row in rows["ruta5"]
        ).encode()
        for row in rows["ruta5"]:
            context = row["sampleContext"]
            if "Diplomatura" in row["title"]:
                context = "El acto se realizó en el Centro Universitario de Carlos Casares."
            if "cierre de los Talleres" in row["title"]:
                context = "El cierre cultural se realizó en Carlos Casares."
            if "Stadnik" in row["title"]:
                context = "Daniel Stadnik y el intendente de Nueve de Julio asistieron al encuentro."
            responses[row["url"]] = (
                f'<meta property="article:published_time" content="{row["published"]}">'
                f'<meta property="og:description" content="{escape(context)}">'
                f'<h1>{escape(row["title"])}</h1><p>Unpublished body fixture.</p>'
            ).encode()
        calls = Counter()

        def request(url, **kwargs):
            calls[url] += 1
            if url.endswith("/robots.txt"):
                return 404, {}, b""
            if kwargs["headers"].get("If-None-Match"):
                return 304, {}, b""
            return 200, {"ETag": '"1"'}, responses.get(url, b"<html><head></head></html>")

        state, edition, incidents, _ = prepare(SOURCES, seed, agenda, {}, baseline, NOW, COMMIT, live=True, request=request)
        validate_snapshot(edition)
        self.assertTrue(edition["deployment"]["hasLive"])
        self.assertFalse(incidents)
        metrics = compare(SOURCES, SAMPLE, edition["articles"], state["collectors"])
        for key, result in metrics.items():
            with self.subTest(source=key):
                self.assertEqual(result["acquired"], result["sampleLocal"])
                self.assertEqual(result["exactTitle"], result["sampleLocal"])
                self.assertEqual(result["exactLocalDate"], result["sampleLocal"])
                self.assertEqual(result["exactCanonicalUrl"], result["sampleLocal"])
                self.assertEqual(result["incorrectInclusions"], 0)
                self.assertEqual(result["duplicates"], 0)
        self.assertEqual(metrics["ruta5"]["exactKnownTime"], 1)
        self.assertEqual(metrics["ruta5"]["observationDelayMinutes"]["count"], 1)
        self.assertEqual(sum("ACCUDI realizará" in row["title"] for row in edition["articles"]), 2)
        self.assertTrue(all("description" not in row for row in edition["articles"]))
        calls.clear()
        _, deployment, _, _ = prepare(SOURCES, seed, agenda, state, edition, NOW + timedelta(minutes=30),
                                      COMMIT, live=True, request=request)
        self.assertIsNone(deployment)
        self.assertEqual(calls[ruta["feed"]], 1)
        self.assertEqual(calls[rows["ruta5"][0]["url"]], 0)

    def test_ruta5_partial_metadata_timeout_and_recovery(self):
        ruta = next(source for source in SOURCES if source["id"] == "ruta5")
        first = "https://noticiasruta5.com/nota/8162/taller/"
        second = "https://noticiasruta5.com/nota/8147/diplomatura/"
        listing = (
            f'<a href="{first}"><span>Carlos Casares Ayer</span><h2>ACCUDI</h2></a>'
            f'<a href="{second}">Carlos Casares 02/12 Diplomatura</a>'
            '<a href="https://outside.invalid/nota/1/unrelated/">Carlos Casares fuera</a>'
            '<a href="/nota/9/privado/">Carlos Casares protegido</a>'
            '<a href="/nota/8147/slug-alternativo/">Carlos Casares otra URL</a>'
        ).encode()
        fail = True
        calls = []

        def request(url, **kwargs):
            calls.append(url)
            if url.endswith("robots.txt"):
                return 200, {}, b"User-agent: *\nDisallow: /nota/9/"
            if url == ruta["feed"]:
                self.assertNotIn("If-None-Match", kwargs["headers"])
                return 200, {"ETag": '"x"'}, listing
            if url == first:
                return 200, {}, b"<h4>Carlos Casares | 3 dic 2026</h4><h1>Taller de ACCUDI</h1><h2>13:24 | Actividad</h2>"
            if url == second and not fail:
                return 200, {}, b'<h1>Diplomatura en Carlos Casares</h1><h4>Carlos Casares | 2 dic 2026</h4>'
            if url == second:
                raise SourceError("fixture timeout")
            self.fail(f"Unexpected destination {urlsplit(url).path}")

        state = refresh_source(ruta, {"articles": []}, NOW, request)
        self.assertEqual(state["status"], "partial")
        self.assertEqual(state["articles"][0]["published"], "2026-12-03T16:24:00Z")
        self.assertEqual(state["validators"], {})
        calls.clear()
        fail = False
        state = refresh_source(ruta, state, NOW + timedelta(minutes=30), request)
        self.assertEqual(calls, [ruta["feed"], second])
        self.assertEqual(len(state["articles"]), 2)
        self.assertEqual(local_day(state["articles"][1]["published"]), "2026-12-02")

    def test_nonlocal_and_generic_controls(self):
        source = next(source for source in SOURCES if source["id"] == "municipalidad")
        controls = [{"title": "Comunicado municipal", "url": source["url"] + "comunicado/",
                     "published": "2026-12-03", "tags": [], "sampleContext": ""}]
        self.assertEqual(parse_feed(feed(controls), source, NOW), [])
