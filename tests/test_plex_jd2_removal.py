import unittest

from dataclasses import replace
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.services import jdownloader_api_service as jd2

from backend.services.plex_jd2_removal import (
    ArchivedLink,
    JD2Inventory,
    RemovalAuthorization,
    RemovalBlocked,
    read_complete_inventory,
    reconcile_removal,
)


class JD2RemovalTests(unittest.TestCase):

    def setUp(self):
        self.sid = uuid4()

        self.authorization = RemovalAuthorization(
            submission_id=self.sid,
            job_id=42,
            links=(
                ArchivedLink(
                    10, 100, "Example.mkv", None
                ),
                ArchivedLink(
                    11, 100, "Example.rar", "SUCCESSFUL"
                ),
            ),
        )

        self.repository = Mock()

        self.repository.get_removal_authorization.return_value = (
            self.authorization
        )

        self.downloads = [
            self.link(10, "Example.mkv"),
            self.link(
                11,
                "Example.rar",
                extractionStatus="SUCCESSFUL",
            ),
        ]

        self.grabbed = []
        self.collecting = False
        self.controller_idle = True

        self.read = Mock(side_effect=self.inventory)
        self.remove = Mock(side_effect=self.remove_selected)

    def link(self, link_id, name, **overrides):
        result = {
            "uuid": link_id,
            "jobUUID": 42,
            "packageUUID": 100,
            "name": name,
            "finished": True,
            "running": False,
        }

        result.update(overrides)

        return result

    def inventory(self):
        return JD2Inventory(
            downloads=tuple(
                dict(row) for row in self.downloads
            ),
            grabbed=tuple(
                dict(row) for row in self.grabbed
            ),
            collecting=self.collecting,
            controller_idle=self.controller_idle,
        )

    def remove_selected(self, ids):
        self.downloads = [
            row for row in self.downloads
            if row["uuid"] not in ids
        ]

    def reconcile(self, enabled=True, batch_size=50):
        return reconcile_removal(
            self.sid,
            self.repository,
            read_inventory=self.read,
            remove_links=self.remove,
            allow_removal=enabled,
            batch_size=batch_size,
        )

    def assert_not_confirmed(self):
        self.repository.confirm_jd2_removal.assert_not_called()

    def test_successful_removal(self):
        result = self.reconcile()

        self.assertEqual(result.state, "removed")

        self.remove.assert_called_once_with([10, 11])

        self.repository.confirm_jd2_removal.assert_called_once_with(
            self.authorization
        )

    @patch.object(
        jd2,
        "get_current_state",
        side_effect=["STOPPED_STATE", "STOPPED_STATE"],
    )
    @patch.object(jd2, "is_collecting", side_effect=[False, False])
    @patch.object(jd2, "query_download_inventory_page", return_value=[])
    @patch.object(jd2, "query_linkgrabber_inventory_page", return_value=[])
    def test_complete_inventory_accepts_stopped_state_and_reads_both_lists(
        self, grabbed, downloads, collecting, state,
    ):
        inventory = read_complete_inventory()

        self.assertEqual(inventory, JD2Inventory((), (), False, True))
        downloads.assert_called_once_with(
            "links", start_at=0, max_results=jd2.MAX_QUERY_RESULTS,
        )
        grabbed.assert_called_once_with(
            start_at=0, max_results=jd2.MAX_QUERY_RESULTS,
        )
        self.assertEqual(collecting.call_count, 2)
        self.assertEqual(state.call_count, 2)

    def test_removal_disabled_by_default(self):
        result = reconcile_removal(
            self.sid,
            self.repository,
            read_inventory=self.read,
            remove_links=self.remove,
        )

        self.assertEqual(
            result.state,
            "removal_disabled",
        )

        self.remove.assert_not_called()
        self.assert_not_confirmed()

    def test_no_authorization_means_no_api_calls(self):
        self.repository.get_removal_authorization.return_value = None

        result = self.reconcile()

        self.assertEqual(
            result.state,
            "not_authorized",
        )

        self.read.assert_not_called()
        self.remove.assert_not_called()

    def test_foreign_submission_authorization_rejected(self):
        self.repository.get_removal_authorization.return_value = (
            replace(
                self.authorization,
                submission_id=uuid4(),
            )
        )

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_unrelated_download_not_removed(self):
        self.downloads.append(
            self.link(
                99, "Unrelated.mkv",
                jobUUID=99,
            )
        )

        result = self.reconcile()

        self.assertEqual(result.state, "removed")

        self.assertEqual(
            [row["uuid"] for row in self.downloads],
            [99],
        )

        self.remove.assert_called_once_with([10, 11])

    def test_unexpected_link_in_same_job_blocks_removal(self):
        self.downloads.append(
            self.link(12, "New.mkv")
        )

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()
        self.assert_not_confirmed()

    def test_changed_job_ownership_blocks_removal(self):
        self.downloads[0]["jobUUID"] = 99

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_changed_package_blocks_removal(self):
        self.downloads[0]["packageUUID"] = 99

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_changed_filename_blocks_removal(self):
        self.downloads[0]["name"] = "Different.mkv"

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_unfinished_link_blocks_removal(self):
        self.downloads[0]["finished"] = False

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_missing_running_allowed_with_idle_controller(self):
        del self.downloads[0]["running"]

        result = self.reconcile()

        self.assertEqual(result.state, "removed")

    def test_nonidle_controller_blocks_removal(self):
        del self.downloads[0]["running"]
        self.controller_idle = False

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()
        self.assert_not_confirmed()

    def test_invalid_running_value_blocks_removal(self):
        self.downloads[0]["running"] = None

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_active_download_blocks_removal(self):
        self.downloads[0]["running"] = True

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_changed_extraction_status_blocks_removal(self):
        self.downloads[1]["extractionStatus"] = "ERROR"

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_link_returned_to_linkgrabber_blocks_removal(self):
        self.grabbed.append(
            self.downloads.pop(0)
        )

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_active_discovery_blocks_removal(self):
        self.collecting = True

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_already_absent_links_are_reconciled(self):
        self.downloads.clear()

        result = self.reconcile()

        self.assertEqual(result.state, "removed")

        self.remove.assert_not_called()

        self.repository.confirm_jd2_removal.assert_called_once()

    def test_partial_removal_only_requests_remaining_ids(self):
        self.downloads.pop(0)

        result = self.reconcile()

        self.assertEqual(result.state, "removed")
        self.remove.assert_called_once_with([11])

    def test_timeout_after_successful_removal(self):
        def timeout_after_removal(ids):
            self.remove_selected(ids)

            raise jd2.JDownloaderError(
                "timeout",
                ambiguous=True,
            )

        self.remove.side_effect = timeout_after_removal

        result = self.reconcile()

        self.assertEqual(result.state, "removed")
        self.remove.assert_called_once()

        self.repository.confirm_jd2_removal.assert_called_once()

    def test_timeout_without_removal_remains_pending(self):
        self.remove.side_effect = jd2.JDownloaderError(
            "timeout",
            ambiguous=True,
        )

        result = self.reconcile()

        self.assertEqual(
            result.state,
            "removal_pending",
        )

        self.assertEqual(
            result.remaining_ids,
            frozenset({10, 11}),
        )

        self.remove.assert_called_once()
        self.assert_not_confirmed()

    def test_success_response_without_removal_not_confirmed(self):
        self.remove.side_effect = None
        self.remove.return_value = True

        result = self.reconcile()

        self.assertEqual(
            result.state,
            "removal_pending",
        )

        self.assert_not_confirmed()

    def test_database_failure_after_removal_recovers(self):
        self.repository.confirm_jd2_removal.side_effect = (
            RuntimeError("Database unavailable")
        )

        with self.assertRaises(RuntimeError):
            self.reconcile()

        self.assertEqual(self.downloads, [])

        self.repository.confirm_jd2_removal.side_effect = None

        result = self.reconcile()

        self.assertEqual(result.state, "removed")
        self.remove.assert_called_once()

    def test_unavailable_inventory_never_confirms_absence(self):
        self.read.side_effect = jd2.JDownloaderError(
            "API unavailable"
        )

        with self.assertRaises(jd2.JDownloaderError):
            self.reconcile()

        self.remove.assert_not_called()
        self.assert_not_confirmed()

    def test_changed_inventory_defers_removal(self):
        before = self.inventory()

        self.downloads.pop(0)

        after = self.inventory()

        self.read.side_effect = [before, after]

        result = self.reconcile()

        self.assertEqual(
            result.state,
            "inventory_changed",
        )

        self.remove.assert_not_called()
        self.assert_not_confirmed()

    def test_changed_authorization_prevents_removal(self):
        self.repository.get_removal_authorization.side_effect = [
            self.authorization,
            None,
        ]

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_duplicate_inventory_record_blocks_removal(self):
        self.downloads.append(
            dict(self.downloads[0])
        )

        with self.assertRaises(RemovalBlocked):
            self.reconcile()

        self.remove.assert_not_called()

    def test_bounded_removal_batches(self):
        first = self.reconcile(batch_size=1)

        self.assertEqual(
            first.state,
            "removal_pending",
        )

        self.assertEqual(
            first.remaining_ids,
            frozenset({11}),
        )

        self.assert_not_confirmed()

        second = self.reconcile(batch_size=1)

        self.assertEqual(second.state, "removed")

        self.assertEqual(
            [call.args[0] for call in self.remove.call_args_list],
            [[10], [11]],
        )


if __name__ == "__main__":
    unittest.main()
