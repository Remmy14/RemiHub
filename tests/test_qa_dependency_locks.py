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
            for name, expected in {'requirements-qa-runtime.lock': '30a91d2392b5d7564b2ec7761e216d5356d0b1fec58268f99688ad9146853c90', 'requirements-qa-test.lock': '7226de7537e8596fd068642ce727bbf80a64be0f347e0527cf81d4530683082b'}.items():
                self.assertEqual(hashlib.sha256((Path(directory) / name).read_bytes()).hexdigest(), expected)
