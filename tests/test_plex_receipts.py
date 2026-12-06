import hashlib
import os
import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from backend.services.plex_placement import PlacementReceipt
from backend.services.plex_processor import MediaProcessor
from backend.services.plex_library import PlexPaths
from backend.services.plex_readiness import FileFingerprint

from backend.services.plex_receipts import (
    ReceiptError,
    ReceiptStore,
)


class ReceiptStoreTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.state = self.root / "receipts"

        self.store = ReceiptStore(self.state)

        self.source = self.root / "Source.2026.mkv"
        self.destination = self.root / "Destination.mkv"

        self.content = b"synthetic media"

        self.source.write_bytes(self.content)

        self.fingerprint = FileFingerprint.from_stat(
            self.source.lstat()
        )

        self.receipt = PlacementReceipt(
            source=self.source,
            destination=self.destination,
            source_fingerprint=self.fingerprint,
            size=len(self.content),
            sha256=hashlib.sha256(
                self.content
            ).hexdigest(),
            replaced_existing=False,
            reused_existing=False,
        )

    def test_missing_receipt(self):
        self.assertIsNone(
            self.store.load(
                self.source,
                self.fingerprint,
            )
        )

    def test_save_and_load(self):
        self.store.save(self.receipt)

        self.assertEqual(
            self.store.load(
                self.source,
                self.fingerprint,
            ),
            self.receipt,
        )

    def test_receipt_survives_store_restart(self):
        self.store.save(self.receipt)

        restarted = ReceiptStore(self.state)

        self.assertEqual(
            restarted.load(
                self.source,
                self.fingerprint,
            ),
            self.receipt,
        )

    def test_receipt_directory_and_file_are_private(self):
        self.store.save(self.receipt)

        self.assertEqual(
            self.state.stat().st_mode & 0o777,
            0o700,
        )

        receipt_file = next(
            self.state.glob("*.json")
        )

        self.assertEqual(
            receipt_file.stat().st_mode & 0o777,
            0o600,
        )

    def test_identical_receipt_save_is_idempotent(self):
        self.store.save(self.receipt)
        self.store.save(self.receipt)

        self.assertEqual(
            len(list(self.state.glob("*.json"))),
            1,
        )

        self.assertEqual(
            list(self.store.iter_receipts()),
            [self.receipt],
        )

    def test_conflicting_receipt_is_not_overwritten(self):
        self.store.save(self.receipt)

        conflict = replace(
            self.receipt,
            destination=self.root / "Other.mkv",
        )

        with self.assertRaises(ReceiptError):
            self.store.save(conflict)

        self.assertEqual(
            self.store.load(
                self.source,
                self.fingerprint,
            ),
            self.receipt,
        )

    def test_new_source_version_has_separate_receipt(self):
        self.store.save(self.receipt)

        self.source.write_bytes(
            b"replacement media contents"
        )

        fingerprint = FileFingerprint.from_stat(
            self.source.lstat()
        )

        self.assertIsNone(
            self.store.load(
                self.source,
                fingerprint,
            )
        )

        self.assertEqual(
            self.store.load(
                self.source,
                self.fingerprint,
            ),
            self.receipt,
        )

    def test_corrupt_receipt_fails_closed(self):
        self.store.save(self.receipt)

        path = next(self.state.glob("*.json"))

        path.write_text("invalid json")

        with self.assertRaises(ReceiptError):
            self.store.load(
                self.source,
                self.fingerprint,
            )

    def test_invalid_receipt_is_not_published(self):
        invalid = replace(
            self.receipt,
            sha256="invalid",
        )

        with self.assertRaises(ReceiptError):
            self.store.save(invalid)

        self.assertEqual(
            list(self.state.iterdir()),
            [],
        )

    def test_receipt_publication_failure_leaves_no_partial_file(self):
        with patch(
            "backend.services.plex_receipts.os.link",
            side_effect=OSError("disk full"),
        ):
            with self.assertRaises(OSError):
                self.store.save(self.receipt)

        self.assertEqual(
            list(self.state.iterdir()),
            [],
        )

    def test_enumeration_ignores_incomplete_receipt_files(self):
        self.store.save(self.receipt)

        (
            self.state / ".receipt-tmp-interrupted"
        ).write_text("partial data")

        self.assertEqual(
            list(self.store.iter_receipts()),
            [self.receipt],
        )

    def test_missing_store_directory_is_not_missing_receipt(self):
        self.state.rmdir()

        with self.assertRaises(FileNotFoundError):
            self.store.load(
                self.source,
                self.fingerprint,
            )

    def test_symlinked_receipt_directory_rejected(self):
        target = self.root / "LinkedReceipts"
        target.symlink_to(
            self.state,
            target_is_directory=True,
        )

        with self.assertRaises(ReceiptError):
            ReceiptStore(target)

    def test_receipt_filename_identity_is_checked(self):
        self.store.save(self.receipt)

        path = next(self.state.glob("*.json"))

        path.rename(
            self.state / ("0" * 64 + ".json")
        )

        with self.assertRaises(ReceiptError):
            list(self.store.iter_receipts())

    def test_processor_recovers_after_restart(self):
        paths = PlexPaths(
            staging_root=self.root / "Temp",
            media_root=self.root,
        )

        staging = paths.staging_directory("Movies")
        staging.mkdir(parents=True)

        paths.library_directory("Movies").mkdir()

        source = staging / "Example.2026.mkv"
        source.write_bytes(self.content)

        def create_processor(store):
            return MediaProcessor(
                paths,
                load_receipt=store.load,
                save_receipt=store.save,
                confirm_storage=lambda receipt: None,
            )

        processor = create_processor(self.store)

        processor.scan("Movies", now=100)

        with patch(
            "backend.services.plex_processor.remove_staged_source",
            side_effect=OSError("interrupted cleanup"),
        ):
            failed = processor.scan("Movies", now=131)

        self.assertEqual(len(failed.errors), 1)
        self.assertTrue(source.exists())

        restarted_store = ReceiptStore(self.state)

        self.assertEqual(
            len(list(restarted_store.iter_receipts())),
            1,
        )

        restarted = create_processor(restarted_store)

        restarted.scan("Movies", now=200)

        with patch(
            "backend.services.plex_processor.publish_media"
        ) as publish:
            result = restarted.scan(
                "Movies",
                now=231,
            )

        publish.assert_not_called()

        self.assertEqual(len(result.placed), 1)
        self.assertFalse(source.exists())

        destination = (
            self.root / "Movies" / "Example (2026).mkv"
        )

        self.assertEqual(
            destination.read_bytes(),
            self.content,
        )


if __name__ == "__main__":
    unittest.main()
