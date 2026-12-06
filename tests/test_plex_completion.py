import hashlib
import tempfile
import unittest

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from backend.services.plex_completion import (
    CompletionBlocked,
    finalize_completion,
    prepare_completion,
)
from backend.services.plex_jd2_evidence import normalize_job
from backend.services.plex_library import PlexPaths
from backend.services.plex_placement import PlacementReceipt
from backend.services.plex_readiness import FileFingerprint
from backend.services.plex_repository import StoredSubmission


class PlexCompletionTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.paths = PlexPaths(
            self.root / "Temp",
            self.root,
        )

        sid = uuid4()

        self.staging = self.paths.submission_directory(
            "Movies", sid
        )

        self.staging.parent.mkdir(parents=True)

        self.paths.library_directory("Movies").mkdir()

        self.submission = StoredSubmission(
            submission_id=sid,
            library="Movies",
            name="Example",
            destination=self.staging,
            jd2_job_id=42,
            outcome="succeeded",
            message="Accepted",
            known_download_ids=frozenset({10}),
            contains_archives=False,
            created_at=datetime.now(timezone.utc),
            completed_at=None,
            jd2_removed_at=None,
        )

        self.content = b"synthetic completed media"

        self.receipt = self.make_receipt(
            "Example.2026.mkv",
            "Example (2026).mkv",
        )

        self.repository = Mock()
        self.repository.record_completion.return_value = True

        self.guard = Mock()
        self.confirm = Mock()

    def make_receipt(self, source, destination):
        final = self.root / "Movies" / destination

        final.write_bytes(self.content)

        return PlacementReceipt(
            source=self.staging / source,
            destination=final,
            source_fingerprint=FileFingerprint(
                device=1,
                inode=2,
                size=len(self.content),
                modified_ns=3,
                changed_ns=4,
            ),
            size=len(self.content),
            sha256=hashlib.sha256(
                self.content
            ).hexdigest(),
            replaced_existing=False,
            reused_existing=False,
        )

    def link(self, link_id, name, **overrides):
        result = {
            "uuid": link_id,
            "jobUUID": 42,
            "packageUUID": 100,
            "name": name,
            "finished": True,
        }

        result.update(overrides)
        return result

    def snapshot(self, links=None, **overrides):
        if links is None:
            links = [
                self.link(10, "Example.2026.mkv")
            ]

        arguments = {
            "downloads": links,
            "grabbed": [],
            "packages": [{
                "uuid": 100,
                "saveTo": str(self.staging),
                "childCount": len(links),
            }],
            "collecting": False,
            "extraction_queue": [],
            "previous_download_ids": frozenset(
                link["uuid"] for link in links
            ),
        }

        arguments.update(overrides)

        return normalize_job(
            self.staging,
            42,
            **arguments,
        )

    def plan(self, **overrides):
        arguments = {
            "submission": self.submission,
            "snapshot": self.snapshot(),
            "receipts": [self.receipt],
        }

        arguments.update(overrides)

        return prepare_completion(**arguments)

    def finalize(self, plan=None):
        if plan is None:
            plan = self.plan()

        return finalize_completion(
            plan,
            self.repository,
            guard_storage=self.guard,
            confirm_storage=self.confirm,
        )

    def test_successful_direct_completion_plan(self):
        plan = self.plan()

        self.assertEqual(
            plan.download_ids,
            frozenset({10}),
        )

        self.assertEqual(
            plan.receipts,
            (self.receipt,),
        )

        self.assertEqual(
            plan.records[0].package_id,
            100,
        )

    def test_unfinished_download_blocks_completion(self):
        snapshot = self.snapshot([
            self.link(
                10,
                "Example.2026.mkv",
                finished=False,
            ),
        ])

        with self.assertRaises(CompletionBlocked):
            self.plan(snapshot=snapshot)

    def test_missing_receipt_blocks_completion(self):
        with self.assertRaises(CompletionBlocked):
            self.plan(receipts=[])

    def test_missing_second_media_receipt_blocks_completion(self):
        snapshot = self.snapshot([
            self.link(10, "Example.2026.mkv"),
            self.link(11, "Other.2026.mkv"),
        ])

        submission = replace(
            self.submission,
            known_download_ids=frozenset({10, 11}),
        )

        with self.assertRaises(CompletionBlocked):
            self.plan(
                snapshot=snapshot,
                submission=submission,
            )

    def test_foreign_receipt_does_not_satisfy_completion(self):
        foreign = replace(
            self.receipt,
            source=self.root / "Other.2026.mkv",
        )

        with self.assertRaises(CompletionBlocked):
            self.plan(receipts=[foreign])

    def test_receipts_from_other_submissions_ignored(self):
        foreign = replace(
            self.receipt,
            source=self.root / "Other.2026.mkv",
        )

        plan = self.plan(
            receipts=[self.receipt, foreign],
        )

        self.assertEqual(
            plan.receipts,
            (self.receipt,),
        )

    def test_duplicate_receipt_source_blocks_completion(self):
        with self.assertRaises(CompletionBlocked):
            self.plan(
                receipts=[self.receipt, self.receipt],
            )

    def test_inventory_must_match_durable_registry(self):
        submission = replace(
            self.submission,
            known_download_ids=frozenset({10, 11}),
        )

        with self.assertRaises(CompletionBlocked):
            self.plan(submission=submission)

    def archive_snapshot(self):
        return self.snapshot([
            self.link(
                10,
                "Example.rar",
                extractionStatus="SUCCESSFUL",
            ),
        ])

    def test_archive_requires_independent_output_inventory(self):
        submission = replace(
            self.submission,
            contains_archives=True,
        )

        with self.assertRaises(CompletionBlocked):
            self.plan(
                submission=submission,
                snapshot=self.archive_snapshot(),
            )

    def test_archive_completion_with_verified_inventory(self):
        submission = replace(
            self.submission,
            contains_archives=True,
        )

        plan = self.plan(
            submission=submission,
            snapshot=self.archive_snapshot(),
            archive_outputs=frozenset({
                self.receipt.source,
            }),
        )

        self.assertTrue(plan.contains_archives)

        self.assertEqual(
            plan.download_ids,
            frozenset({10}),
        )

    def test_archive_inventory_missing_receipt_blocks_completion(self):
        submission = replace(
            self.submission,
            contains_archives=True,
        )

        with self.assertRaises(CompletionBlocked):
            self.plan(
                submission=submission,
                snapshot=self.archive_snapshot(),
                archive_outputs=frozenset({
                    self.receipt.source,
                    self.staging / "Other.2026.mkv",
                }),
            )

    def test_unknown_download_requires_reconciliation(self):
        snapshot = self.snapshot([
            self.link(10, "Example.2026.mkv"),
            self.link(11, "Unknown.bin"),
        ])

        submission = replace(
            self.submission,
            known_download_ids=frozenset({10, 11}),
        )

        with self.assertRaises(CompletionBlocked):
            self.plan(
                snapshot=snapshot,
                submission=submission,
            )

    def test_successful_finalization(self):
        self.assertTrue(self.finalize())

        self.confirm.assert_called_once_with(
            self.receipt
        )

        self.repository.record_placement.assert_called_once_with(
            self.receipt
        )

        self.repository.record_completion.assert_called_once()

    def test_remaining_staging_directory_blocks_finalization(self):
        self.staging.mkdir()

        with self.assertRaises(CompletionBlocked):
            self.finalize()

        self.repository.record_completion.assert_not_called()

    def test_missing_staging_parent_blocks_finalization(self):
        self.staging.parent.rmdir()

        with self.assertRaises(CompletionBlocked):
            self.finalize()

        self.repository.record_completion.assert_not_called()

    def test_missing_destination_blocks_finalization(self):
        self.receipt.destination.unlink()

        with self.assertRaises(FileNotFoundError):
            self.finalize()

        self.repository.record_completion.assert_not_called()

    def test_corrupt_destination_blocks_finalization(self):
        self.receipt.destination.write_bytes(
            b"x" * self.receipt.size
        )

        with self.assertRaises(RuntimeError):
            self.finalize()

        self.repository.record_completion.assert_not_called()

    def test_storage_failure_blocks_finalization(self):
        self.guard.side_effect = OSError(
            "Storage unavailable"
        )

        with self.assertRaises(OSError):
            self.finalize()

        self.repository.record_completion.assert_not_called()

    def test_receipt_import_failure_blocks_finalization(self):
        self.repository.record_placement.side_effect = (
            RuntimeError("Database unavailable")
        )

        with self.assertRaises(RuntimeError):
            self.finalize()

        self.repository.record_completion.assert_not_called()

    def test_already_completed_transaction_is_idempotent(self):
        self.repository.record_completion.return_value = False

        self.assertFalse(self.finalize())


if __name__ == "__main__":
    unittest.main()
