"""Private per-user Humidor API."""
from io import BytesIO
from tempfile import SpooledTemporaryFile
from uuid import UUID
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, Request
from fastapi.responses import Response
from fastapi.routing import APIRoute
from PIL import Image, ImageOps, UnidentifiedImageError
import requests
from psycopg2 import IntegrityError
from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.models import humidor_models as m
from backend.services import humidor_service as db, humidor_providers as providers

class BoundedPhotoRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.path != "/humidor/smokes/{smoke_id}/photos" or "POST" not in self.methods:
            return handler
        async def bounded(request: Request):
            maximum = 5 * 1024 * 1024 + 65536
            declared = request.headers.get("content-length")
            if declared:
                try:
                    if int(declared) > maximum: raise HTTPException(413,"Photo exceeds 5 MiB")
                except ValueError as exc: raise HTTPException(400,"Invalid Content-Length") from exc
            with SpooledTemporaryFile(max_size=1024*1024) as staged:
                size = 0
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > maximum: raise HTTPException(413,"Photo exceeds 5 MiB")
                    staged.write(chunk)
                staged.seek(0)
                async def receive():
                    data = staged.read(65536)
                    return {"type":"http.request","body":data,"more_body":bool(data)}
                return await handler(Request(request.scope, receive=receive))
        return bounded


router=APIRouter(prefix="/humidor",tags=["Humidor"],route_class=BoundedPhotoRoute)


def call(fn,*args):
    try: return {"success":True,"data":fn(*args)}
    except db.NotFound as exc: raise HTTPException(404,str(exc)) from exc
    except db.Conflict as exc: raise HTTPException(409,str(exc)) from exc
    except IntegrityError as exc: raise HTTPException(409,"Referenced or duplicate Humidor record") from exc
    except (requests.RequestException, KeyError, TypeError) as exc: raise HTTPException(503,"Provider detail unavailable") from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc


def user(p): return p.id
def body(value): return value.model_dump(mode="python")


@router.get("/catalog/search")
def search(q:str=Query(min_length=2,max_length=100),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    local=db.list_cigars(user(p),q,20,0)["items"]
    found=providers.search(q)
    return {"success":True,"data":{"local":local,**found}}


@router.get("/catalog/provider/{provider}/{source_id}")
def provider_detail(provider:str,source_id:str,display_text:str|None=Query(None,max_length=300),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(providers.details,provider,source_id,display_text)


@router.get("/cigars")
def cigars(q:str="",limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.list_cigars,user(p),q,limit,offset)


@router.get("/cigars/{id}")
def cigar_detail(id:UUID,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.cigar_detail,user(p),id)


@router.post("/cigars",status_code=201)
def create_cigar(value:m.CigarInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.save_cigar,user(p),body(value))


@router.patch("/cigars/{id}")
def edit_cigar(id:UUID,value:m.CigarInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.save_cigar,user(p),body(value),id)


@router.get("/locations")
def locations(p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.list_locations,user(p))


@router.post("/locations",status_code=201)
def create_location(value:m.LocationInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.save_location,user(p),body(value))


@router.patch("/locations/{id}")
def edit_location(id:UUID,value:m.LocationInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.save_location,user(p),body(value),id)


@router.delete("/locations/{id}")
def archive_location(id:UUID,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.archive_location,user(p),id)


@router.get("/inventory")
def inventory(cigar_id:UUID|None=None,location_id:UUID|None=None,q:str=Query("",max_length=100),min_age_days:int=Query(0,ge=0),min_rest_days:int=Query(0,ge=0),wrapper:str=Query("",max_length=100),strength:str=Query("",max_length=100),limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.inventory,user(p),cigar_id,location_id,q,min_age_days,min_rest_days,wrapper,strength,limit,offset)


@router.get("/cigars/{id}/batches")
def batches(id:UUID,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.batches,user(p),id)


@router.get("/batches/{id}/placements")
def batch_placements(id:UUID,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.batch_placements,user(p),id)


@router.post("/inventory/add",status_code=201)
def add(value:m.AddInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.add,user(p),body(value))


@router.post("/inventory/remove")
def remove(value:m.MovementInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.move,user(p),"remove",body(value))


@router.post("/inventory/adjust")
def adjust(value:m.AdjustInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.move,user(p),"adjust",body(value))


@router.post("/inventory/transfer")
def transfer(value:m.TransferInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.move,user(p),"transfer",body(value))


@router.get("/history")
def history(limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.history,user(p),limit,offset)


@router.post("/smokes",status_code=201)
def smoke(value:m.SmokeInput,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.smoke,user(p),body(value))


@router.get("/smokes")
def smokes(cigar_id:UUID|None=None,limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.smokes,user(p),cigar_id,limit,offset)


@router.get("/dashboard")
def dashboard(p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(db.dashboard,user(p))


def photos(user_id,smoke_id):
    with db.transaction() as cur:
        db.one(cur,"SELECT id FROM public.humidor_smokes WHERE user_id=%s AND id=%s",(user_id,smoke_id),"Smoke not found")
        cur.execute("SELECT id,smoke_id,content_type,byte_size,created_at FROM public.humidor_photos WHERE user_id=%s AND smoke_id=%s ORDER BY created_at,id",(user_id,smoke_id))
        return [dict(r) for r in cur.fetchall()]


@router.get("/smokes/{smoke_id}/photos")
def list_photos(smoke_id:UUID,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    return call(photos,user(p),smoke_id)


@router.post("/smokes/{smoke_id}/photos",status_code=201)
async def upload(smoke_id:UUID,file:UploadFile=File(...),p:AuthenticatedPrincipal=Depends(require_current_principal)):
    raw=await file.read(5*1024*1024+1)
    if len(raw)>5*1024*1024: raise HTTPException(413,"Photo exceeds 5 MiB")
    if file.content_type not in ("image/jpeg","image/png","image/webp"): raise HTTPException(400,"Unsupported image type")
    try:
        image=Image.open(BytesIO(raw)); image.verify()
        image=Image.open(BytesIO(raw))
        if image.width*image.height>12_000_000: raise ValueError("Image dimensions exceed limit")
        image.load()
        image=ImageOps.exif_transpose(image).convert("RGB")
        full=BytesIO(); image.save(full,format="JPEG",quality=84)
        image.thumbnail((320,320)); thumb=BytesIO(); image.save(thumb,format="JPEG",quality=75)
    except (UnidentifiedImageError,Image.DecompressionBombError,OSError,ValueError) as exc:
        raise HTTPException(400,"Invalid image") from exc
    original=full.getvalue(); thumbnail=thumb.getvalue()
    if len(original)>5*1024*1024: raise HTTPException(413,"Processed photo exceeds 5 MiB")
    with db.transaction() as cur:
        cur.execute("SELECT id FROM public.humidor_smokes WHERE user_id=%s AND id=%s FOR UPDATE",(user(p),smoke_id))
        if not cur.fetchone(): raise HTTPException(404,"Smoke not found")
        cur.execute("SELECT count(*) AS n FROM public.humidor_photos WHERE user_id=%s AND smoke_id=%s",(user(p),smoke_id))
        if cur.fetchone()["n"]>=5: raise HTTPException(409,"Photo limit reached")
        cur.execute("INSERT INTO public.humidor_photos(user_id,smoke_id,content_type,image_bytes,thumbnail_bytes,byte_size) VALUES (%s,%s,'image/jpeg',%s,%s,%s) RETURNING id,smoke_id,content_type,byte_size,created_at",(user(p),smoke_id,original,thumbnail,len(original)))
        result=dict(cur.fetchone())
    return {"success":True,"data":result}


@router.get("/smokes/{smoke_id}/photos/{photo_id}/{size}")
def image(smoke_id:UUID,photo_id:UUID,size:str,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    if size not in ("original","thumbnail"): raise HTTPException(404,"Photo not found")
    with db.transaction() as cur:
        cur.execute("SELECT image_bytes,thumbnail_bytes FROM public.humidor_photos WHERE user_id=%s AND smoke_id=%s AND id=%s",(user(p),smoke_id,photo_id))
        row=cur.fetchone()
        if not row: raise HTTPException(404,"Photo not found")
    return Response(bytes(row["image_bytes"] if size=="original" else row["thumbnail_bytes"]),media_type="image/jpeg",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})


@router.delete("/smokes/{smoke_id}/photos/{photo_id}",status_code=204)
def delete_photo(smoke_id:UUID,photo_id:UUID,p:AuthenticatedPrincipal=Depends(require_current_principal)):
    with db.transaction() as cur:
        cur.execute("DELETE FROM public.humidor_photos WHERE user_id=%s AND smoke_id=%s AND id=%s RETURNING id",(user(p),smoke_id,photo_id))
        if not cur.fetchone(): raise HTTPException(404,"Photo not found")
