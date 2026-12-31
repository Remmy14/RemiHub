"""Quick Access remains private to the authenticated user and bounded."""

import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.routers import portal_preferences
from backend.services import portal_quick_access_service as service


def principal(user_id):
    return AuthenticatedPrincipal(
        id=user_id,
        firebase_uid=user_id,
        email=f"{user_id}@example.com",
        display_name=None,
        role="member",
        modules=("fitness",),
    )


class PortalQuickAccessTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(
            portal_preferences.codex_pace_preferences_service, "get_tolerance", return_value=None
        ))

    def test_strict_auth(self):
        with self.assertRaises(HTTPException) as raised:
            require_current_principal(None)
        self.assertEqual(raised.exception.status_code, 401)
        self.assertEqual(
            {(route.path, method) for route in portal_preferences.router.routes for method in route.methods},
            {
                ("/portal/preferences/quick-access", "GET"),
                ("/portal/preferences/quick-access", "PUT"),
            },
        )
        for route in portal_preferences.router.routes:
            dependency_calls = [dependency.call for dependency in route.dependant.dependencies]
            self.assertIn(require_current_principal, dependency_calls, route.path)
        main_source = (Path(__file__).resolve().parents[1] / "backend" / "main.py").read_text()
        self.assertIn(
            "authenticated_shared_routers = [notifications.router, app_update.router, portal_preferences.router]",
            main_source,
        )
        frontend_api = (Path(__file__).resolve().parents[1] / "frontend-web" / "src" / "api" / "quickAccessApi.ts").read_text()
        self.assertEqual(frontend_api.count('"/portal/preferences/quick-access"'), 2)

    def test_per_user_persistence_and_explicit_empty_selection(self):
        rows = {}

        def save(user_id, shortcuts):
            rows[user_id] = shortcuts
            return shortcuts

        with patch.object(service, "get_shortcuts", side_effect=lambda user_id: rows.get(user_id)), \
             patch.object(service, "save_shortcuts", side_effect=save):
            self.assertIsNone(portal_preferences.my_quick_access(principal("alice"))["data"]["shortcuts"])
            self.assertEqual(portal_preferences.update_my_quick_access(portal_preferences.QuickAccessRequest(shortcuts=[]), principal("alice"))["data"]["shortcuts"], [])
            self.assertEqual(portal_preferences.my_quick_access(principal("alice"))["data"]["shortcuts"], [])
            self.assertIsNone(portal_preferences.my_quick_access(principal("bob"))["data"]["shortcuts"])

    def test_rejects_duplicates_invalid_ids_and_seven_shortcuts(self):
        with patch.object(service, "save_shortcuts") as save:
            for shortcuts in (["fitness", "fitness"], ["bad key"]):
                with self.subTest(shortcuts=shortcuts), self.assertRaises(HTTPException) as raised:
                    portal_preferences.update_my_quick_access(portal_preferences.QuickAccessRequest(shortcuts=shortcuts), principal("alice"))
                self.assertEqual(raised.exception.status_code, 422)
            with self.assertRaises(ValidationError):
                portal_preferences.QuickAccessRequest(shortcuts=[str(i) for i in range(7)])
            save.assert_not_called()

    def test_service_queries_always_scope_to_supplied_user(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (["fitness"],)
        self.assertEqual(service.get_shortcuts("alice", conn=conn), ["fitness"])
        self.assertEqual(cursor.execute.call_args.args[1], ("alice",))
        service.save_shortcuts("bob", ["race_day"], conn=conn)
        self.assertEqual(cursor.execute.call_args.args[1], ("bob", ["race_day"]))


if __name__ == "__main__":
    unittest.main()
