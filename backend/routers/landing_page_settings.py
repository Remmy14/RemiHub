"""Administrator settings for the public portal landing page."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal
from backend.services import landing_page_settings_service


router = APIRouter(prefix="/auth/landing-page-settings", tags=["landing page settings"])


class LandingPageSettingsRequest(BaseModel):
    show_race_center: bool
    show_race_draft: bool


@router.get("")
def get_landing_page_settings(
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    return {"success": True, "data": landing_page_settings_service.get_settings()}


@router.put("")
def update_landing_page_settings(
    payload: LandingPageSettingsRequest,
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    return {
        "success": True,
        "data": landing_page_settings_service.save_settings(
            payload.show_race_center, payload.show_race_draft
        ),
    }
