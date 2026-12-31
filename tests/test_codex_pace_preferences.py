"""Offline per-user pace preference contract and conditional import."""

import unittest
from unittest.mock import MagicMock, patch

import anyio.to_thread
import httpx
from fastapi import FastAPI
from fastapi import HTTPException
from pydantic import ValidationError

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.core.qa_isolation import qa_route_allowed
from backend.routers import portal_preferences as router
from backend.services import codex_pace_preferences_service as service


def principal(user_id="user-a"):
    return AuthenticatedPrincipal(user_id, user_id, f"{user_id}@example.invalid", None, "admin", ("*",))


class PacePreferenceTests(unittest.TestCase):
    def test_only_existing_preference_path_is_qa_permitted(self):
        for method in ("GET", "PUT"):
            self.assertTrue(qa_route_allowed(method, "/portal/preferences/quick-access"))
        self.assertFalse(qa_route_allowed("GET", "/agent/usage/quota"))
        self.assertFalse(qa_route_allowed("POST", "/portal/preferences/quick-access"))

    def test_tolerance_only_write_preserves_default_and_ordered_shortcuts(self):
        for shortcuts in (None, [], ["fitness", "race_day", "finance"]):
            with self.subTest(shortcuts=shortcuts), \
                 patch.object(router.portal_quick_access_service, "get_shortcuts", return_value=shortcuts), \
                 patch.object(router.portal_quick_access_service, "save_shortcuts") as save_shortcuts, \
                 patch.object(router.codex_pace_preferences_service, "save_tolerance", return_value=4) as save:
                response = router.update_my_quick_access(router.QuickAccessRequest(pace_tolerance_points=4), principal())
                self.assertEqual(response["data"]["shortcuts"], shortcuts)
                self.assertEqual(response["data"]["pace_tolerance_points"], 4)
                save.assert_called_once_with("user-a", 4, import_if_unset=False)
                save_shortcuts.assert_not_called()

    def test_read_defaults_without_inserting_and_is_per_user(self):
        with patch.object(router.portal_quick_access_service, "get_shortcuts", return_value=None), \
             patch.object(router.codex_pace_preferences_service, "get_tolerance", side_effect=[None, 8]) as get:
            first = router.my_quick_access(principal("user-a"), include_pace=True)["data"]
            second = router.my_quick_access(principal("user-b"), include_pace=True)["data"]
        self.assertEqual(first["pace_tolerance_points"], 2)
        self.assertFalse(first["pace_tolerance_is_set"])
        self.assertEqual(second["pace_tolerance_points"], 8)
        self.assertTrue(second["pace_tolerance_is_set"])
        self.assertEqual([call.args[0] for call in get.call_args_list], ["user-a", "user-b"])

    def test_legacy_shortcut_read_does_not_touch_new_storage(self):
        with patch.object(router.portal_quick_access_service, "get_shortcuts", return_value=None), \
             patch.object(router.codex_pace_preferences_service, "get_tolerance") as get:
            self.assertEqual(router.my_quick_access(principal())["data"], {"shortcuts": None})
            get.assert_not_called()

    def test_validation_rejects_invalid_and_mixed_writes(self):
        for value in (-1, 101, 2.5, "2", True):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                router.QuickAccessRequest(pace_tolerance_points=value)
        for data in ({}, {"pace_tolerance_points": None},
                     {"shortcuts": [], "pace_tolerance_points": 2},
                     {"shortcuts": [], "import_if_unset": True}):
            with self.subTest(data=data), self.assertRaises(HTTPException) as caught:
                router.update_my_quick_access(router.QuickAccessRequest(**data), principal())
            self.assertEqual(caught.exception.status_code, 422)

    def test_service_uses_atomic_insert_only_for_legacy_import(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (6,)
        self.assertEqual(service.save_tolerance("user-a", 4, import_if_unset=True, conn=conn), 6)
        self.assertIn("ON CONFLICT (user_id) DO NOTHING", cursor.execute.call_args_list[0].args[0])
        self.assertEqual(cursor.execute.call_args_list[0].args[1], ("user-a", 4))
        self.assertEqual(cursor.execute.call_args_list[1].args[1], ("user-a",))
        self.assertNotIn("shortcuts", cursor.execute.call_args_list[0].args[0])
        conn.commit.assert_called_once()

    def test_explicit_save_replaces_only_own_tolerance_and_rolls_back_on_error(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (8,)
        self.assertEqual(service.save_tolerance("user-b", 8, conn=conn), 8)
        self.assertIn("ON CONFLICT (user_id) DO UPDATE SET", cursor.execute.call_args_list[0].args[0])
        self.assertEqual(cursor.execute.call_args_list[0].args[1], ("user-b", 8))
        self.assertNotIn("shortcuts", cursor.execute.call_args_list[0].args[0])
        conn.reset_mock()
        cursor.execute.side_effect = RuntimeError("database unavailable")
        with self.assertRaises(RuntimeError):
            service.save_tolerance("user-b", 8, conn=conn)
        conn.rollback.assert_called_once()

    def test_service_rejects_invalid_without_database_access(self):
        with patch.object(service, "_connection") as connect:
            for value in (-1, 101, 2.5, "2", True, None):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    service.save_tolerance("user-a", value)
            connect.assert_not_called()


class PacePreferenceHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def run_inline(func, *args, **kwargs):
            kwargs.pop("abandon_on_cancel", None)
            kwargs.pop("cancellable", None)
            kwargs.pop("limiter", None)
            return func(*args, **kwargs)
        self.enterContext(patch.object(anyio.to_thread, "run_sync", side_effect=run_inline))
        self.app = FastAPI()
        self.app.include_router(router.router)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_authenticated_contract_and_no_client_user_id(self):
        self.assertEqual((await self.client.get("/portal/preferences/quick-access")).status_code, 401)
        self.app.dependency_overrides[require_current_principal] = lambda: principal("user-a")
        with patch.object(router.portal_quick_access_service, "get_shortcuts", return_value=None), \
             patch.object(router.portal_quick_access_service, "save_shortcuts") as shortcuts, \
             patch.object(router.codex_pace_preferences_service, "get_tolerance", return_value=None), \
             patch.object(router.codex_pace_preferences_service, "save_tolerance", return_value=7) as save:
            response = await self.client.get("/portal/preferences/quick-access?include_pace=true")
            self.assertEqual(response.json()["data"], {
                "shortcuts": None, "pace_tolerance_points": 2, "pace_tolerance_is_set": False,
            })
            response = await self.client.put("/portal/preferences/quick-access", json={
                "pace_tolerance_points": 7, "import_if_unset": True,
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"]["pace_tolerance_points"], 7)
            save.assert_called_once_with("user-a", 7, import_if_unset=True)
            shortcuts.assert_not_called()
            invalid = await self.client.put("/portal/preferences/quick-access", json={
                "pace_tolerance_points": "7", "user_id": "user-b",
            })
            self.assertEqual(invalid.status_code, 422)


if __name__ == "__main__":
    unittest.main()
