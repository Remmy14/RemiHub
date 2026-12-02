import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch


class PoolTimeout(TimeoutError):
    pass


def load_worker(name, database, extra_modules=None):
    modules = {'backend.database.database': database}
    modules.update(extra_modules or {})
    spec = importlib.util.spec_from_file_location('isolated_' + name, 'backend/tasks/' + name + '.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class WorkerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.db = types.ModuleType('backend.database.database')
        self.db.PoolAcquisitionTimeout = PoolTimeout
        self.db.get_db_conn = MagicMock()
        self.db.put_db_conn = MagicMock()

    def test_notification_worker_recovers_on_next_poll(self):
        modules = {name: types.ModuleType(name) for name in (
            'httpx', 'google', 'google.auth', 'google.auth.transport',
            'google.auth.transport.requests', 'google.oauth2',
            'google.oauth2.service_account', 'backend.core.firebase_auth')}
        modules['google.auth.transport.requests'].Request = MagicMock()
        modules['google.oauth2'].service_account = modules['google.oauth2.service_account']
        modules['backend.core.firebase_auth'].get_service_account_path = MagicMock()
        worker = load_worker('notification_worker', self.db, modules)
        conn = MagicMock()
        self.db.get_db_conn.side_effect = [PoolTimeout(), conn]
        with patch.object(worker, 'get_unsent_notifications', return_value=[]) as query, \
             patch.object(worker.time, 'sleep', side_effect=[None, KeyboardInterrupt]) as sleep:
            with self.assertRaises(KeyboardInterrupt):
                worker.run_notification_worker()
        query.assert_called_once_with(conn)
        conn.commit.assert_called_once_with()
        self.db.put_db_conn.assert_called_once_with(conn)
        self.assertEqual(sleep.call_args_list, [call(10), call(10)])

    def test_jury_worker_retries_check_on_next_cycle(self):
        names = ('selenium', 'selenium.webdriver', 'selenium.webdriver.chrome',
                 'selenium.webdriver.chrome.options', 'selenium.webdriver.chrome.service',
                 'selenium.webdriver.common', 'selenium.webdriver.common.by',
                 'selenium.webdriver.support', 'selenium.webdriver.support.ui',
                 'selenium.webdriver.support.expected_conditions',
                 'backend.notifications.notifications')
        modules = {name: types.ModuleType(name) for name in names}
        for name, attribute in (('selenium.webdriver.chrome.options', 'Options'),
                                ('selenium.webdriver.chrome.service', 'Service'),
                                ('selenium.webdriver.common.by', 'By'),
                                ('selenium.webdriver.support.ui', 'WebDriverWait'),
                                ('backend.notifications.notifications', 'Notification'),
                                ('backend.notifications.notifications', 'insert_notification')):
            setattr(modules[name], attribute, MagicMock())
        modules['selenium'].webdriver = modules['selenium.webdriver']
        modules['selenium.webdriver.support'].expected_conditions = modules['selenium.webdriver.support.expected_conditions']
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.core.runtime_paths.ensure_log_directory', return_value=Path(directory)):
            worker = load_worker('jury_watch', self.db, modules)
            conn = MagicMock()
            self.db.get_db_conn.side_effect = [PoolTimeout(), conn]
            conn.cursor.return_value.__enter__.return_value.fetchone.return_value = None
            with patch.object(worker, 'SCRAPE_DATE_START', worker.date(2025, 8, 1)), \
                 patch.object(worker, 'SCRAPE_DATE_END', worker.date(2025, 8, 14)), \
                 patch.object(worker, 'date') as today, \
                 patch.object(worker, 'datetime') as now, \
                 patch.object(worker, 'check_jury_status_and_notify') as check, \
                 patch.object(worker.time, 'sleep', side_effect=[None, KeyboardInterrupt]) as sleep:
                today.today.return_value = worker.SCRAPE_DATE_START
                # Use real datetime values for comparisons and window construction.
                from datetime import datetime
                now.side_effect = datetime
                now.now.return_value = datetime(2025, 8, 1, 15, 40)
                with self.assertRaises(KeyboardInterrupt):
                    worker.run_monitor()
            self.assertEqual(self.db.get_db_conn.call_count, 2)
            conn.commit.assert_called_once_with()
            self.db.put_db_conn.assert_called_once_with(conn)
            check.assert_called_once_with()
            self.assertEqual(sleep.call_args_list, [call(60), call(60)])
            for handler in list(worker.logger.handlers):
                handler.close()
                worker.logger.removeHandler(handler)

    def test_speed_worker_recovers_on_next_scheduled_cycle(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.core.runtime_paths.ensure_log_directory', return_value=Path(directory)):
            worker = load_worker('speed_test_worker', self.db)
            conn = MagicMock()
            self.db.get_db_conn.side_effect = [PoolTimeout(), conn]
            result = dict.fromkeys(('recorded_at', 'ping_ms', 'download_mbps', 'upload_mbps',
                                    'server_name', 'server_sponsor', 'server_id',
                                    'server_distance_km', 'client_ip', 'client_isp', 'raw_timestamp'))
            clock = types.SimpleNamespace(time=MagicMock(side_effect=[100, 105, 400, 407]),
                                          sleep=MagicMock(side_effect=[None, KeyboardInterrupt]))
            with patch.object(worker, 'run_speedtest', return_value=result), \
                 patch.object(worker, 'time', clock):
                with self.assertRaises(KeyboardInterrupt):
                    worker.main_loop(interval_seconds=300)
            conn.commit.assert_called_once_with()
            conn.cursor.return_value.__enter__.return_value.execute.assert_called_once()
            self.db.put_db_conn.assert_called_once_with(conn)
            self.assertEqual(clock.sleep.call_args_list, [call(295), call(293)])
            for handler in list(worker.logger.handlers):
                handler.close()
                worker.logger.removeHandler(handler)


if __name__ == '__main__':
    unittest.main()
