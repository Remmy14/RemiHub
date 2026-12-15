from types import SimpleNamespace

import pytest

from backend.core.firebase_auth import (
    FirebaseConfigurationError,
    _expected_project_id,
    _validate_project_id,
)


def test_expected_project_id_is_required(monkeypatch):
    monkeypatch.delenv("FIREBASE_EXPECTED_PROJECT_ID", raising=False)
    with pytest.raises(FirebaseConfigurationError, match="FIREBASE_EXPECTED_PROJECT_ID"):
        _expected_project_id()


@pytest.mark.parametrize(
    ("configured", "token_project", "accepted"),
    [
        ("remihub-qa", "remihub-qa", True),
        ("remihub-qa", "remihub-33a90", False),
        ("remihub-33a90", "remihub-qa", False),
    ],
)
def test_firebase_admin_project_boundary(monkeypatch, configured, token_project, accepted):
    monkeypatch.setenv("FIREBASE_EXPECTED_PROJECT_ID", configured)
    app = SimpleNamespace(project_id=token_project)
    if accepted:
        _validate_project_id(app.project_id, _expected_project_id())
    else:
        with pytest.raises(FirebaseConfigurationError):
            _validate_project_id(app.project_id, _expected_project_id())
