import unittest

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

from backend.services.plex_library import PlexPaths
from backend.services.plex_monitor_api import MonitorAPI
from backend.services.plex_repository import PlexRepository


class HistoryFilterTests(unittest.TestCase):

    def setUp(self):
        self.repo = PlexRepository(
            PlexPaths(
                Path("/test/Temp"),
                Path("/test"),
            )
        )

        self.cursor = Mock()
        self.cursor.fetchall.return_value = []

        @contextmanager
        def transaction():
            yield self.cursor

        self.repo._transaction = transaction

    def test_history_window_applied_before_pagination(self):
        self.repo.list_monitor_submissions(
            state="completed",
            completed_window="12",
            limit=25,
            offset=50,
        )

        sql, params = self.cursor.execute.call_args.args

        self.assertIn("completed_at IS NOT NULL", sql)
        self.assertIn("completed_at >= CURRENT_TIMESTAMP", sql)
        self.assertIn("completed_at <= CURRENT_TIMESTAMP", sql)
        self.assertIn("LIMIT %s OFFSET %s", sql)
        self.assertEqual(params, (12, 25, 50))

    def test_all_history_has_no_time_restriction(self):
        self.repo.list_monitor_submissions(
            state="completed",
            completed_window="all",
        )

        sql, params = self.cursor.execute.call_args.args

        self.assertNotIn(
            "INTERVAL '1 hour'",
            sql,
        )

        self.assertEqual(params, (10, 0))

    def test_hidden_history_requires_no_database_query(self):
        result = self.repo.list_monitor_submissions(
            state="completed",
            completed_window="none",
        )

        self.assertEqual(result, ())
        self.cursor.execute.assert_not_called()

    def test_invalid_window_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.list_monitor_submissions(
                state="completed",
                completed_window="99",
            )

        self.cursor.execute.assert_not_called()

    def test_window_cannot_filter_active_submissions(self):
        with self.assertRaises(ValueError):
            self.repo.list_monitor_submissions(
                state="active",
                completed_window="12",
            )

        self.cursor.execute.assert_not_called()

    def test_monitor_forwards_history_filter(self):
        repository = Mock()

        repository.list_monitor_submissions.return_value = ()

        api = MonitorAPI(repository)

        result = api.list_submissions(
            state="completed",
            limit=25,
            offset=25,
            completed_window="6",
        )

        repository.list_monitor_submissions.assert_called_once_with(
            state="completed",
            limit=25,
            offset=25,
            completed_window="6",
        )

        self.assertEqual(result["data"], [])


if __name__ == "__main__":
    unittest.main()
