"""Private shared Drink Tracker V2 API for web and future native clients."""
from __future__ import annotations
from datetime import date
from tempfile import SpooledTemporaryFile
from uuid import UUID
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from psycopg2 import IntegrityError
from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.models import drink_tracker_models as m
from backend.services import drink_tracker_media as media, drink_tracker_service as service

class BoundedPhotoUploadRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.path != '/drink-tracker/reactions/{reaction_id}/photos' or 'POST' not in self.methods:
            return handler
        async def bounded(request: Request):
            limit = media.MAX_BYTES + 65536
            declared = request.headers.get('content-length')
            if declared is not None:
                try: length = int(declared)
                except ValueError as exc: raise HTTPException(400, 'Invalid Content-Length') from exc
                if length > limit: raise HTTPException(413, 'Photo upload exceeds size limit')
            with SpooledTemporaryFile(max_size=1024 * 1024) as staged:
                received = 0
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > limit: raise HTTPException(413, 'Photo upload exceeds size limit')
                    staged.write(chunk)
                staged.seek(0)
                async def replay_receive():
                    data = staged.read(65536)
                    return {'type':'http.request','body':data,'more_body':bool(data)}
                return await handler(Request(request.scope, receive=replay_receive))
        return bounded

router = APIRouter(prefix='/drink-tracker', tags=['Drink Tracker'], route_class=BoundedPhotoUploadRoute)

def _call(fn, *args):
    try: return {'success': True, 'data': fn(*args)}
    except service.NotFound as exc: raise HTTPException(404, str(exc)) from exc
    except service.Conflict as exc: raise HTTPException(409, str(exc)) from exc
    except service.ConfigurationError as exc: raise HTTPException(503, str(exc)) from exc
    except ValueError as exc: raise HTTPException(400, str(exc)) from exc
    except IntegrityError as exc: raise HTTPException(409, 'Duplicate or referenced Drink Tracker record') from exc

@router.get('/drinks', response_model=m.Envelope[m.Page[m.DrinkOut]])
def drinks(query: str = Query('', max_length=200), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return _call(service.list_drinks, query, limit, offset)
@router.post('/drinks', status_code=201, response_model=m.Envelope[m.DrinkOut])
def create_drink(body: m.DrinkCreate):
    return _call(service.create_drink, body.model_dump(mode='json'))
@router.get('/drinks/{drink_id}', response_model=m.Envelope[m.DrinkOut])
def get_drink(drink_id: UUID): return _call(service.get_drink, str(drink_id))
@router.patch('/drinks/{drink_id}', response_model=m.Envelope[m.DrinkOut])
def update_drink(drink_id: UUID, body: m.DrinkPatch):
    return _call(service.update_drink, str(drink_id), body.model_dump(mode='json', exclude_unset=True))
@router.delete('/drinks/{drink_id}', status_code=204)
def delete_drink(drink_id: UUID): _call(service.delete_drink, str(drink_id))

@router.get('/consumptions', response_model=m.Envelope[m.Page[m.ConsumptionOut]])
def consumptions(start_date: date, end_date: date, timezone: str = Query('UTC', max_length=100),
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return _call(service.list_consumptions, start_date,end_date,timezone,limit,offset)
@router.post('/consumptions', status_code=201, response_model=m.Envelope[m.ConsumptionOut])
def create_consumption(body: m.ConsumptionCreate):
    return _call(service.create_consumption,body.model_dump(mode='json'))
@router.get('/consumptions/{consumption_id}', response_model=m.Envelope[m.ConsumptionOut])
def get_consumption(consumption_id: UUID): return _call(service.get_consumption,str(consumption_id))
@router.patch('/consumptions/{consumption_id}', response_model=m.Envelope[m.ConsumptionOut])
def update_consumption(consumption_id: UUID, body: m.ConsumptionPatch):
    return _call(service.update_consumption,str(consumption_id),body.model_dump(mode='json',exclude_unset=True))
@router.delete('/consumptions/{consumption_id}', status_code=204)
def delete_consumption(consumption_id: UUID): _call(service.delete_consumption,str(consumption_id))
@router.put('/consumptions/{consumption_id}/no-reaction', response_model=m.Envelope[m.ConsumptionOut])
def assess_consumption(consumption_id: UUID, body: m.Assessment):
    return _call(service.set_no_reaction,str(consumption_id),body.no_reaction)

@router.get('/symptoms', response_model=m.Envelope[list[m.SymptomOut]])
def symptoms(): return _call(service.list_symptoms)
@router.post('/symptoms',status_code=201,response_model=m.Envelope[m.SymptomOut])
def create_symptom(body: m.SymptomCreate): return _call(service.create_symptom,body.name)
@router.delete('/symptoms/{symptom_id}',status_code=204)
def delete_symptom(symptom_id: UUID): _call(service.delete_symptom,str(symptom_id))

@router.get('/reactions',response_model=m.Envelope[m.Page[m.ReactionOut]])
def reactions(start_date: date, end_date: date, timezone: str = Query('UTC',max_length=100),
              limit: int = Query(50,ge=1,le=200), offset: int = Query(0,ge=0)):
    return _call(service.list_reactions,start_date,end_date,timezone,limit,offset)
@router.post('/reactions',status_code=201,response_model=m.Envelope[m.ReactionOut])
def create_reaction(body: m.ReactionCreate): return _call(service.create_reaction,body.model_dump(mode='json'))
@router.get('/reactions/{reaction_id}',response_model=m.Envelope[m.ReactionOut])
def get_reaction(reaction_id: UUID): return _call(service.get_reaction,str(reaction_id))
@router.patch('/reactions/{reaction_id}',response_model=m.Envelope[m.ReactionOut])
def update_reaction(reaction_id: UUID,body: m.ReactionPatch):
    return _call(service.update_reaction,str(reaction_id),body.model_dump(mode='json',exclude_unset=True))
@router.delete('/reactions/{reaction_id}',status_code=204)
def delete_reaction(reaction_id: UUID):
    _call(service.delete_reaction,str(reaction_id))
    try: media.reconcile_cleanup()
    except Exception: media.logger.exception('Reaction photo cleanup queued for retry')

@router.get("/reactions/{reaction_id}/photos", response_model=m.Envelope[list[m.PhotoOut]])
def photos(reaction_id: UUID):
    return _call(media.list_photos, str(reaction_id))


@router.post("/reactions/{reaction_id}/photos", status_code=201, response_model=m.Envelope[m.PhotoOut])
async def upload_photo(reaction_id: UUID, file: UploadFile = File(...),
                       principal: AuthenticatedPrincipal = Depends(require_current_principal)):
    try:
        return {"success": True, "data": await media.upload(principal.id, str(reaction_id), file)}
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except service.ConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        await file.close()


@router.delete("/reactions/{reaction_id}/photos/{photo_id}", status_code=204)
def delete_photo(reaction_id: UUID, photo_id: UUID):
    _call(media.delete_photo, str(reaction_id), str(photo_id))


def _send_photo(reaction_id, photo_id, variant):
    result = _call(media.file_for, str(reaction_id), str(photo_id), variant)["data"]
    path, mime = result
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, no-store"})


@router.get("/reactions/{reaction_id}/photos/{photo_id}/original", response_class=FileResponse)
def original(reaction_id: UUID, photo_id: UUID):
    return _send_photo(reaction_id, photo_id, "original")


@router.get("/reactions/{reaction_id}/photos/{photo_id}/thumbnail", response_class=FileResponse)
def thumbnail(reaction_id: UUID, photo_id: UUID):
    return _send_photo(reaction_id, photo_id, "thumbnail")


@router.get('/summary',response_model=m.Envelope[m.Summary])
def summary(start_date: date, end_date: date, timezone: str = Query('UTC',max_length=100)):
    return _call(service.summary,start_date,end_date,timezone)
