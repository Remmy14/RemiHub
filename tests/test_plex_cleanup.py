import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend.services.plex_library import PlexPaths
from backend.services.plex_processor import MediaProcessor
from backend.services.plex_readiness import (
    SubmissionEvidence,
    SubmissionMode,
)
from backend.services.plex_receipts import ReceiptStore


class PlexCleanupTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.paths = PlexPaths(
            staging_root=self.root / "Temp",
            media_root=self.root,
        )

        self.manual = self.paths.staging_directory("Movies")
        self.manual.mkdir(parents=True)

        self.paths.library_directory("Movies").mkdir()

        self.submission = uuid4()

        self.managed = self.paths.submission_directory(
            "Movies",
            self.submission,
        )

        self.managed.mkdir()

        self.store = ReceiptStore(
            self.root / "receipts"
        )

        self.processor = MediaProcessor(
            self.paths,
            load_receipt=self.store.load,
            save_receipt=self.store.save,
            confirm_storage=lambda receipt: None,
        )

        self.complete = SubmissionEvidence(
            mode=SubmissionMode.DIRECT,
            discovery_complete=True,
            all_downloads_complete=True,
            extraction_active=False,
        )

    def write(self, root, name):
        path = root / name

        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        path.write_bytes(b"synthetic contents")

        return path

    def cleanup_managed(
        self,
        evidence=None,
        placement_confirmed=True,
    ):
        return self.processor.cleanup(
            "Movies",
            submission_id=self.submission,
            evidence=evidence,
            placement_confirmed=placement_confirmed,
        )

    def test_known_disposable_files_removed(self):
        names = [
            "readme.txt",
            "release.NFO",
            "checksums.sfv",
            "website.url",
            "poster.jpg",
            "image.png",
            "subtitles.srt",
            "subtitles.ass",
        ]

        files = [
            self.write(self.managed, name)
            for name in names
        ]

        result = self.cleanup_managed(self.complete)

        self.assertEqual(
            set(result.removed_files),
            set(files),
        )

        self.assertFalse(self.managed.exists())
        self.assertEqual(result.errors, ())

    def test_unknown_files_retained(self):
        unknown = self.write(
            self.managed,
            "unknown.bin",
        )

        disposable = self.write(
            self.managed,
            "readme.txt",
        )

        result = self.cleanup_managed(self.complete)

        self.assertTrue(unknown.exists())
        self.assertFalse(disposable.exists())
        self.assertTrue(self.managed.exists())
        self.assertEqual(result.errors, ())

    def test_replication_artifacts_retained(self):
        artifact = self.write(
            self.managed,
            "Example.rh-tmp-123.jpg",
        )

        result = self.cleanup_managed(self.complete)

        self.assertTrue(artifact.exists())
        self.assertTrue(self.managed.exists())
        self.assertEqual(result.removed_files, ())

    def test_incomplete_files_prevent_cleanup(self):
        for name in (
            "Example.mkv.part",
            "Example.mkv.encrypted",
        ):
            with self.subTest(name=name):
                incomplete = self.write(
                    self.managed, name
                )

                info = self.write(
                    self.managed, "readme.txt"
                )

                result = self.cleanup_managed(
                    self.complete
                )

                self.assertEqual(
                    result.reason,
                    "unprocessed_files_remain",
                )

                self.assertTrue(info.exists())
                self.assertTrue(incomplete.exists())

                incomplete.unlink()

    def test_archives_prevent_cleanup(self):
        archive = self.write(
            self.managed,
            "Example.part01.rar",
        )

        info = self.write(
            self.managed,
            "readme.txt",
        )

        result = self.cleanup_managed(self.complete)

        self.assertEqual(
            result.reason,
            "unprocessed_files_remain",
        )

        self.assertTrue(archive.exists())
        self.assertTrue(info.exists())

    def test_remaining_media_prevents_cleanup(self):
        media = self.write(
            self.managed,
            "Example.2026.mkv",
        )

        info = self.write(
            self.managed,
            "readme.txt",
        )

        result = self.cleanup_managed(self.complete)

        self.assertEqual(
            result.reason,
            "unprocessed_files_remain",
        )

        self.assertTrue(media.exists())
        self.assertTrue(info.exists())

    def test_missing_jd2_evidence_prevents_cleanup(self):
        info = self.write(
            self.managed,
            "readme.txt",
        )

        result = self.cleanup_managed()

        self.assertEqual(
            result.reason,
            "submission_not_ready",
        )

        self.assertTrue(info.exists())

    def test_incomplete_submission_prevents_cleanup(self):
        info = self.write(
            self.managed,
            "checksums.sfv",
        )

        for evidence in (
            replace(
                self.complete,
                discovery_complete=False,
            ),
            replace(
                self.complete,
                all_downloads_complete=False,
            ),
            replace(
                self.complete,
                extraction_active=True,
            ),
            replace(
                self.complete,
                extraction_active=None,
            ),
        ):
            with self.subTest(evidence=evidence):
                result = self.cleanup_managed(
                    evidence
                )

                self.assertEqual(
                    result.reason,
                    "submission_not_ready",
                )

                self.assertTrue(info.exists())

    def test_archive_extraction_must_succeed(self):
        info = self.write(
            self.managed,
            "readme.txt",
        )

        evidence = replace(
            self.complete,
            mode=SubmissionMode.ARCHIVE,
            all_extractions_successful=False,
        )

        result = self.cleanup_managed(evidence)

        self.assertEqual(
            result.reason,
            "extraction_not_complete",
        )

        self.assertTrue(info.exists())

    def test_placement_confirmation_required(self):
        info = self.write(
            self.managed,
            "readme.txt",
        )

        result = self.cleanup_managed(
            self.complete,
            placement_confirmed=False,
        )

        self.assertEqual(
            result.reason,
            "placement_not_confirmed",
        )

        self.assertTrue(info.exists())

    def test_nested_empty_directories_removed(self):
        nested = self.managed / "Package" / "Nested"
        nested.mkdir(parents=True)

        result = self.cleanup_managed(self.complete)

        self.assertFalse(self.managed.exists())

        self.assertEqual(
            set(result.removed_directories),
            {
                nested,
                nested.parent,
                self.managed,
            },
        )

    def test_manual_cleanup_preserves_library_root(self):
        info = self.write(
            self.manual,
            "Package/Nested/readme.txt",
        )

        result = self.processor.cleanup("Movies")

        self.assertFalse(info.exists())
        self.assertFalse(
            (self.manual / "Package").exists()
        )

        self.assertTrue(self.manual.exists())
        self.assertEqual(result.errors, ())

    def test_manual_cleanup_does_not_enter_uuid_directories(self):
        info = self.write(
            self.managed,
            "readme.txt",
        )

        self.processor.cleanup("Movies")

        self.assertTrue(info.exists())
        self.assertTrue(self.managed.exists())

    def test_manual_cleanup_waits_for_remaining_media(self):
        media = self.write(
            self.manual,
            "Example.2026.mkv",
        )

        info = self.write(
            self.manual,
            "readme.txt",
        )

        result = self.processor.cleanup("Movies")

        self.assertEqual(
            result.reason,
            "unprocessed_files_remain",
        )

        self.assertTrue(media.exists())
        self.assertTrue(info.exists())

    def test_symlinked_directory_not_entered(self):
        external = self.root / "External"
        external.mkdir()

        target = self.write(
            external,
            "readme.txt",
        )

        link = self.managed / "Linked"

        link.symlink_to(
            external,
            target_is_directory=True,
        )

        self.cleanup_managed(self.complete)

        self.assertTrue(target.exists())
        self.assertTrue(link.is_symlink())

    def test_disposable_symlink_is_not_deleted(self):
        target = self.write(
            self.root,
            "External.txt",
        )

        link = self.managed / "readme.txt"
        link.symlink_to(target)

        self.cleanup_managed(self.complete)

        self.assertTrue(target.exists())
        self.assertTrue(link.is_symlink())

    def test_failed_deletion_is_reported(self):
        info = self.write(
            self.managed,
            "readme.txt",
        )

        with patch.object(
            Path,
            "unlink",
            side_effect=PermissionError("not writable"),
        ):
            result = self.cleanup_managed(
                self.complete
            )

        self.assertTrue(info.exists())
        self.assertEqual(len(result.errors), 1)

        self.assertIn(
            "PermissionError",
            result.errors[0].detail,
        )

    def test_missing_directory_is_not_completion_evidence(self):
        self.managed.rmdir()

        result = self.cleanup_managed(self.complete)

        self.assertEqual(
            result.reason,
            "root_missing",
        )

    def test_full_managed_processing_and_cleanup(self):
        media = self.write(
            self.managed,
            "Package/Example.2026.1080p.mkv",
        )

        info = self.write(
            self.managed,
            "Package/readme.txt",
        )

        evidence = replace(
            self.complete,
            completed_media=frozenset({media}),
        )

        self.processor.scan(
            "Movies",
            submission_id=self.submission,
            evidence=evidence,
            now=100,
        )

        result = self.processor.scan(
            "Movies",
            submission_id=self.submission,
            evidence=evidence,
            now=131,
        )

        self.assertEqual(len(result.placed), 1)

        self.assertFalse(media.exists())
        self.assertTrue(info.exists())

        receipts = list(self.store.iter_receipts())

        self.assertEqual(len(receipts), 1)

        cleanup = self.cleanup_managed(
            evidence,
            placement_confirmed=True,
        )

        self.assertEqual(cleanup.errors, ())
        self.assertFalse(self.managed.exists())

        destination = (
            self.root
            / "Movies"
            / "Example (2026).mkv"
        )

        self.assertEqual(
            destination.read_bytes(),
            b"synthetic contents",
        )


if __name__ == "__main__":
    unittest.main()
