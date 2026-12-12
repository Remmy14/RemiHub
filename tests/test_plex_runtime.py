import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.services.plex_jd2_evidence import normalize_job
from backend.services.plex_library import PlexPaths
from backend.services.plex_processor import MediaProcessor
from backend.services.plex_repository import StoredSubmission
from backend.services.plex_runtime import PlexRuntime


class RuntimeIsolationTests(unittest.TestCase):
    def test_bad_file_does_not_stop_other_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = PlexPaths(root / "Temp", root)
            for library in ("Movies", "TV", "Concerts"):
                paths.staging_directory(library).mkdir(parents=True)
                paths.library_directory(library).mkdir()
            submissions = []
            snapshots = {}
            for name in ("NoYear.mkv", "Good.2026.mkv"):
                sid = uuid4()
                stage = paths.submission_directory("Movies", sid)
                stage.mkdir()
                (stage / name).write_bytes(b"media")
                submissions.append(StoredSubmission(
                    sid, "Movies", name, stage, 42 if name.startswith("No") else 43,
                    "succeeded", "", frozenset({10}), False,
                    datetime.now(timezone.utc), None, None,
                ))
                job = submissions[-1].jd2_job_id
                snapshots[stage] = normalize_job(
                    stage, job,
                    downloads=[{"uuid": 10, "jobUUID": job, "packageUUID": 100,
                                "name": name, "finished": True}],
                    grabbed=[], packages=[{"uuid": 100, "saveTo": str(stage), "childCount": 1}],
                    collecting=False, extraction_queue=[], previous_download_ids=frozenset({10}),
                )
            repo = Mock()
            repo.list_active.return_value = tuple(submissions)
            repo.libraries_with_placements.return_value = frozenset()
            repo.record_placement.return_value = True
            processor = MediaProcessor(paths, record_placement=repo.record_placement, stability_seconds=0)
            update = Mock()
            runtime = PlexRuntime(
                processor, repo, guard_storage=lambda: None,
                maintenance_active=lambda: False, update_library=update,
                observe=lambda stage, job, **kwargs: snapshots[stage],
            )
            runtime.run_once(now=1)
            report = runtime.run_once(now=2)
            self.assertEqual(report.media_placed, 1)
            self.assertEqual(len([issue for issue in report.issues if issue.stage == "processing"]), 1)
            self.assertEqual(repo.record_placement.call_count, 1)
            self.assertFalse((submissions[1].destination / "Good.2026.mkv").exists())
            self.assertTrue((paths.library_directory("Movies") / "Good (2026).mkv").exists())
            update.assert_called()

    def test_committed_placement_triggers_scan_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = PlexPaths(root / "Temp", root)
            repo = Mock()
            repo.list_active.return_value = ()
            repo.libraries_with_placements.return_value = frozenset({"Movies"})
            update = Mock()
            runtime = PlexRuntime(
                MediaProcessor(paths, record_placement=repo.record_placement),
                repo, guard_storage=lambda: None,
                maintenance_active=lambda: False, update_library=update,
            )
            first = runtime.run_once()
            self.assertEqual(first.libraries_updated, ("Movies",))
            self.assertEqual(runtime.run_once().libraries_updated, ())
            update.assert_called_once()
            repo.libraries_with_placements.assert_called_once()

    def test_recovered_scan_failure_retries_next_cycle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = PlexPaths(root / "Temp", root)
            repo = Mock()
            repo.list_active.return_value = ()
            repo.libraries_with_placements.return_value = frozenset({"Movies"})
            update = Mock(side_effect=[RuntimeError("Plex unavailable"), None])
            runtime = PlexRuntime(
                MediaProcessor(paths, record_placement=repo.record_placement),
                repo, guard_storage=lambda: None,
                maintenance_active=lambda: False, update_library=update,
            )
            self.assertEqual(runtime.run_once().libraries_updated, ())
            self.assertEqual(runtime.run_once().libraries_updated, ("Movies",))
            self.assertEqual(update.call_count, 2)

    def test_cleanup_error_after_recording_still_schedules_scan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = PlexPaths(root / "Temp", root)
            for library in ("Movies", "TV", "Concerts"):
                paths.staging_directory(library).mkdir(parents=True)
                paths.library_directory(library).mkdir()
            repo = Mock()
            repo.list_active.return_value = ()
            repo.libraries_with_placements.return_value = frozenset()
            update = Mock()
            processor = MediaProcessor(
                paths, record_placement=repo.record_placement,
                stability_seconds=0,
            )
            runtime = PlexRuntime(
                processor, repo, guard_storage=lambda: None,
                maintenance_active=lambda: False, update_library=update,
                manual_staging_enabled=True,
            )
            # Finish startup scan recovery before this new placement.
            runtime.run_once(now=1)
            source = paths.staging_directory("Movies") / "Good.2026.mkv"
            source.write_bytes(b"media")
            runtime.run_once(now=2)

            def unlink_then_fail(placement):
                placement.source.unlink()
                raise OSError("staging directory fsync failed")

            with patch("backend.services.plex_processor.remove_staged_source", side_effect=unlink_then_fail):
                report = runtime.run_once(now=3)
            self.assertEqual(report.media_placed, 0)
            self.assertEqual(report.libraries_updated, ("Movies",))
            self.assertTrue(any(issue.stage == "processing" for issue in report.issues))
            self.assertFalse(source.exists())
            self.assertTrue((paths.library_directory("Movies") / "Good (2026).mkv").exists())
            repo.record_placement.assert_called_once()
            update.assert_called_once()
