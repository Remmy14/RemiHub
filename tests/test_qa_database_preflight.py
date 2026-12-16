import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.qa_isolation import preflight_qa_database


class QADatabasePreflightTests(unittest.TestCase):
    def test_default_non_qa_auth_allows_implicit_project(self):
        with patch("backend.config.load_config", return_value={"database": "synthetic_test"}), patch.dict(os.environ, {}, clear=True), patch(
            "backend.core.qa_isolation.qa_isolated", return_value=False
        ):
            with contextlib.nullcontext():
                preflight_qa_database()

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
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env={
            "PATH": os.defpath,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            "FIREBASE_EXPECTED_PROJECT_ID": "remihub-qa",
            "REMIHUB_QA_ISOLATED": "1",
            "REMIHUB_AUTH_MODE": "required",
            "REMIHUB_ENABLE_BACKGROUND_TASKS": "0",
            "REMIHUB_QA_EXPECTED_DATABASE": "remihub_qa_synthetic",
        })
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_qa_project_requires_isolation_before_pool_import(self):
        with patch("backend.config.load_config", return_value={"database": "synthetic_test"}), patch.dict(os.environ, {"FIREBASE_EXPECTED_PROJECT_ID": "remihub-qa"}, clear=True), patch(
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

        with patch("backend.config.load_config", return_value={"database": "synthetic_test"}), patch.dict(os.environ, {"FIREBASE_EXPECTED_PROJECT_ID": "production-example"}, clear=True), patch(
            "backend.core.qa_isolation.qa_isolated", return_value=False
        ), patch("backend.core.firebase_auth._get_firebase_app", return_value=SimpleNamespace(project_id="remihub-qa")):
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                preflight_qa_database()

    def test_authenticated_non_qa_startup_allows_implicit_project(self):
        with patch.dict(os.environ, {"REMIHUB_AUTH_MODE": "required"}, clear=True), patch(
            "backend.core.qa_isolation.qa_isolated", return_value=False
        ), patch("backend.config.resolve_database_config_path"), patch("backend.config.load_config", return_value={"database": "production"}):
            with contextlib.nullcontext():
                preflight_qa_database()

    def test_preflight_uses_supported_json_configuration(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "database.json"
            path.write_text(json.dumps({"database": "remihub_qa_synthetic", "host": "127.0.0.1"}))
            with patch.dict(os.environ, {"REMIHUB_DATABASE_CONFIG": str(path)}, clear=True), patch(
                "backend.core.qa_isolation.qa_isolated", return_value=False
            ):
                with self.assertRaisesRegex(RuntimeError, "requires explicit isolation"):
                    preflight_qa_database()

    def test_environment_file_is_loaded_before_database_import(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            config = root / "database.ini"
            config.write_text("[Database]\nuser=test\npassword=test\nhost=127.0.0.1\nport=5432\ndatabase=synthetic_test\n")
            env_file = root / "app.env"
            env_file.write_text(f"FIREBASE_EXPECTED_PROJECT_ID=remihub-qa\nREMIHUB_DATABASE_CONFIG={config}\n")
            script = """
import runpy, sys
class Guard:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "backend.database.database":
            raise AssertionError("database imported before environment preflight")
sys.meta_path.insert(0, Guard())
try:
    runpy.run_module("backend.main")
except RuntimeError as exc:
    assert "requires explicit isolation" in str(exc)
else:
    raise AssertionError("QA environment file was not checked")
"""
            env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": os.environ.get("PYTHONPATH", os.getcwd()), "REMIHUB_ENV_FILE": str(env_file)}
            result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_explicit_environment_file_fails_before_preflight(self):
        import shutil

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "backend").mkdir()
            (root / "backend" / "__init__.py").write_text("")
            shutil.copyfile(Path(__file__).resolve().parents[1] / "backend" / "main.py", root / "backend" / "main.py")
            script = """
import runpy
try:
    runpy.run_module("backend.main")
except RuntimeError as exc:
    assert str(exc) == "Configured environment file is unavailable"
else:
    raise AssertionError("missing explicit environment file was accepted")
"""
            env = {
                "PATH": os.defpath,
                "PYTHONPATH": str(root),
                "REMIHUB_ENV_FILE": str(root / "missing.env"),
            }
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_dev_null_sentinel_disables_default_environment_file(self):
        import shutil

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "backend").mkdir()
            (root / "backend" / "__init__.py").write_text("")
            shutil.copyfile(Path(__file__).resolve().parents[1] / "backend" / "main.py", root / "backend" / "main.py")
            (root / "config").mkdir()
            (root / "config" / "remihub.env").write_text("FIREBASE_EXPECTED_PROJECT_ID=must-not-load\n")
            script = """
import os, runpy, sys, types
core = types.ModuleType("backend.core")
core.__path__ = []
isolation = types.ModuleType("backend.core.qa_isolation")
def stop():
    assert os.environ.get("FIREBASE_EXPECTED_PROJECT_ID") is None
    raise StopIteration()
isolation.preflight_qa_database = stop
sys.modules["backend.core"] = core
sys.modules["backend.core.qa_isolation"] = isolation
try:
    runpy.run_module("backend.main")
except StopIteration:
    pass
else:
    raise AssertionError("QA database preflight was not reached")
"""
            env = {
                "PATH": os.defpath,
                "PYTHONPATH": str(root),
                "REMIHUB_ENV_FILE": os.devnull,
            }
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_default_environment_file_is_loaded_before_preflight(self):
        import shutil

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "backend").mkdir()
            (root / "backend" / "__init__.py").write_text("")
            shutil.copyfile(Path(__file__).resolve().parents[1] / "backend" / "main.py", root / "backend" / "main.py")
            (root / "config").mkdir()
            (root / "config" / "remihub.env").write_text("FIREBASE_EXPECTED_PROJECT_ID=remihub-qa\n")
            script = """
import os, runpy, sys, types
core = types.ModuleType("backend.core")
core.__path__ = []
isolation = types.ModuleType("backend.core.qa_isolation")
def stop():
    assert os.environ.get("FIREBASE_EXPECTED_PROJECT_ID") == "remihub-qa"
    raise StopIteration()
isolation.preflight_qa_database = stop
sys.modules["backend.core"] = core
sys.modules["backend.core.qa_isolation"] = isolation
try:
    runpy.run_module("backend.main")
except StopIteration:
    pass
else:
    raise AssertionError("preflight was not called")
"""
            env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(root)}
            result = subprocess.run([sys.executable, "-c", script], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


import contextlib
