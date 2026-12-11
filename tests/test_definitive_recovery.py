from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from scripts import pages_recovery, production
from scripts.monitor import monitor
from scripts.release_integrity import MANIFEST, make_manifest


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
COMMIT = "a" * 40
PARENT = "b" * 40
DIGEST = "c" * 64
NEW = {"commit": "d" * 40, "digest": "e" * 64, "manifestSha256": "f" * 64, "run": "42",
       "attempt": "1", "checkpoint": PARENT, "stagedAt": (NOW - timedelta(minutes=20)).isoformat()}
OLD = {**NEW, "commit": COMMIT, "digest": DIGEST, "run": "41", "manifestSha256": "1" * 64,
       "browserVerification": {"artifact": "github-pages-41-1"}, "backupSha256": "2" * 64}


class Recovery(unittest.TestCase):
    def plan(self, state, probe, status="settled", now=NOW):
        return pages_recovery.plan(state, probe, valid=production.valid_release,
                                   approved=production.browser_confirmed, now=now, deploy=lambda _: status)[0]

    def test_two_observations_and_deploy_terminal_are_required_for_restore(self):
        state = {"confirmedRelease": OLD, "pendingRelease": NEW}
        self.assertEqual(self.plan(state, "observed"), "recheck")
        self.assertEqual(self.plan(state, "mismatch"), "observe")
        state["releaseRecovery"] = {"suspect": NEW["manifestSha256"], "suspectAt": NOW.isoformat()}
        later = NOW + timedelta(minutes=30)
        self.assertEqual(self.plan(state, "mismatch", "unknown", later), "hold")
        self.assertEqual(self.plan(state, "unavailable", "settled", later), "hold")
        self.assertEqual(self.plan(state, "mismatch", "settled", later), "restore")
        state["releaseRecovery"]["restores"] = [NOW.isoformat(), NOW.isoformat()]
        self.assertEqual(self.plan(state, "mismatch", "settled", later), "hold")

    def test_legacy_and_pending_bytes_cannot_displace_the_browser_verified_anchor(self):
        public = {"deployment": {"commit": NEW["commit"], "digest": NEW["digest"], "publishedAt": NOW.isoformat()}}
        state = {"confirmedRelease": OLD, "pendingRelease": NEW, "collectors": {"source": {"article": "durable"}}}
        with patch.object(production, "verify_public_bundle", return_value=public):
            observed, _, probe = production.probe_current_release(state, public, Mock())
        self.assertIs(observed, state)
        self.assertEqual(observed["confirmedRelease"], OLD)
        self.assertEqual(probe, "observed")
        self.assertEqual(self.plan({"confirmedRelease": {**OLD, "backupSha256": None}}, "confirmed"), "recheck")
        rejected = {**state, "pendingRelease": {**NEW, "purpose": "recheck"}}
        self.assertEqual(self.plan(rejected, "observed", "never"), "observe")

    def test_backup_and_new_browser_pointer_commit_together_and_preserve_acquisition(self):
        snapshot = {"deployment": {"commit": COMMIT, "digest": DIGEST, "publishedAt": NOW.isoformat()}}
        root = (Path.cwd() / ".cache" / f"restore-test-{uuid4().hex}").resolve()
        self.assertTrue(root.is_relative_to(Path.cwd().resolve() / ".cache"))
        root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, root)
        names = ["index.html", "LICENSE", "source.zip", "news.json"]
        for name in names[:-1]:
            (root / name).write_bytes(name.encode())
        (root / "news.json").write_text(json.dumps(snapshot), encoding="utf-8")
        manifest = make_manifest(root, names, snapshot)
        (root / MANIFEST).write_bytes(manifest)
        checksum = sha256(manifest).hexdigest()
        identity = {**OLD, "manifestSha256": checksum}
        saved = {"confirmedRelease": OLD, "pendingRelease": identity, "collectors": {"source": ["new"]}}
        receipt = f"github-pages-41-1:{COMMIT}:{DIGEST}:{checksum}:{PARENT}"
        with patch.dict(production.os.environ, {"GITHUB_RUN_ID": "41", "GITHUB_RUN_ATTEMPT": "1"}), \
                patch.object(production, "load_checkpoint", return_value=(PARENT, saved)), \
                patch.object(production, "validate_snapshot"), patch.object(production, "verify_public_bundle", return_value=snapshot), \
                patch.object(production, "save_checkpoint", return_value="9" * 40) as save:
            production.confirm_release(COMMIT, DIGEST, checksum, receipt, Mock(),
                                       expected_checkpoint=PARENT, artifact_root=root)
        self.assertEqual(save.call_count, 1)
        state = save.call_args.args[1]
        self.assertEqual(state["collectors"], saved["collectors"])
        self.assertNotIn("pendingRelease", state)
        self.assertEqual(state["confirmedRelease"]["backupSha256"], sha256(save.call_args.kwargs["backup"]).hexdigest())

    def test_failed_local_job_needs_correlated_terminal_pages_state(self):
        job = dict(id=77, head_sha=COMMIT, run_id=42, name="deploy", status="completed", conclusion="failure",
                   steps=[{"name": pages_recovery.SUBMIT, "conclusion": "failure"}])
        log = f"2026-12-10T12:00:00.0Z Created deployment for {COMMIT}, ID: 123\n".encode()
        row = json.dumps({"total_count": 1, "jobs": [job]}).encode()
        with patch.dict(pages_recovery.os.environ, {"GITHUB_REPOSITORY": "LGblissed/casares-news-revival", "GH_TOKEN": "fixture"}):
            for status, expected in [("succeed", "settled"), ("deployment_attempt_error", "unknown")]:
                with patch.object(pages_recovery, "github", side_effect=[row, log, json.dumps({"status": status})]):
                    self.assertEqual(pages_recovery.deployment_outcome(NEW), expected)
            with patch.object(pages_recovery, "github", side_effect=[row, b"missing receipt"]) as api:
                self.assertEqual(pages_recovery.deployment_outcome(NEW), "unknown")
                self.assertEqual(api.call_count, 2)

    def test_resumes_verified_recheck_with_skipped_finalization(self):
        pending = {**NEW, "purpose": "recheck"}
        legacy = {**OLD, "backupSha256": None}
        state = {"confirmedRelease": legacy, "pendingRelease": pending}
        jobs = [
            dict(run_id=42, name="deploy", status="completed", conclusion="skipped"),
            dict(run_id=42, name="public-smoke", status="completed", conclusion="success",
                 steps=[{"name": pages_recovery.PUBLIC_SMOKE, "conclusion": "success"}]),
            dict(run_id=42, name="finalize-release", status="completed", conclusion="skipped"),
        ]
        environment = {"GITHUB_REPOSITORY": "LGblissed/casares-news-revival", "GH_TOKEN": "fixture"}
        with patch.dict(pages_recovery.os.environ, environment), patch.object(pages_recovery, "github") as api:
            api.return_value = json.dumps({"total_count": len(jobs), "jobs": jobs})
            self.assertEqual(pages_recovery.deployment_outcome(pending), "recheck-verified")
            api.assert_called_once_with("repos/LGblissed/casares-news-revival/actions/runs/42/attempts/1/jobs?per_page=100")
            self.assertEqual(pages_recovery.deployment_outcome(NEW), "never")
            self.assertEqual(self.plan(state, "observed", "recheck-verified"), "recheck")
            self.assertEqual(self.plan(state, "mismatch", "recheck-verified"), "hold")

            for index, conclusion in ((1, "failure"), (2, "cancelled"), (2, "success")):
                with self.subTest(job=jobs[index]["name"], conclusion=conclusion):
                    changed = [dict(job) for job in jobs]
                    changed[index]["conclusion"] = conclusion
                    api.return_value = json.dumps({"total_count": len(changed), "jobs": changed})
                    outcome = pages_recovery.deployment_outcome(pending)
                    self.assertEqual(outcome, "never")
                    self.assertEqual(self.plan(state, "observed", outcome), "hold")


class Monitor(unittest.TestCase):
    def test_slot_boundary_duplicates_and_long_cycle(self):
        first = monitor.ANCHOR - monitor.HALF + 10 * monitor.PERIOD
        period = monitor.PERIOD
        result = monitor.score([[first, first + 1], [first, first + 1],
                                [first + period, first + 2 * period], [first + 2 * period, first + 2 * period + 1]],
                               first, first + 3 * period)
        self.assertEqual((result["slots"], result["nominal"]), (2, 3))

    def test_monitor_detects_missing_clock_and_public_drift_without_write_access(self):
        now = monitor.millis(NOW.isoformat())
        state = {"lastEffectiveCycle": {"at": NOW.isoformat(), "verification": "exact-bundle"},
                 "confirmedRelease": OLD}
        def fake(url, limit):
            return (json.dumps(state).encode() if url == monitor.STATE else b"{}")
        result = monitor.observe(now, "https://fixture.example.workers.dev", fetch=fake)
        self.assertEqual(result, {"CollectionHealthy": 1, "SourceHealthy": 1,
                                  "ControllerHealthy": 0, "ReleaseHealthy": 0})
        with self.assertRaises(ValueError):
            monitor.observe(now, "https://fixture.example.workers.dev@other.example", fetch=fake)

    def test_monitor_alerts_for_an_aged_reservation_without_a_later_collection(self):
        now = monitor.millis(NOW.isoformat())
        state = {"lastEffectiveCycle": {"at": NOW.isoformat(), "verification": "exact-bundle"},
                 "publisherHolds": {"casares.gob.ar": (NOW - timedelta(minutes=6)).isoformat()}}

        def fake(url, limit):
            return json.dumps(state if url == monitor.STATE else {}).encode()

        origin = "https://fixture.example.workers.dev"
        self.assertEqual(monitor.observe(now, origin, fetch=fake)["SourceHealthy"], 0)
        state["publisherHolds"]["casares.gob.ar"] = (NOW - timedelta(seconds=30)).isoformat()
        self.assertEqual(monitor.observe(now, origin, fetch=fake)["SourceHealthy"], 1)
        state["incidents"] = ["publisher-pacing-municipalidad"]
        self.assertEqual(monitor.observe(now, origin, fetch=fake)["SourceHealthy"], 0)
        self.assertEqual(monitor.observe(now, origin, fetch=fake)["CollectionHealthy"], 1)

    def test_mirror_rejects_stale_or_corrupt_data_and_uses_compare_and_swap(self):
        from base64 import b64encode
        body = b"fixture"
        content = sha256(body)
        expected = b64encode(content.digest()).decode("ascii")
        stamp = monitor.millis(NOW.isoformat())
        release = {**OLD, "confirmedAt": NOW.isoformat(), "backupSha256": content.hexdigest()}
        sdk = ModuleType("botocore.exceptions")
        sdk.BotoCoreError = type("BotoCoreError", (Exception,), {})
        sdk.ClientError = type("ClientError", (Exception,), {})
        with patch.dict(sys.modules, {"botocore.exceptions": sdk}):
            stale = Mock()
            stale.head_object.return_value = {"ETag": '"etag"', "Metadata": {"confirmed-millis": str(stamp + 1)}}
            self.assertFalse(monitor.mirror_release(stale, "fixture", release, fetch=Mock(side_effect=AssertionError)))
            stale.put_object.assert_not_called()
            synced = Mock()
            synced.head_object.side_effect = [{"ETag": '"etag"', "Metadata": {"confirmed-millis": str(stamp - 1)}},
                                               {"ChecksumSHA256": expected}]
            self.assertTrue(monitor.mirror_release(synced, "fixture", release, fetch=lambda *_: body))
            self.assertEqual(synced.put_object.call_args.kwargs["IfMatch"], '"etag"')
            corrupt = Mock()
            corrupt.head_object.return_value = {"ETag": '"etag"', "Metadata": {"confirmed-millis": str(stamp - 1)}}
            self.assertFalse(monitor.mirror_release(corrupt, "fixture", release, fetch=lambda *_: b"wrong"))
            corrupt.put_object.assert_not_called()
