import hashlib
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from backend.services.plex_placement import PlacementError
from backend.services.plex_storage import MergerFSStorage


class StorageTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        root = Path(temp.name)

        self.pool = root / "pool"

        self.branches = (
            root / "branch1",
            root / "branch2",
            root / "branch3",
        )

        for directory in (self.pool, *self.branches):
            (directory / "Movies").mkdir(parents=True)

        self.storage = MergerFSStorage(
            self.pool,
            self.branches,
        )

        # Synthetic branch fixtures are ordinary directories.
        # Live mount behavior is validated separately.
        self.storage.guard = Mock()

        self.relative = Path("Movies/Example.mkv")
        self.path = self.pool / self.relative
        self.content = b"synthetic media"

        self.expected = {
            "size": len(self.content),
            "sha256": hashlib.sha256(
                self.content
            ).hexdigest(),
        }

    def write(self, *directories):
        for directory in directories:
            (directory / self.relative).write_bytes(
                self.content
            )

    def test_matching_physical_replicas(self):
        self.write(self.pool, *self.branches)

        self.assertEqual(
            self.storage.inspect_content(self.path),
            self.expected,
        )

    def test_one_physical_copy_is_valid(self):
        self.write(self.pool, self.branches[0])

        self.assertEqual(
            self.storage.inspect_content(self.path),
            self.expected,
        )

    def test_hidden_physical_copy_blocks_processing(self):
        self.write(self.branches[0])

        with self.assertRaises(PlacementError):
            self.storage.inspect_content(self.path)

    def test_stale_pooled_copy_blocks_processing(self):
        self.write(self.pool)

        with self.assertRaises(PlacementError):
            self.storage.inspect_content(self.path)

    def test_divergent_replica_blocks_processing(self):
        self.write(self.pool, *self.branches)

        (self.branches[1] / self.relative).write_bytes(
            b"obsolete media"
        )

        with self.assertRaises(PlacementError):
            self.storage.inspect_content(self.path)

    def test_absence_requires_all_branches(self):
        self.assertIsNone(
            self.storage.inspect_content(self.path)
        )

    def test_outside_pool_rejected(self):
        with self.assertRaises(PlacementError):
            self.storage.inspect_content(
                self.branches[0] / self.relative
            )

    def test_mount_failure_blocks_verification(self):
        self.write(self.pool, self.branches[0])

        self.storage.guard.side_effect = OSError(
            "Storage unavailable"
        )

        with self.assertRaises(OSError):
            self.storage.inspect_content(self.path)

    def test_verify_destination_against_receipt(self):
        self.write(self.pool, *self.branches)

        receipt = SimpleNamespace(
            destination=self.path,
            **self.expected,
        )

        self.storage.confirm_storage(receipt)

    def test_wrong_receipt_hash_rejected(self):
        self.write(self.pool, *self.branches)

        receipt = SimpleNamespace(
            destination=self.path,
            size=self.expected["size"],
            sha256="0" * 64,
        )

        with self.assertRaises(PlacementError):
            self.storage.confirm_storage(receipt)


if __name__ == "__main__":
    unittest.main()
