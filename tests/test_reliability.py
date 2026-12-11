"""Regression contracts at the boundaries between collection and publication."""

from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from edition import FEED_CONTEXT_VERSION, SourceError, article, collector_policy, read_json, seed_state
from scripts import observe_acquisition, production
from scripts.release_integrity import MANIFEST as MANIFEST_FILE, make_manifest, sha256


ROOT = Path(__file__).resolve().parents[1]
COMMIT, DIGEST, MANIFEST, PARENT = "a" * 40, "b" * 64, "c" * 64, "d" * 40
NOW = datetime(2026, 12, 6, 3, tzinfo=timezone.utc)


def outcome(result):
    return next(json.loads(line.split(": ", 1)[1]) for line in result[3] if line.startswith("Casares outcome: "))


class PreparationContracts(unittest.TestCase):
    def setUp(self):
        self.sources, self.seed, self.agenda = [read_json(ROOT / "data" / name) for name in
                                               ("sources.json", "seed.json", "agenda.json")]
        self.active = production.authorized_sources(self.sources)
        self.states = seed_state(self.sources, self.seed)

    def candidate(self, at):
        snapshot = production.build_candidate(self.sources, self.active, self.seed, self.agenda, self.states, at)
        snapshot["deployment"] = {"commit": COMMIT, "digest": production.public_hash(snapshot),
                                  "publishedAt": at.isoformat(), "hasLive": False}
        return snapshot

    def test_all_current_attempts_can_fail_while_a_deferred_source_has_valid_history(self):
        due, *deferred = self.active
        for source in deferred:
            self.states[source["id"]].update(lastAttempt=NOW.isoformat(), lastSuccess=NOW.isoformat(),
                                             status="unchanged")
        origin = self.candidate(NOW)
        origin["deployment"]["commit"] = "e" * 40
        request = Mock(side_effect=SourceError("offline publisher"))
        result = production.prepare(self.sources, self.seed, self.agenda, {"collectors": self.states}, origin,
                                    NOW, COMMIT, live=True, request=request)
        self.assertEqual(outcome(result)["polledSources"], {due["id"]: "unavailable"})
        self.assertEqual(outcome(result)["collectionOutcome"], "failed")
        self.assertEqual(outcome(result)["acquisition"], "failed")
        self.assertIsNone(result[1])

    def test_actual_expiration_at_midnight_art(self):
        source = next(source for source in self.active if source["id"] == "casares-hoy")
        url = "https://casareshoy.com.ar/el-club-huracan-recibio-material-deportivo-para-su-escuelita-de-rugby/"
        record = article(source, "El Club Huracán recibió material deportivo para su escuelita de rugby", url,
                         "2026-11-08T11:32:56Z", ["Deportes"], via=source["recoveryFeed"])
        self.assertEqual(record["id"], "1c29defc37a20b0b368ad9fa270da92d1d1228eaeab319184874f55dfb371df9")
        self.states[source["id"]]["articles"].append(record)
        before = self.candidate(NOW - timedelta(seconds=1))
        after = self.candidate(NOW)
        self.assertEqual({a["id"] for a in before["articles"]} - {a["id"] for a in after["articles"]}, {record["id"]})
        self.assertFalse({a["id"] for a in after["articles"]} - {a["id"] for a in before["articles"]})
        self.assertEqual(production.candidate_article_delta(before, after, self.active, NOW), {
            "removed": 1, "added": 0, "updated": 0, "removedPriorVersionOutsideWindow": [record["id"]],
        })
        checked = (NOW - timedelta(hours=1)).isoformat()
        self.states[source["id"]].update(feed=source["feed"], policy=collector_policy(source), robotsRules="",
                                         robotsChecked=checked, feedContext=FEED_CONTEXT_VERSION, lastSuccess=checked,
                                         validators={"If-None-Match": '"fixture"'},
                                         recovery={"url": source["recoveryFeed"], "lastAttempt": checked})
        for other in self.active:
            if other != source:
                self.states[other["id"]]["lastAttempt"] = NOW.isoformat()
        def not_modified(url, *, headers):
            self.assertEqual(url, source["feed"])
            self.assertEqual(headers["If-None-Match"], '"fixture"')
            return 304, {}, b""

        result = production.prepare(self.sources, self.seed, self.agenda, {"collectors": self.states}, before,
                                    NOW, COMMIT, live=True, request=not_modified, observe=Mock())
        self.assertEqual(outcome(result)["polledSources"], {source["id"]: "unchanged"})
        self.assertEqual(outcome(result)["candidateArticleDelta"]["removedPriorVersionOutsideWindow"], [record["id"]])
        self.assertNotIn(record["id"], {a["id"] for a in result[1]["articles"]})

    def test_noop_declares_json_only_and_dates_the_historical_exact_read(self):
        _, origin, _, _ = production.prepare(self.sources, self.seed, self.agenda, {}, self.candidate(NOW),
                                             NOW, COMMIT, live=False)
        self.assertIsNotNone(origin)
        confirmed = {**origin["deployment"], "confirmedAt": (NOW - timedelta(hours=6)).isoformat()}
        saved = {"confirmedRelease": confirmed, "edition": origin}
        result = production.prepare(self.sources, self.seed, self.agenda, saved, origin, NOW, COMMIT, live=False)
        self.assertIsNone(result[1])
        report = outcome(result)
        self.assertEqual(report["artifactVerification"], "previously-confirmed")
        self.assertEqual(report.get("verificationScope"), "json-only")
        self.assertEqual(report.get("lastExactBundleCheckAt"), confirmed["confirmedAt"])

    def test_a_different_candidate_can_advance_during_an_exact_probe_outage(self):
        _, origin, _, _ = production.prepare(self.sources, self.seed, self.agenda, {}, self.candidate(NOW),
                                             NOW, COMMIT, live=False)
        pending = {**origin["deployment"], "manifestSha256": MANIFEST, "checkpoint": PARENT, "run": "40", "attempt": "1"}
        old_edition = self.candidate(NOW)
        saved = {"edition": old_edition, "pendingRelease": pending}
        next_commit = "f" * 40
        with patch.object(production, "verify_public_bundle", side_effect=SourceError("fixture timeout")):
            retained, current, probe = production.reconcile_release(saved, origin, Mock())
        state, candidate, _, _ = production.prepare(self.sources, self.seed, self.agenda, retained, current,
                                                    NOW, next_commit, live=False, release_probe=probe)
        self.assertEqual(candidate["deployment"]["commit"], next_commit)
        self.assertEqual(state["pendingRelease"], pending)
        self.assertEqual(state["edition"], old_edition)


class FinalizationContracts(unittest.TestCase):
    def setUp(self):
        self.identity = dict(commit=COMMIT, digest=DIGEST, manifestSha256=MANIFEST, run="41", attempt="1",
                             checkpoint=PARENT)
        self.saved = {"pendingRelease": self.identity, "edition": {"previous": True},
                      "collectors": {"source": {"validators": {"etag": "keep"}}}, "incidents": ["fixture"],
                      "portalFailures": 0}
        self.load = self.enterContext(patch.object(production, "load_checkpoint", return_value=(PARENT, self.saved)))
        self.save = self.enterContext(patch.object(production, "save_checkpoint", return_value="e" * 40))
        self.enterContext(patch.dict("os.environ", {"GITHUB_RUN_ID": "41", "GITHUB_RUN_ATTEMPT": "1"}))
        self.observe = Mock()

    def finalize(self, *, manifest=MANIFEST, receipt=None):
        if receipt is None:
            receipt = f"github-pages-41-1:{COMMIT}:{self.identity['digest']}:{manifest}:{PARENT}"
        return production.confirm_release(COMMIT, self.identity["digest"], manifest, receipt, self.observe,
                                          expected_checkpoint=PARENT)

    def test_exact_loopback_release_then_noop_and_drift(self):
        sources, seed, agenda = [read_json(ROOT / "data" / name) for name in ("sources.json", "seed.json", "agenda.json")]
        snapshot = production.build_candidate(sources, production.authorized_sources(sources), seed, agenda,
                                              seed_state(sources, seed), NOW)
        digest = production.public_hash(snapshot)
        snapshot["deployment"] = dict(commit=COMMIT, digest=digest, publishedAt=NOW.isoformat(), hasLive=False)
        root = ROOT / ".cache" / f"finalize-{uuid4().hex}"
        root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, root)
        files = {"index.html": b"test", "news.json": json.dumps(snapshot).encode(), "LICENSE": b"test", "source.zip": b"test"}
        for name, body in files.items():
            (root / name).write_bytes(body)
        manifest = make_manifest(root, files, snapshot)
        (root / MANIFEST_FILE).write_bytes(manifest)
        expected = sha256(manifest)
        self.identity.update(digest=digest, manifestSha256=expected)

        class Handler(SimpleHTTPRequestHandler):
            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=root)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.enterContext(patch.object(production, "PUBLIC_URL", f"http://127.0.0.1:{server.server_port}/"))
            try:
                (root / "index.html").write_bytes(b"mixed older bytes; JSON is still exact")
                with self.assertRaisesRegex(ValueError, "index.html"):
                    self.finalize(manifest=expected)
                self.save.assert_not_called()
                self.observe.assert_not_called()
                (root / "index.html").write_bytes(files["index.html"])
                self.assertEqual(self.finalize(manifest=expected), "e" * 40)
            finally:
                server.shutdown()
                thread.join()

        parent, confirmed = self.save.call_args.args
        self.assertEqual(parent, PARENT)
        self.assertEqual(confirmed["edition"], snapshot)
        self.assertEqual(confirmed["collectors"], self.saved["collectors"])
        self.assertEqual(confirmed["incidents"], self.saved["incidents"])
        self.assertEqual(confirmed["confirmedRelease"]["browserVerification"], {"artifact": "github-pages-41-1"})
        self.assertEqual(confirmed["lastVerifiedPublication"], {"commit": COMMIT, "digest": digest,
                                                               "publishedAt": NOW.isoformat()})
        self.assertNotIn("pendingRelease", confirmed)
        self.assertIn("pendingRelease", self.saved)
        self.assertEqual(self.observe.call_args.args, ("release-confirmed",))
        self.load.return_value = "e" * 40, confirmed
        with patch.object(production, "verify_public_bundle") as verify:
            self.assertEqual(self.finalize(manifest=expected), "e" * 40)
        verify.assert_not_called()
        self.save.assert_called_once()

    def test_invalid_smoke_receipt_rejected_before_io(self):
        for label, receipt, attempt in (
            ("missing", "", "1"), ("bad-manifest", f"github-pages-41-1:{COMMIT}:{DIGEST}:{DIGEST}:{PARENT}", "1"),
            ("partial-rerun", f"github-pages-41-1:{COMMIT}:{DIGEST}:{MANIFEST}:{PARENT}", "2"),
            ("wrong-checkpoint", f"github-pages-41-1:{COMMIT}:{DIGEST}:{MANIFEST}:{'e'*40}", "1"),
        ):
            with self.subTest(label=label), patch.dict("os.environ", {"GITHUB_RUN_ATTEMPT": attempt}):
                with self.assertRaisesRegex(ValueError, "smoke receipt"):
                    self.finalize(receipt=receipt)
        self.load.assert_not_called()
        self.save.assert_not_called()

    def test_wrong_pending_outranks_existing_confirmation(self):
        states = [{}, {"pendingRelease": None}, {"pendingRelease": {"commit": COMMIT, "digest": DIGEST}},
                  {"confirmedRelease": self.identity, "pendingRelease": {**self.identity, "run": "42"}},
                  {"pendingRelease": {**self.identity, "checkpoint": "e" * 40}},
                  {"pendingRelease": {**self.identity, "manifestSha256": DIGEST}}]
        with patch.object(production, "verify_public_bundle") as verify:
            for state in states:
                with self.subTest(state=state):
                    self.load.return_value = PARENT, state
                    with self.assertRaisesRegex(ValueError, "matching pending"):
                        self.finalize()
        verify.assert_not_called()
        self.save.assert_not_called()

    def test_timeout_conflict_and_recovery_without_browser_claim(self):
        snapshot = {"deployment": {"commit": COMMIT, "digest": DIGEST, "publishedAt": NOW.isoformat()}}
        with patch.object(production, "verify_public_bundle", side_effect=SourceError("CDN timeout")):
            with self.assertRaises(SourceError):
                self.finalize()
        self.save.assert_not_called()
        self.save.side_effect = subprocess.CalledProcessError(1, "git push (conflict fixture)")
        with patch.object(production, "verify_public_bundle", return_value=snapshot):
            with self.assertRaises(subprocess.CalledProcessError):
                self.finalize()
            self.save.assert_called_once()
            self.observe.assert_not_called()
            recovered, _, probe = production.reconcile_release(self.saved, snapshot, self.observe)
        self.assertEqual(probe, "observed")
        self.assertEqual(recovered, self.saved)
        self.assertNotIn("confirmedRelease", recovered)

    def test_new_candidate_supersedes_only_after_checkpoint_write(self):
        with patch.object(production, "verify_local", return_value=b"{}"), patch.object(production, "expect_edition"):
            production.register_release(ROOT, PARENT, COMMIT, DIGEST, "f" * 64, observe=self.observe)
        _, staged = self.save.call_args.args
        self.assertEqual(staged["pendingRelease"]["manifestSha256"], "f" * 64)
        self.assertEqual(staged["edition"], self.saved["edition"])
        self.assertEqual(self.observe.call_args.args, ("release-superseded",))
        self.assertEqual(self.observe.call_args.kwargs["previous"], self.identity)
        self.assertEqual(self.observe.call_args.kwargs["previousCheckpoint"], PARENT)

    def test_stage_rejects_invalid_attempt_or_existing_pending_without_writing(self):
        with patch.object(production, "verify_local", return_value=b"{}"), patch.object(production, "expect_edition"):
            with patch.dict("os.environ", {"GITHUB_RUN_ATTEMPT": "0"}):
                with self.assertRaisesRegex(ValueError, "Invalid staged release identity"):
                    production.register_release(ROOT, PARENT, COMMIT, DIGEST, MANIFEST, observe=self.observe)
            self.load.return_value = PARENT, {**self.saved, "pendingRelease": {**self.identity, "checkpoint": "invalid"}}
            with self.assertRaisesRegex(ValueError, "Invalid pending release identity"):
                production.register_release(ROOT, PARENT, COMMIT, DIGEST, MANIFEST, observe=self.observe)
        self.save.assert_not_called()
        self.observe.assert_not_called()


class CheckpointRace(unittest.TestCase):
    def test_real_git_rejects_a_stale_parent_and_fresh_retry_preserves_the_winner(self):
        root = ROOT / ".cache" / f"checkpoint-race-{uuid4().hex}"
        self.assertTrue(root.resolve().is_relative_to(ROOT / ".cache"))
        root.mkdir(parents=True)

        def remove_readonly(remove, path, error):
            if os.name != "nt" or not isinstance(error, PermissionError):
                raise error
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            remove(path)

        self.addCleanup(shutil.rmtree, root, onexc=remove_readonly)

        def git(*args):
            return subprocess.run(["git", *args], cwd=root, check=True, timeout=10,
                                  capture_output=True, text=True).stdout.strip()

        git("init", "--bare", "-q", "state.git")
        git("init", "-q")
        # Use Git's native local exec transport so Windows needs no POSIX shell.
        # This setting and the bare destination exist only in the disposable test repo.
        git("config", "protocol.ext.allow", "always")
        git("remote", "add", "origin", "ext::git %s state.git")
        pending = dict(commit=COMMIT, digest=DIGEST, manifestSha256=MANIFEST, run="41", attempt="1", checkpoint=PARENT)
        saved = {"version": 1, "pendingRelease": pending, "collectors": {}, "incidents": [], "portalFailures": 0,
                 "publisherPacing": {
                     "casares.gob.ar": {"reserved": True, "at": NOW.isoformat(),
                                        "until": "9999-12-31T23:59:59.999999+00:00", "delaySeconds": 1200},
                     "fixture.test": {"reserved": False, "at": NOW.isoformat(),
                                      "until": NOW.isoformat(), "delaySeconds": 0},
                 }}
        snapshot = {"deployment": {"commit": COMMIT, "digest": DIGEST, "publishedAt": NOW.isoformat()}}
        receipt = f"github-pages-41-1:{COMMIT}:{DIGEST}:{MANIFEST}:{PARENT}"
        observe = Mock()
        with patch.object(production, "ROOT", root), \
                patch.dict("os.environ", {"GITHUB_RUN_ID": "41", "GITHUB_RUN_ATTEMPT": "1"}):
            first = production.save_checkpoint(None, saved)
            projected = json.loads(git("--git-dir=state.git", "show", f"{first}:health.json"))
            self.assertEqual(projected["publisherHolds"], {"casares.gob.ar": NOW.isoformat()})

            def intervening_writer(*_args):
                production.save_checkpoint(first, {**saved, "incidents": ["intervening update"]})
                return snapshot

            with patch.object(production, "verify_public_bundle", side_effect=intervening_writer):
                with self.assertRaises(subprocess.CalledProcessError):
                    production.confirm_release(COMMIT, DIGEST, MANIFEST, receipt, observe, expected_checkpoint=PARENT)
            observe.assert_not_called()
            winner, still_pending = production.load_checkpoint()
            self.assertNotEqual(winner, first)
            self.assertEqual(still_pending["pendingRelease"], pending)

            with patch.object(production, "verify_public_bundle", return_value=snapshot):
                confirmed = production.confirm_release(COMMIT, DIGEST, MANIFEST, receipt, observe, expected_checkpoint=PARENT)
            self.assertEqual(git("--git-dir=state.git", "rev-parse", f"{confirmed}^"), winner)
            self.assertEqual(git("--git-dir=state.git", "rev-parse", f"{winner}^"), first)
            _, final = production.load_checkpoint()
            self.assertEqual(final["incidents"], ["intervening update"])
            self.assertNotIn("pendingRelease", final)

            # A normal fast-forward would recreate a deleted ref or accept a
            # rewind to an ancestor. Neither tip matches the loaded parent.
            for unexpected in (first, None):
                if unexpected:
                    git("--git-dir=state.git", "update-ref", production.STATE_REF, unexpected)
                else:
                    git("--git-dir=state.git", "update-ref", "-d", production.STATE_REF)
                with self.subTest(unexpected=unexpected), self.assertRaises(subprocess.CalledProcessError) as rejection:
                    production.save_checkpoint(confirmed, final)
                self.assertIn(b"Checkpoint push withheld", rejection.exception.stderr)
                seen = git("--git-dir=state.git", "for-each-ref", "--format=%(objectname)", production.STATE_REF)
                self.assertEqual(seen, unexpected or "")


class ScheduleContracts(unittest.TestCase):
    def test_inventory_deduplicates_and_requires_attempt_one_live_evidence_per_run(self):
        at = NOW + timedelta(minutes=2)
        start = {"id": 17, "event": "schedule", "created_at": at.isoformat(), "run_started_at": at.isoformat(),
                 "run_attempt": 1}
        later = NOW + timedelta(minutes=48)
        other = {**start, "id": 18, "created_at": later.isoformat(), "run_started_at": later.isoformat()}
        rows = [start, start, other, {**other, "id": 19, "run_attempt": 2},
                {**other, "id": 20, "event": "workflow_dispatch"}]
        cycle = {"kind": "cycle-start", "run": "17", "attempt": "1", "mode": "live", "trigger": "schedule"}
        events = [(at, cycle), (later, {**cycle, "run": "18", "attempt": "2"})]
        result = observe_acquisition.schedule_inventory({"workflow_runs": rows}, events, NOW,
                                                        NOW + timedelta(hours=1), complete=True)
        self.assertEqual(result["nominalTicks"], 2)
        self.assertEqual(result["registeredRunsCreatedInWindow"], 3)
        self.assertEqual(result["firstStartsInWindow"], 2)
        self.assertFalse(result["firstStartCoverageComplete"])
        self.assertEqual(result["firstStartsWithoutUnambiguousLiveCycleLog"], ["18"])
        self.assertEqual(result["registeredRunsWithoutKnownFirstStart"], ["19"])
        self.assertEqual(result["internalGapSeconds"], [2760])
        self.assertEqual(result["windowsWithObservedLiveCycle"], 1)
        self.assertEqual(result["rightCensoredSeconds"], 720)

    def test_empty_window_distinguishes_incomplete_inventory_from_zero_registered_runs(self):
        result = observe_acquisition.schedule_inventory({"workflow_runs": []}, [], NOW, NOW + timedelta(hours=1))
        self.assertIsNone(result["registeredToTickCountRatio"])
        self.assertEqual(result["emptyWindowSeconds"], 3600)
        self.assertFalse(result["firstStartCoverageComplete"])
        with self.assertRaisesRegex(ValueError, "total_count"):
            observe_acquisition.schedule_inventory({"workflow_runs": [], "total_count": 2}, [], NOW,
                                                   NOW + timedelta(hours=1), complete=True)


class WorkflowContract(unittest.TestCase):
    def test_production_modes_share_verified_workflow_revision_and_checkpoint_receipt(self):
        workflow = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        prepare = workflow.split("\n  prepare:\n", 1)[1].split("\n  candidate-smoke:\n", 1)[0]
        guard = 'if [[ "$sha" != "$GITHUB_WORKFLOW_SHA" || "$sha" != "$current" ]]; then'
        self.assertRegex(prepare, rf"{re.escape(guard)}\n[^\n]+\n\s+exit 0\n\s+fi")
        self.assertLess(prepare.index(guard), prepare.index("printf 'commit=%s"))
        self.assertIn("ref: ${{ steps.revision.outputs.commit }}", prepare)
        self.assertIn("checkpoint: ${{ steps.edition.outputs.checkpoint }}", prepare)
        public = workflow.split("\n  public-smoke:\n", 1)[1].split("\n  finalize-release:\n", 1)[0]
        finalize = workflow.split("\n  finalize-release:\n", 1)[1].split("\n  attention:\n", 1)[0]
        for job in (public, finalize):
            self.assertIn("CHECKPOINT: ${{ needs.prepare.outputs.checkpoint }}", job)
        self.assertIn('"$CASARES_MANIFEST_SHA" "$CHECKPOINT" >> "$GITHUB_OUTPUT"', public)
        self.assertIn('--checkpoint "$CHECKPOINT" --smoke-receipt "$SMOKE_RECEIPT"', finalize)

    def test_durable_writer_follows_both_verifiers_and_deploy_rejects_stale_attempt(self):
        workflow = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        finalize = workflow.split("\n  finalize-release:\n", 1)[1].split("\n  attention:\n", 1)[0]
        self.assertIn("needs: [prepare, public-smoke]", finalize)
        self.assertIn("always() && !cancelled() && github.ref == 'refs/heads/main'", finalize)
        self.assertIn("needs.prepare.result == 'success' && needs.public-smoke.result == 'success'", finalize)
        self.assertIn("needs.deploy.result == 'success'", workflow)
        deploy = workflow.split("\n  deploy:\n", 1)[1].split("\n  public-smoke:\n", 1)[0]
        self.assertLess(deploy.index('github-pages-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT'),
                        deploy.index("uses: actions/deploy-pages"))
