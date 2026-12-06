import tempfile
import unittest

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from backend.services.plex_archive_inventory import (
    discover_archive_media,
    ensure_archive_inventory,
)
from backend.services.plex_completion import CompletionBlocked
from backend.services.plex_jd2_evidence import normalize_job
from backend.services.plex_repository import StoredSubmission


class ArchiveInventoryTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        sid = uuid4()
        self.staging = self.root / str(sid)
        self.staging.mkdir()

        self.first = self.staging / "Show.S01E01.mkv"
        self.second = self.staging / "Show.S01E02.mkv"

        self.first.write_bytes(b"episode one")
        self.second.write_bytes(b"episode two")

        self.submission = StoredSubmission(
            submission_id=sid,
            library="TV",
            name="Example",
            destination=self.staging,
            jd2_job_id=42,
            outcome="succeeded",
            message="Accepted",
            known_download_ids=frozenset({10}),
            contains_archives=True,
            created_at=datetime.now(timezone.utc),
            completed_at=None,
            jd2_removed_at=None,
        )

        self.snapshot = normalize_job(
            self.staging,
            42,
            downloads=[{
                "uuid": 10,
                "jobUUID": 42,
                "packageUUID": 100,
                "name": "season.rar",
                "finished": True,
                "extractionStatus": "SUCCESSFUL",
            }],
            grabbed=[],
            packages=[{
                "uuid": 100,
                "saveTo": str(self.staging),
                "childCount": 1,
            }],
            collecting=False,
            extraction_queue=[],
            previous_download_ids=frozenset({10}),
        )

        self.repository = Mock()

        self.repository.record_archive_inventory.side_effect = (
            lambda submission, paths: paths
        )

        self.manifest = frozenset({
            self.first,
            self.second,
        })

    def ensure(self, submission=None, snapshot=None, receipts=()):
        return ensure_archive_inventory(
            submission or self.submission,
            snapshot or self.snapshot,
            receipts,
            self.repository,
        )

    def test_initial_capture_persists_all_media(self):
        self.assertEqual(
            self.ensure(),
            self.manifest,
        )

        self.repository.record_archive_inventory.assert_called_once_with(
            self.submission,
            self.manifest,
        )

    def test_nested_media_is_discovered(self):
        nested = self.staging / "Package"
        nested.mkdir()

        third = nested / "Show.S01E03.mkv"
        third.write_bytes(b"episode three")

        self.assertEqual(
            self.ensure(),
            self.manifest | {third},
        )

    def test_auxiliary_files_not_part_of_media_inventory(self):
        for name in (
            "readme.txt",
            "poster.jpg",
            "subtitles.srt",
            "unknown.bin",
            "Show.rh-tmp-123.mkv",
        ):
            (self.staging / name).write_bytes(b"data")

        self.assertEqual(
            self.ensure(),
            self.manifest,
        )

    def test_unfinished_extraction_prevents_capture(self):
        snapshot = replace(
            self.snapshot,
            evidence=replace(
                self.snapshot.evidence,
                all_extractions_successful=False,
            ),
        )

        with self.assertRaises(CompletionBlocked):
            self.ensure(snapshot=snapshot)

        self.repository.record_archive_inventory.assert_not_called()

    def test_missing_initial_media_prevents_capture(self):
        self.first.unlink()
        self.second.unlink()

        with self.assertRaises(CompletionBlocked):
            self.ensure()

    def test_existing_receipt_prevents_late_capture(self):
        receipt = SimpleNamespace(source=self.first)

        with self.assertRaises(CompletionBlocked):
            self.ensure(receipts=[receipt])

        self.repository.record_archive_inventory.assert_not_called()

    def test_existing_manifest_survives_partial_processing(self):
        self.first.unlink()

        submission = replace(
            self.submission,
            archive_media_paths=self.manifest,
        )

        self.assertEqual(
            self.ensure(
                submission=submission,
                receipts=[
                    SimpleNamespace(source=self.first),
                ],
            ),
            self.manifest,
        )

        self.repository.record_archive_inventory.assert_not_called()

    def test_missing_unrecorded_media_blocks_processing(self):
        self.first.unlink()

        submission = replace(
            self.submission,
            archive_media_paths=self.manifest,
        )

        with self.assertRaises(CompletionBlocked):
            self.ensure(submission=submission)

    def test_unexpected_new_media_blocks_processing(self):
        third = self.staging / "Show.S01E03.mkv"
        third.write_bytes(b"late media")

        submission = replace(
            self.submission,
            archive_media_paths=self.manifest,
        )

        with self.assertRaises(CompletionBlocked):
            self.ensure(submission=submission)

    def test_removed_staging_recovers_with_complete_receipts(self):
        self.first.unlink()
        self.second.unlink()
        self.staging.rmdir()

        submission = replace(
            self.submission,
            archive_media_paths=self.manifest,
        )

        self.assertEqual(
            self.ensure(
                submission=submission,
                receipts=[
                    SimpleNamespace(source=self.first),
                    SimpleNamespace(source=self.second),
                ],
            ),
            self.manifest,
        )

    def test_incomplete_file_blocks_capture(self):
        path = self.staging / "Show.S01E03.mkv.encrypted"
        path.touch()

        with self.assertRaises(CompletionBlocked):
            self.ensure()

    def test_symlink_directory_blocks_capture(self):
        external = self.root / "External"
        external.mkdir()

        (self.staging / "Linked").symlink_to(
            external,
            target_is_directory=True,
        )

        with self.assertRaises(CompletionBlocked):
            discover_archive_media(self.staging)

    def test_failed_inventory_write_blocks_capture(self):
        self.repository.record_archive_inventory.side_effect = (
            RuntimeError("Database unavailable")
        )

        with self.assertRaises(RuntimeError):
            self.ensure()

    def test_download_ids_must_match_registry(self):
        submission = replace(
            self.submission,
            known_download_ids=frozenset({10, 11}),
        )

        with self.assertRaises(CompletionBlocked):
            self.ensure(submission=submission)


if __name__ == "__main__":
    unittest.main()
