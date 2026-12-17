"""The snapshot must be the bytes PhysioNet released, or nothing runs."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from bedline import snapshot
from bedline.contract import SNAPSHOT_ID, SOURCE_DOI, SnapshotError
from tests.support import requires_snapshot


def _sample_manifest() -> snapshot.Manifest:
    return snapshot.Manifest(
        snapshot_id=SNAPSHOT_ID,
        source_url="https://physionet.org/files/eicu-crd-demo/2.0/",
        doi=SOURCE_DOI,
        licence="Open Data Commons Open Database License (ODbL) v1.0",
        citation="Johnson, A., Pollard, T., Badawi, O., & Raffa, J. (2019).",
        pulled_utc="2026-12-16T00:00:00+00:00",
        files=[snapshot.FileRecord(name="patient.csv.gz", sha256="ab" * 32, bytes=10)],
    )


class ManifestSchema(unittest.TestCase):
    def test_an_unknown_field_is_refused_not_ignored(self):
        payload = json.loads(_sample_manifest().model_dump_json())
        payload["licence_"] = "typo"
        with self.assertRaises(Exception) as caught:
            snapshot.Manifest.model_validate(payload)
        self.assertIn("licence_", str(caught.exception))

    def test_a_missing_field_is_refused(self):
        payload = json.loads(_sample_manifest().model_dump_json())
        del payload["doi"]
        with self.assertRaises(Exception):
            snapshot.Manifest.model_validate(payload)

    def test_asking_for_a_file_the_manifest_does_not_hold_raises(self):
        with self.assertRaises(SnapshotError) as caught:
            _sample_manifest().record("lab.csv.gz")
        self.assertIn("lab.csv.gz", str(caught.exception))

    def test_a_missing_manifest_names_the_command_that_makes_one(self):
        with self.assertRaises(SnapshotError) as caught:
            snapshot.load_manifest(Path("/nonexistent/manifest.json"))
        self.assertIn("bedline snapshot", str(caught.exception))


class AlteredBytes(unittest.TestCase):
    """One changed byte must abort the load, not warn and continue."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.original_dir = snapshot.SNAPSHOT_DIR
        snapshot.SNAPSHOT_DIR = self.tmp
        self.addCleanup(setattr, snapshot, "SNAPSHOT_DIR", self.original_dir)
        self.payload = b"patientunitstayid,age\n141168,64\n"
        (self.tmp / "patient.csv.gz").write_bytes(self.payload)
        self.manifest = snapshot.Manifest(
            snapshot_id=SNAPSHOT_ID,
            source_url="https://physionet.org/files/eicu-crd-demo/2.0/",
            doi=SOURCE_DOI,
            licence="ODbL 1.0",
            citation="…",
            pulled_utc="2026-12-16T00:00:00+00:00",
            files=[
                snapshot.FileRecord(
                    name="patient.csv.gz",
                    sha256=snapshot.sha256_of(self.tmp / "patient.csv.gz"),
                    bytes=len(self.payload),
                )
            ],
        )

    def test_an_untouched_file_verifies(self):
        snapshot.verify(manifest=self.manifest)

    def test_one_altered_byte_raises(self):
        altered = bytearray(self.payload)
        altered[-2] = altered[-2] ^ 0x01  # 64 -> 65, same length
        (self.tmp / "patient.csv.gz").write_bytes(bytes(altered))
        with self.assertRaises(SnapshotError) as caught:
            snapshot.verify(manifest=self.manifest)
        self.assertIn("checksum", str(caught.exception))
        self.assertIn("patient.csv.gz", str(caught.exception))

    def test_a_truncated_file_is_caught_by_size_first(self):
        (self.tmp / "patient.csv.gz").write_bytes(self.payload[:-3])
        with self.assertRaises(SnapshotError) as caught:
            snapshot.verify(manifest=self.manifest)
        self.assertIn("bytes", str(caught.exception))

    def test_a_missing_file_names_the_command_that_fetches_it(self):
        (self.tmp / "patient.csv.gz").unlink()
        with self.assertRaises(SnapshotError) as caught:
            snapshot.verify(manifest=self.manifest)
        self.assertIn("bedline snapshot", str(caught.exception))


class PublishedChecksums(unittest.TestCase):
    def test_an_empty_checksum_file_raises(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        empty = tmp / "SHA256SUMS.txt"
        empty.write_text("", encoding="utf-8")
        with self.assertRaises(SnapshotError):
            snapshot.published_checksums(url=empty.as_uri())

    def test_a_checksum_file_parses_into_name_to_digest(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        sums = tmp / "SHA256SUMS.txt"
        sums.write_text("ab12  patient.csv.gz\ncd34  lab.csv.gz\n", encoding="utf-8")
        parsed = snapshot.published_checksums(url=sums.as_uri())
        self.assertEqual(parsed, {"patient.csv.gz": "ab12", "lab.csv.gz": "cd34"})


@requires_snapshot
class TheRealSnapshot(unittest.TestCase):
    def test_every_file_matches_the_committed_manifest(self):
        manifest = snapshot.verify()
        self.assertEqual(manifest.snapshot_id, SNAPSHOT_ID)
        self.assertEqual(manifest.doi, SOURCE_DOI)
        self.assertTrue(manifest.files)

    def test_the_manifest_covers_every_table_the_contract_names(self):
        from bedline.contract import TABLES

        manifest = snapshot.load_manifest()
        names = {record.name for record in manifest.files}
        self.assertEqual(names, {f"{table}.csv.gz" for table in TABLES})

    def test_the_manifest_records_the_licence_and_the_citation(self):
        manifest = snapshot.load_manifest()
        self.assertIn("ODbL", manifest.licence)
        self.assertIn("eICU", manifest.citation)


if __name__ == "__main__":
    unittest.main()
