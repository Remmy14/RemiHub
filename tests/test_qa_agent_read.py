import asyncio
import hashlib
import hmac
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from starlette.requests import Request

from backend.core.auth import AuthenticatedPrincipal
from backend.core.qa_isolation import qa_agent_read_route, qa_route_allowed
from backend.routers import agent_proxy


UUID = "12345678-1234-1234-1234-123456789abc"
READ_PATHS = ("/agent/cards", f"/agent/cards/{UUID}",
              "/agent/releases", f"/agent/releases/{UUID}")
DENIED_PATHS = ("/agent/attachments", f"/agent/attachments/{UUID}",
                "/agent/backlog", "/agent/statistics", "/agent/usage/quota",
                f"/agent/cards/{UUID}/messages", f"/agent/cards/{UUID}/retry",
                "/agent/cards/not-a-uuid", "/agent/cards/", "/agent/cards/../releases",
                f"/agent/cards/{UUID}extra", f"/agent/releases/{UUID}/retry",
                "/agent/releases/not-a-uuid")


def principal(role="member", granted=True):
    return AuthenticatedPrincipal(id="reviewer", firebase_uid="firebase-reviewer",
                                  email="reviewer@example.invalid", display_name="Reviewer",
                                  role=role, modules=("agent_read",) if granted else ())


def request(method, path):
    async def empty_body():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request({"type": "http", "method": method, "path": path,
                    "query_string": b"", "headers": [], "scheme": "http",
                    "server": ("test", 80)}, empty_body)


class QAAgentReadTests(unittest.TestCase):
    def test_exact_qa_boundary(self):
        for path in READ_PATHS:
            self.assertTrue(qa_agent_read_route("GET", path))
            self.assertTrue(qa_route_allowed("GET", path))
            for method in ("HEAD", "POST", "PUT", "PATCH", "DELETE"):
                self.assertFalse(qa_agent_read_route(method, path))
                self.assertFalse(qa_route_allowed(method, path))
        self.assertTrue(qa_route_allowed("GET", "/agent"))
        self.assertFalse(qa_route_allowed("HEAD", "/agent"))
        for path in DENIED_PATHS:
            self.assertFalse(qa_agent_read_route("GET", path))
            self.assertFalse(qa_route_allowed("GET", path))

    def test_member_qa_read_and_production_denial(self):
        forwarded = []

        async def forward(req, path, user, role=None):
            forwarded.append((req.method, path, user.role, role))
            return {"success": True, "data": [{"id": UUID}]}

        with patch.object(agent_proxy, "_forward", forward), patch.dict(os.environ, {"REMIHUB_QA_ISOLATED": "true"}):
            for path in READ_PATHS:
                result = asyncio.run(agent_proxy.proxy_agent(path.removeprefix("/agent/"),
                                                             request("GET", path), principal()))
                self.assertEqual(result["data"][0]["id"], UUID)
            for path in DENIED_PATHS:
                with self.assertRaises(HTTPException) as denied:
                    asyncio.run(agent_proxy.proxy_agent(path.removeprefix("/agent/"),
                                                        request("GET", path), principal()))
                self.assertEqual(denied.exception.status_code, 403)
            for path in READ_PATHS:
                with self.assertRaises(HTTPException):
                    asyncio.run(agent_proxy.proxy_agent(path.removeprefix("/agent/"),
                                                        request("POST", path), principal()))
            with self.assertRaises(HTTPException):
                asyncio.run(agent_proxy.proxy_agent("cards", request("GET", "/agent/cards"),
                                                    principal(granted=False)))
        self.assertEqual(forwarded, [("GET", path.removeprefix("/agent/"), "member", "qa_agent_read")
                                     for path in READ_PATHS])
        with patch.object(agent_proxy, "_forward", forward), patch.dict(os.environ, {"REMIHUB_QA_ISOLATED": "false"}):
            for path in READ_PATHS:
                with self.assertRaises(HTTPException) as denied:
                    asyncio.run(agent_proxy.proxy_agent(path.removeprefix("/agent/"),
                                                        request("GET", path), principal()))
                self.assertEqual(denied.exception.status_code, 403)
            asyncio.run(agent_proxy.proxy_agent("cards", request("GET", "/agent/cards"),
                                               principal(role="admin", granted=False)))
            asyncio.run(agent_proxy.proxy_agent("cards", request("POST", "/agent/cards"),
                                               principal(role="admin", granted=False)))
        self.assertEqual(forwarded[-2:], [("GET", "cards", "admin", None),
                                          ("POST", "cards", "admin", None)])

    def test_qa_admin_populated_reads_are_signed_as_reviewer_and_other_requests_stop_at_portal(self):
        captured = []
        key = b"qa-admin-test-key"

        class StubClient:
            def __init__(self, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def request(self, method, url, *, content, headers):
                captured.append((method, url, content, headers))
                return httpx.Response(200, json={"success": True, "data": [{"id": UUID}]})

        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "qa.key"
            key_path.write_bytes(key)
            with patch.object(agent_proxy.httpx, "AsyncClient", StubClient), patch.dict(os.environ, {
                "REMIHUB_QA_ISOLATED": "true",
                "REMIHUB_QA_AGENT_API_URL": "http://127.0.0.1:8003",
                "REMIHUB_QA_AGENT_PROXY_KEY_FILE": str(key_path),
            }):
                admin = principal(role="admin", granted=False)
                for path in READ_PATHS:
                    response = asyncio.run(agent_proxy.proxy_agent(
                        path.removeprefix("/agent/"), request("GET", path), admin))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(json.loads(response.body)["data"], [{"id": UUID}])
                for path in (*READ_PATHS, *DENIED_PATHS):
                    methods = ("HEAD", "POST", "PUT", "PATCH", "DELETE") if path in READ_PATHS else ("GET",)
                    for method in methods:
                        with self.subTest(path=path, method=method), self.assertRaises(HTTPException) as denied:
                            asyncio.run(agent_proxy.proxy_agent(
                                path.removeprefix("/agent/"), request(method, path), admin))
                        self.assertEqual(denied.exception.status_code, 403)

        self.assertEqual(len(captured), len(READ_PATHS))
        for path, (method, url, body, headers) in zip(READ_PATHS, captured):
            self.assertEqual((method, url), ("GET", f"http://127.0.0.1:8003{path}"))
            self.assertEqual(headers["X-RemiHub-Agent-Role"], "qa_agent_read")
            fields = (headers["X-RemiHub-Agent-Timestamp"], method, path, "",
                      hashlib.sha256(body).hexdigest(), "reviewer", "firebase-reviewer",
                      "reviewer@example.invalid", "qa_agent_read")
            self.assertTrue(hmac.compare_digest(
                headers["X-RemiHub-Agent-Signature"],
                hmac.new(key, "\n".join(fields).encode(), hashlib.sha256).hexdigest()))

    def test_signed_qa_role(self):
        key = b"unit-test-only-qa-agent-key"
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "key"
            key_path.write_bytes(key)
            with patch.dict(os.environ, {"REMIHUB_AGENT_PROXY_KEY_FILE": str(key_path)}):
                headers = agent_proxy._signed_headers(request("GET", "/agent/cards"),
                                                      principal(), b"", "qa_agent_read")
        self.assertEqual(headers["X-RemiHub-Agent-Role"], "qa_agent_read")
        fields = (headers["X-RemiHub-Agent-Timestamp"], "GET", "/agent/cards", "",
                  hashlib.sha256(b"").hexdigest(), "reviewer", "firebase-reviewer",
                  "reviewer@example.invalid", "qa_agent_read")
        expected = hmac.new(key, "\n".join(fields).encode(), hashlib.sha256).hexdigest()
        self.assertTrue(hmac.compare_digest(headers["X-RemiHub-Agent-Signature"], expected))

    def test_proxy_selects_qa_url_and_key_only_in_isolated_qa(self):
        captured = []

        class StubClient:
            def __init__(self, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def request(self, method, url, *, content, headers):
                captured.append((method, url, content, headers))
                return httpx.Response(200, json={"success": True, "data": [{"id": UUID}]})

        with tempfile.TemporaryDirectory() as directory:
            qa_key = b"qa-test-only-key"
            prod_key = b"production-test-only-key"
            qa_path = Path(directory) / "qa.key"
            prod_path = Path(directory) / "production.key"
            qa_path.write_bytes(qa_key)
            prod_path.write_bytes(prod_key)
            settings = {
                "REMIHUB_QA_AGENT_API_URL": "http://127.0.0.1:8003/",
                "REMIHUB_QA_AGENT_PROXY_KEY_FILE": str(qa_path),
                "REMIHUB_AGENT_API_URL": "http://127.0.0.1:9003/",
                "REMIHUB_AGENT_PROXY_KEY_FILE": str(prod_path),
            }
            with patch.object(agent_proxy.httpx, "AsyncClient", StubClient), patch.dict(os.environ, settings):
                with patch.dict(os.environ, {"REMIHUB_QA_ISOLATED": "true"}):
                    response = asyncio.run(agent_proxy.proxy_agent("cards", request("GET", "/agent/cards"),
                                                                   principal()))
                    self.assertEqual(response.status_code, 200)
                with patch.dict(os.environ, {"REMIHUB_QA_ISOLATED": "false"}):
                    response = asyncio.run(agent_proxy.proxy_agent("cards", request("GET", "/agent/cards"),
                                                                   principal(role="admin")))
                    self.assertEqual(response.status_code, 200)
            self.assertEqual([row[1] for row in captured],
                             ["http://127.0.0.1:8003/agent/cards", "http://127.0.0.1:9003/agent/cards"])
            for (_, _, body, headers), key, role in zip(captured, (qa_key, prod_key),
                                                       ("qa_agent_read", "admin")):
                self.assertEqual(headers["X-RemiHub-Agent-Role"], role)
                fields = (headers["X-RemiHub-Agent-Timestamp"], "GET", "/agent/cards", "",
                          hashlib.sha256(body).hexdigest(), "reviewer", "firebase-reviewer",
                          "reviewer@example.invalid", role)
                expected = hmac.new(key, "\n".join(fields).encode(), hashlib.sha256).hexdigest()
                self.assertTrue(hmac.compare_digest(headers["X-RemiHub-Agent-Signature"], expected))

    def test_isolated_qa_does_not_fall_back_to_production_settings(self):
        with patch.dict(os.environ, {
            "REMIHUB_QA_ISOLATED": "true",
            "REMIHUB_QA_AGENT_API_URL": "",
            "REMIHUB_QA_AGENT_PROXY_KEY_FILE": "",
            "REMIHUB_AGENT_API_URL": "http://127.0.0.1:9003",
            "REMIHUB_AGENT_PROXY_KEY_FILE": "/unused/production.key",
        }):
            with self.assertRaises(HTTPException) as missing_url:
                asyncio.run(agent_proxy.proxy_agent("cards", request("GET", "/agent/cards"), principal()))
            self.assertEqual(missing_url.exception.status_code, 503)
            with patch.dict(os.environ, {"REMIHUB_QA_AGENT_API_URL": "http://127.0.0.1:8003"}):
                with self.assertRaises(HTTPException) as missing_key:
                    asyncio.run(agent_proxy.proxy_agent("cards", request("GET", "/agent/cards"), principal()))
                self.assertEqual(missing_key.exception.status_code, 503)
