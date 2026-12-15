import base64
import json
import time

import pytest

from backend.core.qa_isolation import (
    QA_MEDIA_DIRECTORIES, QA_MEDIA_ROOT, qa_route_allowed, validate_emulator_environment, validate_qa_runtime,
)


def configure(monkeypatch, project="remihub-qa"):
    monkeypatch.setenv("REMIHUB_QA_ISOLATED", "true")
    monkeypatch.setenv("REMIHUB_AUTH_MODE", "required")
    monkeypatch.setenv("REMIHUB_ENABLE_BACKGROUND_TASKS", "false")
    monkeypatch.setenv("REMIHUB_QA_EXPECTED_DATABASE", "remihub_qa_synthetic")
    monkeypatch.setenv("FIREBASE_EXPECTED_PROJECT_ID", project)
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("REMIHUB_ALLOW_AUTH_EMULATOR", raising=False)
    monkeypatch.delenv("REMIHUB_QA_MEDIA_ROOT", raising=False)
    for key, directory in QA_MEDIA_DIRECTORIES.items():
        if project == "remihub-qa":
            monkeypatch.setenv(key, str(QA_MEDIA_ROOT / directory))
        else:
            monkeypatch.delenv(key, raising=False)
    return {"host": "127.0.0.1", "database": "remihub_qa_synthetic"}


def test_qa_runtime_rejects_production_and_unsafe_resources(monkeypatch):
    db = configure(monkeypatch)
    validate_qa_runtime(db)
    for bad in ({"host": "192.168.1.106", "database": db["database"]},
                {"host": "127.0.0.1", "database": "remihub"}):
        with pytest.raises(RuntimeError):
            validate_qa_runtime(bad)
    monkeypatch.setenv("FIREBASE_EXPECTED_PROJECT_ID", "remihub-33a90")
    with pytest.raises(RuntimeError):
        validate_qa_runtime(db)
    monkeypatch.setenv("FIREBASE_EXPECTED_PROJECT_ID", "remihub-qa")
    monkeypatch.setenv("REMIHUB_ENABLE_BACKGROUND_TASKS", "true")
    with pytest.raises(RuntimeError):
        validate_qa_runtime(db)
    monkeypatch.setenv("REMIHUB_QA_ISOLATED", "false")
    with pytest.raises(RuntimeError):
        validate_qa_runtime(db)


@pytest.mark.parametrize("host", ["example.com:9099", "192.168.1.1:9099", "127.0.0.1",
                                   "127.0.0.1:9099/path", "user@127.0.0.1:9099"])
def test_emulator_requires_explicit_loopback_demo(monkeypatch, host):
    configure(monkeypatch, "demo-remihub-qa-poc")
    monkeypatch.setenv("REMIHUB_ALLOW_AUTH_EMULATOR", "1")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", host)
    with pytest.raises(RuntimeError):
        validate_emulator_environment("demo-remihub-qa-poc")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    validate_emulator_environment("demo-remihub-qa-poc")
    with pytest.raises(RuntimeError):
        validate_emulator_environment("remihub-qa")


@pytest.mark.parametrize(("method", "path", "allowed"), [
    ("GET", "/auth/users", True), ("POST", "/auth/users", True),
    ("PATCH", "/auth/users/12345678-1234-1234-1234-123456789abc", True),
    ("PATCH", "/auth/users/not-a-uuid", False), ("DELETE", "/auth/users", False),
    ("GET", "/auth/me", True), ("GET", "/portal/finance", True),
    ("GET", "/portal/fitness/templates", True), ("GET", "/portal/preferences/quick-access", True), ("GET", "/fitness/training-calendar", True),
    ("GET", "/weightlifting/exercises", True), ("POST", "/weightlifting/exercises", True),
    ("POST", "/fitness/scheduled-workouts/abc/garmin/complete", False),
    ("PUT", "/portal/preferences/quick-access", True),
    ("POST", "/agent/cards/approve", False),
    ("POST", "/fitness/unknown", False), ("POST", "/fitness/workout-templates", True),
    ("GET", "/fitness/workout-templates/abc", True), ("POST", "/fitness/workout-templates/abc/archive", True),
    ("POST", "/finance/accounts", False), ("GET", "/plex/status", False),
    ("POST", "/rh-storage/scan", False), ("POST", "/notifications", False),
    ("POST", "/agent/cards/approve", False), ("GET", "/health/services", False),
    ("POST", "/fitness/workout-templates/abc/garmin", False),
    ("GET", "/portal/adventures/trips", True), ("POST", "/adventures/trips", True),
    ("GET", "/adventures/trips/abc/photos/def/original", True),
    ("GET", "/adventures/trips/abc/meal-plan", True),
    ("PUT", "/adventures/trips/abc/meal-plan/2026-12-15/dinner", True),
    ("POST", "/drink-tracker/drinks", True), ("GET", "/portal/drink-tracker", True),
    ("POST", "/christmas/years", True), ("GET", "/portal/christmas", True),
    ("GET", "/portal/fitness-challenges", True), ("POST", "/fitness-challenges", True),
    ("GET", "/finance/summary", True), ("POST", "/finance/manual-accounts", True),
    ("PATCH", "/finance/accounts/abc", True), ("GET", "/finance/monitoring", True),
    ("POST", "/finance/verification/run", False), ("GET", "/finance/verification/runs/abc", False),
    ("POST", "/adventures/../agent", False), ("POST", "/plex/downloads", False),
    ("GET", "/portal/../finance", False),
])
def test_qa_routes(method, path, allowed):
    assert qa_route_allowed(method, path) is allowed


def test_firebase_emulator_verifies_project_audience(monkeypatch):
    import firebase_admin
    import backend.core.firebase_auth as auth
    db = configure(monkeypatch, "demo-remihub-qa-poc")
    monkeypatch.setenv("REMIHUB_ALLOW_AUTH_EMULATOR", "1")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setenv("FIREBASE_CHECK_REVOKED", "false")
    app = firebase_admin.initialize_app(options={"projectId": "demo-remihub-qa-poc"})
    monkeypatch.setattr(auth, "_firebase_app", None)
    def token(project):
        def encode(value):
            return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
        now = int(time.time())
        return encode({"alg": "none", "typ": "JWT"}) + "." + encode({
            "aud": project, "iss": "https://securetoken.google.com/" + project,
            "sub": "synthetic-user", "iat": now, "exp": now + 3600, "auth_time": now,
            "firebase": {"sign_in_provider": "password"}}) + "."
    try:
        assert auth.verify_firebase_id_token(token("demo-remihub-qa-poc"))["uid"] == "synthetic-user"
        with pytest.raises(firebase_admin.auth.InvalidIdTokenError):
            auth.verify_firebase_id_token(token("remihub-33a90"))
    finally:
        firebase_admin.delete_app(app)
        monkeypatch.setattr(auth, "_firebase_app", None)

def test_qa_media_cannot_point_to_production_or_symlinks(monkeypatch):
    db = configure(monkeypatch)
    monkeypatch.setenv("REMIHUB_ADVENTURES_MEDIA_ROOT", "/var/lib/remihub/adventures")
    with pytest.raises(RuntimeError):
        validate_qa_runtime(db)
    db = configure(monkeypatch, "demo-remihub-qa-poc")
    monkeypatch.setenv("REMIHUB_ALLOW_AUTH_EMULATOR", "1")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setenv("REMIHUB_ADVENTURES_MEDIA_ROOT", "/var/lib/remihub/adventures")
    with pytest.raises(RuntimeError):
        validate_qa_runtime(db)


def test_disposable_qa_requires_all_synthetic_media_paths(monkeypatch):
    from tempfile import TemporaryDirectory
    from pathlib import Path
    db = configure(monkeypatch, "demo-remihub-qa-poc")
    monkeypatch.setenv("REMIHUB_ALLOW_AUTH_EMULATOR", "1")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    with pytest.raises(RuntimeError, match="synthetic root"):
        validate_qa_runtime(db)
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
        root = Path(directory) / "remihub_qa_synthetic_media"
        monkeypatch.setenv("REMIHUB_QA_MEDIA_ROOT", str(root))
        for key, name in QA_MEDIA_DIRECTORIES.items():
            monkeypatch.setenv(key, str(root / name))
        validate_qa_runtime(db)
        monkeypatch.delenv("REMIHUB_DRINK_TRACKER_MEDIA_ROOT")
        with pytest.raises(RuntimeError, match="dedicated synthetic"):
            validate_qa_runtime(db)
        monkeypatch.setenv("REMIHUB_DRINK_TRACKER_MEDIA_ROOT", str(root / "drink-tracker"))
        root.mkdir()
        (root / "adventures").symlink_to(Path(directory))
        with pytest.raises(RuntimeError, match="dedicated synthetic"):
            validate_qa_runtime(db)
