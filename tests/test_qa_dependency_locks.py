"""Verify the exported qualification locks retain their reviewed contents."""

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class QualificationLocksTest(unittest.TestCase):
    def test_exported_locks(self):
        script = Path(__file__).resolve().parent / "qualification" / "qa_dependency_locks.py"
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, str(script), directory], check=True)
            for name, expected in {'requirements-qa-runtime.lock': '30a91d2392b5d7564b2ec7761e216d5356d0b1fec58268f99688ad9146853c90', 'requirements-qa-test.lock': '0a5069769bc04460bb41d8a3f99fc8a4828f9d72eadde542be17e6fa6899eec9'}.items():
                self.assertEqual(hashlib.sha256((Path(directory) / name).read_bytes()).hexdigest(), expected)
