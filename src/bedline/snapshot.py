"""Fetch, verify and describe the frozen snapshot.

Decision D9: the data files are never committed. This module rebuilds them
from PhysioNet and proves they are the same bytes the publisher released, by
checking each one against PhysioNet's own published SHA256SUMS.txt and against
the manifest committed in this repository. A mismatch aborts before anything
downstream reads a row.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from bedline.contract import (
    SNAPSHOT_ID,
    SOURCE_CHECKSUMS_URL,
    SOURCE_CITATION,
    SOURCE_DOI,
    SOURCE_LICENCE,
    SOURCE_URL,
    TABLES,
    SnapshotError,
    utc_now_iso,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_DIR = REPO_ROOT / "data" / "snapshot" / SNAPSHOT_ID
MANIFEST_PATH = SNAPSHOT_DIR / "manifest.json"

_CHUNK = 1 << 20


class FileRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    sha256: str
    bytes: int


class Manifest(BaseModel):
    """What this snapshot is, in enough detail to rebuild and credit it."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    source_url: str
    doi: str
    licence: str
    citation: str
    pulled_utc: str
    files: list[FileRecord]

    def record(self, name: str) -> FileRecord:
        for item in self.files:
            if item.name == name:
                return item
        raise SnapshotError(f"{name} is not in the manifest for {self.snapshot_id}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def published_checksums(*, url: str = SOURCE_CHECKSUMS_URL) -> dict[str, str]:
    """PhysioNet publishes SHA256SUMS.txt beside the data. Read it."""
    try:
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
            text = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise SnapshotError(f"could not read {url}: {exc}") from exc
    sums: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            sums[parts[1].strip()] = parts[0].strip()
    if not sums:
        raise SnapshotError(f"{url} held no checksums")
    return sums


def fetch(*, force: bool = False, checksums_url: str = SOURCE_CHECKSUMS_URL) -> Manifest:
    """Download the five tables, verify each against PhysioNet, write a manifest."""
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    published = published_checksums(url=checksums_url)

    records: list[FileRecord] = []
    for table in TABLES:
        name = f"{table}.csv.gz"
        target = SNAPSHOT_DIR / name
        if force or not target.exists():
            url = SOURCE_URL + name
            tmp = target.with_suffix(target.suffix + ".part")
            try:
                with urllib.request.urlopen(url, timeout=300) as response:  # noqa: S310
                    with tmp.open("wb") as out:
                        while chunk := response.read(_CHUNK):
                            out.write(chunk)
            except (urllib.error.URLError, TimeoutError) as exc:
                tmp.unlink(missing_ok=True)
                raise SnapshotError(f"could not download {url}: {exc}") from exc
            tmp.replace(target)

        digest = sha256_of(target)
        expected = published.get(name)
        if expected is None:
            raise SnapshotError(f"{name} is not listed in {checksums_url}")
        if digest != expected:
            target.unlink(missing_ok=True)
            raise SnapshotError(
                f"{name} does not match the checksum PhysioNet publishes "
                f"(got {digest[:12]}…, expected {expected[:12]}…); the file was removed"
            )
        records.append(FileRecord(name=name, sha256=digest, bytes=target.stat().st_size))

    manifest = Manifest(
        snapshot_id=SNAPSHOT_ID,
        source_url=SOURCE_URL,
        doi=SOURCE_DOI,
        licence=SOURCE_LICENCE,
        citation=SOURCE_CITATION,
        pulled_utc=utc_now_iso(),
        files=records,
    )
    write_manifest(manifest)
    return manifest


def write_manifest(manifest: Manifest) -> None:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest.model_dump(), indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )


def load_manifest(path: Path = MANIFEST_PATH) -> Manifest:
    if not path.exists():
        raise SnapshotError(
            f"no manifest at {path}. Run `uv run bedline snapshot` to fetch and verify "
            "the eICU-CRD demo."
        )
    return Manifest.model_validate_json(path.read_text(encoding="utf-8"))


def verify(*, manifest: Manifest | None = None) -> Manifest:
    """Hash every file and compare with the manifest. Raise on any difference."""
    manifest = manifest or load_manifest()
    for record in manifest.files:
        target = SNAPSHOT_DIR / record.name
        if not target.exists():
            raise SnapshotError(
                f"{record.name} is missing from {SNAPSHOT_DIR}. "
                "Run `uv run bedline snapshot` to fetch it."
            )
        size = target.stat().st_size
        if size != record.bytes:
            raise SnapshotError(f"{record.name} is {size} bytes, the manifest says {record.bytes}")
        digest = sha256_of(target)
        if digest != record.sha256:
            raise SnapshotError(
                f"{record.name} has checksum {digest[:12]}…, the manifest says "
                f"{record.sha256[:12]}…"
            )
    return manifest


def is_present() -> bool:
    """True when every file in the manifest is on disk. Does not hash them."""
    if not MANIFEST_PATH.exists():
        return False
    try:
        manifest = load_manifest()
    except SnapshotError:
        return False
    return all((SNAPSHOT_DIR / record.name).exists() for record in manifest.files)


def table_path(table: str) -> Path:
    path = SNAPSHOT_DIR / f"{table}.csv.gz"
    if not path.exists():
        raise SnapshotError(
            f"{path.name} is not in the snapshot. Run `uv run bedline snapshot` first."
        )
    return path


def read_rows(table: str) -> Iterator[dict[str, str]]:
    """Stream one table as dictionaries. Used by the plain-Python half of D8."""
    import csv

    with gzip.open(table_path(table), "rt", newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle)
