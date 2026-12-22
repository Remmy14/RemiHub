"""Compatibility route from the RemiHub portal to the independent Agent API."""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal, require_current_principal
from backend.core.qa_isolation import qa_agent_read_route, qa_isolated

router = APIRouter(tags=["Agent integration"])
_HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length"}


def _proxy_setting(suffix: str) -> str:
    prefix = "REMIHUB_QA_AGENT_" if qa_isolated() else "REMIHUB_AGENT_"
    return os.environ.get(f"{prefix}{suffix}", "").strip()


def _signed_headers(request: Request, principal: AuthenticatedPrincipal, body: bytes,
                    role: str | None = None) -> dict[str, str]:
    key_path = _proxy_setting("PROXY_KEY_FILE")
    if not key_path:
        raise HTTPException(status_code=503, detail="Agent service unavailable")
    try:
        key = Path(key_path).read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Agent service unavailable") from exc
    timestamp = str(int(time.time()))
    role = role or principal.role
    fields = (timestamp, request.method.upper(), request.url.path, request.url.query,
              hashlib.sha256(body).hexdigest(), principal.id, principal.firebase_uid,
              principal.email, role)
    signature = hmac.new(key, "\n".join(fields).encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "X-RemiHub-Agent-Timestamp": timestamp,
        "X-RemiHub-Agent-User-Id": principal.id,
        "X-RemiHub-Agent-Firebase-Uid": principal.firebase_uid,
        "X-RemiHub-Agent-Email": principal.email,
        "X-RemiHub-Agent-Role": role,
        "X-RemiHub-Agent-Signature": signature,
    }


async def _forward(request: Request, path: str, principal: AuthenticatedPrincipal,
                   role: str | None = None) -> Response:
    base = _proxy_setting("API_URL").rstrip("/")
    if not base:
        raise HTTPException(status_code=503, detail="Agent service unavailable")
    body = await request.body()
    headers = {key: value for key, value in request.headers.items()
               if key.lower() not in _HOP_HEADERS | {"authorization"}}
    headers.update(_signed_headers(request, principal, body, role))
    target = f"{base}/agent/{path}"
    if request.url.query:
        target += f"?{request.url.query}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=3.0)) as client:
            upstream = await client.request(request.method, target, content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Agent service unavailable") from exc
    response_headers = {key: value for key, value in upstream.headers.items()
                        if key.lower() not in _HOP_HEADERS}
    return Response(content=upstream.content, status_code=upstream.status_code,
                    headers=response_headers)


@router.api_route("/agent/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                  include_in_schema=False)
async def proxy_agent(path: str, request: Request,
                      principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    if qa_isolated():
        if (not qa_agent_read_route(request.method, request.url.path)
                or (principal.role != "admin" and "agent_read" not in principal.modules)):
            raise HTTPException(status_code=403, detail="Agent operation unavailable in isolated QA")
        return await _forward(request, path, principal, "qa_agent_read")
    return await _forward(request, path, require_admin_principal(principal))
