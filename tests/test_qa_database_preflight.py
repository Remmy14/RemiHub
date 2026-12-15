import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.qa_isolation import preflight_qa_database


class QADatabasePreflightTests(unittest.TestCase):
    def test_production_mode_does_not_read_qa_configuration(self):
        with patch("backend.core.qa_isolation.qa_isolated", return_value=False):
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
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
