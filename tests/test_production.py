"""Exercise the autonomous flow with controlled publisher responses."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from edition import SourceError, collect, parse_events, public_edition, read_json, retry_time, seed_state, write_json
from scripts import production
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
        # Replay December 4 with only the curated links available that day.
        self.seed["articles"] = [row for row in self.seed["articles"] if row["published"] <= NOW.date().isoformat()]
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

    def cycle(self, now, saved, current, *, live=True, news_ok=True, release_probe=None):
        return prepare(self.sources, self.seed, self.agenda, saved, current, now, COMMIT, live=live,
                       request=self.request(news_ok), release_probe=release_probe)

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
        self.assertEqual(state["edition"], self.baseline)
        self.calls.clear()
        later = NOW + timedelta(minutes=30)
        updated, unchanged, _, lines = self.cycle(later, state, edition)
        self.assertIsNone(unchanged)
        self.assertEqual(self.calls, [])
        self.assertEqual(updated["collectors"], state["collectors"])
        self.assertEqual(updated["lastVerifiedPublication"]["digest"], public_hash(edition))
        outcome = next(json.loads(line.removeprefix("Casares outcome: ")) for line in lines
                       if line.startswith("Casares outcome: "))
        self.assertEqual(outcome["collectionOutcome"], "deferred")
        self.assertEqual(outcome["polledSources"], {})
        due = NOW + timedelta(hours=3)
        updated, unchanged, _, _ = self.cycle(due, updated, edition)
        self.assertIsNone(unchanged)
        self.assertEqual(self.calls, [feed])
        self.assertEqual(updated["collectors"]["municipalidad"]["status"], "unchanged")
        self.assertEqual(updated["collectors"]["municipalidad"]["lastSuccess"], due.isoformat())
        self.assertEqual(updated["edition"]["deployment"]["digest"], public_hash(edition))

    def test_missing_checkpoint_recovers_published_records_and_outage_never_degrades(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        state, _, _, _ = self.cycle(NOW, state, edition, live=False)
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

    def test_pending_publication_repairs_mismatch_but_never_republishes_for_a_probe_outage(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        digest = edition["deployment"]["digest"]
        last_verified = {"commit": "e" * 40, "digest": "e" * 64}
        pending = {"commit": COMMIT, "digest": digest, "manifestSha256": "c" * 64, "checkpoint": "f" * 40,
                   "run": "40", "attempt": "1"}
        state.update(lastVerifiedPublication=last_verified, pendingRelease=pending)
        for error, expected_probe, expected_publication in (
            (ValueError("old index.html with new news.json"), "mismatch", "required"),
            (SourceError("manifest probe timed out"), "unavailable", "unverified"),
        ):
            with self.subTest(probe=expected_probe):
                observe = Mock()
                retained = state
                with patch.object(production, "verify_public_bundle", side_effect=error):
                    for hours in (3, 6):
                        due = NOW + timedelta(hours=hours)
                        reconciled, current, probe = production.reconcile_release(retained, edition, observe)
                        retained, candidate, _, lines = self.cycle(due, reconciled, current, release_probe=probe)
                        outcome = next(json.loads(line.removeprefix("Casares outcome: ")) for line in lines
                                       if line.startswith("Casares outcome: "))
                        self.assertEqual(observe.call_args.args, ("release-probe-failed",))
                        self.assertEqual(observe.call_args.kwargs["outcome"], expected_probe)
                        self.assertEqual(outcome["publication"], expected_publication)
                        self.assertEqual(outcome["artifactVerification"], expected_probe)
                        self.assertEqual(retained["edition"], state["edition"])
                        self.assertEqual(retained["lastVerifiedPublication"], last_verified)
                        self.assertEqual(retained["pendingRelease"], pending)
                        self.assertEqual(retained["collectors"]["municipalidad"]["lastSuccess"], due.isoformat())
                        if expected_probe == "mismatch":
                            self.assertEqual(candidate["deployment"]["digest"], digest)
                        else:
                            self.assertIsNone(candidate)
        with patch.object(production, "verify_public_bundle", return_value=edition):
            reconciled, current, probe = production.reconcile_release(retained, edition, observe)
        verified, candidate, _, lines = self.cycle(due, reconciled, current, live=False, release_probe=probe)
        outcome = next(json.loads(line.removeprefix("Casares outcome: ")) for line in lines
                       if line.startswith("Casares outcome: "))
        self.assertIsNone(candidate)
        self.assertEqual(verified["pendingRelease"], retained["pendingRelease"])
        self.assertEqual(outcome["publication"], "verified")
        self.assertEqual(outcome["artifactVerification"], "observed")

    def test_acquisition_fallback_category_preserves_the_curated_topic(self):
        source = next(source for source in self.sources if source["id"] == "casares-multimedios")
        states = seed_state(self.sources, self.seed)
        original = next(item for item in states[source["id"]]["articles"] if item["category"] == "Educación")
        updated = {**original, "title": original["title"] + " · ampliación",
                   "published": "2026-11-20T17:00:00Z", "category": "General", "via": source["feed"]}
        states[source["id"]]["articles"] = [updated]
        candidate = production.build_candidate(self.sources, [source], self.seed, self.agenda, states, NOW)
        recorded = next(item for item in candidate["articles"] if item["id"] == original["id"])
        self.assertEqual(recorded, {**updated, "category": "Educación"})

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

    def test_schedule_waits_for_strict_interval_and_keeps_backoff(self):
        source = {**next(source for source in self.sources if source["id"] == "municipalidad"), "minutes": 30}
        key = source["id"]
        clock = NOW
        waits = []
        def read_clock():
            return clock
        def wait(seconds):
            nonlocal clock
            waits.append(seconds)
            clock += timedelta(seconds=seconds)
        def tick(state, request=None):
            return collect([source], state, clock, request or self.request(), scheduled=True, clock=read_clock, wait=wait)

        first = tick(seed_state([source], {"articles": []}))
        self.calls.clear()
        clock = NOW + timedelta(minutes=29, seconds=54, milliseconds=500)
        second = tick(first)
        self.assertEqual(waits, [5.5])
        self.assertEqual(second[key]["lastAttempt"], (NOW + timedelta(minutes=30)).isoformat())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(tick(second), second)
        self.assertEqual(len(self.calls), 1)

        # A long shift skips the current slot; a later invocation recovers without resetting the interval.
        clock += timedelta(minutes=28)
        self.assertEqual(tick(second), second)
        clock += timedelta(minutes=32)
        failure = tick(second, self.request(news_ok=False))
        attempts = len(self.calls)
        clock += timedelta(minutes=59, seconds=55)
        self.assertEqual(tick(failure), failure)
        self.assertEqual(waits, [5.5])
        self.assertEqual(len(self.calls), attempts)
        clock += timedelta(seconds=5)
        resumed = tick(failure)
        self.assertEqual(resumed[key]["status"], "unchanged")

    def test_retry_after_is_not_truncated_or_discarded_after_policy_change(self):
        wait_until = datetime.fromisoformat(retry_time("172800"))
        self.assertGreater(wait_until, datetime.now(timezone.utc) + timedelta(hours=47))
        source = next(source for source in self.sources if source["id"] == "municipalidad")
        state = seed_state([source], {"articles": []})
        state[source["id"]].update(lastAttempt=NOW.isoformat(), lastPolicy="obsolete", retryAfter=(NOW + timedelta(days=2)).isoformat())
        self.assertEqual(collect([source], state, NOW + timedelta(days=1), self.request(), scheduled=True), state)
        self.assertEqual(self.calls, [])

    def test_general_outage_keeps_previous_publication_and_marks_acquisition_failed(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        next_state, pending, _, lines = self.cycle(NOW + timedelta(hours=3), state, edition, news_ok=False)
        outcome = json.loads(next(line.partition(": ")[2] for line in lines if line.startswith("Casares outcome: ")))
        self.assertIsNone(pending)
        self.assertEqual(outcome["publication"], "verified")
        self.assertEqual(outcome["acquisition"], "failed")
        self.assertEqual(next_state["edition"], edition)

    def test_verified_noop_retains_and_reports_an_isolated_ruta5_incident(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        ruta = next(source for source in read_json(DATA / "sources.json") if source["id"] == "ruta5")
        self.sources = [ruta if source["id"] == "ruta5" else source for source in self.sources]
        state["collectors"]["ruta5"] = {"articles": [], "status": "invalid", "lastSuccess": None,
                                       "failures": 2, "lastAttempt": (NOW - timedelta(hours=3)).isoformat()}
        def request(url, **_kwargs):
            if url.endswith("robots.txt"):
                return 404, {}, b""
            if url == ruta["feed"]:
                return 200, {}, b"<title>Layout changed</title>"
            return 304, {}, b""
        next_state, artifact, alerts, lines = prepare(self.sources, self.seed, self.agenda, state, edition,
                                                      NOW + timedelta(hours=3), COMMIT, live=True, request=request)
        outcome = json.loads(next(line.partition(": ")[2] for line in lines if line.startswith("Casares outcome: ")))
        self.assertIsNone(artifact)
        self.assertEqual(outcome["publication"], "verified")
        self.assertEqual(outcome["digest"], edition["deployment"]["digest"])
        self.assertEqual(outcome["acquisition"], "degraded")
        self.assertEqual(outcome["polledSources"], {"ruta5": "invalid", "municipalidad": "unchanged"})
        self.assertEqual(outcome["degradedSources"], ["ruta5"])
        self.assertEqual(alerts, {"ruta5"})
        self.assertEqual(next_state["edition"], edition)

    def test_checkpoint_failure_stops_workflow_before_publication_output(self):
        with patch("sys.argv", ["production.py", "code", "--commit", COMMIT]), \
             patch.object(production, "load_checkpoint", return_value=("parent", {})), \
             patch.object(production, "fetch_public", return_value=self.baseline), \
             patch.object(production, "prepare", return_value=({"version": 1}, None, set(), [])), \
             patch.object(production, "save_checkpoint", side_effect=RuntimeError("fixture write conflict")), \
             patch.object(production, "github_outputs") as outputs:
            with self.assertRaisesRegex(RuntimeError, "fixture write conflict"):
                production.main()
            outputs.assert_not_called()

    def test_malformed_checkpoint_fails_closed(self):
        with patch.object(production, "git", side_effect=["remote", "", "sha", '{"version":1,"collectors":[]}']) as git:
            with self.assertRaisesRegex(ValueError, "invalid durable checkpoint"):
                production.load_checkpoint()
            self.assertEqual(git.call_count, 4)

    def test_interrupted_local_write_keeps_the_previous_file(self):
        path = DATA.parent / ".cache" / f"checkpoint-{uuid4().hex}" / "state.json"
        try:
            old = {"version": 1, "articles": ["verified"]}
            write_json(path, old)
            with patch.object(Path, "replace", side_effect=OSError("fixture interrupted write")):
                with self.assertRaisesRegex(OSError, "interrupted write"):
                    write_json(path, {"version": 1, "articles": ["incomplete"]})
            self.assertEqual(read_json(path), old)
            self.assertEqual(list(path.parent.iterdir()), [path])
        finally:
            path.unlink(missing_ok=True)
            path.parent.rmdir()

    def test_checkpoint_concurrent_write_conflict_has_no_forced_retry(self):
        parent, child = "1" * 40, "2" * 40
        rejection = subprocess.CalledProcessError(1, "fixture push", stderr=b"non-fast-forward")
        with patch.object(production, "git", side_effect=["blob", "health", "", "tree", child, rejection]) as git:
            with self.assertRaises(subprocess.CalledProcessError):
                production.save_checkpoint(parent, {"version": 1})
            calls = [call.args for call in git.call_args_list]
            self.assertIn("-p", calls[4])
            self.assertIn(parent, calls[4])
            self.assertEqual(calls[5][-3:], ("push", "origin", child + ":" + production.STATE_REF))
            self.assertIn("core.hooksPath=", calls[5][3])
            env = git.call_args.kwargs["env"]
            self.assertEqual((env["CASARES_STATE_PARENT"], env["CASARES_STATE_CHILD"]), (parent, child))

    def test_public_probe_requires_verified_content_not_just_matching_identity(self):
        _, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        expected = edition["deployment"]["digest"]
        altered = {**edition, "articles": [{**edition["articles"][0], "title": "Tampered title"}, *edition["articles"][1:]]}
        with patch.object(production, "fetch", side_effect=[(200, {}, b""), (200, {}, json.dumps(altered).encode())]):
            with self.assertRaisesRegex(ValueError, "integrity"):
                production.fetch_public()
        with patch.object(production, "fetch", return_value=(200, {}, b"<title>Casares News</title>")), \
             patch.object(production, "fetch_public", return_value=edition), \
             patch.object(production.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "expected site"):
                production.verify_public(COMMIT, "d" * 64)
            production.verify_public(COMMIT, expected)

    def test_older_checkpoint_does_not_overwrite_delivered_correction(self):
        state, edition, _, _ = self.cycle(NOW, {}, self.baseline)
        older = state["collectors"]["municipalidad"]
        older["lastAttempt"] = (NOW - timedelta(hours=1)).isoformat()
        delivered = {**edition, "articles": [{**edition["articles"][0], "title": "Título corregido en el original"},
                                            *edition["articles"][1:]]}
        delivered["deployment"] = {**edition["deployment"], "digest": public_hash(delivered)}
        restored, candidate, _, _ = self.cycle(NOW, state, delivered, live=False)
        self.assertIsNone(candidate)
        self.assertEqual(restored["collectors"]["municipalidad"]["articles"][0]["title"], delivered["articles"][0]["title"])
        _, candidate, _, _ = self.cycle(NOW + timedelta(hours=3), restored, delivered)
        self.assertIsNone(candidate)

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
