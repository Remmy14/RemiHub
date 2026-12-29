"""Synthetic, offline coverage for Codex quota push routing."""

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from psycopg2 import pool


class OfflineThreadedConnectionPool:
    def __init__(self, *_args, **_kwargs):
        pass

    def getconn(self):
        raise AssertionError("quota tests must not open a database connection")

    def putconn(self, _connection):
        pass


pool.ThreadedConnectionPool = OfflineThreadedConnectionPool

from backend.tasks import notification_worker as worker


ADMIN_ID = "11111111-1111-4111-8111-111111111111"
EVENT_KEY = "a" * 64
CREATED_AT = datetime(2026, 12, 28, tzinfo=timezone.utc)
TOKEN = (1, "admin-device", "synthetic-token", "Test device", "android")


class Cursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchall(self):
        return list(self.rows)


class Connection:
    def __init__(self, *cursors):
        self.cursors = list(cursors)
        self.commit = MagicMock()
        self.rollback = MagicMock()

    def cursor(self):
        return self.cursors.pop(0)


def shared_data(**changes):
    data = {"type": "codex_quota_alert", "audience": "active_admins",
            "user_id": "active_admins", "event_key": EVENT_KEY}
    data.update(changes)
    return data


class CodexQuotaNotificationTests(unittest.TestCase):
    def test_pending_query_checks_exact_contract_admin_and_deliverability(self):
        cursor = Cursor()
        worker.get_unsent_notifications(Connection(cursor), after=(CREATED_AT, 12))
        sql, params = cursor.executed[0]
        self.assertIn("notifications.sent = FALSE", sql)
        self.assertIn("jsonb_typeof(notifications.data) = 'object'", sql)
        self.assertIn("notifications.module = 'Agent'", sql)
        self.assertIn("notifications.data->>'event_key' ~ '^[0-9a-f]{64}$'", sql)
        self.assertIn("notifications.data->>'audience' = 'active_admins'", sql)
        self.assertIn("notifications.data->>'user_id' = 'active_admins'", sql)
        self.assertIn("JOIN public.remihub_users AS users", sql)
        self.assertIn("users.role = 'admin'", sql)
        self.assertIn("users.is_active = TRUE", sql)
        self.assertIn("token.is_active = TRUE", sql)
        self.assertIn("NOT (notifications.data ? 'user_id')", sql)
        self.assertIn("ORDER BY notifications.created_at ASC, notifications.id ASC", sql)
        self.assertEqual(params, (CREATED_AT, CREATED_AT, 12))

    def test_exact_shared_and_existing_per_user_routes(self):
        self.assertEqual(worker.quota_alert_target("Agent", shared_data()), "active_admins")
        self.assertEqual(worker.quota_alert_target(
            "Agent", {"type": "codex_quota_alert", "user_id": ADMIN_ID}), ADMIN_ID)
        for module, data in (
            ("Other", shared_data()),
            ("Agent", shared_data(event_key="A" * 64)),
            ("Agent", shared_data(event_key="a" * 63)),
            ("Agent", shared_data(user_id=ADMIN_ID)),
            ("Agent", {"type": "codex_quota_alert", "user_id": "member"}),
            ("Agent", {"type": "codex_quota_alert", "user_id": ADMIN_ID,
                       "audience": "active_admins"}),
        ):
            with self.subTest(module=module, data=data):
                self.assertIsNone(worker.quota_alert_target(module, data))

    def test_admin_token_lookup_rechecks_role_activity_and_device_at_dispatch(self):
        cursor = Cursor([TOKEN])
        rows = worker.get_active_device_tokens(Connection(cursor), admin_only=True)
        sql, params = cursor.executed[0]
        self.assertEqual(rows, [TOKEN])
        self.assertIn("JOIN public.remihub_users AS users ON users.id = token.user_id", sql)
        self.assertIn("users.is_active = TRUE", sql)
        self.assertIn("users.role = 'admin'", sql)
        self.assertIn("token.is_active = TRUE", sql)
        self.assertEqual(params, (None, None))

        targeted = Cursor([TOKEN])
        worker.get_active_device_tokens(Connection(targeted), user_id=ADMIN_ID,
                                        admin_only=True)
        self.assertEqual(targeted.executed[0][1], (ADMIN_ID, ADMIN_ID))

    @patch.object(worker, "send_fcm_notification")
    def test_shared_alert_dispatch_preserves_text_and_only_safe_type(self, send):
        send.return_value = SimpleNamespace(status_code=200)
        lookup, marked = Cursor([TOKEN]), Cursor()
        conn = Connection(lookup, marked)
        worker.process_notification(conn, 9, "Quota reset", "Available again",
                                    shared_data(extra="private"), module="Agent")
        send.assert_called_once_with("Quota reset", "Available again", "synthetic-token",
                                     data={"type": "codex_quota_alert"})
        self.assertIn("users.role = 'admin'", lookup.executed[0][0])
        self.assertIn("SET sent = TRUE", marked.executed[0][0])
        self.assertEqual(marked.executed[0][1], (9,))

    @patch.object(worker, "send_fcm_notification")
    def test_unavailable_admins_and_malformed_rows_never_send(self, send):
        for data, module in ((shared_data(), "Agent"),
                             (shared_data(event_key="invalid"), "Agent"),
                             ({"type": "codex_quota_alert"}, "Agent"),
                             ({"audience": "active_admins"}, "Agent"),
                             (["codex_quota_alert"], "Agent")):
            with self.subTest(data=data):
                cursor = Cursor()
                conn = Connection(cursor)
                worker.process_notification(conn, 10, "Quota", "Body", data, module=module)
                if not isinstance(data, dict) or worker.quota_alert_target(module, data) is None:
                    self.assertEqual(cursor.executed, [])
                else:
                    self.assertIn("users.role = 'admin'", cursor.executed[0][0])
        send.assert_not_called()

    @patch.object(worker, "send_fcm_notification")
    def test_per_user_quota_failure_remains_pending_for_retry(self, send):
        send.return_value = SimpleNamespace(status_code=503, text="unavailable",
                                            json=lambda: {})
        lookup = Cursor([TOKEN])
        conn = Connection(lookup)
        worker.process_notification(conn, 11, "Quota", "Body",
                                    {"type": "codex_quota_alert", "user_id": ADMIN_ID},
                                    module="Agent")
        self.assertEqual(lookup.executed[0][1], (ADMIN_ID, ADMIN_ID))
        self.assertEqual(conn.cursors, [])
        send.assert_called_once_with("Quota", "Body", "synthetic-token",
                                     data={"type": "codex_quota_alert"})

    @patch.object(worker, "send_fcm_notification")
    def test_stale_admin_token_is_deactivated_without_marking_notice_sent(self, send):
        send.return_value = SimpleNamespace(status_code=404, text="not found")
        lookup, deactivated = Cursor([TOKEN]), Cursor()
        conn = Connection(lookup, deactivated)
        worker.process_notification(conn, 13, "Quota", "Body", shared_data(),
                                    module="Agent")
        self.assertIn("SET is_active = FALSE", deactivated.executed[0][0])
        self.assertEqual(deactivated.executed[0][1], (1,))
        self.assertEqual(conn.cursors, [])

    @patch.object(worker, "send_fcm_notification")
    def test_unrelated_global_notification_keeps_legacy_route(self, send):
        send.return_value = SimpleNamespace(status_code=200)
        conn = Connection(Cursor([TOKEN]), Cursor())
        worker.process_notification(conn, 12, "Global", "Body", {"type": "ordinary"})
        send.assert_called_once_with("Global", "Body", "synthetic-token",
                                     data={"type": "ordinary"})

    def test_worker_advances_past_failed_batch_to_unrelated_notice(self):
        first = [(i, "Quota", "Body", shared_data(), "Agent", CREATED_AT)
                 for i in range(1, 11)]
        later = [(11, "Other", "Body", {}, "Other", CREATED_AT)]
        conn = Connection()
        with patch.object(worker, "get_db_conn", return_value=conn), \
             patch.object(worker, "put_db_conn"), \
             patch.object(worker, "get_unsent_notifications", side_effect=[first, later]) as query, \
             patch.object(worker, "process_notification") as dispatch, \
             patch.object(worker.time, "sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                worker.run_notification_worker()
        self.assertEqual(dispatch.call_count, 11)
        self.assertEqual(dispatch.call_args_list[-1], call(
            conn, 11, "Other", "Body", data={}, module="Other"))
        self.assertEqual(query.call_args_list[1], call(conn, after=(CREATED_AT, 10)))
        self.assertEqual(conn.commit.call_count, 2)

    def test_worker_dispatches_queued_shared_notice_to_admin_lookup(self):
        row = (14, "Reset", "Usable again", shared_data(), "Agent", CREATED_AT)
        conn = Connection()
        with patch.object(worker, "get_db_conn", return_value=conn), \
             patch.object(worker, "put_db_conn"), \
             patch.object(worker, "get_unsent_notifications", return_value=[row]), \
             patch.object(worker, "get_active_device_tokens", return_value=[TOKEN]) as lookup, \
             patch.object(worker, "send_fcm_notification",
                          return_value=SimpleNamespace(status_code=200)) as send, \
             patch.object(worker, "mark_notification_sent") as mark, \
             patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                worker.run_notification_worker()
        lookup.assert_called_once_with(conn, user_id=None, admin_only=True)
        send.assert_called_once_with("Reset", "Usable again", "synthetic-token",
                                     data={"type": "codex_quota_alert"})
        mark.assert_called_once_with(conn, 14)
        conn.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
