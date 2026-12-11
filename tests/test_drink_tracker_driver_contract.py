"""Offline checks for psycopg2's default UUID handling in Drink Tracker."""
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from psycopg2 import pool
from psycopg2.extensions import string_types


class OfflinePool:
    def __init__(self, *_args, **_kwargs):
        pass

    def getconn(self):
        raise AssertionError("No database connection expected")

    def putconn(self, _conn):
        pass


class DrinkTrackerDriverContractTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        from backend import config

        fake_config = {"Database": {
            "user": "test", "password": "test", "host": "localhost",
            "port": "5432", "database": "test",
        }}
        with patch.object(config, "load_config", return_value=fake_config), \
             patch.object(pool, "ThreadedConnectionPool", OfflinePool):
            from backend.models import drink_tracker_models as models
            from backend.services import drink_tracker_media as media
            from backend.services import drink_tracker_service as service
        cls.models = models
        cls.media = media
        cls.service = service

    def test_reaction_links_use_driver_supported_text_array(self):
        # PostgreSQL text[] has a default psycopg2 caster; uuid[] does not.
        self.assertIn("l.drink_id::text", self.service.REACTION_SELECT)
        self.assertIn("'{}'::text[]", self.service.REACTION_SELECT)
        self.assertIn(1009, string_types)
        drink_id = uuid4()
        decoded = string_types[1009]("{" + str(drink_id) + "}", None)
        self.assertEqual(string_types[1009]("{}", None), [])
        row = {"id": uuid4(), "severity": 4, "symptoms": [], "body_areas": [],
               "onset_at": datetime.now(timezone.utc), "duration_minutes": None,
               "timing_relative_minutes": None, "treatments": [], "notes": None,
               "drink_ids": decoded, "created_by": None, "updated_by": None,
               "created_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc)}
        self.assertEqual(self.models.ReactionOut.model_validate(row).drink_ids, [drink_id])

    async def test_upload_uses_sql_adaptable_photo_key(self):
        reaction_id = str(uuid4())
        user_id = str(uuid4())
        recorded = []
        row = {"id": uuid4(), "reaction_id": UUID(reaction_id), "storage_key": uuid4(),
               "original_filename": "evidence.jpg", "content_type": "image/jpeg",
               "byte_size": 8, "uploaded_at": datetime.now(timezone.utc)}

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, sql, args):
                recorded.append((sql, args))

            def fetchone(self):
                return row

        class Connection:
            def cursor(self, **_kwargs):
                return Cursor()

            def commit(self):
                pass

            def rollback(self):
                pass

        @contextmanager
        def transaction():
            yield Cursor()

        class File:
            filename = "evidence.jpg"
            content_type = "image/jpeg"

            async def read(self, _limit):
                return b"raw"

        file = File()
        with patch.object(self.service, "transaction", transaction), \
             patch.object(self.service, "reaction", return_value=row), \
             patch.object(self.media, "storage_root", return_value=Path("/tmp/drink-test")), \
             patch.object(self.media, "get_db_conn", return_value=Connection()), \
             patch.object(self.media, "put_db_conn"), \
             patch.object(self.media.image_tools, "_encode", return_value=("image/jpeg", b"original", b"thumb")), \
             patch.object(self.media.image_tools, "_atomic_file"), \
             patch.object(self.media.image_tools, "_fsync_directory"):
            result = await self.media.upload(user_id, reaction_id, file)
        self.assertEqual(result["original_filename"], "evidence.jpg")
        storage_writes = [(sql, args) for sql, args in recorded if "storage_key" in sql]
        self.assertEqual(len(storage_writes), 3)
        for _sql, args in storage_writes:
            self.assertFalse(any(isinstance(value, UUID) for value in args))


if __name__ == "__main__":
    unittest.main()
