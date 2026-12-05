"""Prepare the public bundle and reproducible demo/source archives."""

import argparse
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.release_integrity import MANIFEST, make_manifest, sha256, verify_local


SOURCE_FILES = ".source-files.json"
PROJECT_FILES = {".gitignore", "LICENSE", "README.md", "edition.py", "package.json",
                 "SECURITY.md", "CHANGELOG.md"}
SOURCE_DIRS = {".github", "data", "docs", "scripts", "site", "tests"}
DEMO_LAUNCH_FILES = {
    "scripts/Abrir Casares News.cmd": "Abrir Casares News.cmd",
    "scripts/launch.py": "scripts/launch.py",
    "docs/START_HERE.md": "START_HERE.md",
}


def source_path(name):
    relative = PurePosixPath(name)
    if (not relative.parts or "\\" in name or ":" in name or relative.is_absolute()
            or ".." in relative.parts or relative.as_posix() != name):
        raise ValueError("Invalid source archive path")
    return relative


def included(name):
    path = source_path(name)
    return (name in PROJECT_FILES
            or path.parts[0] in SOURCE_DIRS
            and "__pycache__" not in path.parts
            and not path.name.casefold().startswith((".env", ".npmrc", "linkedin"))
            and path.suffix.casefold() not in {".pem", ".key", ".pyc", ".zip"})


def source_inventory(root):
    if (root / ".git").exists():
        listing = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z"]).decode("utf-8")
        names = listing.rstrip("\0").split("\0")
    elif (root / SOURCE_FILES).is_file():
        names = json.loads((root / SOURCE_FILES).read_bytes())
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise ValueError("Invalid source archive inventory")
    else:
        # Preserve packaging for older source exports with no inventory.
        names = [*PROJECT_FILES, *(item.relative_to(root).as_posix() for directory in SOURCE_DIRS
                                   for item in (root / directory).rglob("*") if item.is_file())]
    files = {name for name in names if included(name)}
    if not PROJECT_FILES <= files or not DEMO_LAUNCH_FILES.keys() <= files or "site/index.html" not in files:
        raise ValueError("Required source files are missing from the release inventory")
    return sorted(files)


def read_source(root, name):
    relative = source_path(name)
    path = root / relative
    if not path.is_file() or path.resolve() != root.resolve() / relative:
        raise ValueError(f"Missing or linked source archive file: {name}")
    return path.read_bytes()


def archive_file(archive, name, body):
    info = ZipInfo(name)
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, body, compress_type=ZIP_DEFLATED, compresslevel=9)


def check_zip(path):
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError(f"Archive failed its integrity check: {path.name}")


def package(site, out, *, root=ROOT):
    source_names = source_inventory(root)
    site_names = [name.removeprefix("site/") for name in source_names if name.startswith("site/")]
    public_names = {*site_names, "news.json", "LICENSE", "source.zip"}
    public = out / "public"
    if public.resolve() != out.resolve() / "public":
        raise ValueError("The publication directory must not be a link")
    existing = {item.relative_to(public).as_posix() for item in public.rglob("*") if item.is_file()}
    if not existing <= public_names | {MANIFEST}:
        raise ValueError("The publication directory contains extra files. Choose an empty output directory.")

    edition_bytes = read_source(site, "news.json")
    edition = json.loads(edition_bytes)
    if edition["version"] != 1 or not edition["articles"]:
        raise ValueError("A usable edition is needed for distribution")
    assets = {}
    for name in site_names:
        data = read_source(site, name)
        if data != read_source(root, f"site/{name}"):
            raise ValueError(f"Outdated asset {name}. Rebuild the edition first.")
        assets[name] = data

    out.mkdir(parents=True, exist_ok=True)
    source_name = "Casares-News-Final-Source.zip"
    demo_name = "Casares-News-Final-Demo.zip"
    # Complete and validate both archives and the public inventory before
    # replacing any files in an existing local output.
    stage = out.resolve() / f".staging-{uuid4().hex}"
    stage.mkdir()
    try:
        staged_public = stage / "public"
        staged_public.mkdir()
        for name, data in {**assets, "news.json": edition_bytes, "LICENSE": read_source(root, "LICENSE")}.items():
            target = staged_public / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        source = stage / source_name
        with ZipFile(source, "w") as archive:
            for name in source_names:
                archive_file(archive, name, read_source(root, name))
            archive_file(archive, SOURCE_FILES, (json.dumps(source_names) + "\n").encode("utf-8"))
        check_zip(source)
        shutil.copyfile(source, staged_public / "source.zip")
        manifest = make_manifest(staged_public, public_names, edition)
        (staged_public / MANIFEST).write_bytes(manifest)
        identity = edition.get("deployment") or {}
        verify_local(staged_public, sha256(manifest), identity.get("commit"), identity.get("digest"))

        demo = stage / demo_name
        with ZipFile(demo, "w") as archive:
            for name in sorted(public_names | {MANIFEST}):
                archive_file(archive, name, (staged_public / name).read_bytes())
            for source_pathname, archive_path in sorted(DEMO_LAUNCH_FILES.items()):
                archive_file(archive, archive_path, read_source(root, source_pathname))
        check_zip(demo)

        # Manifest last, so readers detecting mixed files reject them.
        for name in [*sorted(public_names), MANIFEST]:
            destination = public / name
            if destination.resolve() != public.resolve() / name:
                raise ValueError("Linked output file in release directory")
            destination.parent.mkdir(parents=True, exist_ok=True)
            (staged_public / name).replace(destination)
        source.replace(out / source_name)
        demo.replace(out / demo_name)
    finally:
        if stage.resolve() != stage:
            raise ValueError("The staging directory no longer points to the created directory")
        shutil.rmtree(stage)

    return sha256(manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=ROOT / "dist")
    parser.add_argument("--out", type=Path, default=ROOT / ".preview" / "release")
    args = parser.parse_args()
    try:
        manifest = package(args.site, args.out)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(f"Static site and verified archives: {args.out.resolve()}")
    print(f"Release manifest SHA-256: {manifest}")


if __name__ == "__main__":
    main()
