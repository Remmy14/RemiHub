import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from backend.services import plex_cutover as cutover

from backend.services.plex_historical_import import (
    HistoricalImportError,
    write_backup,
)


def fixture():
    return {
        "packages": [
            {"uuid": 100, "childCount": 2},
            {"uuid": 200, "childCount": 1},
        ],
        "links": [
            {
                "uuid": 10,
                "packageUUID": 100,
                "name": "Movie.part1.rar",
                "finished": True,
                "extractionStatus": "SUCCESSFUL",
            },
            {
                "uuid": 11,
                "packageUUID": 100,
                "name": "Movie.part2.rar",
                "finished": True,
                "extractionStatus": "SUCCESSFUL",
            },
            {
                "uuid": 20,
                "packageUUID": 200,
                "name": "Other.mkv",
                "finished": True,
            },
        ],
    }


class CutoverTests(unittest.TestCase):

    def test_successful_packages_eligible(self):
        plan = cutover.plan_cutover(fixture())

        self.assertEqual(
            plan.eligible_links,
            {10, 11, 20},
        )

        self.assertEqual(
            plan.eligible_packages,
            {100, 200},
        )

    def test_failed_volume_retains_entire_package(self):
        inventory = fixture()

        inventory["links"][0][
            "extractionStatus"
        ] = "ERROR"

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {10, 11})
        self.assertEqual(plan.eligible_links, {20})

    def test_archive_requires_successful_extraction(self):
        inventory = fixture()

        del inventory["links"][0]["extractionStatus"]

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {10, 11})

    def test_unfinished_download_retained(self):
        inventory = fixture()

        inventory["links"][2]["finished"] = False

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {20})

    def test_running_download_retained(self):
        inventory = fixture()

        inventory["links"][2]["running"] = True

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {20})

    def test_unknown_running_value_retained(self):
        inventory = fixture()

        inventory["links"][2]["running"] = None

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {20})

    def test_unknown_file_type_retained(self):
        inventory = fixture()

        inventory["links"][2]["name"] = "unknown.bin"

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {20})

    def test_package_extraction_error_retained(self):
        inventory = fixture()

        inventory["packages"][0][
            "extractionStatus"
        ] = "ERROR"

        plan = cutover.plan_cutover(inventory)

        self.assertEqual(plan.retained_links, {10, 11})

    def test_linkgrabber_must_be_empty(self):
        with patch.object(
            cutover.jd2,
            "_call",
            return_value=[{"uuid": 123}],
        ):
            with self.assertRaises(HistoricalImportError):
                cutover.require_empty_linkgrabber()

    def test_invalid_linkgrabber_response_rejected(self):
        with patch.object(
            cutover.jd2,
            "_call",
            return_value=None,
        ):
            with self.assertRaises(HistoricalImportError):
                cutover.require_empty_linkgrabber()

    def test_capture_checks_linkgrabber_twice(self):
        with (
            patch.object(
                cutover,
                "require_empty_linkgrabber",
            ) as check,
            patch.object(
                cutover,
                "capture_inventory",
                return_value=fixture(),
            ),
        ):
            cutover.capture_cutover_inventory()

        self.assertEqual(check.call_count, 2)

    def test_exact_backup_and_database_required(self):
        with tempfile.TemporaryDirectory() as directory:
            backup = Path(directory) / "history.json"
            inventory = fixture()

            write_backup(backup, inventory)

            repository = Mock()

            plan = cutover.verify_cutover(
                backup,
                repository,
                inventory,
            )

            self.assertEqual(
                plan.eligible_links,
                {10, 11, 20},
            )

            repository.verify_historical_downloads.assert_called_once()

    def test_changed_inventory_blocks_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            backup = Path(directory) / "history.json"

            write_backup(backup, fixture())

            changed = fixture()

            changed["links"][2]["name"] = "Changed.mkv"

            repository = Mock()

            with self.assertRaises(HistoricalImportError):
                cutover.verify_cutover(
                    backup,
                    repository,
                    changed,
                )

            repository.verify_historical_downloads.assert_not_called()


if __name__ == "__main__":
    unittest.main()
