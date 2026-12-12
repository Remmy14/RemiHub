"""Versioned Plex monitor endpoints.

Included beneath the existing module-protected /plex router.
"""

import os

from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, SkipValidation

from backend.core.auth import require_current_principal
from backend.services.plex_library import PlexPaths
from backend.services.plex_monitor_api import MonitorAPI
from backend.services.plex_repository import PlexRepository


router = APIRouter(
    prefix="/v2",
    dependencies=[Depends(require_current_principal)],
)


def get_monitor_api():
    from backend.config import load_application_config

    config = load_application_config()["Plex Monitor"]

    paths = PlexPaths(
        staging_root=Path(config["download_dir"]),
        media_root=Path(config["media_dir"]),
    )

    return MonitorAPI(
        PlexRepository(paths)
    )


def require_enabled():
    if os.getenv("REMIHUB_PLEX_V2_ENABLED") != "1":
        raise HTTPException(
            status_code=503,
            detail="Plex redesign is not enabled",
        )


class CreateSubmission(BaseModel):
    urls: str = Field(min_length=1, max_length=200000)
    library: Literal["Movies", "TV", "Concerts"]
    name: str = Field(min_length=1, max_length=250)
    # Validate in the endpoint so FastAPI cannot echo rejected input in a 422.
    archive_password: SkipValidation[str | None] = Field(default=None, repr=False)


@router.post(
    "/submissions",
    dependencies=[Depends(require_enabled)],
)
def create_submission(
    request: CreateSubmission,
    api: MonitorAPI = Depends(get_monitor_api),
):
    if request.archive_password is not None and not isinstance(request.archive_password, str):
        raise HTTPException(status_code=422, detail="Invalid archive password")

    from backend.services.plex_worker_mode import (
        v2_submission_enabled,
    )

    try:
        enabled = v2_submission_enabled()
    except ValueError:
        enabled = False

    if not enabled:
        raise HTTPException(
            status_code=503,
            detail="Plex V2 submissions are paused",
        )

    try:
        password_option = (
            {"archive_password": request.archive_password}
            if request.archive_password else {}
        )
        return api.create_submission(
            urls=request.urls,
            library=request.library,
            name=request.name,
            **password_option,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid download submission",
        ) from exc


@router.get(
    "/submissions",
    dependencies=[Depends(require_enabled)],
)
def list_submissions(
    state: Literal[
        "active", "attention", "completed", "all"
    ] = "active",
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
    include_live: bool = False,
    completed_window: Literal[
        "1", "2", "6", "12", "24", "all", "none"
    ] = "all",
    api: MonitorAPI = Depends(get_monitor_api),
):
    if include_live and limit > 10:
        raise HTTPException(
            status_code=400,
            detail="Live monitoring is limited to 10 submissions",
        )

    if state != "completed" and completed_window != "all":
        raise HTTPException(
            status_code=400,
            detail="History window requires completed submissions",
        )

    return api.list_submissions(
        state=state,
        limit=limit,
        offset=offset,
        include_live=include_live,
        completed_window=completed_window,
    )


@router.get(
    "/submissions/{submission_id}",
    dependencies=[Depends(require_enabled)],
)
def get_submission(
    submission_id: UUID,
    api: MonitorAPI = Depends(get_monitor_api),
):
    result = api.get_submission(submission_id)

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Submission not found",
        )

    return {"data": result}


@router.get(
    "/placements",
    dependencies=[Depends(require_enabled)],
)
def get_placements(
    submission_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    api: MonitorAPI = Depends(get_monitor_api),
):
    data = api.repository.list_monitor_placements(
        submission_id=submission_id,
        limit=limit,
        offset=offset,
    )

    return {
        "data": data,
        "limit": limit,
        "offset": offset,
        "has_more": len(data) == limit,
    }


@router.get(
    "/history",
    dependencies=[Depends(require_enabled)],
)
def get_history(
    submission_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    api: MonitorAPI = Depends(get_monitor_api),
):
    data = api.repository.list_monitor_history(
        submission_id=submission_id,
        limit=limit,
        offset=offset,
    )

    return {
        "data": data,
        "limit": limit,
        "offset": offset,
        "has_more": len(data) == limit,
    }
