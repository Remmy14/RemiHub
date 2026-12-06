import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from backend.services import jdownloader_api_service as jd2

from backend.services.plex_historical_import import (
    HistoricalImportError,
    capture_inventory,
    import_backup,
    load_backup,
    validate_inventory,
    write_backup,
)


def fixture():
    return {
        "packages": [{
            "uuid": 100,
            "name": "Historical package",
            "childCount": 2,
            "saveTo": "/test/Temp/Movies",
        }],
        "links": [
            {
                "uuid": 10,
                "packageUUID": 100,
                "name": "Example.mkv",
                "finished": True,
                "jobUUID": 42,
            },
            {
                "uuid": 11,
                "packageUUID": 100,
                "name": "Unfinished.mkv",
                "finished": False,
            },
        ],
    }


class HistoricalImportTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()

        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.backup = self.root / "history.json"
        self.inventory = fixture()

    def test_preserves_finished_and_unfinished_records(self):
        records = validate_inventory(self.inventory)

        self.assertEqual(len(records), 2)

        self.assertTrue(
            json.loads(records[0].payload)["link"]["finished"]
        )

        self.assertFalse(
            json.loads(records[1].payload)["link"]["finished"]
        )

    def test_missing_legacy_job_id_is_supported(self):
        records = validate_inventory(self.inventory)

        self.assertEqual(records[0].job_id, 42)
        self.assertIsNone(records[1].job_id)

    def test_incomplete_package_inventory_rejected(self):
        self.inventory["links"].pop()

        with self.assertRaises(HistoricalImportError):
            validate_inventory(self.inventory)

    def test_missing_package_rejected(self):
        self.inventory["packages"].clear()

        with self.assertRaises(HistoricalImportError):
            validate_inventory(self.inventory)

    def test_duplicate_link_rejected(self):
        self.inventory["links"].append(
            self.inventory["links"][0]
        )

        with self.assertRaises(HistoricalImportError):
            validate_inventory(self.inventory)

    def test_duplicate_package_rejected(self):
        self.inventory["packages"].append(
            self.inventory["packages"][0]
        )

        with self.assertRaises(HistoricalImportError):
            validate_inventory(self.inventory)

    def test_backup_round_trip(self):
        result = write_backup(
            self.backup,
            self.inventory,
        )

        self.assertEqual(result["links"], 2)
        self.assertEqual(result["packages"], 1)

        self.assertEqual(
            load_backup(self.backup),
            validate_inventory(self.inventory),
        )

    def test_backup_permissions_are_private(self):
        write_backup(self.backup, self.inventory)

        self.assertEqual(
            self.backup.stat().st_mode & 0o777,
            0o600,
        )

    def test_backup_cannot_overwrite_existing_file(self):
        write_backup(self.backup, self.inventory)

        original = self.backup.read_bytes()

        with self.assertRaises(FileExistsError):
            write_backup(self.backup, self.inventory)

        self.assertEqual(
            self.backup.read_bytes(),
            original,
        )

    def test_corrupted_backup_is_rejected(self):
        write_backup(self.backup, self.inventory)

        envelope = json.loads(
            self.backup.read_text()
        )

        envelope["body"]["inventory"]["links"][0]["name"] = (
            "Changed.mkv"
        )

        self.backup.write_text(
            json.dumps(envelope)
        )

        with self.assertRaises(HistoricalImportError):
            load_backup(self.backup)

    def test_public_backup_directory_rejected(self):
        self.root.chmod(0o755)

        with self.assertRaises(HistoricalImportError):
            write_backup(self.backup, self.inventory)

    def test_public_backup_file_rejected(self):
        write_backup(self.backup, self.inventory)

        self.backup.chmod(0o644)

        with self.assertRaises(HistoricalImportError):
            load_backup(self.backup)

    def test_import_uses_verified_backup(self):
        write_backup(self.backup, self.inventory)

        repository = Mock()

        repository.record_historical_downloads.return_value = 2

        result = import_backup(
            self.backup,
            repository,
        )

        self.assertEqual(
            result["verified_records"],
            2,
        )

        self.assertEqual(
            result["inserted_records"],
            2,
        )

        repository.record_historical_downloads.assert_called_once_with(
            validate_inventory(self.inventory)
        )

    def test_invalid_backup_never_reaches_repository(self):
        write_backup(self.backup, self.inventory)

        self.backup.write_text("{}")

        repository = Mock()

        with self.assertRaises(HistoricalImportError):
            import_backup(self.backup, repository)

        repository.record_historical_downloads.assert_not_called()

    def capture(self, side_effect=None, state="IDLE"):
        def read(kind, *, start_at, max_results):
            return self.inventory[kind][
                start_at:start_at + max_results
            ]

        with (
            patch.object(
                jd2,
                "get_current_state",
                return_value=state,
            ),
            patch.object(
                jd2,
                "is_collecting",
                return_value=False,
            ),
            patch.object(
                jd2,
                "get_extraction_queue",
                return_value=[],
            ),
            patch.object(
                jd2,
                "MAX_QUERY_RESULTS",
                1,
            ),
            patch.object(
                jd2,
                "query_download_inventory_page",
                side_effect=side_effect or read,
            ),
        ):
            return capture_inventory()

    def test_paginated_inventory_capture(self):
        result = self.capture()

        self.assertEqual(
            validate_inventory(result),
            validate_inventory(self.inventory),
        )

    def test_active_jd2_blocks_capture(self):
        with self.assertRaises(HistoricalImportError):
            self.capture(state="RUNNING")

    def test_changed_inventory_blocks_capture(self):
        calls = 0

        def read(kind, *, start_at, max_results):
            nonlocal calls

            if kind == "packages" and start_at == 0:
                calls += 1

            rows = self.inventory[kind][
                start_at:start_at + max_results
            ]

            if calls == 2 and kind == "links":
                return [
                    dict(row, name="Changed.mkv")
                    for row in rows
                ]

            return rows

        with self.assertRaises(HistoricalImportError):
            self.capture(side_effect=read)

    def test_unfiltered_inventory_query(self):
        with patch.object(
            jd2,
            "_call",
            return_value=[],
        ) as call:
            jd2.query_download_inventory_page(
                "links",
                start_at=200,
            )

        endpoint, query = call.call_args.args

        self.assertEqual(
            endpoint,
            "downloadsV2/queryLinks",
        )

        self.assertNotIn("jobUUIDs", query)
        self.assertEqual(query["startAt"], 200)


if __name__ == "__main__":
    unittest.main()
