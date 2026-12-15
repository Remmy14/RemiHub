import unittest
from unittest.mock import patch

from backend.core import qa_isolation


class QaFirebaseBoundaryTests(unittest.TestCase):
    def test_permanent_qa_requires_revocation(self):
        for value in ("false", "0", "off", "invalid"):
            with self.subTest(value=value), patch.dict("os.environ", {"FIREBASE_CHECK_REVOKED": value}, clear=True):
                with self.assertRaises(RuntimeError):
                    qa_isolation._validate_qa_firebase_revocation()

    def test_revocation_default_and_disposable_emulator(self):
        with patch.dict("os.environ", {}, clear=True):
            qa_isolation._validate_qa_firebase_revocation()
        with patch.dict("os.environ", {"FIREBASE_AUTH_EMULATOR_HOST": "localhost:9099", "FIREBASE_EXPECTED_PROJECT_ID": "demo-qa", "FIREBASE_CHECK_REVOKED": "false"}, clear=True):
            qa_isolation._validate_qa_firebase_revocation()

    def test_settings_route_is_available_to_qa(self):
        self.assertIn("/portal/settings", qa_isolation._LOCAL_ROUTES["GET"])
