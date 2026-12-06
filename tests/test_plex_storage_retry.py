import hashlib
import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from backend.services import plex_storage as storage

from backend.services.plex_placement import (
    FileChangedDuringVerification,
    PlacementError,
    _fingerprint,
)


class StorageRetryTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.path = Path(temp.name) / "media.mkv"
        self.content = b"synthetic media content"

        self.path.write_bytes(self.content)

        self.digest = hashlib.sha256(
            self.content
        ).hexdigest()

        self.expected = {
            "size": len(self.content),
            "sha256": self.digest,
        }

    def test_transient_fingerprint_change_retried(self):
        with (
            patch.object(
                storage,
                "_digest",
                side_effect=[
                    FileChangedDuringVerification(
                        "Transient fingerprint change"
                    ),
                    self.digest,
                ],
            ) as digest,
            patch.object(storage.time, "sleep") as sleep,
        ):
            result = storage.MergerFSStorage._file_content(
                self.path
            )

        self.assertEqual(result, self.expected)
        self.assertEqual(digest.call_count, 2)
        sleep.assert_called_once_with(
            storage.VERIFICATION_RETRY_SECONDS
        )

    def test_persistent_instability_fails_closed(self):
        with (
            patch.object(
                storage,
                "_digest",
                side_effect=FileChangedDuringVerification(
                    "Persistent instability"
                ),
            ) as digest,
            patch.object(storage.time, "sleep") as sleep,
        ):
            with self.assertRaises(
                FileChangedDuringVerification
            ):
                storage.MergerFSStorage._file_content(
                    self.path
                )

        self.assertEqual(digest.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_other_verification_errors_not_retried(self):
        with (
            patch.object(
                storage,
                "_digest",
                side_effect=PlacementError(
                    "Non-transient failure"
                ),
            ) as digest,
            patch.object(storage.time, "sleep") as sleep,
        ):
            with self.assertRaises(PlacementError):
                storage.MergerFSStorage._file_content(
                    self.path
                )

        digest.assert_called_once()
        sleep.assert_not_called()

    def test_outer_fingerprint_change_retried(self):
        before = _fingerprint(self.path)

        changed = replace(
            before,
            changed_ns=before.changed_ns + 1,
        )

        with (
            patch.object(
                storage,
                "_optional_fingerprint",
                return_value=before,
            ),
            patch.object(
                storage,
                "_fingerprint",
                side_effect=[changed, before],
            ),
            patch.object(
                storage,
                "_digest",
                return_value=self.digest,
            ) as digest,
            patch.object(storage.time, "sleep") as sleep,
        ):
            result = storage.MergerFSStorage._file_content(
                self.path
            )

        self.assertEqual(result, self.expected)
        self.assertEqual(digest.call_count, 2)
        sleep.assert_called_once()

    def test_disappearing_file_not_treated_as_absent(self):
        before = _fingerprint(self.path)

        with (
            patch.object(
                storage,
                "_optional_fingerprint",
                side_effect=[before, None],
            ),
            patch.object(
                storage,
                "_digest",
                side_effect=FileChangedDuringVerification(
                    "Changed"
                ),
            ),
            patch.object(storage.time, "sleep"),
        ):
            with self.assertRaises(PlacementError):
                storage.MergerFSStorage._file_content(
                    self.path
                )


if __name__ == "__main__":
    unittest.main()
