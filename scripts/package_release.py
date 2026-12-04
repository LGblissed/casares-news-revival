"""Prepare a static site and a matching source archive for distribution."""

import argparse
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def write_archive(path, files, base):
    with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for item in sorted(files):
            if not item.resolve().is_relative_to(base.resolve()):
                raise ValueError("Archive file leaves its source directory")
            archive.write(item, item.relative_to(base).as_posix())
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("Archive failed its integrity check")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=ROOT / "dist")
    parser.add_argument("--out", type=Path, default=ROOT / ".preview" / "release")
    args = parser.parse_args()
    public = args.out / "public"
    edition = json.loads((args.site / "news.json").read_text(encoding="utf-8"))
    if edition["version"] != 1 or not edition["articles"]:
        parser.error("A usable edition is needed for distribution")
    # Package only generated public files that have a source counterpart,
    # plus the snapshot. Local logs, caches and configuration stay outside.
    site_paths = [path.relative_to(ROOT / "site") for path in (ROOT / "site").rglob("*") if path.is_file()]
    for path in (*site_paths, Path("news.json")):
        origin = args.site / path
        if not origin.resolve().is_relative_to(args.site.resolve()):
            parser.error("A public asset leaves the build directory")
        if path != Path("news.json") and origin.read_bytes() != (ROOT / "site" / path).read_bytes():
            parser.error(f"Outdated asset {path}. Rebuild the edition first.")
        target = public / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, target)
    shutil.copyfile(ROOT / "LICENSE", public / "LICENSE")

    project_files = [".gitignore", "LICENSE", "README.md", "edition.py", "package.json",
                     "SECURITY.md", "CHANGELOG.md"]
    demo_launch_files = {
        "scripts/Abrir Casares News.cmd": "Abrir Casares News.cmd",
        "scripts/launch.py": "scripts/launch.py",
        "docs/START_HERE.md": "START_HERE.md",
    }
    files = [ROOT / name for name in project_files]
    for directory in (".github", "data", "docs", "scripts", "site", "tests"):
        files.extend(
            item for item in (ROOT / directory).rglob("*")
            if item.is_file() and "__pycache__" not in item.parts
            and not item.name.startswith((".env", ".npmrc"))
            and not item.name.casefold().startswith("linkedin")
            and item.suffix not in {".pem", ".key", ".pyc", ".zip"}
        )
    source = args.out / "Casares-News-Final-Source.zip"
    write_archive(source, files, ROOT)
    shutil.copyfile(source, public / "source.zip")
    public_files = [public / path for path in (*site_paths, Path("news.json"), Path("LICENSE"), Path("source.zip"))]
    if set(path for path in public.rglob("*") if path.is_file()) != set(public_files):
        parser.error("The publication directory contains extra files. Choose an empty output directory.")
    demo = args.out / "Casares-News-Final-Demo.zip"
    with ZipFile(demo, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for item in sorted(public_files):
            archive.write(item, item.relative_to(public).as_posix())
        for source_path, archive_path in demo_launch_files.items():
            archive.write(ROOT / source_path, archive_path)
    with ZipFile(demo) as archive:
        if archive.testzip() is not None:
            raise ValueError("Demo archive failed its integrity check")
    print(f"Static site and verified archives: {args.out.resolve()}")


if __name__ == "__main__":
    main()
