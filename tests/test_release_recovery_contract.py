"""Faults across the durable-state and public-byte trust boundary."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, call, patch

from edition import SourceError, article, read_json, seed_state
from scripts import production


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 7, 23, 55, tzinfo=timezone.utc)
COMMIT = "a" * 40
MANIFEST = "b" * 64
CHECKPOINT = "e" * 40


class ReleaseRecoveryContracts(TestCase):
    def setUp(self):
        self.sources, self.seed, self.agenda = (
            read_json(ROOT / "data" / name) for name in ("sources.json", "seed.json", "agenda.json")
        )
        self.active = production.authorized_sources(self.sources)
        original_source = next(source for source in self.active if source["id"] == "casares-hoy")
        self.record = article(original_source, "Titular de prueba del archivo confirmado",
                              "https://casareshoy.com.ar/prueba-confirmada/", NOW.isoformat(),
                              ["Cultura"], via=original_source["feed"])
        states = seed_state(self.sources, self.seed)
        states[original_source["id"]]["articles"].append(self.record)
        self.current = production.build_candidate(self.sources, self.active, self.seed, self.agenda, states, NOW)
        self.identity = {"commit": COMMIT, "digest": production.public_hash(self.current)}
        self.current["deployment"] = {**self.identity, "publishedAt": NOW.isoformat(), "hasLive": True}
        self.confirmed = {**self.identity, "manifestSha256": MANIFEST, "run": "10", "attempt": "1",
                          "checkpoint": CHECKPOINT, "browserVerification": {"artifact": "github-pages-10-1"}}
        self.saved = {"edition": self.current, "confirmedRelease": self.confirmed}

    def prepare(self, saved, current, *, release_probe=None, commit=COMMIT):
        return production.prepare(self.sources, self.seed, self.agenda, saved, current, NOW, commit,
                                  live=False, release_probe=release_probe, require_exact_recovery=True)

    def report(self, lines):
        return json.loads(next(line.removeprefix("Casares outcome: ") for line in lines
                               if line.startswith("Casares outcome: ")))

    def test_unanchored_title_is_never_resealed_or_adopted(self):
        unanchored = deepcopy(self.current)
        altered = next(item for item in unanchored["articles"] if item["id"] == self.record["id"])
        altered["title"] = "Titular alterado en una copia pública autoconsistente"
        unanchored["deployment"]["digest"] = production.public_hash(unanchored)
        production.expect_edition(unanchored, COMMIT, unanchored["deployment"]["digest"])

        observed, current, probe = production.probe_current_release(self.saved, unanchored, Mock())
        self.assertEqual(probe, "unanchored")
        saved, candidate, _, _ = self.prepare(observed, current, release_probe=probe, commit="d" * 40)
        self.assertEqual(saved["edition"], self.current)
        self.assertIsNone(candidate)
        retained = next(item for item in saved["collectors"]["casares-hoy"]["articles"] if item["id"] == self.record["id"])
        self.assertEqual(retained["title"], self.record["title"])

        empty, candidate, _, lines = self.prepare({}, unanchored, commit="d" * 40)
        self.assertIsNone(empty["edition"])
        self.assertNotIn("lastVerifiedPublication", empty)
        self.assertIsNone(candidate)
        self.assertEqual(self.report(lines)["publication"], "unverified")

    def test_interrupted_pending_can_coexist_with_an_exact_old_noop(self):
        for same_identity in (False, True):
            with self.subTest(same_editorial_identity=same_identity):
                pending = {**self.identity, "manifestSha256": "c" * 64, "run": "11", "attempt": "1",
                           "checkpoint": "f" * 40,
                           "stagedAt": (NOW - timedelta(hours=1)).isoformat()}
                if not same_identity:
                    pending["commit"] = "d" * 40
                durable = {**self.saved, "pendingRelease": pending}
                observe = Mock()
                probes = [ValueError("different candidate"), self.current] if same_identity else [self.current]
                with patch.object(production, "verify_public_bundle", side_effect=probes) as verifier:
                    reconciled, observed, probe = production.probe_current_release(durable, self.current, observe)
                expected_calls = [call(COMMIT, self.identity["digest"], MANIFEST)]
                if same_identity:
                    expected_calls.insert(0, call(COMMIT, self.identity["digest"], pending["manifestSha256"]))
                self.assertEqual(verifier.call_args_list, expected_calls)
                self.assertEqual(reconciled, durable)
                self.assertEqual(probe, "confirmed")
                self.assertEqual(observe.call_args.args, ("release-pending-not-observed",))
                state, candidate, _, lines = self.prepare(reconciled, observed, release_probe=probe)
                self.assertEqual(state["pendingRelease"], pending)
                self.assertEqual(state["confirmedRelease"], self.confirmed)
                self.assertIsNone(candidate)
                self.assertEqual(self.report(lines)["verificationScope"], "exact-bundle")
                self.assertEqual(self.report(lines)["publication"], "verified")

    def test_public_probe_outage_blocks_staging_even_for_new_commit(self):
        with patch.object(production, "verify_public_bundle", side_effect=SourceError("fixture timeout")):
            saved, observed, probe = production.probe_current_release(self.saved, self.current, Mock())
        self.assertEqual(probe, "unavailable")
        after, candidate, _, lines = self.prepare(saved, observed, release_probe=probe, commit="d" * 40)
        self.assertEqual(after["confirmedRelease"], self.confirmed)
        self.assertIsNone(candidate)
        self.assertEqual(self.report(lines)["publication"], "unverified")

    def test_exact_probe_loss_opens_one_incident_and_exact_recovery_closes_it(self):
        first, _, alerts, _ = self.prepare(self.saved, self.current, release_probe="unavailable")
        self.assertEqual(first["portalFailures"], 1)
        self.assertFalse(alerts)
        second, _, alerts, _ = self.prepare(first, self.current, release_probe="unavailable")
        self.assertEqual(second["portalFailures"], 2)
        self.assertEqual(alerts, {"portal"})
        third, _, alerts, _ = self.prepare(second, self.current, release_probe="unavailable")
        self.assertIn("portal", third["incidents"])
        self.assertFalse(alerts)
        recovered, _, alerts, _ = self.prepare(third, self.current, release_probe="confirmed")
        self.assertEqual(recovered["portalFailures"], 0)
        self.assertNotIn("portal", recovered["incidents"])
        self.assertFalse(alerts)

    def test_invalid_pending_identity_never_becomes_confirmed_even_for_matching_bytes(self):
        for key, value in (("checkpoint", ""), ("run", None), ("attempt", "02")):
            with self.subTest(field=key):
                state = {**self.saved, "pendingRelease": {**self.confirmed, key: value}}
                with patch.object(production, "verify_public_bundle", return_value=self.current) as verifier:
                    reconciled, _, probe = production.probe_current_release(state, self.current, Mock())
                self.assertIs(reconciled, state)
                self.assertEqual(probe, "unavailable")
                verifier.assert_not_called()
