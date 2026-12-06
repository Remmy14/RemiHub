import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.services.plex_library import PlexPaths

from backend.services.plex_processor import MediaProcessor

from backend.services.plex_readiness import (
    SubmissionEvidence,
    SubmissionMode,
)


class MediaProcessorTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.paths = PlexPaths(
            staging_root=self.root / "Temp",
            media_root=self.root,
        )

        for library in ("Movies", "TV", "Concerts"):
            self.paths.staging_directory(library).mkdir(
                parents=True
            )

            self.paths.library_directory(library).mkdir()

        self.receipts = {}

        self.save = Mock(side_effect=self.save_receipt)
        self.confirm = Mock()

        self.processor = MediaProcessor(
            self.paths,
            load_receipt=self.load_receipt,
            save_receipt=self.save,
            confirm_storage=self.confirm,
        )

    def save_receipt(self, receipt):
        key = (
            receipt.source,
            receipt.source_fingerprint,
        )

        self.receipts[key] = receipt

    def load_receipt(self, source, fingerprint):
        return self.receipts.get(
            (source, fingerprint)
        )

    def write(self, path, content=b"synthetic media"):
        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        path.write_bytes(content)

        return path

    def manual_movie(self):
        return self.write(
            self.paths.staging_directory("Movies")
            / "Example.2026.1080p.mkv"
        )

    def scan_twice(
        self,
        library,
        *,
        submission_id=None,
        evidence=None,
    ):
        first = self.processor.scan(
            library,
            submission_id=submission_id,
            evidence=evidence,
            now=100,
        )

        second = self.processor.scan(
            library,
            submission_id=submission_id,
            evidence=evidence,
            now=131,
        )

        return first, second

    def test_manual_movie_processed_end_to_end(self):
        source = self.manual_movie()

        first, second = self.scan_twice("Movies")

        destination = (
            self.root / "Movies" / "Example (2026).mkv"
        )

        self.assertEqual(len(first.placed), 0)
        self.assertEqual(len(second.placed), 1)

        self.assertFalse(source.exists())

        self.assertEqual(
            destination.read_bytes(),
            b"synthetic media",
        )

        self.save.assert_called_once()
        self.confirm.assert_called_once()

    def test_manual_concert_processed(self):
        source = self.write(
            self.paths.staging_directory("Concerts")
            / "Artist.Live.2025.mkv"
        )

        _, result = self.scan_twice("Concerts")

        self.assertEqual(len(result.placed), 1)

        self.assertFalse(source.exists())

        self.assertTrue(
            (
                self.root
                / "Concerts"
                / "Artist Live (2025).mkv"
            ).exists()
        )

    def test_nested_manual_tv_file(self):
        source = self.write(
            self.paths.staging_directory("TV")
            / "Package"
            / "Nested"
            / "Example.Show.S01E02.mkv"
        )

        _, result = self.scan_twice("TV")

        self.assertEqual(len(result.placed), 1)
        self.assertFalse(source.exists())

        destination = (
            self.root
            / "TV"
            / "Example Show"
            / "Season 01"
            / "Example Show - S01E02.mkv"
        )

        self.assertTrue(destination.exists())

    def test_manual_scan_skips_uuid_directories(self):
        submission = uuid4()

        source = self.write(
            self.paths.submission_directory(
                "Movies", submission
            )
            / "Example.2026.mkv"
        )

        _, result = self.scan_twice("Movies")

        self.assertEqual(result.items, ())
        self.assertTrue(source.exists())

    def test_missing_managed_evidence_blocks_processing(self):
        submission = uuid4()

        source = self.write(
            self.paths.submission_directory(
                "Movies", submission
            )
            / "Example.2026.mkv"
        )

        _, result = self.scan_twice(
            "Movies",
            submission_id=submission,
        )

        self.assertEqual(len(result.placed), 0)
        self.assertTrue(source.exists())

        self.assertEqual(
            result.items[0].detail,
            "submission_unknown",
        )

    def test_managed_scan_never_falls_back_to_manual(self):
        submission = uuid4()

        source = self.write(
            self.paths.submission_directory(
                "Movies", submission
            )
            / "Example.2026.mkv"
        )

        _, result = self.scan_twice(
            "Movies",
            submission_id=submission,
            evidence=SubmissionEvidence(
                mode=SubmissionMode.MANUAL,
            ),
        )

        self.assertEqual(len(result.placed), 0)
        self.assertTrue(source.exists())

    def test_direct_submission_processes_incrementally(self):
        submission = uuid4()

        root = self.paths.submission_directory(
            "TV", submission
        )

        first_episode = self.write(
            root / "Example.S01E01.mkv"
        )

        second_episode = self.write(
            root / "Example.S01E02.mkv"
        )

        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT,
            discovery_complete=True,
            completed_media=frozenset({first_episode}),
            all_downloads_complete=False,
            extraction_active=False,
        )

        _, result = self.scan_twice(
            "TV",
            submission_id=submission,
            evidence=evidence,
        )

        self.assertEqual(len(result.placed), 1)

        self.assertFalse(first_episode.exists())
        self.assertTrue(second_episode.exists())

    def test_archive_submission_waits_until_complete(self):
        submission = uuid4()

        root = self.paths.submission_directory(
            "TV", submission
        )

        first_episode = self.write(
            root / "Example.S01E01.mkv"
        )

        second_episode = self.write(
            root / "Example.S01E02.mkv"
        )

        incomplete = SubmissionEvidence(
            mode=SubmissionMode.ARCHIVE,
            discovery_complete=True,
            all_downloads_complete=True,
            all_extractions_successful=False,
            extraction_active=True,
        )

        _, waiting = self.scan_twice(
            "TV",
            submission_id=submission,
            evidence=incomplete,
        )

        self.assertEqual(len(waiting.placed), 0)

        complete = replace(
            incomplete,
            all_extractions_successful=True,
            extraction_active=False,
        )

        result = self.processor.scan(
            "TV",
            submission_id=submission,
            evidence=complete,
            now=162,
        )

        self.assertEqual(len(result.placed), 2)

        self.assertFalse(first_episode.exists())
        self.assertFalse(second_episode.exists())

    def test_manual_archive_prevents_unsafe_processing(self):
        source = self.manual_movie()

        self.write(
            source.parent / "Example.part01.rar"
        )

        _, result = self.scan_twice("Movies")

        self.assertEqual(len(result.placed), 0)
        self.assertTrue(source.exists())

    def test_direct_evidence_conflicting_with_archive(self):
        submission = uuid4()

        root = self.paths.submission_directory(
            "Movies", submission
        )

        source = self.write(
            root / "Example.2026.mkv"
        )

        self.write(root / "Example.rar")

        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT,
            discovery_complete=True,
            completed_media=frozenset({source}),
            extraction_active=False,
        )

        _, result = self.scan_twice(
            "Movies",
            submission_id=submission,
            evidence=evidence,
        )

        self.assertEqual(len(result.placed), 0)
        self.assertTrue(source.exists())

    def test_disposable_and_unknown_files_preserved_for_cleanup(self):
        root = self.paths.staging_directory("Movies")

        disposable = self.write(root / "readme.txt")
        subtitle = self.write(root / "Example.srt")
        unknown = self.write(root / "unknown.bin")
        temporary = self.write(root / "Example.mkv.rh-tmp-123")

        _, result = self.scan_twice("Movies")

        states = {
            item.source.name: item.state
            for item in result.items
        }

        self.assertEqual(
            states[disposable.name],
            "discard_pending",
        )

        self.assertEqual(
            states[subtitle.name],
            "discard_pending",
        )

        self.assertEqual(
            states[unknown.name],
            "unknown",
        )

        self.assertEqual(
            states[temporary.name],
            "ignored",
        )

        for path in (
            disposable,
            subtitle,
            unknown,
            temporary,
        ):
            self.assertTrue(path.exists())

    def test_naming_failure_preserves_file(self):
        source = self.write(
            self.paths.staging_directory("Movies")
            / "MissingYear.mkv"
        )

        _, result = self.scan_twice("Movies")

        self.assertEqual(len(result.errors), 1)
        self.assertTrue(source.exists())

        self.assertIn(
            "MediaNamingError",
            result.errors[0].detail,
        )

    def test_receipt_failure_preserves_source(self):
        source = self.manual_movie()

        self.save.side_effect = OSError(
            "receipt storage unavailable"
        )

        _, result = self.scan_twice("Movies")

        self.assertEqual(len(result.errors), 1)
        self.assertTrue(source.exists())

        self.assertTrue(
            (
                self.root
                / "Movies"
                / "Example (2026).mkv"
            ).exists()
        )

    def test_receipt_failure_recovery(self):
        source = self.manual_movie()

        self.save.side_effect = OSError(
            "receipt storage unavailable"
        )

        self.scan_twice("Movies")

        self.save.side_effect = self.save_receipt

        result = self.processor.scan(
            "Movies", now=162
        )

        self.assertEqual(len(result.placed), 1)
        self.assertFalse(source.exists())

        receipt = next(iter(self.receipts.values()))

        self.assertTrue(receipt.reused_existing)

    def test_storage_confirmation_failure_preserves_source(self):
        source = self.manual_movie()

        self.confirm.side_effect = RuntimeError(
            "storage verification unavailable"
        )

        _, result = self.scan_twice("Movies")

        self.assertEqual(len(result.errors), 1)
        self.assertTrue(source.exists())

        self.save.assert_not_called()

    def test_existing_receipt_recovers_failed_cleanup(self):
        source = self.manual_movie()

        with patch(
            "backend.services.plex_processor.remove_staged_source",
            side_effect=OSError("cleanup interrupted"),
        ):
            _, failed = self.scan_twice("Movies")

        self.assertEqual(len(failed.errors), 1)
        self.assertTrue(source.exists())

        self.save.assert_called_once()

        with patch(
            "backend.services.plex_processor.publish_media"
        ) as publish:
            result = self.processor.scan(
                "Movies", now=162
            )

        publish.assert_not_called()

        self.assertEqual(len(result.placed), 1)
        self.assertFalse(source.exists())

    def test_old_receipt_does_not_overwrite_newer_destination(self):
        source = self.manual_movie()

        with patch(
            "backend.services.plex_processor.remove_staged_source",
            side_effect=OSError("cleanup interrupted"),
        ):
            self.scan_twice("Movies")

        destination = (
            self.root
            / "Movies"
            / "Example (2026).mkv"
        )

        destination.write_bytes(b"newer media version")

        result = self.processor.scan(
            "Movies", now=162
        )

        self.assertEqual(len(result.errors), 1)

        self.assertEqual(
            destination.read_bytes(),
            b"newer media version",
        )

        self.assertTrue(source.exists())

    def test_symlinked_source_directory_is_not_entered(self):
        external = self.root / "External"
        external.mkdir()

        source = self.write(
            external / "Example.2026.mkv"
        )

        link = (
            self.paths.staging_directory("Movies")
            / "Linked"
        )

        link.symlink_to(
            external,
            target_is_directory=True,
        )

        _, result = self.scan_twice("Movies")

        self.assertEqual(result.items, ())
        self.assertTrue(source.exists())

    def test_symlinked_destination_directory_is_rejected(self):
        source = self.write(
            self.paths.staging_directory("TV")
            / "Example.S01E01.mkv"
        )

        external = self.root / "External"
        external.mkdir()

        (
            self.root / "TV" / "Example"
        ).symlink_to(
            external,
            target_is_directory=True,
        )

        _, result = self.scan_twice("TV")

        self.assertEqual(len(result.errors), 1)
        self.assertTrue(source.exists())

        self.assertEqual(
            list(external.iterdir()),
            [],
        )

    def test_missing_submission_directory_is_not_success(self):
        result = self.processor.scan(
            "Movies",
            submission_id=uuid4(),
        )

        self.assertFalse(result.root_exists)
        self.assertEqual(result.placed, ())

    def test_multiple_files_continue_after_naming_failure(self):
        self.write(
            self.paths.staging_directory("Movies")
            / "BadName.mkv"
        )

        good = self.manual_movie()

        _, result = self.scan_twice("Movies")

        self.assertEqual(len(result.errors), 1)
        self.assertEqual(len(result.placed), 1)

        self.assertFalse(good.exists())


if __name__ == "__main__":
    unittest.main()
