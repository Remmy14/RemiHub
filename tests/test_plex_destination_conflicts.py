import json
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

from backend.services import plex_service


class Cursor:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        return self.rows.pop(0) if self.rows else []


class DestinationConflictPersistenceTests(unittest.TestCase):
    def transaction(self, cursor):
        @contextmanager
        def fake_transaction():
            yield cursor
        return patch.object(plex_service, '_transaction', fake_transaction)

    def test_conflict_snapshot_and_outcome_are_persisted_without_request(self):
        source = '/tmp/staging/film.mkv'
        destination = '/tmp/library/film.mkv'
        snapshot = {'source': [1, 2, 3, 4, 5, 6], 'destination': [7, 8, 9, 10, 11, 12]}
        cursor = Cursor([('file-id', None, None, None, 'failed', destination)])
        with self.transaction(cursor):
            plex_service.record_file_state(source, 'failed', destination=destination,
                                           error='Destination already exists', source_size=4,
                                           outcome='destination_conflict', conflict_snapshot=snapshot)
        updates = [(sql, params) for sql, params in cursor.calls if 'UPDATE public.plex_download_files' in sql]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][1][4], 'destination_conflict')
        self.assertEqual(json.loads(updates[0][1][5]), snapshot)
        self.assertEqual(len([sql for sql, _ in cursor.calls if 'INSERT INTO public.plex_download_events' in sql]), 1)

    def test_unassociated_conflict_is_listed(self):
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        cursor = Cursor([[('file-id', None, '/staging/film.mkv', '/library/film.mkv',
                           'Destination already exists', now)]])
        with self.transaction(cursor):
            result = plex_service.list_destination_conflicts()
        self.assertEqual(result['data'][0]['request_id'], None)
        self.assertEqual(result['data'][0]['destination_path'], '/library/film.mkv')
        self.assertEqual(result['data'][0]['updated_at'], now.isoformat())

    def test_latest_snapshot_is_read_for_restart_skip(self):
        snapshot = {'source': [1], 'destination': [2]}
        cursor = Cursor([('/library/film.mkv', snapshot)])
        with self.transaction(cursor):
            result = plex_service.read_destination_conflict('/staging/film.mkv')
        self.assertEqual(result, {'destination': '/library/film.mkv', 'snapshot': snapshot})

    def test_missing_source_retires_active_conflict_without_file_operation(self):
        cursor = Cursor([[('file-id', '/path/that/does/not/exist.mkv')]])
        with self.transaction(cursor):
            plex_service.retire_missing_destination_conflicts()
        updates = [(sql, params) for sql, params in cursor.calls if 'UPDATE public.plex_download_files' in sql]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][1], ('file-id',))


if __name__ == '__main__':
    unittest.main()
