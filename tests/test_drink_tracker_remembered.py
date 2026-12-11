"""V2 catalog search replaces V1 remembered-entry suggestions."""
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from psycopg2 import pool

class Cursor:
    def __init__(self): self.calls = []
    def execute(self, sql, args): self.calls.append((sql,args))
    def fetchone(self): return {'total':1}
    def fetchall(self): return [{'id':'saved-drink'}]

class CatalogSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from backend import config
        class OfflinePool:
            def __init__(self,*args,**kwargs): pass
        fake = {'Database':{'user':'test','password':'test','host':'localhost','port':'5432','database':'test'}}
        with patch.object(config,'load_config',return_value=fake), patch.object(pool,'ThreadedConnectionPool',OfflinePool):
            from backend.services import drink_tracker_service
        cls.service = drink_tracker_service

    def test_catalog_search_is_escaped_and_excludes_archived(self):
        cursor = Cursor()
        @contextmanager
        def transaction(): yield cursor
        with patch.object(self.service,'transaction',transaction):
            page = self.service.list_drinks(' 50%_\\ ',20,0)
        self.assertEqual(page['items'],[{'id':'saved-drink'}])
        sql, args = cursor.calls[0]
        self.assertIn('archived_at IS NULL',sql)
        self.assertIn('ESCAPE',sql)
        self.assertEqual(args,(r'%50\%\_\\%',)*3)
        self.assertNotIn('remembered',sql)

if __name__ == '__main__': unittest.main()
