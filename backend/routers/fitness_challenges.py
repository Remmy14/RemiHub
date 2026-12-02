"""Private, membership-scoped Fitness Challenges API."""
from __future__ import annotations

from tempfile import SpooledTemporaryFile
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute

from backend.core.auth import AuthenticatedPrincipal, require_admin_principal, require_current_principal
from backend.models import fitness_challenges_models as m
from backend.services import fitness_challenges_media as media
from backend.services import fitness_challenges_service as service
from backend.services import fitness_challenges_weight as weight
from backend.services import fitness_challenges_weight_media as weight_media


class BoundedPhotoUploadRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.path not in ("/fitness-challenges/{challenge_id}/entries/{entry_id}/photos",
                             "/fitness-challenges/{challenge_id}/weighins/{weighin_id}/photos") or "POST" not in self.methods:
            return handler

        async def bounded(request: Request):
            try:
                limit = media.max_bytes() + 65536
            except service.ConfigurationError as exc:
                raise HTTPException(503, str(exc)) from exc
            claimed = request.headers.get("content-length")
            if claimed is not None:
                try:
                    if int(claimed) > limit:
                        raise HTTPException(413, "Photo request exceeds size limit")
                except ValueError as exc:
                    raise HTTPException(400, "Invalid Content-Length") from exc
            with SpooledTemporaryFile(max_size=1024 * 1024) as staged:
                received = 0
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > limit:
                        raise HTTPException(413, "Photo request exceeds size limit")
                    staged.write(chunk)
                staged.seek(0)

                async def replay():
                    data = staged.read(65536)
                    return {"type": "http.request", "body": data, "more_body": bool(data)}

                return await handler(Request(request.scope, receive=replay))

        return bounded


router = APIRouter(prefix="/fitness-challenges", tags=["Fitness Challenges"], route_class=BoundedPhotoUploadRoute)


def _call(fn, *args, **kwargs):
    try:
        return {"success": True, "data": fn(*args, **kwargs)}
    except service.ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("")
def list_challenges(principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(service.list_challenges, principal.id, principal.role == "admin")


@router.post("", status_code=201)
def create_challenge(body: m.ChallengeCreate, _principal: AuthenticatedPrincipal = Depends(require_admin_principal)):
    values = body.model_dump(exclude={"participant_ids"})
    return _call(service.create, values, body.participant_ids)


@router.get("/{challenge_id}")
def challenge_detail(challenge_id: UUID, principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(service.detail, str(challenge_id), principal.id, principal.role == "admin")


@router.patch("/{challenge_id}")
def update_challenge(challenge_id: UUID, body: m.ChallengeUpdate,
                     _principal: AuthenticatedPrincipal = Depends(require_admin_principal)):
    return _call(service.update, str(challenge_id), body.model_dump(exclude_unset=True))


@router.put("/{challenge_id}/participants")
def replace_participants(challenge_id: UUID, body: m.ParticipantsReplace,
                         _principal: AuthenticatedPrincipal = Depends(require_admin_principal)):
    return _call(service.replace_participants, str(challenge_id), body.participant_ids)


@router.get("/{challenge_id}/entries")
def list_entries(challenge_id: UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                 principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(service.list_entries, str(challenge_id), principal.id, principal.role == "admin", limit, offset)


@router.post("/{challenge_id}/entries", status_code=201)
def create_entry(challenge_id: UUID, body: m.EntryCreate,
                 principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(service.create_entry, str(challenge_id), principal.id, body.model_dump())


@router.patch("/{challenge_id}/entries/{entry_id}")
def update_entry(challenge_id: UUID, entry_id: UUID, body: m.EntryUpdate,
                 principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(service.update_entry, str(challenge_id), str(entry_id), principal.id, body.model_dump(exclude_unset=True))


@router.delete("/{challenge_id}/entries/{entry_id}", status_code=204)
def delete_entry(challenge_id: UUID, entry_id: UUID,
                 principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    _call(service.delete_entry, str(challenge_id), str(entry_id), principal.id)


@router.post("/{challenge_id}/entries/{entry_id}/photos", status_code=201)
async def upload_photo(challenge_id: UUID, entry_id: UUID, file: UploadFile = File(...),
                       principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    try:
        return {"success": True, "data": await media.upload(str(challenge_id), str(entry_id), principal.id, file)}
    except service.ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/{challenge_id}/entries/{entry_id}/photos/{photo_id}", status_code=204)
def delete_photo(challenge_id: UUID, entry_id: UUID, photo_id: UUID,
                 principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    _call(media.delete, str(challenge_id), str(entry_id), str(photo_id), principal.id)


def _send(challenge_id, entry_id, photo_id, principal, variant):
    try:
        path, mime = media.file_for(str(challenge_id), str(entry_id), str(photo_id), principal.id,
                                    principal.role == "admin", variant)
    except service.ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/{challenge_id}/entries/{entry_id}/photos/{photo_id}/thumbnail", response_class=FileResponse)
def thumbnail(challenge_id: UUID, entry_id: UUID, photo_id: UUID,
              principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _send(challenge_id, entry_id, photo_id, principal, "thumbnail")


@router.get("/{challenge_id}/entries/{entry_id}/photos/{photo_id}/original", response_class=FileResponse)
def original(challenge_id: UUID, entry_id: UUID, photo_id: UUID,
             principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _send(challenge_id, entry_id, photo_id, principal, "original")


@router.get("/{challenge_id}/weighins")
def own_weighins(challenge_id: UUID, principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(weight.own_history, str(challenge_id), principal.id)


@router.post("/{challenge_id}/weighins", status_code=201)
def create_weighin(challenge_id: UUID, body: m.WeighinCreate,
                   principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(weight.save_weighin, str(challenge_id), principal.id, body.model_dump())


@router.patch("/{challenge_id}/weighins/{weighin_id}")
def update_weighin(challenge_id: UUID, weighin_id: UUID, body: m.WeighinUpdate,
                   principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(weight.save_weighin, str(challenge_id), principal.id,
                 body.model_dump(exclude_unset=True), str(weighin_id))


@router.delete("/{challenge_id}/weighins/{weighin_id}", status_code=204)
def delete_weighin(challenge_id: UUID, weighin_id: UUID,
                   principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    _call(weight.delete_weighin, str(challenge_id), str(weighin_id), principal.id)


@router.put("/{challenge_id}/weight-consent")
def set_weight_consent(challenge_id: UUID, body: m.WeightConsent,
                       principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(weight.set_consent, str(challenge_id), principal.id, body.model_dump())


@router.post("/{challenge_id}/weighins/{weighin_id}/photos", status_code=201)
async def upload_weighin_photo(challenge_id: UUID, weighin_id: UUID, file: UploadFile = File(...),
                               principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    try:
        return {"success": True, "data": await weight_media.upload(str(challenge_id), str(weighin_id), principal.id, file)}
    except service.ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.patch("/{challenge_id}/weighins/{weighin_id}/photos/{photo_id}")
def share_weighin_photo(challenge_id: UUID, weighin_id: UUID, photo_id: UUID, body: m.WeightPhotoSharing,
                        principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _call(weight_media.set_sharing, str(challenge_id), str(weighin_id), str(photo_id),
                 principal.id, body.share_photo)


@router.delete("/{challenge_id}/weighins/{weighin_id}/photos/{photo_id}", status_code=204)
def delete_weighin_photo(challenge_id: UUID, weighin_id: UUID, photo_id: UUID,
                         principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    _call(weight_media.delete, str(challenge_id), str(weighin_id), str(photo_id), principal.id)


def _send_weighin_photo(challenge_id, weighin_id, photo_id, principal, variant):
    try:
        path, mime = weight_media.file_for(str(challenge_id), str(weighin_id), str(photo_id),
                                           principal.id, principal.role == "admin", variant)
    except service.ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/{challenge_id}/weighins/{weighin_id}/photos/{photo_id}/thumbnail", response_class=FileResponse)
def weighin_thumbnail(challenge_id: UUID, weighin_id: UUID, photo_id: UUID,
                      principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _send_weighin_photo(challenge_id, weighin_id, photo_id, principal, "thumbnail")


@router.get("/{challenge_id}/weighins/{weighin_id}/photos/{photo_id}/original", response_class=FileResponse)
def weighin_original(challenge_id: UUID, weighin_id: UUID, photo_id: UUID,
                     principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    return _send_weighin_photo(challenge_id, weighin_id, photo_id, principal, "original")
