import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from backend.services.plex_completion import CompletionBlocked, prepare_completion, finalize_completion
from backend.services.plex_jd2_evidence import normalize_job
from backend.services.plex_repository import StoredSubmission


class CompletionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        parent = Path(directory.name)
        self.sid = uuid4()
        self.root = parent / str(self.sid)
        self.root.mkdir()
        self.media = self.root / "Movie.2026.mkv"
        self.sample = self.root / "Movie.sample.mkv"
        self.destination = parent / "Movies" / "Movie (2026).mkv"
        self.submission = StoredSubmission(
            submission_id=self.sid, library="Movies", name="Movie",
            destination=self.root, jd2_job_id=42, outcome="succeeded",
            message="", known_download_ids=frozenset({10, 11}),
            contains_archives=False, created_at=datetime.now(timezone.utc),
            completed_at=None, jd2_removed_at=None,
        )
        links = [
            {"uuid": 10, "jobUUID": 42, "packageUUID": 100,
             "name": self.media.name, "finished": True},
            {"uuid": 11, "jobUUID": 42, "packageUUID": 100,
             "name": self.sample.name, "finished": True},
        ]
        self.snapshot = normalize_job(
            self.root, 42, downloads=links, grabbed=[],
            packages=[{"uuid": 100, "saveTo": str(self.root), "childCount": 2}],
            collecting=False, extraction_queue=[],
            previous_download_ids=frozenset({10, 11}),
        )

    def test_historical_sample_placement_does_not_block_full_media(self):
        plan = prepare_completion(
            self.submission, self.snapshot,
            {self.media: self.destination, self.sample: self.destination},
        )
        self.assertEqual(plan.expected_media, frozenset({self.media}))
        self.assertEqual(plan.download_ids, frozenset({10, 11}))

    def test_missing_full_media_placement_blocks_completion(self):
        with self.assertRaises(CompletionBlocked):
            prepare_completion(self.submission, self.snapshot, {self.sample: self.destination})

    def test_colliding_expected_destinations_block_completion(self):
        second = self.root / "Movie.2026.720p.mkv"
        links = [
            {"uuid": 10, "jobUUID": 42, "packageUUID": 100,
             "name": self.media.name, "finished": True},
            {"uuid": 11, "jobUUID": 42, "packageUUID": 100,
             "name": second.name, "finished": True},
        ]
        snapshot = normalize_job(
            self.root, 42, downloads=links, grabbed=[],
            packages=[{"uuid": 100, "saveTo": str(self.root), "childCount": 2}],
            collecting=False, extraction_queue=[],
            previous_download_ids=frozenset({10, 11}),
        )
        with self.assertRaisesRegex(CompletionBlocked, "shares a library destination"):
            prepare_completion(self.submission, snapshot, {
                self.media: self.destination, second: self.destination,
            })

    def test_completion_does_not_rehash_final_media(self):
        plan = prepare_completion(self.submission, self.snapshot, {self.media: self.destination})
        self.root.rmdir()
        repository = Mock()
        repository.record_completion.return_value = True
        self.assertTrue(finalize_completion(plan, repository, guard_storage=lambda: None))
        repository.record_completion.assert_called_once_with(plan)

    def test_staging_root_blocks_completion(self):
        plan = prepare_completion(self.submission, self.snapshot, {self.media: self.destination})
        with self.assertRaises(CompletionBlocked):
            finalize_completion(plan, Mock(), guard_storage=lambda: None)
