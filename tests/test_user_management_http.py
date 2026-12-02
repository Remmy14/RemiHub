import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import UUID

from fastapi import HTTPException

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal
from backend.routers import auth
from backend.services.user_access_service import create_member, list_users


USER_ID = "f6be0d30-fd4c-4984-9ef1-3634bf9fb8fe"


def principal(role):
    return AuthenticatedPrincipal(USER_ID, "firebase-id", "a@example.com", None, role)


class UserManagementRouteTests(unittest.TestCase):
    def test_member_is_denied_by_admin_dependency(self):
        with self.assertRaises(HTTPException) as caught:
            require_admin_principal(principal("member"))
        self.assertEqual(caught.exception.status_code, 403)
        for route in ("/auth/users", "/auth/users/{user_id}"):
            endpoints = [item for item in auth.router.routes if item.path == route]
            self.assertTrue(endpoints)
            self.assertTrue(all(
                any(dependency.call is require_admin_principal for dependency in item.dependant.dependencies)
                for item in endpoints
            ))

    def test_admin_list_contains_last_login(self):
        timestamp = datetime(2026, 1, 2, tzinfo=timezone.utc)
        with patch.object(auth, "list_users", return_value=[{"last_login_at": timestamp}]):
            response = auth.enrolled_users(principal("admin"))
        self.assertEqual(response["data"][0]["last_login_at"], timestamp)

    def test_enrollment_has_no_initial_grants(self):
        with patch.object(auth, "create_member", return_value={"modules": [], "is_active": True}) as create:
            response = auth.enroll_member(
                auth.EnrollMemberRequest(firebase_uid=" uid ", email="M@example.com"),
                principal("admin"),
            )
        create.assert_called_once_with(firebase_uid="uid", email="m@example.com", display_name=None)
        self.assertEqual(response["data"]["modules"], [])

    def test_update_replaces_and_revokes_complete_grant_set(self):
        with patch.object(auth, "update_member_access", return_value={"modules": [], "is_active": False}) as update:
            response = auth.update_member(
                UUID(USER_ID), auth.UpdateMemberAccessRequest(is_active=False, modules=[]), principal("admin")
            )
        update.assert_called_once_with(USER_ID, is_active=False, modules=[])
        self.assertEqual(response["data"]["modules"], [])

    def test_service_list_and_enrollment_return_last_login(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [(USER_ID, "uid", "m@example.com", None, "member", True, [], None)]
        self.assertIsNone(list_users(conn)[0]["last_login_at"])
        self.assertIn("u.last_login_at", cursor.execute.call_args.args[0])
        cursor.fetchone.return_value = (USER_ID, "uid", "m@example.com", None, "member", True, [], None)
        self.assertEqual(create_member("uid", "m@example.com", conn=conn)["modules"], [])


if __name__ == "__main__":
    unittest.main()
