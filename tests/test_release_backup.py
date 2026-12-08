"""Release retention, storage faults and offline recovery of exact bytes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import sqlite3
from unittest import TestCase
from uuid import uuid4

from edition import read_json, seed_state
from scripts import production, release_backup as backup
from scripts.release_integrity import MANIFEST, make_manifest, sha256


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 7, 23, 55, tzinfo=timezone.utc)


class ReleaseBackupTests(TestCase):
    def setUp(self):
        self.root = ROOT / ".cache" / f"release-backup-{uuid4().hex}"
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)
        self.database = self.root / "backups.sqlite"
        sources, seed, agenda = (
            read_json(ROOT / "data" / name) for name in ("sources.json", "seed.json", "agenda.json")
        )
        self.snapshot = production.build_candidate(sources, production.authorized_sources(sources), seed,
                                                   agenda, seed_state(sources, seed), NOW)

    def bundle(self, number):
        directory = self.root / f"bundle-{number}"
        directory.mkdir()
        snapshot = deepcopy(self.snapshot)
        commit, digest = f"{number:040x}", production.public_hash(snapshot)
        snapshot["deployment"] = {"commit": commit, "digest": digest, "hasLive": False,
                                  "publishedAt": (NOW + timedelta(minutes=number)).isoformat()}
        payload = {"index.html": b"test index", "news.json": json.dumps(snapshot).encode(),
                   "LICENSE": b"test license", "source.zip": b"test source", "assets/app.mjs": b"test asset"}
        for name, data in payload.items():
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = make_manifest(directory, payload, snapshot)
        (directory / MANIFEST).write_bytes(manifest)
        return directory, backup.Anchor(sha256(manifest), commit, digest)

    def output(self, name, anchor):
        path = self.root / name
        backup.restore(self.database, path, anchor)
        return {item.relative_to(path).as_posix(): item.read_bytes() for item in path.rglob("*") if item.is_file()}

    def test_retains_two_latest_exact_bundles_and_never_writes_state(self):
        old, middle, newest = [self.bundle(i) for i in range(1, 4)]
        durable_state = self.root / "state.json"
        durable_state.write_bytes(b"fixture durable collector state")
        for original, anchor in (old, middle, newest):
            self.assertTrue(backup.store(self.database, original, anchor))
        self.assertFalse(backup.store(self.database, *newest))
        removed = self.root / "removed"
        with self.assertRaisesRegex(ValueError, "missing"):
            backup.restore(self.database, removed, old[1])
        self.assertFalse(removed.exists())
        with self.assertRaisesRegex(ValueError, "strictly newer"):
            backup.store(self.database, *old)
        for label, (original, anchor) in (("previous", middle), ("latest", newest)):
            expected = {item.relative_to(original).as_posix(): item.read_bytes()
                        for item in original.rglob("*") if item.is_file()}
            self.assertEqual(self.output(label, anchor), expected)
        self.assertEqual(durable_state.read_bytes(), b"fixture durable collector state")
        self.assertLessEqual(self.database.stat().st_size, backup.PAGE_SIZE * backup.MAX_PAGES)

    def test_failed_rotation_cannot_erase_previous_bundles(self):
        first, second, third = [self.bundle(i) for i in range(1, 4)]
        backup.store(self.database, *first)
        backup.store(self.database, *second)
        with closing(sqlite3.connect(self.database)) as database, database:
            database.execute("""CREATE TRIGGER simulated_storage_failure BEFORE INSERT ON releases
                                BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated storage failure"):
            backup.store(self.database, *third)
        self.assertIn(MANIFEST, self.output("first-still-there", first[1]))
        self.assertIn(MANIFEST, self.output("second-still-there", second[1]))

    def test_concurrent_backup_of_the_same_publication_rotates_once(self):
        first, second, newest = [self.bundle(i) for i in range(1, 4)]
        backup.store(self.database, *first)
        backup.store(self.database, *second)
        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(backup.store, self.database, *newest) for _ in range(2)]
            self.assertEqual(sorted(item.result(timeout=10) for item in attempts), [False, True])
        self.assertIn(MANIFEST, self.output("second-still-there", second[1]))
        self.assertIn(MANIFEST, self.output("latest-single", newest[1]))

    def test_tampered_bytes_and_self_consistent_replacement_refuse_restore(self):
        first, second = [self.bundle(i) for i in range(1, 3)]
        backup.store(self.database, *first)
        _, other_bytes = backup.capture(*second)
        with closing(sqlite3.connect(self.database)) as database, database:
            database.execute("UPDATE releases SET archive = ?, archive_sha = ? WHERE manifest = ?",
                             (other_bytes, sha256(other_bytes), first[1].manifest))
        output = self.root / "tampered"
        with self.assertRaisesRegex(ValueError, "manifest"):
            backup.restore(self.database, output, first[1])
        self.assertFalse(output.exists())
        with self.assertRaisesRegex(ValueError, "manifest"):
            backup.store(self.database, *second)

    def test_backup_capture_is_reproducible_and_rejects_loose_files(self):
        directory, anchor = self.bundle(1)
        self.assertEqual(backup.capture(directory, anchor), backup.capture(directory, anchor))
        (directory / "unexpected.txt").write_bytes(b"not part of the public manifest")
        with self.assertRaisesRegex(ValueError, "inventory"):
            backup.store(self.database, directory, anchor)
        self.assertFalse(self.database.exists())

    def test_restore_refuses_existing_output_and_requires_the_edition_anchor(self):
        directory, anchor = self.bundle(1)
        backup.store(self.database, directory, anchor)
        wrong = anchor._replace(commit="f" * 40)
        output = self.root / "wrong-commit"
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            backup.restore(self.database, output, wrong)
        self.assertFalse(output.exists())
        with self.assertRaises(FileExistsError):
            backup.restore(self.database, directory, anchor)
        self.assertEqual((directory / "assets/app.mjs").read_bytes(), b"test asset")

    def test_portable_inventory_rejects_case_and_prefix_collision(self):
        for bad in (("a", "A"), ("assets", "assets/a.js"), ("dir/CON.txt",), ("folder/a.",), ("../state.json",)):
            with self.subTest(names=bad), self.assertRaises(ValueError):
                backup.portable_names(bad)
