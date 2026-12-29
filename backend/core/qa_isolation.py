"""Fail closed for the restricted QA portal runtime."""
import ipaddress
import os
import re
from urllib.parse import urlsplit
from pathlib import Path

from starlette.responses import JSONResponse


def qa_isolated() -> bool:
    return os.environ.get("REMIHUB_QA_ISOLATED", "").lower() in {"1", "true", "yes"}


def validate_emulator_environment(project: str) -> None:
    host = os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "")
    if not host:
        return
    if (os.environ.get("REMIHUB_ALLOW_AUTH_EMULATOR") != "1"
            or project != "demo-remihub-qa-poc" or not qa_isolated()):
        raise RuntimeError("Firebase Auth Emulator is restricted to disposable QA qualification")
    try:
        parsed = urlsplit("//" + host)
        address = ipaddress.ip_address(parsed.hostname or "")
        valid = (address.is_loopback and parsed.port is not None and 0 < parsed.port < 65536
                 and not parsed.username and not parsed.password and not parsed.path
                 and not parsed.query and not parsed.fragment)
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeError("Firebase Auth Emulator must use a loopback IP and port")


QA_MEDIA_ROOT = Path("/opt/remihub-agent/deployment/qa/media")
QA_MEDIA_DIRECTORIES = {
    "REMIHUB_ADVENTURES_MEDIA_ROOT": "adventures",
    "REMIHUB_DRINK_TRACKER_MEDIA_ROOT": "drink-tracker",
    "REMIHUB_FITNESS_CHALLENGES_MEDIA_ROOT": "fitness-challenges",
}


def validate_qa_media(project: str) -> None:
    if project == "remihub-qa":
        root = QA_MEDIA_ROOT
    else:
        raw = os.environ.get("REMIHUB_QA_MEDIA_ROOT")
        if not raw:
            raise RuntimeError("Disposable QA media requires its own synthetic root")
        root = Path(raw)
        if (not root.is_absolute() or root.resolve() != root or root.name != "remihub_qa_synthetic_media"
                or any(root == p or p in root.parents for p in (Path("/tmp"), Path("/var/tmp"), Path("/run")))):
            raise RuntimeError("Invalid disposable QA media root")
    for key, directory in QA_MEDIA_DIRECTORIES.items():
        expected = root / directory
        if os.environ.get(key) != str(expected) or expected.resolve() != expected:
            raise RuntimeError("QA media must use dedicated synthetic directories")


def validate_qa_runtime(database: dict) -> None:
    project = os.environ.get("FIREBASE_EXPECTED_PROJECT_ID", "")
    validate_emulator_environment(project)
    if not qa_isolated():
        if project in {"remihub-qa", "demo-remihub-qa-poc"}:
            raise RuntimeError("QA Firebase projects require the isolated QA runtime")
        return
    _validate_qa_firebase_revocation()
    if project not in {"remihub-qa", "demo-remihub-qa-poc"}:
        raise RuntimeError("Isolated QA requires its dedicated Firebase project")
    if project == "demo-remihub-qa-poc" and not os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"):
        raise RuntimeError("Disposable QA requires the Auth Emulator")
    if os.environ.get("REMIHUB_AUTH_MODE", "required") != "required":
        raise RuntimeError("Isolated QA requires authentication")
    if os.environ.get("REMIHUB_ENABLE_BACKGROUND_TASKS", "").lower() not in {"0", "false", "no", "off"}:
        raise RuntimeError("Isolated QA requires background tasks disabled")
    expected = os.environ.get("REMIHUB_QA_EXPECTED_DATABASE", "")
    if (not re.fullmatch(r"remihub_qa_(?:synthetic|poc)(?:_[a-z0-9_]+)?", expected)
            or database.get("database") != expected
            or database.get("host") not in {"127.0.0.1", "::1"}):
        raise RuntimeError("Isolated QA requires its named loopback synthetic database")
    validate_qa_media(project)
    _validate_firebase_project(os.environ["FIREBASE_EXPECTED_PROJECT_ID"])


# These routes use the synthetic database only. External Garmin operations,
# deployment controls and integration routers remain denied by default.
_LOCAL_ROUTES = {
    "GET": ('/fitness/(?:weight-measurements(?:/latest)?|weight-reminder|workout-templates|plan-templates|plan-instances(?:/current)?|scheduled-workouts|training-calendar|today|history)', '/fitness/workout-templates/[A-Za-z0-9_-]+(?:/completed-workouts)?', '/fitness/plan-(?:templates|instances)/[A-Za-z0-9_-]+', '/fitness/(?:recurring-series|scheduled-workouts)/[A-Za-z0-9_-]+(?:/historical-efforts)?', '/weightlifting/(?:settings|exercises|grid)', '/weightlifting/exercises/[A-Za-z0-9_-]+/history', '/portal/preferences/quick-access', '/portal/settings'),
    "POST": (
        r"/fitness/(?:workout-templates|plan-templates|recurring-series(?:/preview)?|scheduled-workouts)",
        r"/fitness/workout-templates/[A-Za-z0-9_-]+/(?:archive|restore)",
        r"/fitness/plan-templates/[A-Za-z0-9_-]+/(?:archive|restore|instances)",
        r"/fitness/plan-instances/[A-Za-z0-9_-]+/(?:complete|remove-unstarted|remove-remaining|repeat-week)",
        r"/fitness/recurring-series/[A-Za-z0-9_-]+/remove-remaining",
        r"/fitness/scheduled-workouts/[A-Za-z0-9_-]+/(?:undo-reschedule|replace-template|complete|skip|reschedule)",
        r"/weightlifting/exercises(?:/[A-Za-z0-9_-]+/(?:archive|restore))?",
    ),
    "PUT": (
        r"/fitness/(?:weight-measurements|weight-reminder)",
        r"/fitness/workout-templates/[A-Za-z0-9_-]+/lifting-exercises",
        r"/fitness/plan-templates/[A-Za-z0-9_-]+/items",
        r"/weightlifting/(?:settings|exercises/order|entries)",
        r"/portal/preferences/quick-access",
    ),
    "PATCH": (
        r"/fitness/(?:workout-templates|plan-templates)/[A-Za-z0-9_-]+",
        r"/weightlifting/(?:exercises|entries)/[A-Za-z0-9_-]+",
    ),
    "DELETE": (
        r"/fitness/scheduled-workouts/[A-Za-z0-9_-]+",
        r"/weightlifting/entries",
    ),
}


# These routers use the synthetic database. Humidor photos stay in that database;
# the other media routers use dedicated QA directories. Other routers remain denied.
_LOCAL_MODULES = ("adventures", "drink-tracker", "christmas", "fitness-challenges", "humidor")
_FINANCE_ROUTES = {
    "GET": (r"/finance/(?:summary|history|accounts|preflight|monitoring|manual-accounts)",
            r"/finance/manual-accounts/[A-Za-z0-9_-]+"),
    "POST": (r"/finance/manual-accounts",),
    "PATCH": (r"/finance/(?:manual-accounts|accounts)/[A-Za-z0-9_-]+",),
}


_AGENT_READ_UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def qa_agent_read_route(method: str, path: str) -> bool:
    """The exact Agent API intersection approved for isolated QA review."""
    return method == "GET" and bool(re.fullmatch(
        rf"/agent/(?:cards|releases)(?:/{_AGENT_READ_UUID})?", path,
    ))


def qa_route_allowed(method: str, path: str) -> bool:
    if "\\" in path or "//" in path or any(part in {".", ".."} for part in path.split("/")):
        return False
    if path == "/agent":
        return method == "GET"  # Portal document, not an Agent API route.
    if path.startswith("/agent/"):
        return qa_agent_read_route(method, path)
    if method in {"GET", "HEAD"}:
        if path in {"/", "/auth/me", "/openapi.json", "/favicon.png", "/favicon.ico", "/remihub-favicon.svg"}:
            return True
        # These paths serve static portal files; the local preference endpoint
        # is separately listed above.
        if (re.fullmatch(r"/portal(?:/fitness(?:/(?:schedule|calendar|templates|plans|weightlifting))?)?", path)
                or any(path == p or path.startswith(p + "/") for p in ("/assets", "/module-icons", "/static"))):
            return True
        if any(re.fullmatch(r"/portal/" + module + r"(?:/[A-Za-z0-9_-]+)*", path)
               for module in (*_LOCAL_MODULES, "finance")):
            return True
    route_method = "GET" if method == "HEAD" else method
    # Existing administrator-only enrollment routes operate on the synthetic QA database.
    if route_method in {"GET", "PUT"} and path == "/auth/landing-page-settings":
        return True
    if route_method in {"GET", "PUT"} and path == "/auth/codex-quota-alert-settings":
        return True
    if route_method in {"GET", "HEAD"} and (path == "/portal/users" or path.startswith("/portal/users/")):
        return True
    if route_method in {"GET", "POST"} and path == "/auth/users":
        return True
    if route_method == "PATCH" and re.fullmatch(
            r"/auth/users/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", path):
        return True
    if route_method in {"GET", "POST", "PUT", "PATCH", "DELETE"} and any(
            re.fullmatch(r"/" + module + r"(?:/[A-Za-z0-9_-]+)*", path)
            for module in _LOCAL_MODULES):
        return True
    if any(re.fullmatch(pattern, path) for pattern in _FINANCE_ROUTES.get(route_method, ())):
        return True
    return any(re.fullmatch(pattern, path) for pattern in _LOCAL_ROUTES.get(route_method, ()))


class QARouteBoundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if qa_isolated() and scope["type"] == "http" and not qa_route_allowed(scope["method"], scope["path"]):
            await JSONResponse({"detail": "This operation is unavailable in isolated QA"}, status_code=403)(
                scope, receive, send)
            return
        if qa_isolated() and scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await self.app(scope, receive, send)


def _validate_firebase_project(expected: str) -> None:
    """Fail closed if the initialized QA verifier belongs to another project."""
    import firebase_admin

    if os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"):
        try:
            app = firebase_admin.get_app()
        except ValueError:
            app = firebase_admin.initialize_app(options={"projectId": expected})
    else:
        from backend.core.firebase_auth import _get_firebase_app

        app = _get_firebase_app()
    if app.project_id != expected:
        raise RuntimeError("Firebase verifier project does not match the expected project")


def preflight_qa_database() -> None:
    """Check the configured database and Firebase project before pool imports."""
    from pathlib import Path
    from backend.config import load_config, resolve_database_config_path

    isolated = qa_isolated()
    expected = os.environ.get("FIREBASE_EXPECTED_PROJECT_ID", "").strip()
    explicit_path = os.environ.get("REMIHUB_DATABASE_CONFIG")
    if isolated and not explicit_path:
        raise RuntimeError("Isolated QA requires an explicit database configuration")
    config = load_config(resolve_database_config_path(Path(__file__).resolve().parents[2] / "config" / "config.ini"))
    database = config.get("Database", config)
    database_name = database.get("database", "")
    qa_project = expected == "remihub-qa" or expected.startswith("demo-")
    qa_database = bool(re.search(r"(^|[_-])qa([_-]|$)", database_name, re.IGNORECASE))
    if not isolated and (qa_project or qa_database):
        raise RuntimeError("QA startup requires explicit isolation")
    if isolated and not expected:
        raise RuntimeError("Isolated QA requires FIREBASE_EXPECTED_PROJECT_ID")
    if isolated:
        validate_qa_runtime(database)
    else:
        auth_mode = os.environ.get("REMIHUB_AUTH_MODE", "required").strip().lower()
        if expected:
            if os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"):
                raise RuntimeError("Production cannot use the Firebase Auth Emulator")
            _validate_firebase_project(expected)


def _validate_qa_firebase_revocation():
    emulator = bool(os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"))
    demo = os.environ.get("FIREBASE_EXPECTED_PROJECT_ID", "").startswith("demo-")
    if emulator and demo:
        return
    if os.environ.get("FIREBASE_CHECK_REVOKED", "true").strip().lower() not in {"1", "true", "yes", "on"}:
        raise RuntimeError("Permanent QA requires Firebase token revocation checks")
