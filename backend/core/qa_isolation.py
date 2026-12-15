"""Fail closed for the restricted QA portal runtime."""
import ipaddress
import os
import re
from urllib.parse import urlsplit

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


def validate_qa_runtime(database: dict) -> None:
    project = os.environ.get("FIREBASE_EXPECTED_PROJECT_ID", "")
    validate_emulator_environment(project)
    if not qa_isolated():
        if project in {"remihub-qa", "demo-remihub-qa-poc"}:
            raise RuntimeError("QA Firebase projects require the isolated QA runtime")
        return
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


def qa_route_allowed(method: str, path: str) -> bool:
    if "\\" in path or "//" in path or any(part in {".", ".."} for part in path.split("/")):
        return False
    if method in {"GET", "HEAD"}:
        if path in {"/", "/auth/me", "/openapi.json", "/favicon.png", "/favicon.ico", "/remihub-favicon.svg",
                    "/fitness/training-calendar", "/fitness/scheduled-workouts", "/fitness/history",
                    "/fitness/plan-instances/current", "/weightlifting/exercises"}:
            return True
        if any(path == p or path.startswith(p + "/") for p in ("/portal", "/assets", "/module-icons", "/static")):
            return True
    # Workout template operations use the synthetic database only. Expand
    # this list through review when qualifying additional local features.
    if path == "/fitness/workout-templates":
        return method in {"GET", "POST"}
    if not re.fullmatch(r"/fitness/workout-templates/[A-Za-z0-9_-]+(?:/(?:completed-workouts|archive|restore|lifting-exercises))?", path):
        return False
    suffix = path.rsplit("/", 1)[-1]
    if suffix == "completed-workouts":
        return method == "GET"
    if suffix in {"archive", "restore"}:
        return method == "POST"
    if suffix == "lifting-exercises":
        return method == "PUT"
    return method in {"GET", "PATCH"}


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
