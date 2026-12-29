"""Administrator settings for Codex usage reset alerts."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal
from backend.services import codex_quota_alert_settings_service


router = APIRouter(prefix="/auth/codex-quota-alert-settings", tags=["Codex quota alert settings"])


class CodexQuotaAlertSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    threshold_percent: Annotated[
        StrictInt,
        Field(
            ge=1,
            le=100,
            description=(
                "Percent of a five-hour or weekly Codex allowance remaining. An observed "
                "allowance at or below this value qualifies for one alert when it resets to "
                "100% remaining and usage is available. Reaching the threshold alone does "
                "not send an alert; untouched allowances never qualify."
            ),
        ),
    ]


@router.get("")
def get_codex_quota_alert_settings(
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    return {"success": True, "data": codex_quota_alert_settings_service.get_settings()}


@router.put("")
def update_codex_quota_alert_settings(
    payload: CodexQuotaAlertSettingsRequest,
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    return {
        "success": True,
        "data": codex_quota_alert_settings_service.save_settings(payload.threshold_percent),
    }
