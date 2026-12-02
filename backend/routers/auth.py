import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.core.auth import require_admin_principal
from backend.services.user_access_service import (
    UserConflictError,
    UserNotFoundError,
    create_member,
    list_users,
    update_member_access,
)


router = APIRouter(prefix="/auth", tags=["authentication"])


class EnrollMemberRequest(BaseModel):
    firebase_uid: str = Field(min_length=1, max_length=256)
    email: str = Field(min_length=3, max_length=320)
    display_name: str | None = Field(default=None, max_length=200)


class UpdateMemberAccessRequest(BaseModel):
    is_active: bool | None = None
    modules: list[str] | None = None


def _module_key(value: str) -> str:
    key = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key):
        raise HTTPException(status_code=422, detail="Invalid module key")
    return key


@router.get("/me")
def authenticated_user(
    principal: AuthenticatedPrincipal = Depends(require_current_principal),
):
    return {
        "success": True,
        "data": {
            "id": principal.id,
            "email": principal.email,
            "display_name": principal.display_name,
            "role": principal.role,
            "modules": list(principal.modules),
        },
    }


@router.get("/users")
def enrolled_users(
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    return {"success": True, "data": list_users()}


@router.post("/users", status_code=status.HTTP_201_CREATED)
def enroll_member(
    payload: EnrollMemberRequest,
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    firebase_uid = payload.firebase_uid.strip()
    if not firebase_uid:
        raise HTTPException(status_code=422, detail="Firebase UID is required")
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(status_code=422, detail="A valid email address is required")
    try:
        user = create_member(
            firebase_uid=firebase_uid,
            email=email,
            display_name=payload.display_name.strip() if payload.display_name else None,
        )
    except UserConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"success": True, "data": user}


@router.patch("/users/{user_id}")
def update_member(
    user_id: UUID,
    payload: UpdateMemberAccessRequest,
    _principal: AuthenticatedPrincipal = Depends(require_admin_principal),
):
    modules = None
    if payload.modules is not None:
        modules = sorted({_module_key(value) for value in payload.modules})
    if payload.is_active is None and modules is None:
        raise HTTPException(status_code=422, detail="No user access changes were supplied")
    try:
        user = update_member_access(
            str(user_id),
            is_active=payload.is_active,
            modules=modules,
        )
    except UserNotFoundError as exc:
        raise HTTPException(status_code=404, detail="RemiHub user not found") from exc
    except UserConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"success": True, "data": user}
