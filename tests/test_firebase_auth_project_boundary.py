from types import SimpleNamespace
from backend.core.firebase_auth import FirebaseConfigurationError, _expected_project_id, _validate_project_id
import os
import unittest
from unittest.mock import patch

class QaBoundaryTests(unittest.TestCase):

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=False))

    def setenv(self, key, value):
        os.environ[key] = value

    def delenv(self, key, raising=True):
        if raising and key not in os.environ:
            raise KeyError(key)
        os.environ.pop(key, None)

    def setattr(self, obj, name, value):
        self.enterContext(patch.object(obj, name, value))

    def test_expected_project_id_is_required(self):
        self.delenv('FIREBASE_EXPECTED_PROJECT_ID', raising=False)
        with self.assertRaisesRegex(FirebaseConfigurationError, 'FIREBASE_EXPECTED_PROJECT_ID'):
            _expected_project_id()

    def _case_test_firebase_admin_project_boundary(self, configured, token_project, accepted):
        self.setenv('FIREBASE_EXPECTED_PROJECT_ID', configured)
        app = SimpleNamespace(project_id=token_project)
        if accepted:
            _validate_project_id(app.project_id, _expected_project_id())
        else:
            with self.assertRaises(FirebaseConfigurationError):
                _validate_project_id(app.project_id, _expected_project_id())

def _parameter_case(method, values):

    def test(self):
        return method(self, *values)
    return test
for _index, _values in enumerate([('remihub-qa', 'remihub-qa', True), ('remihub-qa', 'remihub-33a90', False), ('remihub-33a90', 'remihub-qa', False)]):
    setattr(QaBoundaryTests, 'test_firebase_admin_project_boundary_%03d' % _index, _parameter_case(QaBoundaryTests._case_test_firebase_admin_project_boundary, _values))
