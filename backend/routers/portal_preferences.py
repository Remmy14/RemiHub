"""Current user's portal navigation preferences."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictInt

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.services import codex_pace_preferences_service, portal_quick_access_service


router = APIRouter(prefix="/portal/preferences", tags=["portal preferences"])


class QuickAccessRequest(BaseModel):
    shortcuts: list[str] | None = Field(default=None, max_length=6)
    pace_tolerance_points: Annotated[StrictInt, Field(ge=0, le=100)] | None = None
    import_if_unset: StrictBool = False


@router.get("/quick-access")
def my_quick_access(
    principal: AuthenticatedPrincipal = Depends(require_current_principal),
    include_pace: bool = False,
):
    data = {"shortcuts": portal_quick_access_service.get_shortcuts(principal.id)}
    if include_pace:
        points = codex_pace_preferences_service.get_tolerance(principal.id)
        data.update({
            "pace_tolerance_points": points if points is not None else codex_pace_preferences_service.DEFAULT_TOLERANCE_POINTS,
            "pace_tolerance_is_set": points is not None,
        })
    return {"success": True, "data": data}


@router.put("/quick-access")
def update_my_quick_access(
    payload: QuickAccessRequest,
    principal: AuthenticatedPrincipal = Depends(require_current_principal),
):
    has_shortcuts = "shortcuts" in payload.model_fields_set
    has_tolerance = "pace_tolerance_points" in payload.model_fields_set
    if has_shortcuts == has_tolerance or (payload.import_if_unset and not has_tolerance):
        raise HTTPException(status_code=422, detail="Choose shortcuts or pace tolerance")
    if has_tolerance:
        if payload.pace_tolerance_points is None:
            raise HTTPException(status_code=422, detail="Pace tolerance is required")
        saved = codex_pace_preferences_service.save_tolerance(
            principal.id, payload.pace_tolerance_points,
            import_if_unset=payload.import_if_unset,
        )
        return {"success": True, "data": {
            "shortcuts": portal_quick_access_service.get_shortcuts(principal.id),
            "pace_tolerance_points": saved,
            "pace_tolerance_is_set": True,
        }}
    if payload.shortcuts is None or len(set(payload.shortcuts)) != len(payload.shortcuts) or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key)
        for key in payload.shortcuts
    ):
        raise HTTPException(status_code=422, detail="Invalid shortcut identifiers")
    return {
        "success": True,
        "data": {
            "shortcuts": portal_quick_access_service.save_shortcuts(
                principal.id, payload.shortcuts
            )
        },
    }
