import unittest
from unittest.mock import MagicMock, patch

from backend.services import portal_quick_access_service as service


class PortalQuickAccessConnectionTests(unittest.TestCase):
    def test_connection_lifecycle_for_both_operations(self):
        for operation in ("get", "save"):
            for failure_point in (None, "query", "commit"):
                for owned in (False, True):
                    with self.subTest(operation=operation, failure=failure_point, owned=owned):
                        conn = MagicMock()
                        cursor = conn.cursor.return_value.__enter__.return_value
                        cursor.fetchone.return_value = (["fitness"],)
                        failure = RuntimeError("operation failed")
                        if failure_point == "query":
                            cursor.execute.side_effect = failure
                        elif failure_point == "commit":
                            conn.commit.side_effect = failure
                        with patch.object(service, "_connection", return_value=(conn, owned)), \
                             patch.object(service, "_release_connection") as release:
                            def invoke():
                                if operation == "get":
                                    return service.get_shortcuts("alice")
                                return service.save_shortcuts("alice", ["fitness"])

                            if failure_point:
                                with self.assertRaises(RuntimeError) as caught:
                                    invoke()
                                self.assertIs(caught.exception, failure)
                                conn.rollback.assert_called_once_with()
                            else:
                                self.assertEqual(invoke(), ["fitness"])
                                conn.rollback.assert_not_called()
                            self.assertEqual(conn.commit.call_count, 0 if failure_point == "query" else 1)
                            release.assert_called_once_with(conn, owned)
