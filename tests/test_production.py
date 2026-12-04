"""Exercise the autonomous flow with controlled publisher responses."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from edition import SourceError, collect, parse_events, public_edition, read_json, seed_state
from scripts.production import prepare, public_hash, validate_snapshot


DATA = Path(__file__).resolve().parents[1] / "data"
NOW = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)
COMMIT = "a" * 40
RSS = b"""<rss><channel><item><title>Registro de oposicion: obra en calle Salta</title>
<link>https://casares.gob.ar/aviso-prueba/</link><pubDate>Fri, 4 Dec 2026 10:00:00 -0300</pubDate>
<category>municipio</category><description>Fixture; this content must never be retained.</description>
</item></channel></rss>"""


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.sources, self.seed, self.agenda = [read_json(DATA / name) for name in
                                               ("sources.json", "seed.json", "agenda.json")]
        self.sources = [source if source["id"] == "municipalidad" else {**source, "acceptance": "LINK_ONLY"}
                        for source in self.sources]
        self.baseline = public_edition(self.sources, seed_state(self.sources, self.seed), self.seed["date"], None)
        self.calls = []

    def request(self, news_ok=True):
        def get(url, **kwargs):
            self.calls.append(url)
            if url.endswith("robots.txt"):
                return 404, {}, b""
            if not news_ok:
                raise SourceError("fixture publisher outage")
            if kwargs.get("headers", {}).get("If-None-Match") == '"fixture"':
                return 304, {}, b""
            return 200, {"ETag": '"fixture"'}, RSS
        return get

    def cycle(self, now, saved, current, *, live=True, news_ok=True):
        return prepare(self.sources, self.seed, self.agenda, saved, current, now, COMMIT, live=live,
                       request=self.request(news_ok))

    def test_new_records_publish_once_and_scheduled_checks_do_not_redeploy(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        self.assertTrue(edition["deployment"]["hasLive"])
        feed = next(source["feed"] for source in self.sources if source["id"] == "municipalidad")
        self.assertEqual(self.calls, ["https://casares.gob.ar/robots.txt", feed])
        history = sum(item["source"] == "municipalidad" for item in self.baseline["articles"])
        self.assertEqual(len(edition["articles"]), len(self.baseline["articles"]) - history + 1)
        self.assertEqual(len(edition["events"]), 4)
        self.assertNotIn("status", edition["sources"][0])
        self.assertEqual(edition["articles"][0]["title"], "Registro de oposicion: obra en calle Salta")
        self.assertNotIn("description", edition["articles"][0])
        validate_snapshot(edition)
        self.calls.clear()
        later = NOW + timedelta(minutes=30)
        updated, unchanged, _, _ = self.cycle(later, state, edition)
        self.assertIsNone(unchanged)
        self.assertEqual(self.calls, [])
        self.assertEqual(updated, state)
        due = NOW + timedelta(hours=3)
        updated, unchanged, _, _ = self.cycle(due, updated, edition)
        self.assertIsNone(unchanged)
        self.assertEqual(self.calls, [feed])
        self.assertEqual(updated["collectors"]["municipalidad"]["status"], "unchanged")
        self.assertEqual(updated["collectors"]["municipalidad"]["lastSuccess"], due.isoformat())
        self.assertEqual(updated["edition"]["deployment"]["digest"], public_hash(edition))

    def test_missing_checkpoint_recovers_published_records_and_outage_never_degrades(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        early, empty, _, _ = self.cycle(NOW, {}, None)
        self.assertIsNone(empty)
        self.assertIsNone(early["edition"])
        recovered, unchanged, _, _ = self.cycle(NOW, {}, edition, news_ok=False)
        self.assertIsNone(unchanged)
        self.assertEqual(public_hash(recovered["edition"]), public_hash(edition))
        first, deployment, alerts, _ = self.cycle(NOW, state, None, live=False)
        self.assertIsNone(deployment)
        self.assertFalse(alerts)
        second, deployment, alerts, _ = self.cycle(NOW, first, None, live=False)
        self.assertEqual(public_hash(deployment), public_hash(edition))
        self.assertEqual(alerts, {"portal"})
        _, _, alerts, _ = self.cycle(NOW, second, None, live=False)
        self.assertFalse(alerts)

    def test_robots_cache_preserves_conditional_requests(self):
        source = next(source for source in self.sources if source["id"] == "municipalidad")
        source = {**source, "minutes": 30}
        states = seed_state([source], self.seed)
        first = collect([source], states, NOW, self.request(), scheduled=True)
        self.calls.clear()
        later = NOW + timedelta(minutes=30)
        next_states = collect([source], first, later, self.request(), scheduled=True)
        self.assertEqual(self.calls, [source["feed"]])
        self.assertEqual(next_states[source["id"]]["status"], "unchanged")

    def test_cultural_cards_require_explicit_valid_date_and_same_origin(self):
        source = next(source for source in self.sources if source["id"] == "sociedad-israelita")
        links = b"""<a href="/actividad/12/">19/12/2026 <span>19:30hs</span> Calendario</a>
                    <a href="/actividad/13/">20/12 22:00hs</a>
                    <a href="/actividad/14/">30/02/2027 20:00hs</a>
                    <a href="https://other.invalid/actividad/15/">19/12/2026 19:30hs</a>"""
        parsed = parse_events(links, source, NOW)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["start"], "2026-12-19T22:30:00Z")
        self.assertEqual(parsed[0]["url"], "https://si-cc.org/actividad/12/")


if __name__ == "__main__":
    unittest.main()
