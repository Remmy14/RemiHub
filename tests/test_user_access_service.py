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


class ConnectionFailureTests(unittest.TestCase):
    def test_injected_connection_rolls_back_on_commit_failure(self):
        from backend.services import user_access_service as service
        row = ("user-id", "uid", "m@example.com", "Member", "member", True, [], None)
        for operation in ("list", "create", "update"):
            with self.subTest(operation=operation):
                conn = MagicMock()
                cursor = conn.cursor.return_value.__enter__.return_value
                cursor.fetchall.return_value = []
                cursor.fetchone.side_effect = [("member",), row] if operation == "update" else [row]
                failure = RuntimeError("commit failed")
                conn.commit.side_effect = failure
                with self.assertRaises(RuntimeError) as caught:
                    if operation == "list":
                        service.list_users(conn=conn)
                    elif operation == "create":
                        service.create_member("uid", "m@example.com", conn=conn)
                    else:
                        service.update_member_access("user-id", conn=conn)
                self.assertIs(caught.exception, failure)
                conn.rollback.assert_called_once_with()

    def test_owned_connection_released_once_and_primary_error_preserved(self):
        import sys
        import types
        from unittest.mock import patch
        from backend.services import user_access_service as service

        for failure_point in ("commit", "query"):
            with self.subTest(failure_point=failure_point):
                conn = MagicMock()
                cursor = conn.cursor.return_value.__enter__.return_value
                cursor.fetchall.return_value = []
                failure = ValueError(failure_point)
                if failure_point == "query":
                    cursor.execute.side_effect = failure
                else:
                    conn.commit.side_effect = failure
                conn.rollback.side_effect = RuntimeError("rollback failed")
                db = types.ModuleType("backend.database.database")
                db.get_db_conn = MagicMock(return_value=conn)
                db.put_db_conn = MagicMock()
                with patch.dict(sys.modules, {"backend.database.database": db}), \
                     self.assertLogs(service.logger, level="ERROR"):
                    with self.assertRaises(ValueError) as caught:
                        service.list_users()
                self.assertIs(caught.exception, failure)
                conn.rollback.assert_called_once_with()
                db.put_db_conn.assert_called_once_with(conn)


if __name__ == "__main__":
    unittest.main()
