import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from backend.services.plex_library import PlexPaths
from backend.services.plex_placement import (
    PlacementError,
    _fingerprint,
)
from backend.services.plex_placement_journal import PlacementJournal
from backend.services.plex_receipts import ReceiptStore
from backend.services.plex_processor import MediaProcessor


class JournalTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.paths = PlexPaths(
            self.root / 'Temp',
            self.root / 'Media',
        )

        self.source = (
            self.paths.staging_directory('Movies')
            / 'Example.2026.mkv'
        )

        self.destination = (
            self.paths.library_directory('Movies')
            / 'Example (2026).mkv'
        )

        for path in (self.source, self.destination):
            path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

        self.source.write_bytes(b'new version')
        self.destination.write_bytes(b'old version')

        self.receipts = ReceiptStore(
            self.root / 'receipts'
        )

        self.guard = Mock()
        self.confirm = Mock()

        self.journal = self.restart()

    def restart(self):
        return PlacementJournal(
            self.root / 'journal',
            self.paths,
            self.receipts,
            guard_storage=self.guard,
            confirm_storage=self.confirm,
        )

    def run_placement(self):
        return self.journal.process(
            self.source,
            self.destination,
            expected=_fingerprint(self.source),
        )

    def backups(self):
        return list(
            self.destination.parent.glob(
                '.rh-tmp-plex-backup-*'
            )
        )

    def test_success_replaces_and_cleans(self):
        receipt = self.run_placement()

        self.assertTrue(receipt.replaced_existing)
        self.assertFalse(self.source.exists())

        self.assertEqual(
            self.destination.read_bytes(),
            b'new version',
        )

        self.assertEqual(self.backups(), [])
        self.assertFalse(self.journal.pending.exists())

    def test_receipt_failure_preserves_old_and_new(self):
        with patch.object(
            self.receipts,
            'save',
            side_effect=OSError('disk full'),
        ):
            with self.assertRaises(OSError):
                self.run_placement()

        self.assertEqual(
            self.source.read_bytes(),
            b'new version',
        )

        self.assertEqual(
            self.backups()[0].read_bytes(),
            b'old version',
        )

        self.assertTrue(self.journal.pending.exists())

        self.journal = self.restart()

        receipt = self.run_placement()

        self.assertTrue(receipt.replaced_existing)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.backups(), [])

    def test_storage_confirmation_failure_retains_old_copy(self):
        self.confirm.side_effect = OSError(
            'storage error'
        )

        with self.assertRaises(OSError):
            self.run_placement()

        self.assertTrue(self.source.exists())

        self.assertEqual(
            self.backups()[0].read_bytes(),
            b'old version',
        )

        self.confirm.side_effect = None

        self.run_placement()

        self.assertFalse(self.source.exists())

    def test_unresolved_intent_blocks_other_source(self):
        with patch.object(
            self.receipts,
            'save',
            side_effect=OSError,
        ):
            with self.assertRaises(OSError):
                self.run_placement()

        other = self.source.parent / 'Other.2026.mkv'
        other.write_bytes(b'another')

        with self.assertRaises(PlacementError):
            self.restart().process(
                other,
                self.destination.parent / 'Other (2026).mkv',
                expected=_fingerprint(other),
            )

        self.assertTrue(other.exists())

    def test_unexpected_destination_not_overwritten(self):
        with patch.object(
            self.receipts,
            'save',
            side_effect=OSError,
        ):
            with self.assertRaises(OSError):
                self.run_placement()

        self.destination.write_bytes(
            b'external replacement'
        )

        with self.assertRaises(PlacementError):
            self.run_placement()

        self.assertEqual(
            self.destination.read_bytes(),
            b'external replacement',
        )

        self.assertEqual(
            self.backups()[0].read_bytes(),
            b'old version',
        )

    def test_restart_after_source_removal(self):
        original = Path.unlink

        def fail_pending(path, *args, **kwargs):
            if path == self.journal.pending:
                raise OSError(
                    'crash before journal cleanup'
                )

            return original(path, *args, **kwargs)

        with patch.object(
            Path,
            'unlink',
            fail_pending,
        ):
            with self.assertRaises(OSError):
                self.run_placement()

        self.assertFalse(self.source.exists())

        self.assertTrue(
            self.restart().recover_finished()
        )

        self.assertFalse(self.journal.pending.exists())

    def test_processor_uses_journal(self):
        processor = MediaProcessor(
            self.paths,
            load_receipt=self.receipts.load,
            save_receipt=self.receipts.save,
            confirm_storage=self.confirm,
            placement_journal=self.journal,
        )

        processor.scan('Movies', now=100)

        result = processor.scan('Movies', now=131)

        self.assertEqual(len(result.placed), 1)
        self.assertFalse(self.source.exists())

    def test_failed_publication_retains_backup(self):
        with patch(
            'backend.services.plex_placement_journal.publish_media',
            side_effect=OSError,
        ):
            with self.assertRaises(OSError):
                self.run_placement()

        self.assertEqual(
            self.destination.read_bytes(),
            b'old version',
        )

        self.assertEqual(
            self.backups()[0].read_bytes(),
            b'old version',
        )

        self.assertTrue(self.source.exists())

    def test_missing_source_without_receipt_blocks_recovery(self):
        with patch.object(
            self.receipts,
            'save',
            side_effect=OSError,
        ):
            with self.assertRaises(OSError):
                self.run_placement()

        self.source.unlink()

        with self.assertRaises(PlacementError):
            self.restart().recover_finished()

        self.assertEqual(
            self.backups()[0].read_bytes(),
            b'old version',
        )

    def test_guard_failure_leaves_original_untouched(self):
        self.guard.side_effect = OSError(
            'mount absent'
        )

        with self.assertRaises(OSError):
            self.run_placement()

        self.assertEqual(
            self.destination.read_bytes(),
            b'old version',
        )

        self.assertFalse(self.journal.pending.exists())


if __name__ == "__main__":
    unittest.main()
