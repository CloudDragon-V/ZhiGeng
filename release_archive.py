"""Publish verified portable packages to the local release directory."""
from pathlib import Path
import hashlib
import json
import re
import shutil

DEFAULT_RELEASE_ROOT = Path(__file__).resolve().parent / "releases"


def archive_release(archive, version, report=None, release_root=DEFAULT_RELEASE_ROOT):
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-.][A-Za-z0-9]+)*", version):
        raise ValueError("Invalid release version")
    archive = Path(archive).resolve()
    folder = Path(release_root).resolve() / "版本归档" / version
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / archive.name
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if report and report.get("sha256") and report["sha256"] != digest:
        raise RuntimeError("Package does not match its verification report")
    if destination.exists():
        with destination.open("rb") as stream:
            old_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if old_digest != digest:
            backup = destination.with_name(destination.stem + "-" + old_digest[:10] + destination.suffix)
            if not backup.exists():
                shutil.copy2(destination, backup)
    if archive != destination.resolve():
        shutil.copy2(archive, destination)
    with destination.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise RuntimeError("Archived package verification failed")
    (folder / "SHA256.txt").write_text(digest + "  " + destination.name + "\n", encoding="utf-8")
    if report:
        published = dict(report, archive=str(destination), release_root=str(Path(release_root).resolve()))
        (folder / "验证报告.json").write_text(json.dumps(published, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination
