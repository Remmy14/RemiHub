import tempfile
import unittest

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from backend.services.plex_jd2_evidence import (
    JobSnapshot,
    normalize_job,
)

from backend.services.plex_library import PlexPaths

from backend.services.plex_processor import MediaProcessor

from backend.services.plex_readiness import (
    SubmissionEvidence,
    SubmissionMode,
)

from backend.services.plex_receipts import ReceiptStore

from backend.services.plex_repository import StoredSubmission

from backend.services.plex_runtime import PlexRuntime


class PlexRuntimeTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.paths = PlexPaths(
            self.root / "Temp",
            self.root,
        )

        for library in ("Movies", "TV", "Concerts"):
            self.paths.staging_directory(library).mkdir(
                parents=True
            )
            self.paths.library_directory(library).mkdir()

        self.receipts = ReceiptStore(
            self.root / "receipts"
        )

        self.processor = MediaProcessor(
            self.paths,
            load_receipt=self.receipts.load,
            save_receipt=self.receipts.save,
            confirm_storage=lambda receipt: None,
        )

        self.repository = Mock()
        self.repository.list_active.return_value = ()
        self.repository.record_placement.return_value = True

        self.guard = Mock()
        self.manual_guard = Mock()
        self.maintenance = Mock(return_value=False)
        self.update = Mock()
        self.observe = Mock()

        self.runtime = PlexRuntime(
            self.processor,
            self.receipts,
            self.repository,
            guard_storage=self.guard,
            maintenance_active=self.maintenance,
            update_library=self.update,
            observe=self.observe,
            manual_staging_enabled=True,
            manual_staging_guard=self.manual_guard,
        )

    def write(self, path):
        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        path.write_bytes(b"synthetic media")

        return path

    def manual_movie(self):
        return self.write(
            self.paths.staging_directory("Movies")
            / "Example.2026.mkv"
        )

    def run_twice(self):
        first = self.runtime.run_once(now=100)
        second = self.runtime.run_once(now=131)

        return first, second

    def managed_submission(self, library="TV"):
        sid = uuid4()

        submission = StoredSubmission(
            submission_id=sid,
            library=library,
            name="Example season",
            destination=self.paths.submission_directory(
                library, sid
            ),
            jd2_job_id=42,
            outcome="succeeded",
            message="Accepted",
            known_download_ids=frozenset({10}),
            contains_archives=False,
            created_at=datetime.now(timezone.utc),
            completed_at=None,
            jd2_removed_at=None,
        )

        self.repository.list_active.return_value = (
            submission,
        )

        filename = (
            "Show.S01E01.mkv"
            if library == "TV"
            else "Artist.Live.2025.mkv"
        )
        source = self.write(
            submission.destination / filename
        )

        return submission, source

    def direct_observation(
        self,
        root,
        job_id,
        filename="Show.S01E01.mkv",
        **kwargs,
    ):
        return normalize_job(
            root,
            job_id,
            downloads=[{
                "uuid": 10,
                "jobUUID": job_id,
                "packageUUID": 100,
                "name": filename,
                "finished": True,
            }],
            grabbed=[],
            packages=[{
                "uuid": 100,
                "saveTo": str(root),
                "childCount": 1,
            }],
            collecting=False,
            extraction_queue=[],
            **kwargs,
        )

    def test_manual_pipeline_updates_plex_and_history(self):
        source = self.manual_movie()

        first, second = self.run_twice()

        self.assertEqual(first.media_placed, 0)
        self.assertEqual(second.media_placed, 1)
        self.assertFalse(source.exists())

        self.assertEqual(second.receipts_imported, 1)

        self.assertEqual(
            second.libraries_updated,
            ("Movies",),
        )

        self.update.assert_called_once_with("Movies")

        self.repository.record_placement.assert_called_once()

    def test_maintenance_prevents_processing(self):
        source = self.manual_movie()

        self.maintenance.return_value = True

        first, second = self.run_twice()

        self.assertTrue(first.paused)
        self.assertTrue(second.paused)
        self.assertTrue(source.exists())

        self.repository.list_active.assert_not_called()

        self.update.assert_not_called()

    def test_storage_failure_prevents_processing(self):
        source = self.manual_movie()

        self.guard.side_effect = OSError(
            "mount unavailable"
        )

        _, second = self.run_twice()

        self.assertTrue(second.paused)
        self.assertTrue(source.exists())
        self.assertEqual(second.media_placed, 0)

        self.repository.list_active.assert_not_called()

    def test_manual_staging_waits_until_jd2_is_idle(self):
        source = self.manual_movie()
        self.manual_guard.side_effect = RuntimeError(
            "JD2 download controller is active"
        )

        _, result = self.run_twice()

        self.assertTrue(source.exists())
        self.assertEqual(result.media_placed, 0)
        self.assertIn(
            "manual_processing",
            [issue.stage for issue in result.issues],
        )
        self.repository.list_active.assert_called()
        self.manual_guard.assert_called()

    def test_registry_outage_does_not_block_manual_media(self):
        source = self.manual_movie()

        self.repository.list_active.side_effect = (
            RuntimeError("database unavailable")
        )

        _, result = self.run_twice()

        self.assertEqual(result.media_placed, 1)
        self.assertFalse(source.exists())

        self.assertIn(
            "registry",
            [item.stage for item in result.issues],
        )

        self.update.assert_called_once_with("Movies")

    def test_history_outage_does_not_block_plex_scan(self):
        source = self.manual_movie()

        self.repository.record_placement.side_effect = (
            RuntimeError("database unavailable")
        )

        _, result = self.run_twice()

        self.assertEqual(result.media_placed, 1)
        self.assertFalse(source.exists())

        self.assertIn(
            "receipt_import",
            [item.stage for item in result.issues],
        )

        self.update.assert_called_once_with("Movies")

        self.repository.record_placement.side_effect = None

        recovered = self.runtime.run_once(now=162)

        self.assertEqual(
            recovered.receipts_imported,
            1,
        )

        self.update.assert_called_once()

    def test_failed_plex_scan_is_retried(self):
        self.manual_movie()

        self.update.side_effect = RuntimeError(
            "Plex unavailable"
        )

        _, failed = self.run_twice()

        self.assertEqual(failed.media_placed, 1)
        self.assertEqual(failed.libraries_updated, ())

        self.update.side_effect = None

        recovered = self.runtime.run_once(now=162)

        self.assertEqual(
            recovered.libraries_updated,
            ("Movies",),
        )

        self.assertEqual(self.update.call_count, 2)

    def test_concert_placement_refreshes_live_concerts_after_retry(self):
        _, source = self.managed_submission("Concerts")
        self.observe.side_effect = lambda root, job_id, **kwargs: (
            self.direct_observation(
                root,
                job_id,
                filename="Artist.Live.2025.mkv",
                **kwargs,
            )
        )

        self.update.side_effect = RuntimeError("Plex unavailable")

        _, failed = self.run_twice()

        self.assertEqual(failed.media_placed, 1)
        self.assertFalse(source.exists())
        self.assertEqual(failed.libraries_updated, ())
        self.assertIn(
            "plex_scan",
            [issue.stage for issue in failed.issues],
        )

        self.update.side_effect = None

        recovered = self.runtime.run_once(now=162)

        self.assertEqual(recovered.libraries_updated, ("Concerts",))
        self.assertEqual(
            [call.args for call in self.update.call_args_list],
            [("Live Concerts",), ("Live Concerts",)],
        )

    def test_successful_receipt_not_repeated_each_cycle(self):
        self.manual_movie()

        self.run_twice()

        result = self.runtime.run_once(now=162)

        self.assertEqual(result.receipts_imported, 0)
        self.assertEqual(result.libraries_updated, ())

        self.repository.record_placement.assert_called_once()
        self.update.assert_called_once()

    def test_managed_direct_download_processed(self):
        submission, source = self.managed_submission()

        self.observe.side_effect = self.direct_observation

        first, second = self.run_twice()

        self.assertEqual(first.media_placed, 0)
        self.assertEqual(second.media_placed, 1)
        self.assertFalse(source.exists())

        self.update.assert_called_once_with("TV Shows")

        # Existing durable ownership facts need no new write.
        self.repository.record_observation.assert_not_called()

        self.assertEqual(
            self.observe.call_args.kwargs[
                "previous_download_ids"
            ],
            frozenset({10}),
        )

    def test_new_ownership_facts_saved_before_processing(self):
        submission, source = self.managed_submission()

        self.repository.list_active.return_value = (
            replace(
                submission,
                known_download_ids=frozenset(),
            ),
        )

        self.observe.side_effect = self.direct_observation

        self.repository.record_observation.side_effect = (
            RuntimeError("registry unavailable")
        )

        _, result = self.run_twice()

        self.assertTrue(source.exists())
        self.assertEqual(result.media_placed, 0)

        self.repository.record_observation.assert_called()

    def test_jd2_outage_does_not_block_manual_files(self):
        _, managed = self.managed_submission()
        manual = self.manual_movie()

        self.observe.return_value = JobSnapshot(
            evidence=SubmissionEvidence(
                mode=SubmissionMode.UNKNOWN,
            ),
            reason="evidence_unavailable",
        )

        _, result = self.run_twice()

        self.assertTrue(managed.exists())
        self.assertFalse(manual.exists())
        self.assertEqual(result.media_placed, 1)

    def test_busy_discovery_does_not_seed_confirmation(self):
        _, source = self.managed_submission()

        def busy_then_quiet(root, job_id, **kwargs):
            if self.observe.call_count == 1:
                return JobSnapshot(
                    evidence=SubmissionEvidence(
                        mode=SubmissionMode.DIRECT,
                        discovery_complete=False,
                    ),
                    reason="discovering",
                    download_ids=frozenset({10}),
                    discovery_candidate=False,
                )

            return self.direct_observation(
                root,
                job_id,
                **kwargs,
            )

        self.observe.side_effect = busy_then_quiet

        _, second = self.run_twice()

        self.assertTrue(source.exists())
        self.assertEqual(second.media_placed, 0)

        self.assertIsNone(
            self.observe.call_args.kwargs[
                "previous_download_ids"
            ]
        )

        third = self.runtime.run_once(now=162)

        self.assertEqual(third.media_placed, 1)
        self.assertFalse(source.exists())

    def test_wrong_submission_root_rejected(self):
        submission, source = self.managed_submission()

        self.repository.list_active.return_value = (
            replace(
                submission,
                destination=self.root / "Wrong",
            ),
        )

        _, result = self.run_twice()

        self.assertTrue(source.exists())
        self.assertEqual(result.media_placed, 0)

        self.observe.assert_not_called()

    def test_managed_cleanup_deferred_until_completion(self):
        submission, source = self.managed_submission()

        info = self.write(
            submission.destination / "readme.txt"
        )

        self.observe.side_effect = self.direct_observation

        _, result = self.run_twice()

        self.assertEqual(result.media_placed, 1)
        self.assertFalse(source.exists())
        self.assertTrue(info.exists())

    def test_manual_processing_can_remain_disabled(self):
        source = self.manual_movie()

        self.runtime.manual_staging_enabled = False

        _, result = self.run_twice()

        self.assertTrue(source.exists())
        self.assertEqual(result.media_placed, 0)

    def test_runtime_errors_do_not_expose_exception_contents(self):
        self.repository.list_active.side_effect = (
            RuntimeError("private connection details")
        )

        result = self.runtime.run_once(now=100)

        self.assertNotIn(
            "private connection details",
            repr(result),
        )


    def test_direct_submission_finalizes_after_placement(self):
        submission, media = self.managed_submission()

        info = self.write(
            submission.destination / "readme.txt"
        )

        self.runtime.completion_enabled = True
        self.observe.side_effect = self.direct_observation

        self.repository.record_completion.return_value = True

        _, result = self.run_twice()

        self.assertEqual(result.media_placed, 1)
        self.assertEqual(result.submissions_completed, 1)

        self.assertFalse(media.exists())
        self.assertFalse(info.exists())
        self.assertFalse(submission.destination.exists())

        self.repository.record_completion.assert_called_once()

    def archive_observation(
        self,
        root,
        job_id,
        **kwargs,
    ):
        return normalize_job(
            root,
            job_id,
            downloads=[{
                "uuid": 10,
                "jobUUID": job_id,
                "packageUUID": 100,
                "name": "season.rar",
                "finished": True,
                "extractionStatus": "SUCCESSFUL",
            }],
            grabbed=[],
            packages=[{
                "uuid": 100,
                "saveTo": str(root),
                "childCount": 1,
            }],
            collecting=False,
            extraction_queue=[],
            **kwargs,
        )

    def setup_archive(self):
        submission, first = self.managed_submission()

        second = self.write(
            submission.destination / "Show.S01E02.mkv"
        )

        submission = replace(
            submission,
            contains_archives=True,
        )

        self.repository.list_active.return_value = (
            submission,
        )

        self.observe.side_effect = self.archive_observation

        self.repository.record_completion.return_value = True

        def persist_inventory(stored, paths):
            self.assertTrue(first.exists())
            self.assertTrue(second.exists())

            updated = replace(
                stored,
                archive_media_paths=paths,
            )

            self.repository.list_active.return_value = (
                updated,
            )

            return paths

        self.repository.record_archive_inventory.side_effect = (
            persist_inventory
        )

        return submission, first, second

    def test_archive_inventory_captured_before_placement(self):
        submission, first, second = self.setup_archive()

        self.runtime.run_once(now=100)

        self.repository.record_archive_inventory.assert_not_called()

        result = self.runtime.run_once(now=131)

        self.assertEqual(result.media_placed, 0)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

        self.repository.record_archive_inventory.assert_called_once()

        result = self.runtime.run_once(now=162)

        self.assertEqual(result.media_placed, 2)
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())

        self.repository.record_archive_inventory.assert_called_once()

    def test_archive_completion_uses_durable_inventory(self):
        submission, first, second = self.setup_archive()

        self.runtime.completion_enabled = True

        self.runtime.run_once(now=100)
        self.runtime.run_once(now=131)

        result = self.runtime.run_once(now=162)

        self.assertEqual(result.media_placed, 2)
        self.assertEqual(result.submissions_completed, 1)

        self.assertFalse(submission.destination.exists())

        plan = (
            self.repository.record_completion.call_args.args[0]
        )

        self.assertTrue(plan.contains_archives)

        self.assertEqual(
            {receipt.source for receipt in plan.receipts},
            {first, second},
        )

    def test_archive_inventory_failure_prevents_placement(self):
        submission, first, second = self.setup_archive()

        self.repository.record_archive_inventory.side_effect = (
            RuntimeError("Database unavailable")
        )

        self.runtime.run_once(now=100)
        self.runtime.run_once(now=131)

        result = self.runtime.run_once(now=162)

        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

        self.assertEqual(result.media_placed, 0)

        self.repository.record_completion.assert_not_called()

    def test_archive_inventory_change_blocks_processing(self):
        submission, first, second = self.setup_archive()

        self.runtime.run_once(now=100)
        self.runtime.run_once(now=131)

        third = self.write(
            submission.destination / "Show.S01E03.mkv"
        )

        result = self.runtime.run_once(now=162)

        self.assertEqual(result.media_placed, 0)

        self.assertTrue(first.exists())
        self.assertTrue(second.exists())
        self.assertTrue(third.exists())

    def test_pending_removals_are_reconciled_independently(self):
        sid = uuid4()

        self.repository.list_pending_removals.return_value = (
            sid,
        )

        reconcile = Mock()

        self.runtime.reconcile_pending = reconcile

        self.runtime.run_once(now=100)

        reconcile.assert_called_once_with(sid)


if __name__ == "__main__":
    unittest.main()
