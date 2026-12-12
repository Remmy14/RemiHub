"""Behavioral checks for the simplified Plex placement lifecycle."""

import tempfile
import unittest
import io
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.services.plex_library import FileKind, PlexPaths, classify_file
from backend.services.plex_placement import PlacementError, publish_media, remove_staged_source
from backend.services.plex_processor import MediaProcessor
from backend.services.plex_readiness import SubmissionEvidence, SubmissionMode


class SimplifiedPlacementTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "staging" / "Movie.2026.mkv"
        self.destination = self.root / "library" / "Movie (2026).mkv"
        self.source.parent.mkdir()
        self.destination.parent.mkdir()
        self.source.write_bytes(b"full length media")

    def test_copy_verify_replace_and_cleanup(self):
        self.destination.write_bytes(b"old media")
        placed = publish_media(self.source, self.destination)
        self.assertTrue(placed.replaced_existing)
        self.assertEqual(self.destination.read_bytes(), b"full length media")
        self.assertTrue(self.source.exists())
        self.assertTrue(remove_staged_source(placed))
        self.assertFalse(self.source.exists())

    def test_checksum_mismatch_keeps_source_and_unpublished_destination(self):
        from backend.services.plex_placement import _digest

        def mismatched_temporary(path):
            return "0" * 64 if path.name.startswith(".rh-tmp-plex-") else _digest(path)

        with patch("backend.services.plex_placement._digest", side_effect=mismatched_temporary):
            with self.assertRaises(PlacementError):
                publish_media(self.source, self.destination)
        self.assertTrue(self.source.exists())
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.glob(".rh-tmp-plex-*")), [])

    def test_corrupt_copy_read_does_not_replace_destination_or_remove_source(self):
        self.destination.write_bytes(b"old media")
        original_open = Path.open
        source_reads = 0

        def open_with_corrupt_second_read(path, mode="r", *args, **kwargs):
            nonlocal source_reads
            if path == self.source and mode == "rb":
                source_reads += 1
                if source_reads == 2:
                    return io.BytesIO(b"x" * len(b"full length media"))
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", open_with_corrupt_second_read):
            with self.assertRaisesRegex(PlacementError, "Checksum mismatch"):
                publish_media(self.source, self.destination)
        self.assertEqual(self.source.read_bytes(), b"full length media")
        self.assertEqual(self.destination.read_bytes(), b"old media")
        self.assertEqual(list(self.destination.parent.glob(".rh-tmp-plex-*")), [])

    def test_incomplete_companion_before_copy_blocks_publication(self):
        self.destination.write_bytes(b"old media")
        for suffix in (".part", ".encrypted"):
            with self.subTest(suffix=suffix):
                companion = self.source.with_name(self.source.name + suffix)
                companion.write_bytes(b"downloading")
                with self.assertRaisesRegex(PlacementError, "Incomplete companion"):
                    publish_media(self.source, self.destination)
                self.assertEqual(self.destination.read_bytes(), b"old media")
                self.assertTrue(self.source.exists())
                companion.unlink()

    def test_incomplete_companion_appearing_after_copy_blocks_publication(self):
        self.destination.write_bytes(b"old media")
        companion = self.source.with_name(self.source.name + ".part")
        from backend.services.plex_placement import _digest

        def digest_then_create_companion(path):
            result = _digest(path)
            if path.name.startswith(".rh-tmp-plex-"):
                companion.write_bytes(b"downloading")
            return result

        with patch("backend.services.plex_placement._digest", side_effect=digest_then_create_companion):
            with self.assertRaisesRegex(PlacementError, "Incomplete companion"):
                publish_media(self.source, self.destination)
        self.assertEqual(self.destination.read_bytes(), b"old media")
        self.assertTrue(self.source.exists())
        self.assertEqual(list(self.destination.parent.glob(".rh-tmp-plex-*")), [])

    def test_source_change_during_temporary_hash_blocks_publication(self):
        self.destination.write_bytes(b"old media")
        from backend.services.plex_placement import _digest

        def digest_then_change_source(path):
            result = _digest(path)
            if path.name.startswith(".rh-tmp-plex-"):
                self.source.write_bytes(b"x" * len(b"full length media"))
            return result

        with patch("backend.services.plex_placement._digest", side_effect=digest_then_change_source):
            with self.assertRaisesRegex(PlacementError, "Source changed"):
                publish_media(self.source, self.destination)
        self.assertTrue(self.source.exists())
        self.assertEqual(self.destination.read_bytes(), b"old media")
        self.assertEqual(list(self.destination.parent.glob(".rh-tmp-plex-*")), [])

    def test_destination_replacement_during_recovery_hash_keeps_source(self):
        self.destination.write_bytes(self.source.read_bytes())
        from backend.services.plex_placement import _digest
        external = b"other library media"

        def digest_then_replace_destination(path):
            result = _digest(path)
            if path == self.destination:
                replacement = self.destination.with_name("external-copy.mkv")
                replacement.write_bytes(external)
                replacement.replace(self.destination)
            return result

        with patch("backend.services.plex_placement._digest", side_effect=digest_then_replace_destination):
            with self.assertRaisesRegex(PlacementError, "Destination changed"):
                publish_media(self.source, self.destination)
        self.assertTrue(self.source.exists())
        self.assertEqual(self.destination.read_bytes(), external)
        self.assertEqual(list(self.destination.parent.glob(".rh-tmp-plex-*")), [])

    def test_interruption_after_publish_recovers_without_replacing(self):
        first = publish_media(self.source, self.destination)
        second = publish_media(self.source, self.destination)
        self.assertTrue(second.reused_existing)
        self.assertEqual(second.sha256, first.sha256)
        remove_staged_source(second)
        self.assertEqual(self.destination.read_bytes(), b"full length media")

    def test_failed_publish_preserves_existing_and_source(self):
        self.destination.write_bytes(b"old")
        with patch("backend.services.plex_placement.os.replace", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                publish_media(self.source, self.destination)
        self.assertEqual(self.destination.read_bytes(), b"old")
        self.assertTrue(self.source.exists())
        self.assertEqual(list(self.destination.parent.glob(".rh-tmp-plex-*")), [])

    def test_stale_copy_temp_is_removed_without_touching_old_backup(self):
        import os
        import time
        temporary = self.destination.parent / ".rh-tmp-plex-abcdefgh"
        backup = self.destination.parent / ".rh-tmp-plex-backup-legacy"
        temporary.write_bytes(b"abandoned")
        backup.write_bytes(b"old destination")
        old = time.time() - 7200
        os.utime(temporary, (old, old))
        os.utime(backup, (old, old))
        publish_media(self.source, self.destination)
        self.assertFalse(temporary.exists())
        self.assertTrue(backup.exists())

    def test_changed_source_is_not_removed(self):
        placed = publish_media(self.source, self.destination)
        self.source.write_bytes(b"new content")
        with self.assertRaises(PlacementError):
            remove_staged_source(placed)
        self.assertTrue(self.source.exists())

    def test_samples_are_disposable_without_discarding_unknowns(self):
        for name in ("Movie.sample.mkv", "Movie-SAMPLE.mp4", "Movie_sample.avi"):
            self.assertIs(classify_file(name), FileKind.DISCARD)
        for name in ("Movie.mkv.part", "Movie.rar", "unknown.bin"):
            self.assertIsNot(classify_file(name), FileKind.DISCARD)


class SimplifiedProcessorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paths = PlexPaths(self.root / "Temp", self.root)
        for library in ("Movies", "TV", "Concerts"):
            self.paths.staging_directory(library).mkdir(parents=True)
            self.paths.library_directory(library).mkdir()
        self.record = Mock()
        self.processor = MediaProcessor(self.paths, record_placement=self.record, stability_seconds=0)

    def test_progress_callback_failure_does_not_block_valid_media(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        source = root / "Movie.2026.mkv"
        source.write_bytes(b"media")
        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT, discovery_complete=True,
            completed_media=frozenset({source}),
            all_downloads_complete=True, extraction_active=False,
        )
        progress = Mock(side_effect=RuntimeError("progress unavailable"))
        processor = MediaProcessor(
            self.paths, record_placement=self.record,
            on_file_start=progress, stability_seconds=0,
        )
        processor.scan("Movies", submission_id=sid, evidence=evidence, now=1)
        result = processor.scan("Movies", submission_id=sid, evidence=evidence, now=2)
        self.assertEqual(len(result.placed), 1)
        self.assertEqual(result.errors, ())
        self.record.assert_called_once()
        progress.assert_called_once_with(sid, source)

    def test_large_submission_reports_each_file_before_cycle_finishes(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        sources = []
        for number in range(143):
            source = root / f"Movie{number:03d}.2026.mkv"
            source.write_bytes(b"media")
            sources.append(source)
        seen = []
        started = []

        def record(placement):
            seen.append(placement)
            if len(seen) == 25:
                self.assertTrue(root.exists())
                self.assertEqual(len(list(root.glob("*.mkv"))), 119)

        processor = MediaProcessor(
            self.paths, record_placement=record,
            on_file_start=lambda submission_id, source: started.append((submission_id, source.name)),
            stability_seconds=0,
        )
        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT, discovery_complete=True,
            completed_media=frozenset(sources),
            all_downloads_complete=True, extraction_active=False,
        )
        processor.scan("Movies", submission_id=sid, evidence=evidence, now=1)
        result = processor.scan("Movies", submission_id=sid, evidence=evidence, now=2)
        self.assertEqual(len(result.placed), 143)
        self.assertEqual(len(seen), 143)
        self.assertEqual(len(started), 143)
        self.assertEqual(started[24][0], sid)

    def test_one_bad_file_does_not_block_other_file(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        bad = root / "NoYear.mkv"
        good = root / "Good.2026.mkv"
        bad.write_bytes(b"bad")
        good.write_bytes(b"good")
        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT, discovery_complete=True,
            completed_media=frozenset((bad, good)),
            all_downloads_complete=True, extraction_active=False,
        )
        self.processor.scan("Movies", submission_id=sid, evidence=evidence, now=1)
        result = self.processor.scan("Movies", submission_id=sid, evidence=evidence, now=2)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(len(result.placed), 1)
        self.assertTrue(bad.exists())
        self.assertFalse(good.exists())
        self.assertEqual(self.record.call_count, 1)

    def test_database_failure_keeps_source_for_retry(self):
        source = self.paths.staging_directory("Movies") / "Good.2026.mkv"
        source.write_bytes(b"media")
        self.record.side_effect = RuntimeError("database down")
        self.processor.scan("Movies", now=1)
        failed = self.processor.scan("Movies", now=2)
        self.assertEqual(len(failed.errors), 1)
        self.assertTrue(source.exists())
        self.record.side_effect = None
        recovered = self.processor.scan("Movies", now=3)
        self.assertEqual(len(recovered.placed), 1)
        self.assertTrue(self.record.call_args.args[0].reused_existing)
        self.assertFalse(source.exists())

    def test_changed_source_after_ready_check_is_not_published(self):
        source = self.paths.staging_directory("Movies") / "Good.2026.mkv"
        source.write_bytes(b"original media")
        self.processor.scan("Movies", now=1)
        from backend.services.plex_readiness import evaluate_readiness

        def change_after_check(*args, **kwargs):
            result = evaluate_readiness(*args, **kwargs)
            if result.ready:
                source.write_bytes(b"different medi")
            return result

        with patch("backend.services.plex_processor.evaluate_readiness", side_effect=change_after_check):
            result = self.processor.scan("Movies", now=2)
        self.assertEqual(len(result.errors), 1)
        self.assertTrue(source.exists())
        self.assertFalse((self.paths.library_directory("Movies") / "Good (2026).mkv").exists())
        self.record.assert_not_called()

    def test_colliding_staged_media_are_neither_published_nor_removed(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        first = root / "Film.2026.1080p.mkv"
        second = root / "Film.2026.720p.mkv"
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT, discovery_complete=True,
            completed_media=frozenset((first, second)),
            all_downloads_complete=True, extraction_active=False,
        )
        self.processor.scan("Movies", submission_id=sid, evidence=evidence, now=1)
        result = self.processor.scan("Movies", submission_id=sid, evidence=evidence, now=2)
        self.assertEqual(len(result.errors), 2)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())
        self.assertFalse((self.paths.library_directory("Movies") / "Film (2026).mkv").exists())
        self.record.assert_not_called()

    def test_recorded_destination_owner_blocks_later_colliding_file(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        later = root / "Film.2026.720p.mkv"
        later.write_bytes(b"second")
        owner = root / "Film.2026.1080p.mkv"
        destination = self.paths.library_directory("Movies") / "Film (2026).mkv"
        destination.write_bytes(b"first")
        self.processor.destination_owner = lambda submission, path, source: owner
        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT, discovery_complete=True,
            completed_media=frozenset((owner, later)),
            all_downloads_complete=True, extraction_active=False,
        )
        self.processor.scan("Movies", submission_id=sid, evidence=evidence, now=1)
        result = self.processor.scan("Movies", submission_id=sid, evidence=evidence, now=2)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(destination.read_bytes(), b"first")
        self.assertTrue(later.exists())
        self.record.assert_not_called()

    def test_prior_record_never_republishes_over_newer_destination(self):
        source = self.paths.staging_directory("Movies") / "Good.2026.mkv"
        source.write_bytes(b"old media")
        destination = self.paths.library_directory("Movies") / "Good (2026).mkv"
        destination.write_bytes(b"new media")
        import hashlib
        self.processor.prior_placement = lambda path: (
            destination, len(b"old media"), hashlib.sha256(b"old media").hexdigest()
        )
        self.processor.scan("Movies", now=1)
        result = self.processor.scan("Movies", now=2)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(destination.read_bytes(), b"new media")
        self.assertTrue(source.exists())
        self.record.assert_not_called()

    def test_returning_content_after_replacement_is_published(self):
        import hashlib

        source = self.paths.staging_directory("Movies") / "Good.2026.mkv"
        destination = self.paths.library_directory("Movies") / "Good (2026).mkv"
        source.write_bytes(b"version B")
        destination.write_bytes(b"version A")
        self.processor.prior_placement = lambda path: (
            destination, len(b"version A"),
            hashlib.sha256(b"version A").hexdigest(),
        )
        self.processor.scan("Movies", now=1)
        result = self.processor.scan("Movies", now=2)
        self.assertEqual(len(result.placed), 1)
        self.assertEqual(destination.read_bytes(), b"version B")
        self.assertFalse(source.exists())
        self.record.assert_called_once()

    def test_terminal_cleanup_discards_sample_but_retains_unknown(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        sample = root / "Good.sample.mkv"
        unknown = root / "unknown.bin"
        sample.write_bytes(b"short clip")
        unknown.write_bytes(b"unknown")
        evidence = SubmissionEvidence(
            mode=SubmissionMode.DIRECT, discovery_complete=True,
            all_downloads_complete=True, extraction_active=False,
        )
        cleanup = self.processor.cleanup(
            "Movies", submission_id=sid, evidence=evidence,
            placement_confirmed=True,
        )
        self.assertFalse(sample.exists())
        self.assertTrue(unknown.exists())
        self.assertFalse(cleanup.errors)

    def test_manual_scan_does_not_enter_submission_directory(self):
        sid = uuid4()
        root = self.paths.submission_directory("Movies", sid)
        root.mkdir()
        source = root / "Movie.2026.mkv"
        source.write_bytes(b"media")
        self.processor.scan("Movies", now=1)
        result = self.processor.scan("Movies", now=2)
        self.assertFalse(result.placed)
        self.assertTrue(source.exists())
