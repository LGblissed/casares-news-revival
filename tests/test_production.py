"""Exercise the autonomous flow with controlled publisher and weather responses."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest

from edition import CASARES, SourceError, collect, parse_events, public_edition, read_json, seed_state
from scripts.production import prepare, public_hash, validate_snapshot
from scripts.weather import CURRENT, DAILY, URL, normalize, refresh_weather


DATA = Path(__file__).resolve().parents[1] / "data"
NOW = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)
COMMIT = "a" * 40
RSS = b"""<rss><channel><item><title>Registro de oposicion municipal original</title>
<link>https://casares.gob.ar/aviso-prueba/</link><pubDate>Fri, 4 Dec 2026 10:00:00 -0300</pubDate>
<category>municipio</category><description>Fixture; this content must never be retained.</description>
</item></channel></rss>"""


def forecast(now):
    local = now.astimezone(CASARES)
    return {
        "utc_offset_seconds": -10800,
        "current_units": {"temperature_2m": "°C"},
        "daily_units": {"temperature_2m_max": "°C", "temperature_2m_min": "°C",
                        "precipitation_probability_max": "%", "wind_speed_10m_max": "km/h",
                        "wind_gusts_10m_max": "km/h"},
        "current": {"time": local.strftime("%Y-%m-%dT%H:%M"), **dict(zip(CURRENT, (18, 0, 1)))},
        "daily": {"time": [(local.date() + timedelta(days=offset)).isoformat() for offset in range(5)],
                  **{key: [value] * 5 for key, value in zip(DAILY, (0, 25, 14, 10, 12, 22, 4))}},
    }


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.sources, self.seed, self.agenda = [read_json(DATA / name) for name in
                                               ("sources.json", "seed.json", "agenda.json")]
        self.baseline = public_edition(self.sources, seed_state(self.sources, self.seed), self.seed["date"], None)
        self.calls = []

    def request(self, now, weather_ok=True, news_ok=True):
        def get(url, **kwargs):
            self.calls.append(url)
            if url == URL:
                if not weather_ok:
                    raise SourceError("fixture weather outage")
                return 200, {}, json.dumps(forecast(now)).encode()
            if url.endswith("robots.txt"):
                return 404, {}, b""
            if not news_ok:
                raise SourceError("fixture publisher outage")
            if kwargs.get("headers", {}).get("If-None-Match") == '"fixture"':
                return 304, {}, b""
            return 200, {"ETag": '"fixture"'}, RSS
        return get

    def cycle(self, now, saved, current, *, live=True, weather_ok=True, news_ok=True):
        return prepare(self.sources, self.seed, self.agenda, saved, current, now, COMMIT, live=live,
                       request=self.request(now, weather_ok, news_ok))

    def test_new_records_publish_once_weather_and_internal_changes_do_not(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline, weather_ok=False)
        self.assertTrue(edition["deployment"]["hasLive"])
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(edition["articles"]), len(self.baseline["articles"]) + 1)
        self.assertEqual(len(edition["events"]), 4)
        self.assertNotIn("status", edition["sources"][0])
        self.assertEqual(edition["articles"][0]["title"], "Registro de oposición municipal")
        self.assertNotIn("description", edition["articles"][0])
        validate_snapshot(edition)
        self.calls.clear()
        later = NOW + timedelta(minutes=30)
        updated, unchanged, _, _ = self.cycle(later, state, edition)
        self.assertIsNone(unchanged)
        self.assertEqual(self.calls, [URL])
        self.assertEqual(len(updated["weather"]["data"]["days"]), 5)
        self.assertEqual(updated["edition"]["deployment"]["digest"], public_hash(edition))

    def test_missing_checkpoint_recovers_published_records_and_outage_never_degrades(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        early, empty, _, _ = self.cycle(NOW, {}, None)
        self.assertIsNone(empty)
        self.assertIsNone(early["edition"])
        recovered, unchanged, _, _ = self.cycle(NOW, {}, edition, weather_ok=False, news_ok=False)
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

    def test_separate_robots_cache_and_weather_snapshot_recovery(self):
        source = next(source for source in self.sources if source["id"] == "municipalidad")
        source = {**source, "minutes": 30}
        states = seed_state([source], self.seed)
        first = collect([source], states, NOW, self.request(NOW), scheduled=True)
        self.calls.clear()
        later = NOW + timedelta(minutes=30)
        next_states = collect([source], first, later, self.request(later), scheduled=True)
        self.assertEqual(self.calls, [source["feed"]])
        self.assertEqual(next_states[source["id"]]["status"], "unchanged")
        clear = refresh_weather({}, NOW, self.request(NOW))
        retained = refresh_weather(clear, later, self.request(later, weather_ok=False))
        self.assertEqual(retained["data"], clear["data"])
        self.assertEqual(retained["failures"], 1)
        malformed = forecast(NOW)
        malformed["daily"]["time"][2] = "2026-02-30"
        with self.assertRaises(ValueError):
            normalize(malformed, NOW)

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
