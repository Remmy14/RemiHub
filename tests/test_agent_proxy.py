import hashlib
import hmac

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.routers import agent_proxy


def _app(principal=None):
    app = FastAPI()
    app.include_router(agent_proxy.router)
    if principal is not None:
        app.dependency_overrides[require_current_principal] = lambda: principal
    return app


def test_agent_proxy_rejects_anonymous_request(monkeypatch):
    monkeypatch.delenv("REMIHUB_AGENT_API_URL", raising=False)
    with TestClient(_app()) as client:
        response = client.get("/agent/cards")
    assert response.status_code == 401


def test_agent_proxy_signs_admin_context_and_preserves_contract(tmp_path, monkeypatch):
    key = b"unit-test-only-agent-proxy-key"
    key_path = tmp_path / "agent-proxy.key"
    key_path.write_bytes(key)
    monkeypatch.setenv("REMIHUB_AGENT_PROXY_KEY_FILE", str(key_path))
    monkeypatch.setenv("REMIHUB_AGENT_API_URL", "http://127.0.0.1:8003")
    principal = AuthenticatedPrincipal(
        id="user-123", firebase_uid="firebase-456", email="admin@example.invalid",
        display_name="Admin", role="admin",
    )
    captured = {}

    class StubAsyncClient:
        def __init__(self, **kwargs):
            captured["timeout"] = kwargs["timeout"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def request(self, method, url, *, content, headers):
            captured.update(method=method, url=url, content=content, headers=headers)
            return httpx.Response(200, json={"success": True, "data": []})

    monkeypatch.setattr(agent_proxy.httpx, "AsyncClient", StubAsyncClient)
    with TestClient(_app(principal)) as client:
        response = client.get("/agent/cards?limit=7")

    assert response.status_code == 200
    assert response.json() == {"success": True, "data": []}
    assert captured["url"] == "http://127.0.0.1:8003/agent/cards?limit=7"
    headers = captured["headers"]
    signed = (
        headers["X-RemiHub-Agent-Timestamp"], captured["method"],
        "/agent/cards", "limit=7", hashlib.sha256(b"").hexdigest(),
        "user-123", "firebase-456", "admin@example.invalid", "admin",
    )
    expected = hmac.new(key, "\n".join(signed).encode(), hashlib.sha256).hexdigest()
    assert hmac.compare_digest(headers["X-RemiHub-Agent-Signature"], expected)
    assert "authorization" not in {name.lower() for name in headers}
