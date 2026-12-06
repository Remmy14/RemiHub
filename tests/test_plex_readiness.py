import os
import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from backend.services.plex_readiness import (
    ReadinessReason,
    SubmissionEvidence,
    SubmissionMode,
    evaluate_readiness,
)


class PlexReadinessTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.media = self.root / "Example.S01E01.mkv"
        self.media.write_bytes(b"synthetic media contents")

        self.manual = SubmissionEvidence(
            mode=SubmissionMode.MANUAL
        )

        self.direct = SubmissionEvidence(
            mode=SubmissionMode.DIRECT,
            discovery_complete=True,
            completed_media=frozenset({self.media}),
            extraction_active=False,
        )

        self.archive = SubmissionEvidence(
            mode=SubmissionMode.ARCHIVE,
            discovery_complete=True,
            all_downloads_complete=True,
            all_extractions_successful=True,
            extraction_active=False,
        )

    def scan(
        self,
        evidence=None,
        previous=None,
        now=100.0,
        path=None,
    ):
        return evaluate_readiness(
            path if path is not None else self.media,
            evidence if evidence is not None else self.manual,
            previous=previous,
            now=now,
        )

    def stable_scan(self, evidence=None, path=None):
        first = self.scan(
            evidence=evidence,
            path=path,
        )

        return self.scan(
            evidence=evidence,
            previous=first.observation,
            now=131.0,
            path=path,
        )

    def test_first_observation_is_not_ready(self):
        result = self.scan()

        self.assertFalse(result.ready)
        self.assertEqual(
            result.reason,
            ReadinessReason.FILE_NOT_STABLE,
        )

    def test_manual_file_ready_after_stability_interval(self):
        self.assertTrue(self.stable_scan().ready)

    def test_manual_file_not_ready_before_interval(self):
        first = self.scan()

        result = self.scan(
            previous=first.observation,
            now=129.0,
        )

        self.assertEqual(
            result.reason,
            ReadinessReason.FILE_NOT_STABLE,
        )

    def test_stability_interval_boundary(self):
        first = self.scan()

        result = self.scan(
            previous=first.observation,
            now=130.0,
        )

        self.assertTrue(result.ready)

    def test_growing_file_resets_stability(self):
        first = self.scan()

        with self.media.open("ab") as handle:
            handle.write(b"additional media data")

        result = self.scan(
            previous=first.observation,
            now=131.0,
        )

        self.assertFalse(result.ready)

        self.assertEqual(
            result.observation.stable_since,
            131.0,
        )

        self.assertTrue(
            self.scan(
                previous=result.observation,
                now=162.0,
            ).ready
        )

    def test_same_size_metadata_change_resets_stability(self):
        first = self.scan()

        info = self.media.stat()

        os.utime(
            self.media,
            ns=(
                info.st_atime_ns,
                info.st_mtime_ns + 1_000_000_000,
            ),
        )

        result = self.scan(
            previous=first.observation,
            now=131.0,
        )

        self.assertFalse(result.ready)

    def test_old_timestamp_does_not_imply_readiness(self):
        os.utime(self.media, (1000, 1000))

        self.assertFalse(self.scan().ready)

    def test_encrypted_companion_blocks_processing(self):
        companion = self.media.with_name(
            self.media.name + ".encrypted"
        )

        companion.write_bytes(b"encrypted data")

        result = self.stable_scan()

        self.assertEqual(
            result.reason,
            ReadinessReason.INCOMPLETE_COMPANION,
        )

        companion.unlink()

        self.assertFalse(self.scan().ready)
        self.assertTrue(self.stable_scan().ready)

    def test_part_companion_blocks_processing(self):
        companion = self.media.with_name(
            self.media.name + ".part"
        )

        companion.write_bytes(b"partial download")

        self.assertEqual(
            self.stable_scan().reason,
            ReadinessReason.INCOMPLETE_COMPANION,
        )

    def test_companion_blocks_completed_direct_download(self):
        companion = self.media.with_name(
            self.media.name + ".encrypted"
        )

        companion.touch()

        self.assertEqual(
            self.stable_scan(self.direct).reason,
            ReadinessReason.INCOMPLETE_COMPANION,
        )

    def test_non_media_files_are_rejected(self):
        for name in (
            "readme.txt",
            "episode.rar",
            "episode.mkv.part",
            "episode.mkv.encrypted",
            "episode.rh-tmp-123.mkv",
            "unknown.bin",
        ):
            with self.subTest(name=name):
                path = self.root / name
                path.write_bytes(b"data")

                self.assertEqual(
                    self.scan(path=path).reason,
                    ReadinessReason.NOT_MEDIA,
                )

    def test_empty_media_is_not_ready(self):
        self.media.write_bytes(b"")

        self.assertEqual(
            self.scan().reason,
            ReadinessReason.EMPTY_FILE,
        )

    def test_missing_file_is_not_ready(self):
        self.media.unlink()

        self.assertEqual(
            self.scan().reason,
            ReadinessReason.FILE_UNAVAILABLE,
        )

    def test_symlink_is_not_processed(self):
        link = self.root / "Linked.mkv"
        link.symlink_to(self.media)

        self.assertEqual(
            self.scan(path=link).reason,
            ReadinessReason.NOT_REGULAR_FILE,
        )

    def test_directory_is_not_processed(self):
        directory = self.root / "Directory.mkv"
        directory.mkdir()

        self.assertEqual(
            self.scan(path=directory).reason,
            ReadinessReason.NOT_REGULAR_FILE,
        )

    def test_direct_download_processes_incrementally(self):
        evidence = replace(
            self.direct,
            all_downloads_complete=False,
        )

        self.assertTrue(
            self.stable_scan(evidence).ready
        )

    def test_other_episode_completion_is_not_sufficient(self):
        other = self.root / "Example.S01E02.mkv"
        other.write_bytes(b"other episode")

        result = self.stable_scan(
            self.direct,
            path=other,
        )

        self.assertEqual(
            result.reason,
            ReadinessReason.DOWNLOAD_INCOMPLETE,
        )

    def test_exact_path_matching_not_filename_only(self):
        other_directory = self.root / "other"
        other_directory.mkdir()

        other = other_directory / self.media.name
        other.write_bytes(b"another episode")

        result = self.stable_scan(
            self.direct,
            path=other,
        )

        self.assertEqual(
            result.reason,
            ReadinessReason.DOWNLOAD_INCOMPLETE,
        )

    def test_direct_discovery_must_be_complete(self):
        evidence = replace(
            self.direct,
            discovery_complete=False,
        )

        self.assertEqual(
            self.stable_scan(evidence).reason,
            ReadinessReason.DISCOVERY_INCOMPLETE,
        )

    def test_unknown_submission_does_not_fall_back_to_manual(self):
        evidence = SubmissionEvidence(
            mode=SubmissionMode.UNKNOWN,
        )

        self.assertEqual(
            self.stable_scan(evidence).reason,
            ReadinessReason.SUBMISSION_UNKNOWN,
        )

    def test_archive_waits_for_all_downloads(self):
        evidence = replace(
            self.archive,
            all_downloads_complete=False,
        )

        self.assertEqual(
            self.stable_scan(evidence).reason,
            ReadinessReason.DOWNLOAD_INCOMPLETE,
        )

    def test_archive_waits_for_successful_extraction(self):
        evidence = replace(
            self.archive,
            all_extractions_successful=False,
        )

        self.assertEqual(
            self.stable_scan(evidence).reason,
            ReadinessReason.EXTRACTION_INCOMPLETE,
        )

    def test_archive_waits_for_active_extraction(self):
        evidence = replace(
            self.archive,
            extraction_active=True,
        )

        self.assertEqual(
            self.stable_scan(evidence).reason,
            ReadinessReason.EXTRACTION_ACTIVE,
        )

    def test_missing_extraction_state_blocks_processing(self):
        for base in (self.direct, self.archive):
            with self.subTest(mode=base.mode):
                evidence = replace(
                    base,
                    extraction_active=None,
                )

                self.assertEqual(
                    self.stable_scan(evidence).reason,
                    ReadinessReason.EXTRACTION_STATE_UNKNOWN,
                )

    def test_archive_ready_after_successful_extraction(self):
        self.assertTrue(
            self.stable_scan(self.archive).ready
        )

    def test_archive_can_be_ready_after_archive_deletion(self):
        archive = self.root / "season.rar"
        archive.write_bytes(b"archive")
        archive.unlink()

        self.assertTrue(
            self.stable_scan(self.archive).ready
        )

    def test_finished_archive_media_must_still_be_stable(self):
        self.assertEqual(
            self.scan(self.archive).reason,
            ReadinessReason.FILE_NOT_STABLE,
        )

    def test_observation_for_different_file_is_not_reused(self):
        first = self.scan()

        other = self.root / "Other.mkv"
        other.write_bytes(b"other media")

        result = self.scan(
            previous=first.observation,
            now=131.0,
            path=other,
        )

        self.assertFalse(result.ready)

    def test_filesystem_error_fails_closed(self):
        with patch.object(
            Path,
            "lstat",
            side_effect=PermissionError("unavailable"),
        ):
            self.assertEqual(
                self.scan().reason,
                ReadinessReason.FILE_UNAVAILABLE,
            )

    def test_negative_stability_interval_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_readiness(
                self.media,
                self.manual,
                stability_seconds=-1,
            )


if __name__ == "__main__":
    unittest.main()
