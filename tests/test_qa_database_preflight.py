import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.qa_isolation import preflight_qa_database


class QADatabasePreflightTests(unittest.TestCase):
    def test_production_without_project_setting_does_not_initialize_firebase(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "backend.core.qa_isolation.qa_isolated", return_value=False
        ), patch("backend.core.qa_isolation._validate_firebase_project") as validate:
            preflight_qa_database()
            validate.assert_not_called()

    def test_isolated_qa_requires_explicit_configuration(self):
        with patch("backend.core.qa_isolation.qa_isolated", return_value=True), patch.dict(
            os.environ, {}, clear=True
        ):
            with self.assertRaises(RuntimeError):
                preflight_qa_database()

    def test_rejected_configuration_prevents_database_import_at_startup(self):
        script = """
import os, runpy, sys, tempfile
from pathlib import Path
from backend.core import qa_isolation
with tempfile.TemporaryDirectory() as d:
    path = Path(d) / "database.ini"
    path.write_text("[Database]\\nhost=production.invalid\\ndatabase=production\\n")
    os.environ["REMIHUB_DATABASE_CONFIG"] = str(path)
    qa_isolation.qa_isolated = lambda: True
    def reject(config):
        assert config["host"] == "production.invalid"
        raise RuntimeError("rejected synthetic configuration")
    qa_isolation.validate_qa_runtime = reject
    class Guard:
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "backend.database.database":
                raise AssertionError("database imported before preflight")
    sys.meta_path.insert(0, Guard())
    try:
        runpy.run_module("backend.main")
    except RuntimeError as exc:
        assert str(exc) == "rejected synthetic configuration"
    else:
        raise AssertionError("startup did not reject the configuration")
"""
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_qa_project_requires_isolation_before_pool_import(self):
        with patch.dict(os.environ, {"FIREBASE_EXPECTED_PROJECT_ID": "remihub-qa"}, clear=True), patch(
            "backend.core.qa_isolation.qa_isolated", return_value=False
        ):
            with self.assertRaisesRegex(RuntimeError, "requires explicit isolation"):
                preflight_qa_database()

    def test_qa_database_requires_isolation_before_pool_import(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "database.ini"
            path.write_text("[Database]\nname=test\ndatabase=remihub_qa_synthetic\n")
            with patch.dict(os.environ, {"REMIHUB_DATABASE_CONFIG": str(path)}, clear=True), patch(
                "backend.core.qa_isolation.qa_isolated", return_value=False
            ):
                with self.assertRaisesRegex(RuntimeError, "requires explicit isolation"):
                    preflight_qa_database()

    def test_production_rejects_qa_firebase_credentials(self):
        from types import SimpleNamespace

        with patch.dict(os.environ, {"FIREBASE_EXPECTED_PROJECT_ID": "production-example"}, clear=True), patch(
            "backend.core.qa_isolation.qa_isolated", return_value=False
        ), patch("backend.core.firebase_auth._get_firebase_app", return_value=SimpleNamespace(project_id="remihub-qa")):
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                preflight_qa_database()
