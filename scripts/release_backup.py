"""Bounded local storage and byte-exact restore for two verified Pages releases."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import NamedTuple
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from scripts.production import expect_edition
from scripts.release_integrity import MANIFEST, MAX_FILE_BYTES, MAX_FILES, public_path, sha256, verify_local, verify_manifest


CAPACITY = 2
MAX_BUNDLE_BYTES = 2 * 1024 * 1024
PAGE_SIZE = 4096
MAX_PAGES = 2048
STORE_ID = 0x434E5242
RESERVED_PATH = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)", re.I)


class Anchor(NamedTuple):
    manifest: str
    commit: str
    digest: str


def portable_names(names):
    names = tuple(names)
    keys = {name.casefold() for name in names}
    if len(names) > MAX_FILES + 1 or len(keys) != len(names):
        raise ValueError("Backup inventory is too large or has colliding names")
    for name in names:
        path = Path(MANIFEST) if name == MANIFEST else public_path(name)
        if any(part.endswith(".") or RESERVED_PATH.match(part) for part in path.parts):
            raise ValueError("Backup contains a path unavailable on Windows")
        if any(parent.as_posix().casefold() in keys for parent in path.parents):
            raise ValueError("Backup inventory uses a file as a parent directory")
    return names


def checked_payload(blob, anchor):
    if (not isinstance(blob, bytes) or len(blob) > MAX_BUNDLE_BYTES
            or not all(isinstance(value, str) and re.fullmatch(rf"[a-f0-9]{{{size}}}", value)
                       for value, size in zip(anchor, (64, 40, 64)))):
        raise ValueError("Backup exceeds its bound or lacks an independent release anchor")
    with ZipFile(BytesIO(blob)) as archive:
        members = archive.infolist()
        names = portable_names(item.filename for item in members)
        if (sum(item.file_size for item in members) > MAX_BUNDLE_BYTES
                or any(item.compress_type != ZIP_STORED or item.file_size > MAX_FILE_BYTES
                       or (item.external_attr >> 16) & 0o170000 != 0o100000 for item in members)):
            raise ValueError("Backup must contain only bounded, uncompressed file bytes")
        edition = verify_manifest(archive.read, *anchor, exact_names=names)
        identity = expect_edition(json.loads(edition), anchor.commit, anchor.digest)["deployment"]
        timestamp = datetime.fromisoformat(identity["publishedAt"])
        if timestamp.tzinfo is None:
            raise ValueError("Backup publication timestamp must be timezone-aware")
        published = timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
        return published, {name: archive.read(name) for name in names}


def capture(root, anchor):
    if not root.is_dir():
        raise ValueError("Backup input must be a sealed public directory")
    root = root.resolve()
    names = portable_names(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    blob = BytesIO()
    size = 0
    with ZipFile(blob, "w", compression=ZIP_STORED) as archive:
        for name in sorted(names):
            file = root / name
            if file.resolve() != file:
                raise ValueError("Backup input contains a linked file")
            with file.open("rb") as stream:
                body = stream.read(MAX_FILE_BYTES + 1)
            size += len(body)
            if len(body) > MAX_FILE_BYTES or size > MAX_BUNDLE_BYTES:
                raise ValueError("Backup input exceeds its bound")
            member = ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100600 << 16
            archive.writestr(member, body)
    data = blob.getvalue()
    published, _ = checked_payload(data, anchor)
    return published, data


def materialize(blob, output, anchor):
    """Write a verified copy into a fresh directory."""
    _, files = checked_payload(blob, anchor)
    output.mkdir(parents=True)
    for name, body in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


def validate_database(connection):
    if (connection.execute("PRAGMA application_id").fetchone()[0] != STORE_ID
            or connection.execute("PRAGMA user_version").fetchone()[0] != 1
            or connection.execute("PRAGMA page_size").fetchone()[0] != PAGE_SIZE
            or connection.execute("PRAGMA page_count").fetchone()[0] > MAX_PAGES):
        raise ValueError("Backup database identity or size differs")


def validate_record(row, anchor):
    manifest, source, digest, published, checksum, blob = row
    if (manifest, source, digest) != anchor or sha256(blob) != checksum:
        raise ValueError("Backup release record is inconsistent")
    bundle_time, files = checked_payload(blob, anchor)
    if bundle_time != published:
        raise ValueError("Backup publication timestamp differs from its bundle")
    return files


def store(database, source, anchor):
    published, blob = capture(source, anchor)
    with closing(sqlite3.connect(database, timeout=2)) as connection, connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute(f"PRAGMA page_size={PAGE_SIZE}")
        connection.execute("PRAGMA synchronous=FULL")
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        if mode != "delete":
            raise ValueError("Backup database requires bounded rollback journaling")
        connection.execute("BEGIN IMMEDIATE")
        if (connection.execute("PRAGMA application_id").fetchone()[0] == 0
                and connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 0):
            connection.execute(f"PRAGMA application_id={STORE_ID}")
            connection.execute("PRAGMA user_version=1")
            connection.execute(f"""CREATE TABLE releases (
                manifest TEXT PRIMARY KEY, source_commit TEXT NOT NULL, edition_digest TEXT NOT NULL,
                published TEXT NOT NULL UNIQUE, archive_sha TEXT NOT NULL, archive BLOB NOT NULL
                CHECK (length(archive) <= {MAX_BUNDLE_BYTES})
            )""")
        validate_database(connection)
        connection.execute(f"PRAGMA max_page_count={MAX_PAGES}")
        rows = connection.execute("SELECT * FROM releases ORDER BY published DESC LIMIT ?", (CAPACITY + 1,)).fetchall()
        if len(rows) > CAPACITY:
            raise ValueError("Backup database contains too many releases")
        for row in rows:
            validate_record(row, anchor if row[0] == anchor.manifest else Anchor(*row[:3]))
        if any(row[0] == anchor.manifest for row in rows):
            return False
        if rows and published <= rows[0][3]:
            raise ValueError("Backup rotation requires a strictly newer verified publication")
        if len(rows) == CAPACITY:
            connection.execute("DELETE FROM releases WHERE manifest=?", (rows[-1][0],))
        connection.execute("INSERT INTO releases VALUES (?, ?, ?, ?, ?, ?)",
                           (*anchor, published, sha256(blob), blob))
        return True


def restore(database, output, anchor):
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        validate_database(connection)
        row = connection.execute("SELECT * FROM releases WHERE manifest=?", (anchor.manifest,)).fetchone()
    if row is None:
        raise ValueError("Requested anchored backup is missing")
    files = validate_record(row, anchor)
    output.mkdir(exist_ok=False)
    for name in [*sorted(set(files) - {MANIFEST}), MANIFEST]:
        file = output / name
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("xb") as stream:
            stream.write(files[name])
    verify_local(output, *anchor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("store", "restore"))
    parser.add_argument("database", type=Path)
    parser.add_argument("directory", type=Path, help="sealed public input or fresh restore output")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    anchor = Anchor(args.manifest_sha256, args.commit, args.digest)
    try:
        if args.mode == "store":
            stored = store(args.database, args.directory, anchor)
            print("Stored verified release." if stored else "Verified release already present.")
        else:
            restore(args.database, args.directory, anchor)
            print("Restored exact Pages bytes to a fresh local directory.")
    except (BadZipFile, ValueError, KeyError, TypeError, OSError, sqlite3.DatabaseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
