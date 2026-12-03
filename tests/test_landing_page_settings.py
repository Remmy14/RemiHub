import unittest
from unittest.mock import MagicMock, patch

from backend.core.auth import require_admin_principal
from backend.routers import landing_page_settings
from backend.services import landing_page_settings_service as settings_service


class LandingPageSettingsTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cursor = self.conn.cursor.return_value.__enter__.return_value

    def test_read_returns_persisted_independent_flags(self):
        self.cursor.fetchone.return_value = (False, True)
        self.assertEqual(
            settings_service.get_settings(self.conn),
            {"show_race_center": False, "show_race_draft": True},
        )
        self.assertIn("landing_page_settings", self.cursor.execute.call_args.args[0])

    def test_missing_row_defaults_both_visible(self):
        self.cursor.fetchone.return_value = None
        self.assertEqual(settings_service.get_settings(self.conn), settings_service.DEFAULT_SETTINGS)

    def test_save_writes_both_flags_and_commits(self):
        self.cursor.fetchone.return_value = (True, False)
        self.assertEqual(
            settings_service.save_settings(True, False, self.conn),
            {"show_race_center": True, "show_race_draft": False},
        )
        self.assertEqual(self.cursor.execute.call_args.args[1], (True, False))
        self.conn.commit.assert_called_once()

    def test_settings_routes_require_admin(self):
        for method in ("GET", "PUT"):
            routes = [route for route in landing_page_settings.router.routes
                      if route.path == "/auth/landing-page-settings" and method in route.methods]
            self.assertEqual(len(routes), 1)
            self.assertTrue(any(dependency.call is require_admin_principal
                                for dependency in routes[0].dependant.dependencies))

    def test_admin_update_passes_independent_values_to_service(self):
        payload = landing_page_settings.LandingPageSettingsRequest(show_race_center=False, show_race_draft=True)
        with patch.object(landing_page_settings.landing_page_settings_service, "save_settings",
                          return_value={"show_race_center": False, "show_race_draft": True}) as save:
            response = landing_page_settings.update_landing_page_settings(payload, MagicMock())
        save.assert_called_once_with(False, True)
        self.assertEqual(response["data"]["show_race_draft"], True)

if __name__ == "__main__":
    unittest.main()
