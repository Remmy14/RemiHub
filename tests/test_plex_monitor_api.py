import unittest

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from backend.services.plex_jd2_evidence import (
    JobSnapshot,
    normalize_job,
)
from backend.services.plex_library import PlexPaths
from backend.services.plex_monitor_api import (
    MonitorAPI,
    project_snapshot,
)
from backend.services.plex_readiness import (
    SubmissionEvidence,
    SubmissionMode,
)
from backend.services.plex_repository import StoredSubmission
from backend.services.plex_submission import SubmissionResult


class MonitorAPITests(unittest.TestCase):

    def setUp(self):
        self.paths = PlexPaths(
            Path("/test/Temp"),
            Path("/test"),
        )

        self.sid = uuid4()

        self.submission = StoredSubmission(
            submission_id=self.sid,
            library="TV",
            name="Example season",
            destination=self.paths.submission_directory(
                "TV", self.sid
            ),
            jd2_job_id=42,
            outcome="succeeded",
            message="Internal message",
            known_download_ids=frozenset({10, 11}),
            contains_archives=False,
            created_at=datetime.now(timezone.utc),
            completed_at=None,
            jd2_removed_at=None,
        )

        self.repo = Mock()
        self.repo.paths = self.paths

        self.repo.get.return_value = self.submission

        self.repo.list_monitor_submissions.return_value = (
            self.submission,
        )

        self.repo.count_submission_placements.return_value = 1
        self.repo.latest_submission_placement.return_value = None
        self.repo.monitor_placement_summaries.return_value = {self.sid: (1, None)}

        self.observe = Mock()
        self.submit = Mock()

        self.api = MonitorAPI(
            self.repo,
            observe=self.observe,
            submit=self.submit,
        )

        self.observe.return_value = self.snapshot()

    def snapshot(self, *, unknown_size=False):
        links = [
            {
                "uuid": 10,
                "jobUUID": 42,
                "packageUUID": 100,
                "name": "Show.S01E01.mkv",
                "finished": True,
                "bytesLoaded": 100,
                "bytesTotal": 100,
                "private_url": "https://private.example",
            },
            {
                "uuid": 11,
                "jobUUID": 42,
                "packageUUID": 100,
                "name": "Show.S01E02.mkv",
                "finished": False,
                "bytesLoaded": 200,
                "bytesTotal": -1 if unknown_size else 900,
                "speed": 20,
            },
        ]

        return normalize_job(
            self.submission.destination,
            42,
            downloads=links,
            grabbed=[],
            packages=[{
                "uuid": 100,
                "name": "Season 1",
                "saveTo": str(self.submission.destination),
                "childCount": 2,
            }],
            collecting=False,
            extraction_queue=[],
            previous_download_ids=None,
        )

    def test_progress_uses_total_bytes(self):
        result = project_snapshot(self.snapshot())

        self.assertEqual(
            result["progress"]["percent"],
            30.0,
        )

        self.assertEqual(
            result["progress"]["finished_files"],
            1,
        )

    def test_unknown_size_does_not_invent_percentage(self):
        result = project_snapshot(
            self.snapshot(unknown_size=True)
        )

        self.assertIsNone(
            result["progress"]["percent"]
        )

        self.assertIsNone(
            result["progress"]["bytes_total"]
        )

    def test_package_contains_individual_files(self):
        result = project_snapshot(self.snapshot())

        self.assertEqual(len(result["packages"]), 1)
        self.assertEqual(result["packages"][0]["name"], "Season 1")

        self.assertEqual(
            len(result["packages"][0]["files"]),
            2,
        )

    def test_multi_movie_names_and_parent_progress_share_unique_links(self):
        links = [
            {
                "uuid": 10, "jobUUID": 42, "packageUUID": 100,
                "name": "First.Movie.2026.mkv", "finished": True,
                "bytesLoaded": 100, "bytesTotal": 100, "speed": 0,
            },
            {
                "uuid": 11, "jobUUID": 42, "packageUUID": 100,
                "name": "Second.Movie.2026.mkv", "finished": False,
                "bytesLoaded": 50, "bytesTotal": 200, "speed": 20,
            },
            {
                "uuid": 12, "jobUUID": 42, "packageUUID": 101,
                "name": "Third.Movie.2026.mkv", "finished": False,
                "bytesLoaded": 75, "bytesTotal": 300, "speed": 30,
            },
        ]
        packages = [
            {
                "uuid": 100, "name": f"RemiHub - Movies - {self.sid}",
                "saveTo": str(self.submission.destination), "childCount": 2,
                "bytesLoaded": 9999, "bytesTotal": 9999,
            },
            {
                "uuid": 101, "name": f"RemiHub - Movies - {self.sid}",
                "saveTo": str(self.submission.destination), "childCount": 1,
                "bytesLoaded": 9999, "bytesTotal": 9999,
            },
        ]
        snapshot = normalize_job(
            self.submission.destination, 42, downloads=links,
            grabbed=[], packages=packages, collecting=False,
            extraction_queue=[],
        )
        result = project_snapshot(snapshot, submission_name="Movie collection")
        first, second = result["packages"]

        self.assertEqual(first["name"], "First.Movie.2026, Second.Movie.2026")
        self.assertEqual(second["name"], "Third.Movie.2026")
        self.assertEqual([first["id"], second["id"]], ["100", "101"])
        self.assertEqual(
            [file["id"] for package in result["packages"] for file in package["files"]],
            ["10", "11", "12"],
        )
        self.assertEqual(result["progress"]["total_files"], 3)
        self.assertEqual(result["progress"]["finished_files"], 1)
        self.assertEqual(result["progress"]["bytes_loaded"], 225)
        self.assertEqual(result["progress"]["bytes_total"], 600)
        self.assertEqual(result["progress"]["percent"], 37.5)
        self.assertEqual(result["progress"]["speed_bytes_per_second"], 50)
        self.assertEqual(
            result["progress"]["bytes_loaded"],
            sum(package["progress"]["bytes_loaded"] for package in result["packages"]),
        )
        self.observe.return_value = snapshot
        detail = self.api.get_submission(self.sid)
        self.assertEqual(detail["id"], str(self.sid))
        self.assertEqual(detail["job_id"], "42")

    def test_generated_name_falls_back_to_submission_for_empty_package(self):
        snapshot = JobSnapshot(
            evidence=SubmissionEvidence(mode=SubmissionMode.UNKNOWN),
            reason="discovering",
            packages=({"uuid": 100, "name": f"RemiHub - Movies - {self.sid}"},),
        )
        result = project_snapshot(snapshot, submission_name="Movie collection")
        self.assertEqual(result["packages"][0]["name"], "Movie collection")

    def test_ancillary_links_do_not_hide_media_or_supply_package_title(self):
        def observe_names(names):
            links = [
                {
                    "uuid": 10 + index, "jobUUID": 42, "packageUUID": 100,
                    "name": name, "finished": False,
                    "bytesLoaded": 0, "bytesTotal": 100,
                }
                for index, name in enumerate(names)
            ]
            return normalize_job(
                self.submission.destination, 42, downloads=links,
                grabbed=[], packages=[{
                    "uuid": 100, "name": f"RemiHub - Movies - {self.sid}",
                    "saveTo": str(self.submission.destination),
                    "childCount": len(links),
                }], collecting=False, extraction_queue=[],
            )

        with_media = project_snapshot(
            observe_names(["English.srt", "Spanish.srt", "Movie.2026.mkv"]),
            submission_name="Movie collection",
        )
        self.assertEqual(with_media["packages"][0]["name"], "Movie.2026")
        self.assertEqual(with_media["progress"]["total_files"], 3)

        with_archive = project_snapshot(
            observe_names(["English.srt", "Movie.Release.2026.rar"]),
            submission_name="Movie collection",
        )
        self.assertEqual(with_archive["packages"][0]["name"], "Movie.Release.2026")

        ancillary_only = project_snapshot(
            observe_names(["English.srt", "release.nfo"]),
            submission_name="Movie collection",
        )
        self.assertEqual(ancillary_only["packages"][0]["name"], "Movie collection")

    def test_duplicate_projection_links_are_unavailable(self):
        snapshot = self.snapshot()
        duplicate = replace(snapshot, links=snapshot.links + (snapshot.links[0],))
        result = project_snapshot(duplicate)
        self.assertFalse(result["available"])
        self.assertIsNone(result["progress"])

    def test_speed_excludes_finished_files(self):
        result = project_snapshot(self.snapshot())

        self.assertEqual(
            result["progress"]["speed_bytes_per_second"],
            20,
        )

    def test_jd2_identifiers_are_strings(self):
        result = project_snapshot(self.snapshot())

        package = result["packages"][0]

        self.assertEqual(package["id"], "100")

        self.assertEqual(
            package["files"][0]["id"],
            "10",
        )

    def test_private_fields_not_exposed(self):
        result = self.api.get_submission(self.sid)

        rendered = repr(result)

        self.assertNotIn("private.example", rendered)
        self.assertNotIn("Internal message", rendered)
        self.assertNotIn("/test/Temp", rendered)

    def test_archive_media_count_ignores_historical_sample(self):
        submission = replace(
            self.submission,
            contains_archives=True,
            archive_media_paths=frozenset({
                self.submission.destination / "Show.S01E01.mkv",
                self.submission.destination / "Show.sample.mkv",
            }),
        )
        self.repo.list_monitor_submissions.return_value = (submission,)
        self.assertEqual(
            self.api.list_submissions()["data"][0]["expected_archive_media"],
            1,
        )

    def test_default_list_does_not_query_jd2(self):
        self.api.list_submissions()

        self.observe.assert_not_called()

    def test_live_list_excludes_expanded_packages(self):
        result = self.api.list_submissions(
            include_live=True
        )

        live = result["data"][0]["live"]

        self.assertNotIn("packages", live)

        self.assertEqual(
            result["data"][0]["state"],
            "downloading",
        )

    def test_lightweight_list_reports_current_placement_and_processing(self):
        placed_at = datetime(2026, 12, 12, 12, 34, 56, tzinfo=timezone.utc)
        self.repo.monitor_placement_summaries.return_value = {self.sid: (25, placed_at)}
        self.repo.list_monitor_submissions.return_value = (
            replace(self.submission, processing_phase="processing",
                    processing_file="Episode.25.mkv"),
        )
        result = self.api.list_submissions(include_live=False)["data"][0]
        self.assertEqual(result["placed_files"], 25)
        self.assertEqual(result["latest_placement_at"], placed_at.isoformat())
        self.assertEqual(result["processing"]["current_file"], "Episode.25.mkv")
        self.assertEqual(result["state"], "active")  # Existing Android contract.
        self.repo.monitor_placement_summaries.assert_called_with([self.sid])
        self.repo.count_submission_placements.assert_not_called()
        self.observe.assert_not_called()

    def test_interrupted_processing_is_marked_unconfirmed(self):
        self.repo.get.return_value = replace(
            self.submission, processing_phase="processing",
            processing_file="Long.Movie.mkv",
            processing_updated_at=datetime.now(timezone.utc) - timedelta(minutes=11),
        )
        result = self.api.get_submission(self.sid)
        self.assertTrue(result["processing"]["stale"])
        self.assertEqual(result["state"], "downloading")

    def test_expanded_submission_includes_packages(self):
        result = self.api.get_submission(self.sid)

        self.assertEqual(
            len(result["live"]["packages"]),
            1,
        )

    def test_completed_submission_does_not_query_jd2(self):
        self.repo.get.return_value = replace(
            self.submission,
            completed_at=datetime.now(timezone.utc),
        )

        result = self.api.get_submission(self.sid)

        self.assertEqual(
            result["state"],
            "completed",
        )

        self.observe.assert_not_called()

    def test_failed_submission_requires_attention(self):
        self.repo.get.return_value = replace(
            self.submission,
            outcome="failed",
            jd2_job_id=None,
        )

        result = self.api.get_submission(self.sid)

        self.assertEqual(
            result["state"],
            "attention_required",
        )

        self.observe.assert_not_called()

    def test_unknown_submission_returns_none(self):
        self.repo.get.return_value = None

        self.assertIsNone(
            self.api.get_submission(self.sid)
        )

    def test_api_outage_not_presented_as_zero_progress(self):
        self.observe.return_value = JobSnapshot(
            evidence=SubmissionEvidence(
                mode=SubmissionMode.UNKNOWN,
            ),
            reason="evidence_unavailable",
        )

        result = self.api.get_submission(self.sid)

        self.assertFalse(
            result["live"]["available"]
        )

        self.assertIsNone(
            result["live"]["progress"]
        )

    def test_api_exception_does_not_expose_private_details(self):
        self.observe.side_effect = RuntimeError(
            "Private connection details"
        )

        result = self.api.get_submission(self.sid)

        self.assertEqual(
            result["state"],
            "evidence_unavailable",
        )

        self.assertNotIn(
            "Private connection details",
            repr(result),
        )

    def test_live_query_limit(self):
        with self.assertRaises(ValueError):
            self.api.list_submissions(
                limit=11,
                include_live=True,
            )

        self.observe.assert_not_called()

    def test_read_operations_do_not_write_history(self):
        self.api.get_submission(self.sid)

        self.api.list_submissions(
            include_live=True
        )

        self.repo.record_observation.assert_not_called()
        self.repo.record_placement.assert_not_called()
        self.repo.record_completion.assert_not_called()
        self.repo.record_pending.assert_not_called()
        self.submit.assert_not_called()

    def test_submission_uses_existing_persistence_callbacks(self):
        self.submit.return_value = SubmissionResult(
            self.sid,
            42,
            "succeeded",
            "Accepted",
        )

        result = self.api.create_submission(
            urls="https://example.test/download",
            library="TV",
            name="Example",
        )

        self.assertEqual(
            result["outcome"],
            "succeeded",
        )
        self.assertEqual(result["message"], "Accepted")

        self.submit.assert_called_once_with(
            "https://example.test/download",
            "TV",
            "Example",
            paths=self.paths,
            record_pending=self.repo.record_pending,
            record_outcome=self.repo.record_outcome,
        )

    def test_submission_passes_password_without_returning_it(self):
        password = "  Secret VALUE  "
        self.submit.return_value = SubmissionResult(
            self.sid, 42, "succeeded", "Accepted",
        )

        result = self.api.create_submission(
            urls="https://example.test/download",
            library="TV", name="Example", archive_password=password,
        )

        self.assertEqual(self.submit.call_args.kwargs["archive_password"], password)
        self.assertNotIn(password, repr(result))


if __name__ == "__main__":
    unittest.main()
