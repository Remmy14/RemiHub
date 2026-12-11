"""Remembered suggestions reuse immutable drink entries without a catalog."""
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from psycopg2 import pool


class Cursor:
    def __init__(self):
        self.sql = ""
        self.args = ()

    def execute(self, sql, args):
        self.sql, self.args = sql, args

    def fetchall(self):
        return [{"id": "existing-drink"}]


class RememberedDrinksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from backend import config

        class OfflinePool:
            def __init__(self, *_args, **_kwargs):
                pass

        fake_config = {"Database": {"user": "test", "password": "test", "host": "localhost",
                                    "port": "5432", "database": "test"}}
        with patch.object(config, "load_config", return_value=fake_config), \
             patch.object(pool, "ThreadedConnectionPool", OfflinePool):
            from backend.services import drink_tracker_service
        cls.service = drink_tracker_service

    def test_searches_all_dates_and_deduplicates_reusable_details(self):
        cursor = Cursor()

        @contextmanager
        def transaction():
            yield cursor

        with patch.object(self.service, "transaction", transaction):
            self.assertEqual(self.service.remembered_drinks(" 50%_\\ ", 20), [{"id": "existing-drink"}])

        self.assertEqual(cursor.args, (r"%50\%\_\\%",) * 3 + (20,))
        self.assertIn("PARTITION BY lower(name)", cursor.sql)
        self.assertIn("abv, ingredients", cursor.sql)
        self.assertIn("rank = 1", cursor.sql)
        self.assertIn("ORDER BY d.consumed_at DESC", cursor.sql)
        self.assertNotIn("start_date", cursor.sql)


if __name__ == "__main__":
    unittest.main()
