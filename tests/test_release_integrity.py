import hashlib
import json
import os
from pathlib import Path
import shutil
from unittest import TestCase, mock
from uuid import uuid4
from zipfile import ZipFile

from edition import SourceError
from scripts import package_release, production
from scripts.release_integrity import MANIFEST, make_manifest, sha256, verify_local, verify_manifest


COMMIT = "a" * 40
DIGEST = "b" * 64
PARENT = "f" * 40


class ReleaseIntegrityTest(TestCase):
    def setUp(self):
        self.scratch = Path.cwd() / ".cache" / f"release-test-{uuid4().hex}"
        self.scratch.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.scratch)

    def fixture(self, root, title):
        snapshot = {"deployment": {"commit": COMMIT, "digest": DIGEST}, "articles": [{"title": title}]}
        files = {
            "index.html": f"<title>Casares News</title><h1>{title}</h1>".encode(),
            "assets/app.mjs": title.encode(),
            "news.json": json.dumps(snapshot).encode(),
            "LICENSE": b"license",
            "source.zip": b"source",
        }
        for name, body in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        manifest = make_manifest(root, files.keys(), snapshot)
        (root / MANIFEST).write_bytes(manifest)
        return sha256(manifest), files["news.json"]

    def test_rejects_a_coherent_older_package_and_mixed_or_missing_bytes(self):
        older = self.scratch / "older"
        current = self.scratch / "current"
        self.fixture(older, "previous")
        expected, edition = self.fixture(current, "candidate")
        self.assertEqual(verify_local(current, expected, COMMIT, DIGEST), edition)
        with self.assertRaisesRegex(ValueError, "expected candidate"):
            verify_local(older, expected, COMMIT, DIGEST)
        shutil.copyfile(older / "index.html", current / "index.html")
        with self.assertRaisesRegex(ValueError, "index.html"):
            verify_local(current, expected, COMMIT, DIGEST)
        self.fixture(current, "candidate")
        (current / "assets/app.mjs").unlink()
        with self.assertRaisesRegex(ValueError, "inventory"):
            verify_local(current, expected, COMMIT, DIGEST)

    def test_public_verifier_rejects_tampered_news_bytes(self):
        expected, edition = self.fixture(self.scratch, "candidate")
        (self.scratch / "news.json").write_bytes(edition + b"\n")

        def read(url, headers, *, limit):
            name = url.removeprefix(production.PUBLIC_URL) or "index.html"
            return 200, {}, (self.scratch / name).read_bytes()

        with mock.patch.object(production, "fetch", side_effect=read), \
                mock.patch.object(production, "validate_snapshot"):
            with self.assertRaisesRegex(ValueError, "news.json"):
                production.verify_public_bundle(COMMIT, DIGEST, expected)

    def test_public_verifier_distinguishes_missing_file_from_unavailable_probe(self):
        expected, _ = self.fixture(self.scratch, "candidate")
        for status, error in ((404, ValueError), (410, ValueError), (503, SourceError)):
            with self.subTest(status=status), mock.patch.object(
                production, "fetch", side_effect=[(200, {}, (self.scratch / MANIFEST).read_bytes()), (status, {}, b"")],
            ):
                with self.assertRaisesRegex(error, str(status)):
                    production.verify_public_bundle(COMMIT, DIGEST, expected)

    def test_manifest_requires_an_independent_digest_and_safe_inventory(self):
        files = {name: "0" * 64 for name in ("index.html", "news.json", "LICENSE", "source.zip", "../outside")}
        manifest = json.dumps({"version": 1, "commit": COMMIT, "editionDigest": DIGEST, "files": files}).encode()

        def read(path):
            self.assertEqual(path, MANIFEST)
            return manifest

        with self.assertRaisesRegex(ValueError, "Invalid public release path"):
            verify_manifest(read, sha256(manifest), COMMIT, DIGEST)
        with self.assertRaisesRegex(ValueError, "Expected release manifest"):
            verify_manifest(read, None, COMMIT, DIGEST)

    def test_register_does_not_write_over_a_collection_that_has_moved(self):
        with mock.patch.object(production, "verify_local", return_value=b"{}"), \
                mock.patch.object(production, "expect_edition"), \
                mock.patch.object(production, "load_checkpoint", return_value=("e" * 40, {})), \
                mock.patch.object(production, "save_checkpoint") as write:
            with self.assertRaisesRegex(ValueError, "Checkpoint moved"):
                production.register_release(Path("fixture"), PARENT, COMMIT, DIGEST, "c" * 64)
        write.assert_not_called()

    def test_reconcile_lost_confirmation_only_after_an_exact_read(self):
        manifest = "c" * 64
        pending = {"commit": COMMIT, "digest": DIGEST, "manifestSha256": manifest, "checkpoint": PARENT,
                   "run": "30", "attempt": "1"}
        old = {"commit": "d" * 40, "digest": "d" * 64}
        saved = {"pendingRelease": pending, "lastVerifiedPublication": old}
        current = {"deployment": {"commit": COMMIT, "digest": DIGEST, "publishedAt": "2026-12-07T23:13:24Z"}}
        observe = mock.Mock()
        with mock.patch.object(production, "verify_public_bundle", side_effect=ValueError("mixed assets")):
            preserved, _, probe = production.reconcile_release(saved, current, observe)
        self.assertEqual(probe, "mismatch")
        self.assertEqual(preserved["lastVerifiedPublication"], old)
        self.assertIn("pendingRelease", preserved)
        with mock.patch.object(production, "verify_public_bundle", return_value=current) as verify:
            confirmed, _, probe = production.reconcile_release(saved, current, observe)
        self.assertEqual(probe, "confirmed")
        verify.assert_called_once_with(COMMIT, DIGEST, manifest)
        self.assertFalse("pendingRelease" in confirmed)
        self.assertEqual(confirmed["lastVerifiedPublication"], current["deployment"])
        self.assertEqual(confirmed["edition"], current)
        self.assertEqual(confirmed["confirmedRelease"]["manifestSha256"], manifest)
        self.assertIn("pendingRelease", saved)

    def test_exact_package_contains_expected_members_and_stable_zip_metadata(self):
        root = self.scratch / "src"
        site = self.scratch / "dist"
        source_names = {*package_release.PROJECT_FILES, *package_release.DEMO_LAUNCH_FILES, "site/index.html"}
        for name in source_names:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf-8")
        (root / ".source-files.json").write_text(json.dumps(sorted(source_names)), encoding="utf-8")
        (root / "site" / "untracked.html").write_text("exclude this file", encoding="utf-8")
        site.mkdir()
        shutil.copyfile(root / "site/index.html", site / "index.html")
        (site / "news.json").write_text(json.dumps({"version": 1, "articles": [{"title": "Fixture"}]}), encoding="utf-8")
        first = self.scratch / "first"
        second = self.scratch / "second"
        before = package_release.package(site, first, root=root)
        os.utime(root / "site/index.html", (1_000_000_000, 1_000_000_000))
        after = package_release.package(site, second, root=root)
        self.assertEqual(before, after)
        for archive_name in ("Casares-News-Final-Source.zip", "Casares-News-Final-Demo.zip"):
            self.assertEqual(hashlib.sha256((first / archive_name).read_bytes()).digest(),
                             hashlib.sha256((second / archive_name).read_bytes()).digest())
        with ZipFile(first / "Casares-News-Final-Source.zip") as archive:
            self.assertEqual(set(archive.namelist()), source_names | {".source-files.json"})
        self.assertIsInstance(verify_local(second / "public", after, None, None), bytes)
        (second / "public" / "untracked.html").write_text("unaccounted", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "extra files"):
            package_release.package(site, second, root=root)
