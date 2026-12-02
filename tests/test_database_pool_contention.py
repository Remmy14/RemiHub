import importlib.util
import sys
import threading
import time
import types
import unittest
from unittest.mock import MagicMock, patch


class PoolError(Exception):
    pass


def load_database(settings=None):
    pool = types.SimpleNamespace(PoolError=PoolError, ThreadedConnectionPool=MagicMock())
    psycopg = types.ModuleType('psycopg2')
    psycopg.pool = pool
    config = {'Database': {'user': 'test', 'password': 'test', 'host': 'test',
                           'port': '1', 'database': 'test'}}
    config['Database'].update(settings or {})
    spec = importlib.util.spec_from_file_location('isolated_database', 'backend/database/database.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'psycopg2': psycopg}), \
         patch('backend.config.load_config', return_value=config):
        spec.loader.exec_module(module)
    return module, pool


class PoolContentionTests(unittest.TestCase):
    def setUp(self):
        self.db, self.pool = load_database()
        self.db.acquisition_timeout = 0.15

    def test_defaults(self):
        self.assertEqual(self.pool.ThreadedConnectionPool.call_args.kwargs['maxconn'], 20)
        self.assertEqual(load_database()[0].acquisition_timeout, 10)

    def test_configured_limits(self):
        db, pool = load_database({'maxconn': '7', 'acquisition_timeout': '0.5'})
        self.assertEqual(pool.ThreadedConnectionPool.call_args.kwargs['maxconn'], 7)
        self.assertEqual(db.acquisition_timeout, 0.5)
        with self.assertRaises(ValueError):
            load_database({'acquisition_timeout': 'nan'})

    def test_release_wakes_waiter(self):
        waiting = threading.Event()
        connection = object()
        available = []
        def get():
            if available:
                return available.pop()
            waiting.set()
            raise PoolError('connection pool exhausted')
        self.db.db_pool.getconn.side_effect = get
        self.db.db_pool.putconn.side_effect = available.append
        results = []
        thread = threading.Thread(target=lambda: results.append(self.db.get_db_conn()))
        thread.start()
        self.assertTrue(waiting.wait(1))
        self.db.put_db_conn(connection)
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [connection])

    def test_timeout_logs_once_without_busy_wait(self):
        self.db.db_pool.getconn.side_effect = PoolError('connection pool exhausted')
        started = time.monotonic()
        with self.assertLogs(self.db.logger, level='ERROR') as logs:
            with self.assertRaisesRegex(self.db.PoolAcquisitionTimeout, 'Timed out acquiring'):
                self.db.get_db_conn()
        self.assertGreaterEqual(time.monotonic() - started, 0.12)
        self.assertEqual(self.db.db_pool.getconn.call_count, 2)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("maxconn=20", logs.output[0])
        self.assertRegex(logs.output[0], r"elapsed=0\.\d{3} seconds")

    def test_other_errors_propagate(self):
        for error in (PoolError('connection pool is closed'), OSError('network')):
            with self.subTest(error=error):
                self.db.db_pool.getconn.reset_mock()
                self.db.db_pool.getconn.side_effect = error
                with self.assertRaises(type(error)) as caught:
                    self.db.get_db_conn()
                self.assertIs(caught.exception, error)
                self.db.db_pool.getconn.assert_called_once()


if __name__ == '__main__':
    unittest.main()
