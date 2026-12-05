"""Seal a bounded set of public files and verify it against a trusted digest."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re


MANIFEST = "release-manifest.json"
REQUIRED_PUBLIC = {"index.html", "news.json", "LICENSE", "source.zip"}
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 100


def sha256(body):
    return hashlib.sha256(body).hexdigest()


def public_path(name):
    if (not isinstance(name, str) or len(name) > 240
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", name)
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or name == MANIFEST):
        raise ValueError("Invalid public release path")
    return PurePosixPath(name)


def read_public(root, name):
    relative = PurePosixPath(MANIFEST) if name == MANIFEST else public_path(name)
    path = root / relative
    if not path.is_file() or path.resolve() != root.resolve() / relative:
        raise ValueError(f"Missing or linked public file: {name}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"Public file exceeds verification limit: {name}")
    return path.read_bytes()


def make_manifest(root, names, edition):
    deployment = edition.get("deployment") or {}
    manifest = {
        "version": 1,
        "commit": deployment.get("commit"),
        "editionDigest": deployment.get("digest"),
        "files": {name: sha256(read_public(root, name)) for name in sorted(names)},
    }
    return (json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def verify_manifest(read, expected, commit, edition_digest, *, exact_names=None):
    """Return the edition's verified bytes after comparing every listed resource."""
    if not re.fullmatch(r"[a-f0-9]{64}", expected or ""):
        raise ValueError("Expected release manifest SHA-256 is required")
    body = read(MANIFEST)
    if sha256(body) != expected:
        raise ValueError("Public release manifest does not match the expected candidate")
    manifest = json.loads(body)
    if (not isinstance(manifest, dict) or manifest.get("version") != 1
            or manifest.get("commit") != commit or manifest.get("editionDigest") != edition_digest):
        raise ValueError("Public release identity does not match the expected candidate")
    files = manifest.get("files")
    if not isinstance(files, dict) or len(files) > MAX_FILES or not REQUIRED_PUBLIC <= files.keys():
        raise ValueError("Invalid public release inventory")
    if exact_names is not None and set(files) | {MANIFEST} != set(exact_names):
        raise ValueError("Local release inventory does not match its manifest")
    for name, checksum in files.items():
        public_path(name)
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError(f"Invalid checksum for public file: {name}")

    edition = None
    for name, checksum in files.items():
        payload = read(name)
        if len(payload) > MAX_FILE_BYTES or sha256(payload) != checksum:
            raise ValueError(f"Public file differs from the expected candidate: {name}")
        if name == "news.json":
            edition = payload
    return edition


def verify_local(root, expected, commit, edition_digest):
    root = Path(root).resolve()
    return verify_manifest(
        lambda name: read_public(root, name), expected, commit, edition_digest,
        exact_names={path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()},
    )
