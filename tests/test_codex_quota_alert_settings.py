"""Offline tests for the shared Codex alert setting and QA boundary."""

import unittest
from unittest.mock import MagicMock, patch

import anyio.to_thread
import httpx
from fastapi import FastAPI
from fastapi import HTTPException
from pydantic import ValidationError

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal, require_current_principal
from backend.core.qa_isolation import qa_route_allowed
from backend.routers import codex_quota_alert_settings as router
from backend.services import codex_quota_alert_settings_service as service


class CodexQuotaAlertSettingsTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cursor = self.conn.cursor.return_value.__enter__.return_value

    def test_missing_row_defaults_to_95_without_inserting(self):
        self.cursor.fetchone.return_value = None
        self.assertEqual(service.get_settings(self.conn), {"threshold_percent": 95})
        self.assertIn("WHERE id = TRUE", self.cursor.execute.call_args.args[0])
        self.conn.commit.assert_called_once()

    def test_saved_value_is_read_from_singleton(self):
        for percent in (1, 94, 95, 100):
            with self.subTest(percent=percent):
                self.cursor.fetchone.return_value = (percent,)
                self.assertEqual(service.save_settings(percent, self.conn), {"threshold_percent": percent})
                self.assertIn("ON CONFLICT (id)", self.cursor.execute.call_args.args[0])
                self.assertEqual(self.cursor.execute.call_args.args[1], (percent,))
                self.assertEqual(service.get_settings(self.conn), {"threshold_percent": percent})

    def test_invalid_service_values_do_not_touch_database(self):
        for value in (0, 101, 95.5, "95", True, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                service.save_settings(value, self.conn)
        self.cursor.execute.assert_not_called()
        self.conn.commit.assert_not_called()

    def test_database_error_rolls_back(self):
        self.cursor.execute.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            service.save_settings(95, self.conn)
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_request_validation_rejects_invalid_inputs(self):
        for value in (0, 101, 95.5, "95", True, None):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                router.CodexQuotaAlertSettingsRequest.model_validate({"threshold_percent": value})
        for value in (1, 94, 95, 100):
            self.assertEqual(router.CodexQuotaAlertSettingsRequest(threshold_percent=value).threshold_percent, value)
        with self.assertRaises(ValidationError):
            router.CodexQuotaAlertSettingsRequest.model_validate({})

    def test_request_schema_defines_remaining_allowance_contract(self):
        field = router.CodexQuotaAlertSettingsRequest.model_json_schema()["properties"]["threshold_percent"]
        self.assertEqual((field["minimum"], field["maximum"]), (1, 100))
        self.assertIn("remaining", field["description"])
        self.assertIn("resets to 100%", field["description"])
        self.assertIn("untouched allowances never qualify", field["description"])

    def test_get_and_put_require_admin_even_in_transition(self):
        for method in ("GET", "PUT"):
            routes = [route for route in router.router.routes
                      if route.path == "/auth/codex-quota-alert-settings" and method in route.methods]
            self.assertEqual(len(routes), 1)
            self.assertTrue(any(dependency.call is require_admin_principal
                                for dependency in routes[0].dependant.dependencies))
        member = AuthenticatedPrincipal("id", "uid", "member@example.com", None, "member")
        with self.assertRaises(HTTPException) as denied:
            require_admin_principal(member)
        self.assertEqual(denied.exception.status_code, 403)

    def test_admin_route_returns_saved_value(self):
        payload = router.CodexQuotaAlertSettingsRequest(threshold_percent=95)
        with patch.object(router.codex_quota_alert_settings_service, "save_settings",
                          return_value={"threshold_percent": 95}) as save:
            response = router.update_codex_quota_alert_settings(payload, MagicMock())
        save.assert_called_once_with(95)
        self.assertEqual(response, {"success": True, "data": {"threshold_percent": 95}})

    def test_qa_allows_only_exact_local_admin_settings_operations(self):
        path = "/auth/codex-quota-alert-settings"
        for method in ("GET", "PUT"):
            self.assertTrue(qa_route_allowed(method, path))
        for method, other_path in (("POST", path), ("DELETE", path),
                                   ("GET", path + "/other"), ("PUT", path + "/other")):
            self.assertFalse(qa_route_allowed(method, other_path))


class CodexQuotaAlertSettingsHttpTests(unittest.IsolatedAsyncioTestCase):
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

    async def test_anonymous_and_member_cannot_read_or_write(self):
        for method in ("get", "put"):
            response = await getattr(self.client, method)(
                "/auth/codex-quota-alert-settings", **({"json": {"threshold_percent": 95}} if method == "put" else {})
            )
            self.assertEqual(response.status_code, 401)
        self.app.dependency_overrides[require_current_principal] = lambda: AuthenticatedPrincipal(
            "id", "uid", "member@example.com", None, "member"
        )
        for method in ("get", "put"):
            response = await getattr(self.client, method)(
                "/auth/codex-quota-alert-settings", **({"json": {"threshold_percent": 95}} if method == "put" else {})
            )
            self.assertEqual(response.status_code, 403)

    async def test_admin_reads_and_invalid_put_never_saves(self):
        self.app.dependency_overrides[require_current_principal] = lambda: AuthenticatedPrincipal(
            "id", "uid", "admin@example.com", None, "admin"
        )
        with patch.object(router.codex_quota_alert_settings_service, "get_settings",
                          return_value={"threshold_percent": 95}), patch.object(
                              router.codex_quota_alert_settings_service, "save_settings"
                          ) as save:
            response = await self.client.get("/auth/codex-quota-alert-settings")
            self.assertEqual(response.json()["data"], {"threshold_percent": 95})
            for value in (0, 101, 95.5, "95", True, None):
                response = await self.client.put("/auth/codex-quota-alert-settings",
                                                 json={"threshold_percent": value})
                self.assertEqual(response.status_code, 422, value)
            self.assertEqual((await self.client.put("/auth/codex-quota-alert-settings", json={})).status_code, 422)
            save.assert_not_called()
            save.return_value = {"threshold_percent": 100}
            response = await self.client.put("/auth/codex-quota-alert-settings",
                                             json={"threshold_percent": 100})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"], {"threshold_percent": 100})
            save.assert_called_once_with(100)


if __name__ == "__main__":
    unittest.main()
