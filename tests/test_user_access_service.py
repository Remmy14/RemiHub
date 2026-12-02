import unittest
from unittest.mock import MagicMock

from backend.services.user_access_service import (
    UserConflictError,
    update_member_access,
)


class UserAccessServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cursor = self.conn.cursor.return_value.__enter__.return_value

    def test_empty_module_set_revokes_every_existing_grant(self):
        self.cursor.fetchone.side_effect = [
            ("member",),
            ("f6be0d30-fd4c-4984-9ef1-3634bf9fb8fe", "firebase-1", "m@example.com", "Member", "member", True, [], None),
        ]

        result = update_member_access(
            "f6be0d30-fd4c-4984-9ef1-3634bf9fb8fe",
            modules=[],
            conn=self.conn,
        )

        self.assertEqual(result["modules"], [])
        self.assertTrue(
            any(
                "DELETE FROM public.remihub_user_modules" in call.args[0]
                for call in self.cursor.execute.call_args_list
            )
        )
        self.cursor.executemany.assert_not_called()
        self.conn.commit.assert_called_once_with()

    def test_update_replaces_grants_and_can_disable_member(self):
        self.cursor.fetchone.side_effect = [
            ("member",),
            ("f6be0d30-fd4c-4984-9ef1-3634bf9fb8fe", "firebase-1", "m@example.com", "Member", "member", False, ["fitness"], None),
        ]

        result = update_member_access(
            "f6be0d30-fd4c-4984-9ef1-3634bf9fb8fe",
            is_active=False,
            modules=["fitness", "fitness"],
            conn=self.conn,
        )

        self.assertFalse(result["is_active"])
        self.assertEqual(result["modules"], ["fitness"])
        self.cursor.executemany.assert_called_once_with(
            unittest.mock.ANY,
            [("f6be0d30-fd4c-4984-9ef1-3634bf9fb8fe", "fitness")],
        )
        self.conn.commit.assert_called_once_with()

    def test_admin_account_cannot_be_changed_by_member_access_api(self):
        self.cursor.fetchone.return_value = ("admin",)
        with self.assertRaises(UserConflictError):
            update_member_access("admin-id", modules=[], conn=self.conn)
        self.conn.rollback.assert_called_once_with()
        self.conn.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()

class OwnedConnectionCleanupTests(unittest.TestCase):
    def test_commit_and_rollback_errors_release_once(self):
        from backend.services import user_access_service as service
        import sys
        import types
        from unittest.mock import patch

        for operation in ('commit', 'rollback'):
            with self.subTest(operation=operation):
                conn = MagicMock()
                cur = conn.cursor.return_value.__enter__.return_value
                cur.fetchall.return_value = []
                if operation == 'rollback':
                    cur.execute.side_effect = ValueError('query')
                getattr(conn, operation).side_effect = RuntimeError(operation)
                db = types.ModuleType('backend.database.database')
                db.get_db_conn = MagicMock(return_value=conn)
                db.put_db_conn = MagicMock()
                with patch.dict(sys.modules, {'backend.database.database': db}):
                    with self.assertRaisesRegex(RuntimeError, operation):
                        service.list_users()
                db.put_db_conn.assert_called_once_with(conn)
