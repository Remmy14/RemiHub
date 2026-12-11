"""Offline checks for V2 migration safety and route replacement."""
import re
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch
from psycopg2 import pool

ROOT = Path(__file__).resolve().parents[1]

class V2ContractTests(unittest.TestCase):
    def test_forward_migration_is_additive_and_keeps_v1_history(self):
        sql = (ROOT / 'backend/database/migrations/0045_drink_tracker_v2.up.sql').read_text()
        statements = re.findall(r'^\s*(CREATE|ALTER|INSERT|UPDATE|DELETE|DROP|TRUNCATE)\b', sql, re.I | re.M)
        self.assertTrue(statements)
        self.assertEqual({s.upper() for s in statements}, {'CREATE'})
        self.assertIn('CREATE UNIQUE INDEX drink_tracker_symptoms_name_idx', sql)
        self.assertIn('lower(btrim(name))', sql)
        self.assertIn('drink_snapshot jsonb NOT NULL', sql)
        self.assertTrue((ROOT / 'backend/database/migrations/0044_drink_tracker.up.sql').exists())

    def test_router_exposes_v2_only(self):
        from backend import config
        class OfflinePool:
            def __init__(self, *_args, **_kwargs): pass
        fake = {'Database': {'user':'test','password':'test','host':'localhost','port':'5432','database':'test'}}
        with patch.object(config,'load_config',return_value=fake), patch.object(pool,'ThreadedConnectionPool',OfflinePool):
            from backend.routers import drink_tracker
        routes = {(method, route.path) for route in drink_tracker.router.routes for method in route.methods}
        self.assertIn(('POST','/drink-tracker/consumptions'), routes)
        self.assertIn(('POST','/drink-tracker/symptoms'), routes)
        self.assertIn(('GET','/drink-tracker/summary'), routes)
        self.assertNotIn(('GET','/drink-tracker/drinks/remembered'), routes)
        self.assertNotIn(('PUT','/drink-tracker/drinks/{drink_id}/no-reaction'), routes)
        self.assertNotIn(('GET','/drink-tracker/consumptions/recent'), routes)

    def test_date_filtered_consumptions_support_pages_beyond_first_hundred(self):
        from backend import config
        class OfflinePool:
            def __init__(self, *_args, **_kwargs): pass
        fake = {'Database': {'user':'test','password':'test','host':'localhost','port':'5432','database':'test'}}
        with patch.object(config,'load_config',return_value=fake), patch.object(pool,'ThreadedConnectionPool',OfflinePool):
            from backend.services import drink_tracker_service as service
        class Cursor:
            def __init__(self): self.calls = []
            def execute(self, sql, args): self.calls.append((sql,args))
            def fetchone(self): return {'total': 301}
            def fetchall(self): return [{'id': 'older-record'}]
        cursor = Cursor()
        @contextmanager
        def transaction(): yield cursor
        with patch.object(service, 'transaction', transaction):
            page = service.list_consumptions(date(2024, 1, 10), date(2024, 1, 10), 'UTC', 50, 250)
        self.assertEqual(page['items'], [{'id': 'older-record'}])
        self.assertEqual(page['total'], 301)
        self.assertEqual(page['offset'], 250)
        self.assertEqual(cursor.calls[-1][1][-2:], (50, 250))
        self.assertIn('c.consumed_at >= %s AND c.consumed_at < %s', cursor.calls[-1][0])

if __name__ == '__main__': unittest.main()
