"""Current user's portal navigation preferences."""

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.services import portal_quick_access_service


router = APIRouter(prefix="/portal/preferences", tags=["portal preferences"])


class QuickAccessRequest(BaseModel):
    shortcuts: list[str] = Field(max_length=6)


@router.get("/quick-access")
def my_quick_access(
    principal: AuthenticatedPrincipal = Depends(require_current_principal),
):
    return {
        "success": True,
        "data": {"shortcuts": portal_quick_access_service.get_shortcuts(principal.id)},
    }


@router.put("/quick-access")
def update_my_quick_access(
    payload: QuickAccessRequest,
    principal: AuthenticatedPrincipal = Depends(require_current_principal),
):
    if len(set(payload.shortcuts)) != len(payload.shortcuts) or any(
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
