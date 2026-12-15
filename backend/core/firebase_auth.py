from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_SERVICE_ACCOUNT_PATH = _PROJECT_ROOT / "config" / "firebase-service-account.json"
_firebase_app = None
_firebase_lock = threading.Lock()


class FirebaseConfigurationError(RuntimeError):
    """Raised when server-side Firebase authentication is not configured."""


def get_service_account_path() -> Path:
    configured = os.environ.get("FIREBASE_SERVICE_ACCOUNT_FILE")
    return Path(configured) if configured else _DEFAULT_SERVICE_ACCOUNT_PATH


def _expected_project_id() -> str:
    expected = os.environ.get("FIREBASE_EXPECTED_PROJECT_ID", "").strip()
    if not expected:
        raise FirebaseConfigurationError("FIREBASE_EXPECTED_PROJECT_ID must be configured")
    return expected


def _validate_project_id(project_id: str | None, expected_project_id: str) -> None:
    if project_id != expected_project_id:
        raise FirebaseConfigurationError(
            "Firebase credential project does not match FIREBASE_EXPECTED_PROJECT_ID"
        )


def _check_revoked_tokens() -> bool:
    value = os.environ.get("FIREBASE_CHECK_REVOKED", "true").strip().lower()
    return value not in {"0", "false", "no", "off"}


def _get_firebase_app():
    global _firebase_app

    expected_project = _expected_project_id()
    from backend.core.qa_isolation import validate_emulator_environment
    try:
        validate_emulator_environment(expected_project)
    except RuntimeError as exc:
        raise FirebaseConfigurationError(str(exc)) from exc
    if _firebase_app is not None:
        _validate_project_id(_firebase_app.project_id, expected_project)
        return _firebase_app

    with _firebase_lock:
        if _firebase_app is not None:
            _validate_project_id(_firebase_app.project_id, expected_project)
            return _firebase_app

        try:
            import firebase_admin
            from firebase_admin import credentials
        except ImportError as exc:
            raise FirebaseConfigurationError(
                "firebase-admin is not installed"
            ) from exc

        try:
            _firebase_app = firebase_admin.get_app()
            _validate_project_id(_firebase_app.project_id, expected_project)
            return _firebase_app
        except ValueError:
            pass

        service_account_path = get_service_account_path()
        if not service_account_path.is_file():
            raise FirebaseConfigurationError(
                f"Firebase service account file not found: {service_account_path}"
            )

        credential = credentials.Certificate(str(service_account_path))
        credential_project = getattr(credential, "project_id", None)
        if credential_project:
            _validate_project_id(credential_project, expected_project)
        _firebase_app = firebase_admin.initialize_app(credential)
        try:
            _validate_project_id(_firebase_app.project_id, expected_project)
        except FirebaseConfigurationError:
            firebase_admin.delete_app(_firebase_app)
            _firebase_app = None
            raise
        return _firebase_app


def verify_firebase_id_token(id_token: str) -> dict[str, Any]:
    if not id_token:
        raise ValueError("Firebase ID token cannot be blank")

    try:
        from firebase_admin import auth as firebase_auth
    except ImportError as exc:
        raise FirebaseConfigurationError(
            "firebase-admin is not installed"
        ) from exc

    return firebase_auth.verify_id_token(
        id_token,
        app=_get_firebase_app(),
        check_revoked=_check_revoked_tokens(),
    )
