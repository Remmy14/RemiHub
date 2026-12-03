"""Compatibility route from the RemiHub portal to the independent Agent API."""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal

router = APIRouter(tags=["Agent integration"])
_HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length"}


def _signed_headers(request: Request, principal: AuthenticatedPrincipal, body: bytes) -> dict[str, str]:
    key_path = os.environ.get("REMIHUB_AGENT_PROXY_KEY_FILE", "").strip()
    if not key_path:
        raise HTTPException(status_code=503, detail="Agent service unavailable")
    try:
        key = Path(key_path).read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Agent service unavailable") from exc
    timestamp = str(int(time.time()))
    role = principal.role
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


async def _forward(request: Request, path: str, principal: AuthenticatedPrincipal) -> Response:
    base = os.environ.get("REMIHUB_AGENT_API_URL", "").rstrip("/")
    if not base:
        raise HTTPException(status_code=503, detail="Agent service unavailable")
    body = await request.body()
    headers = {key: value for key, value in request.headers.items()
               if key.lower() not in _HOP_HEADERS | {"authorization"}}
    headers.update(_signed_headers(request, principal, body))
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


@router.api_route("/agent", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                  include_in_schema=False)
async def proxy_agent_root(request: Request,
                           principal: AuthenticatedPrincipal = Depends(require_admin_principal)):
    return await _forward(request, "", principal)


@router.api_route("/agent/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                  include_in_schema=False)
async def proxy_agent(path: str, request: Request,
                      principal: AuthenticatedPrincipal = Depends(require_admin_principal)):
    return await _forward(request, path, principal)
