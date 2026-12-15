"""Replay verified links and publisher recovery without network access."""
from datetime import UTC, datetime, timedelta
import json
from unittest import TestCase
from unittest.mock import Mock
from urllib.parse import urlsplit

import edition
from scripts import production
from scripts.acquisition_pacing import LEGACY_ROBOTS, STOP, PublisherPacing
from scripts.monitor import monitor

NOW = datetime(2026, 12, 16, 5, tzinfo=UTC)
SOURCES = {s["id"]: s for s in edition.read_json(edition.ROOT / "data/sources.json")}
HOY = SOURCES["casares-hoy"]
TORO = SOURCES["portal-el-toro"]
ONLINE = SOURCES["casares-online"]


def feed(url, title, opening="", published="2026-12-14", description=""):
    return (f'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
            f'<link>{url}</link><title>{title}</title><pubDate>{published}</pubDate>'
            f'<description>{description}</description><content:encoded><![CDATA[{opening}]]></content:encoded>'
            '</item></channel></rss>').encode()


class DailyFreshness(TestCase):
    def test_original_day_and_local_participation_without_seed(self):
        for source, slug, title, day, opening in [
            (HOY, "hockey-huracan-dio-todo-en-mar-del-plata", "Hockey: Huracán dio todo en Mar del Plata",
             "2026-12-14", "El equipo de Carlos Casares participó en Mar del Plata."),
            (HOY, "basquet-deportivo-subcampeon-de-la-liga-de-trenque-lauquen",
             "Básquet: Deportivo subcampeón de la liga de Trenque Lauquen",
             "2026-12-14", "<p>Final en Trenque Lauquen.</p><p>Deportivo Casares llegó al podio.</p>"),
            (TORO, "2026/comunidad/tragedia-en-un-acceso-de-carlos-casares-un-motociclista-de-25-anos-murio-tras-perder-el-control-del-vehiculo",
             "Tragedia en un acceso de Carlos Casares", "2026-12-12", "")]:
            url = source["url"] + slug + "/"
            observations = {}
            story, = edition.parse_feed(feed(url, title, opening, day), source, NOW, observations=observations)
            self.assertEqual((story["url"], story["published"]), (url, day))
            self.assertNotIn("llegó al podio", json.dumps(observations, ensure_ascii=False))
            if source is HOY:
                self.assertEqual(story["category"], "Deportes")

    def test_future_entry_is_fetched_again_even_if_publisher_etag_never_changes(self):
        url = ONLINE["url"] + "actividad/"
        body = feed(url, "Actividad en Carlos Casares", published=(NOW + timedelta(minutes=2)).isoformat())
        wire = Mock(return_value=(200, {"ETag": "same"}, body))
        previous = dict(feed=ONLINE["feed"], robotsChecked=NOW.isoformat(), robotsRules="", articles=[])
        first = edition.refresh_source(ONLINE, previous, NOW, wire)
        self.assertFalse(first["articles"])
        second = edition.refresh_source(ONLINE, first, NOW + timedelta(minutes=30), wire)
        self.assertNotIn("If-None-Match", wire.call_args.kwargs["headers"])
        self.assertEqual(second["articles"][0]["url"], url)

    def test_mixed_feed_ignores_footer_and_reuses_completed_detail(self):
        url = ONLINE["url"] + "fixture/"
        body = feed(url, "Encuentro regional", "<p>Asistieron autoridades</p><footer>Carlos Casares</footer>")
        detail = b'<meta name="description" content="Fue una reunion regional">'
        wire = Mock(side_effect=[(200, {}, body), (200, {}, detail), (200, {}, body)])
        prior = dict(feed=ONLINE["feed"], robotsChecked=NOW.isoformat(), robotsRules="", articles=[])
        first = edition.refresh_source(ONLINE, prior, NOW, wire)
        second = edition.refresh_source(ONLINE, first, NOW + timedelta(minutes=30), wire)
        self.assertFalse(second["articles"])
        self.assertEqual(second["detailRequests"], 0)
        self.assertTrue(second["observations"][url]["detailsChecked"])

    def test_recovery_feed_can_use_existing_detail_budget(self):
        url = HOY["url"] + "fixture/"
        observations = {}
        edition.parse_feed(feed(url, "Final de hockey"), HOY, NOW, observations=observations, via=HOY["recoveryFeed"])
        body = b'<script type="application/ld+json">{"@type":"Article","headline":"Final de hockey","articleBody":"Jugo Deportivo Casares."}</script>'
        wire = Mock(return_value=(200, {}, body))
        edition.enrich_observations(HOY, observations, b"", wire, NOW, None, restricted=True)
        self.assertTrue(edition.selected_record(observations[url]))
        wire.assert_called_once()

    def test_recovery_only_through_robots_and_preserves_delay(self):
        for source in [HOY, TORO, SOURCES["municipalidad"]]:
            host = urlsplit(source["url"]).netloc
            at, reserved, delay = LEGACY_ROBOTS[host]
            ledger = {host: dict(at=at, reserved=reserved, until=STOP.isoformat(), delaySeconds=delay)}
            previous = {source["id"]: dict(feed=source["feed"])}
            robot = source["url"] + "robots.txt"
            wire = Mock(return_value=(200, {}, b"User-agent: *"))
            gate = PublisherPacing([source], previous, ledger, Mock(), clock=lambda: NOW, request=wire)
            with self.assertRaises(edition.PublisherDeferred):
                gate.send(source["feed"])
            gate.send(robot)
            self.assertFalse(gate.finish()[host]["reserved"])
            if source is not TORO:
                with self.assertRaises(edition.PublisherDeferred):
                    gate.send(source["feed"])
            wire.assert_called_once()
            previous[source["id"]]["retryAfter"] = (NOW + timedelta(days=7)).isoformat()
            gate = PublisherPacing([source], previous, ledger, Mock(), clock=lambda: NOW, request=wire)
            with self.assertRaises(edition.PublisherDeferred):
                gate.send(robot)
            wire.assert_called_once()

    def test_invalid_html_rechecks_only_policy_and_never_shortens_retry(self):
        host = "portaleltoro.com"
        prior = {TORO["id"]: dict(feed=TORO["feed"])}
        url = TORO["url"] + "robots.txt"
        for headers in [{}, {"Retry-After": "604800"}, {"Retry-After": "invalid"}]:
            wire = Mock(return_value=(200, headers, b"<html>"))
            first = PublisherPacing([TORO], prior, {}, Mock(), clock=lambda: NOW, request=wire)
            first.send(url)
            later = PublisherPacing([TORO], prior, first.finish(), Mock(),
                                    clock=lambda: NOW + timedelta(days=2), request=wire)
            with self.assertRaises(edition.PublisherDeferred):
                later.send(TORO["feed"])
            if headers:
                with self.assertRaises(edition.PublisherDeferred):
                    later.send(url)
                if headers["Retry-After"].isdigit():
                    after = PublisherPacing([TORO], prior, first.finish(), Mock(),
                                            clock=lambda: NOW + timedelta(days=8), request=wire)
                    after.send(url)
            else:
                later.send(url)

    def test_new_deployment_does_not_refresh_the_news_clock(self):
        story = dict(url="a", via="feed", source="online", published=(NOW - timedelta(hours=26)).isoformat())
        items = [story, dict(story, via="a", published=NOW.isoformat()), dict(story, published="2026-12-16")]
        state = dict(edition=dict(articles=items, deployment=dict(digest="x")), confirmedRelease=dict(digest="x"))
        projection = production._health_projection(state)
        result = monitor.observe(int(NOW.timestamp()*1000), "https://fixture.workers.dev",
                                 fetch=lambda url, limit: json.dumps(projection).encode())
        self.assertEqual(result["LatestStoryAgeMinutes"], 26 * 60)
