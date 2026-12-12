# Python Imports

# 3rd Party Imports
import uuid
import os
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

# Local Imports
from backend.core.auth import require_current_principal
from backend.services import plex_service

router = APIRouter(prefix="/plex", tags=["Plex"])


@router.post("/addDownload")
def add_download(req: plex_service.DownloadRequest):
    if req.archive_password is not None and not isinstance(req.archive_password, str):
        raise HTTPException(status_code=422, detail="Invalid archive password")

    from backend.services.plex_worker_mode import (
        legacy_submission_enabled,
        worker_mode,
    )

    try:
        mode = worker_mode()
        enabled = legacy_submission_enabled()
    except ValueError:
        mode = "paused"
        enabled = False

    if mode == "v2":
        if os.getenv("REMIHUB_PLEX_V2_ENABLED") != "1":
            raise HTTPException(
                status_code=503,
                detail="Plex redesign is not enabled",
            )

        if os.getenv("REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS") != "1":
            raise HTTPException(
                status_code=503,
                detail="Plex submissions are paused",
            )

        from backend.routers.plex_v2 import get_monitor_api

        try:
            password_option = (
                {"archive_password": req.archive_password}
                if req.archive_password else {}
            )
            result = get_monitor_api().create_submission(
                urls=req.url,
                library=req.category,
                name=req.name,
                **password_option,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid download submission",
            ) from exc

        outcome = result["outcome"]
        return JSONResponse(content={
            "success": outcome == "succeeded",
            "message": (
                "Download job added."
                if outcome == "succeeded"
                else "Download request was not confirmed; review its status before retrying."
            ),
            "count": 1,
            "requests": [{
                "request_id": result["id"],
                "jd2_job_id": (
                    int(result["job_id"])
                    if result["job_id"] is not None
                    else None
                ),
                "submission_outcome": outcome,
                "message": result["message"],
            }],
        }, media_type="application/json")

    if not enabled:
        raise HTTPException(
            status_code=503,
            detail="Legacy Plex submissions are paused",
        )

    if req.category not in plex_service.CATEGORY_PATHS:
        raise HTTPException(status_code=400, detail="Invalid category")

    try:
        result = plex_service.submit_downloads(req)
    except plex_service.EmptyDownloadUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return JSONResponse(content=result, media_type="application/json")

@router.get("/recentRequests")
def getRecentRequests():
    try:
        from backend.services.plex_worker_mode import worker_mode

        if worker_mode() == "v2":
            from backend.routers.plex_v2 import get_monitor_api

            legacy = plex_service.get_recent_download_requests()
            old_rows = legacy.get("data", []) if legacy.get("success") else []
            v2_rows = get_monitor_api().repository.list_legacy_requests(limit=10)

            def requested_at(row):
                value = row.get("requested_at")
                if isinstance(value, datetime):
                    return value.timestamp()
                if isinstance(value, str):
                    try:
                        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        return float("-inf")
                return float("-inf")

            return {
                "success": True,
                "data": sorted(
                    [*old_rows, *v2_rows],
                    key=requested_at,
                    reverse=True,
                )[:10],
            }

        data = plex_service.get_recent_download_requests()
        return data

    except Exception as e:
        return JSONResponse(
            content={"success": False, "message": str(e)},
            media_type="application/json"
        )


@router.get("/downloads", dependencies=[Depends(require_current_principal)])
def get_downloads(limit: int = Query(10, ge=1, le=25), offset: int = Query(0, ge=0, le=10000)):
    return plex_service.get_downloads(limit, offset)


@router.get("/destination-conflicts", dependencies=[Depends(require_current_principal)])
def get_destination_conflicts(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)):
    return plex_service.list_destination_conflicts(limit, offset)


@router.get("/downloads/{request_id}", dependencies=[Depends(require_current_principal)])
def get_download(request_id: uuid.UUID):
    result = plex_service.get_downloads(limit=1, request_id=str(request_id))
    if not result["data"]:
        raise HTTPException(status_code=404, detail="Download request not found")
    return {"success": True, "data": result["data"][0], "jd2_available": result["jd2_available"]}


@router.post("/downloads/{request_id}/cleanup", dependencies=[Depends(require_current_principal)])
def cleanup_download(request_id: uuid.UUID):
    from backend.services.plex_worker_mode import worker_mode

    if worker_mode() != "legacy":
        raise HTTPException(
            status_code=503,
            detail="Legacy Plex cleanup is paused",
        )

    try:
        return plex_service.cleanup_download(str(request_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# Included through the existing Plex module authorization policy.
from backend.routers import plex_v2

router.include_router(plex_v2.router)
