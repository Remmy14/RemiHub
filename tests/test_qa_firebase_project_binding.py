import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.core.qa_isolation import _validate_qa_firebase_project


class QAFirebaseProjectBindingTests(unittest.TestCase):
    def test_rejects_mismatched_permanent_verifier(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "backend.core.firebase_auth._get_firebase_app",
            return_value=SimpleNamespace(project_id="production-example"),
        ):
            with self.assertRaises(RuntimeError):
                _validate_qa_firebase_project("qa-example")

    def test_accepts_matching_permanent_verifier(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "backend.core.firebase_auth._get_firebase_app",
            return_value=SimpleNamespace(project_id="qa-example"),
        ):
            _validate_qa_firebase_project("qa-example")

    def test_emulator_initializes_demo_project_without_certificate(self):
        app = SimpleNamespace(project_id="demo-remihub")
        with patch.dict(os.environ, {"FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099"}, clear=True), patch(
            "firebase_admin.get_app", side_effect=ValueError
        ), patch("firebase_admin.initialize_app", return_value=app) as initialize:
            _validate_qa_firebase_project("demo-remihub")
            initialize.assert_called_once_with(options={"projectId": "demo-remihub"})

    def test_emulator_rejects_existing_wrong_project(self):
        with patch.dict(os.environ, {"FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099"}, clear=True), patch(
            "firebase_admin.get_app", return_value=SimpleNamespace(project_id="other")
        ):
            with self.assertRaises(RuntimeError):
                _validate_qa_firebase_project("demo-remihub")
