import unittest
from unittest.mock import patch

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from backend.core.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    require_module_access,
)


router = APIRouter()
router.add_api_route(
    "/private/fitness",
    lambda: {"success": True},
    methods=["GET"],
    dependencies=[Depends(require_module_access("fitness"))],
)
router.add_api_route(
    "/private/challenges",
    lambda: {"success": True},
    methods=["GET"],
    dependencies=[Depends(require_module_access("challenges"))],
)
router.add_api_route("/race/public", lambda: {"success": True}, methods=["GET"])
app = FastAPI()
app.include_router(router)
client = TestClient(app)


def member(modules=()):
    return AuthenticatedPrincipal(
        "member", "firebase-member", "member@example.com", "Member", "member", tuple(modules)
    )


class ModuleAuthorizationHttpTests(unittest.TestCase):
    def test_anonymous_private_api_is_denied_in_required_mode(self):
        with patch.dict(__import__("os").environ, {"REMIHUB_AUTH_MODE": "required"}, clear=True):
            response = client.get("/private/fitness")
        self.assertEqual(response.status_code, 401)

    def test_member_grant_is_limited_to_one_module(self):
        app.dependency_overrides[get_current_principal] = lambda: member(["fitness"])
        try:
            self.assertEqual(client.get("/private/fitness").status_code, 200)
            self.assertEqual(client.get("/private/challenges").status_code, 403)
        finally:
            app.dependency_overrides.clear()

    def test_admin_has_access_and_race_remains_public(self):
        admin = AuthenticatedPrincipal("admin", "firebase-admin", "a@b.com", "Admin", "admin")
        app.dependency_overrides[get_current_principal] = lambda: admin
        try:
            self.assertEqual(client.get("/private/challenges").status_code, 200)
        finally:
            app.dependency_overrides.clear()
        self.assertEqual(client.get("/race/public").status_code, 200)


if __name__ == "__main__":
    unittest.main()
