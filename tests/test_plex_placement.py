import hashlib
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from backend.services import plex_placement as placement
from backend.services.plex_readiness import FileFingerprint


class PlexPlacementTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.staging = self.root / "Temp"
        self.library = self.root / "Movies"

        self.staging.mkdir()
        self.library.mkdir()

        self.source = self.staging / "Example.2026.mkv"
        self.destination = self.library / "Example (2026).mkv"

        self.content = b"synthetic new media contents"

        self.source.write_bytes(self.content)

    def fingerprint(self):
        return FileFingerprint.from_stat(
            self.source.lstat()
        )

    def publish(self):
        return placement.publish_media(
            self.source,
            self.destination,
            expected=self.fingerprint(),
        )

    def assert_no_temporary_files(self):
        self.assertEqual(
            list(self.library.glob(".rh-tmp-*")),
            [],
        )

    def test_publish_new_file(self):
        receipt = self.publish()

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

        self.assertTrue(self.source.exists())

        self.assertEqual(
            receipt.size,
            len(self.content),
        )

        self.assertFalse(receipt.replaced_existing)
        self.assertFalse(receipt.reused_existing)

        self.assert_no_temporary_files()

    def test_receipt_contains_content_hash(self):
        receipt = self.publish()

        self.assertEqual(
            receipt.sha256,
            hashlib.sha256(self.content).hexdigest(),
        )

    def test_cleanup_after_publication(self):
        receipt = self.publish()

        self.assertTrue(
            placement.remove_staged_source(receipt)
        )

        self.assertFalse(self.source.exists())

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

    def test_cleanup_is_idempotent(self):
        receipt = self.publish()

        self.assertTrue(
            placement.remove_staged_source(receipt)
        )

        self.assertFalse(
            placement.remove_staged_source(receipt)
        )

    def test_new_copy_replaces_larger_existing_file(self):
        self.destination.write_bytes(b"old data" * 1000)

        receipt = self.publish()

        self.assertTrue(receipt.replaced_existing)

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

    def test_new_copy_replaces_smaller_existing_file(self):
        self.destination.write_bytes(b"old")

        receipt = self.publish()

        self.assertTrue(receipt.replaced_existing)

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

    def test_same_size_different_content_is_replaced(self):
        self.destination.write_bytes(
            b"x" * len(self.content)
        )

        receipt = self.publish()

        self.assertTrue(receipt.replaced_existing)
        self.assertFalse(receipt.reused_existing)

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

    def test_identical_existing_content_is_reused(self):
        self.destination.write_bytes(self.content)

        original_inode = self.destination.stat().st_ino

        receipt = self.publish()

        self.assertTrue(receipt.reused_existing)
        self.assertFalse(receipt.replaced_existing)

        self.assertEqual(
            self.destination.stat().st_ino,
            original_inode,
        )

    def test_interrupted_publication_is_recoverable(self):
        first = self.publish()

        # Simulate restart before recording or cleaning up.
        second = self.publish()

        self.assertTrue(second.reused_existing)

        self.assertEqual(
            first.sha256,
            second.sha256,
        )

        placement.remove_staged_source(second)

        self.assertFalse(self.source.exists())

    def test_existing_hard_link_is_recovered(self):
        os.link(self.source, self.destination)

        receipt = self.publish()

        self.assertTrue(receipt.reused_existing)

        placement.remove_staged_source(receipt)

        self.assertFalse(self.source.exists())

        self.assertEqual(
            self.destination.read_bytes(),
            self.content,
        )

    def test_copy_failure_preserves_both_original_files(self):
        self.destination.write_bytes(b"old media")

        with patch.object(
            placement,
            "_copy_to_temporary",
            side_effect=OSError("disk full"),
        ):
            with self.assertRaises(OSError):
                self.publish()

        self.assertEqual(
            self.source.read_bytes(),
            self.content,
        )

        self.assertEqual(
            self.destination.read_bytes(),
            b"old media",
        )

        self.assert_no_temporary_files()

    def test_publication_failure_preserves_old_destination(self):
        self.destination.write_bytes(b"old media")

        with patch.object(
            placement.os,
            "replace",
            side_effect=PermissionError("not writable"),
        ):
            with self.assertRaises(PermissionError):
                self.publish()

        self.assertTrue(self.source.exists())

        self.assertEqual(
            self.destination.read_bytes(),
            b"old media",
        )

        self.assert_no_temporary_files()

    def test_changed_source_before_publication_is_rejected(self):
        original = self.fingerprint()

        self.source.write_bytes(b"changed media")

        with self.assertRaises(placement.PlacementError):
            placement.publish_media(
                self.source,
                self.destination,
                expected=original,
            )

        self.assertFalse(self.destination.exists())

    def test_source_change_during_copy_prevents_publication(self):
        original_copy = placement._copy_to_temporary

        def changing_copy(source, output, mode):
            result = original_copy(
                source,
                output,
                mode,
            )

            source.write_bytes(
                b"changed while copying"
            )

            return result

        self.destination.write_bytes(b"old media")

        with patch.object(
            placement,
            "_copy_to_temporary",
            side_effect=changing_copy,
        ):
            with self.assertRaises(placement.PlacementError):
                self.publish()

        self.assertTrue(self.source.exists())

        self.assertEqual(
            self.destination.read_bytes(),
            b"old media",
        )

        self.assert_no_temporary_files()

    def test_destination_change_during_copy_prevents_replacement(self):
        original_copy = placement._copy_to_temporary

        def changing_copy(source, output, mode):
            result = original_copy(
                source,
                output,
                mode,
            )

            self.destination.write_bytes(
                b"other writer's new destination"
            )

            return result

        self.destination.write_bytes(b"old media")

        with patch.object(
            placement,
            "_copy_to_temporary",
            side_effect=changing_copy,
        ):
            with self.assertRaises(placement.PlacementError):
                self.publish()

        self.assertEqual(
            self.destination.read_bytes(),
            b"other writer's new destination",
        )

        self.assertTrue(self.source.exists())

    def test_corrupt_temporary_copy_does_not_replace_destination(self):
        original_copy = placement._copy_to_temporary

        def corrupt_copy(source, output, mode):
            size, digest = original_copy(
                source,
                output,
                mode,
            )

            output.seek(0)
            output.write(b"X")
            output.flush()

            return size, digest

        self.destination.write_bytes(b"old media")

        with patch.object(
            placement,
            "_copy_to_temporary",
            side_effect=corrupt_copy,
        ):
            with self.assertRaises(placement.PlacementError):
                self.publish()

        self.assertEqual(
            self.destination.read_bytes(),
            b"old media",
        )

        self.assertTrue(self.source.exists())

        self.assert_no_temporary_files()

    def test_cleanup_refuses_changed_destination(self):
        receipt = self.publish()

        self.destination.write_bytes(
            b"x" * receipt.size
        )

        with self.assertRaises(placement.PlacementError):
            placement.remove_staged_source(receipt)

        self.assertTrue(self.source.exists())

    def test_cleanup_refuses_missing_destination(self):
        receipt = self.publish()

        self.destination.unlink()

        with self.assertRaises(FileNotFoundError):
            placement.remove_staged_source(receipt)

        self.assertTrue(self.source.exists())

    def test_cleanup_refuses_changed_source(self):
        receipt = self.publish()

        self.source.write_bytes(b"newer staging content")

        with self.assertRaises(placement.PlacementError):
            placement.remove_staged_source(receipt)

        self.assertTrue(self.source.exists())

    def test_symlink_source_is_rejected(self):
        original = self.fingerprint()

        real_source = self.staging / "Real.mkv"

        self.source.rename(real_source)

        self.source.symlink_to(real_source)

        with self.assertRaises(placement.PlacementError):
            placement.publish_media(
                self.source,
                self.destination,
                expected=original,
            )

        self.assertFalse(self.destination.exists())

    def test_symlink_destination_is_rejected(self):
        target = self.root / "Other.mkv"
        target.write_bytes(b"do not overwrite")

        self.destination.symlink_to(target)

        with self.assertRaises(placement.PlacementError):
            self.publish()

        self.assertEqual(
            target.read_bytes(),
            b"do not overwrite",
        )

    def test_empty_source_is_rejected(self):
        self.source.write_bytes(b"")

        with self.assertRaises(placement.PlacementError):
            self.publish()

        self.assertFalse(self.destination.exists())

    def test_same_path_is_rejected(self):
        with self.assertRaises(placement.PlacementError):
            placement.publish_media(
                self.source,
                self.source,
                expected=self.fingerprint(),
            )

        self.assertTrue(self.source.exists())

    def test_incomplete_companion_prevents_publication(self):
        companion = self.source.with_name(
            self.source.name + ".encrypted"
        )

        companion.touch()

        with self.assertRaises(placement.PlacementError):
            self.publish()

        self.assertFalse(self.destination.exists())

    def test_source_permissions_are_preserved(self):
        self.source.chmod(0o644)

        self.publish()

        self.assertEqual(
            self.destination.stat().st_mode & 0o777,
            0o644,
        )


if __name__ == "__main__":
    unittest.main()
