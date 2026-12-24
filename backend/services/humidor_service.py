"""Owner-scoped Humidor persistence and stock operations."""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import unicodedata
from urllib.parse import urlparse
from psycopg2.extras import RealDictCursor, Json, register_uuid
from backend.database.database import get_db_conn, put_db_conn
from backend.services import humidor_rules
from backend.services.humidor_labels import variant_label

# FastAPI supplies UUID objects for route IDs and idempotency keys. Psycopg2
# otherwise cannot bind them, including on the replay lookup before mutation.
register_uuid()

RATING_WEIGHTS = {'appearance': 10, 'construction': 10, 'draw': 15, 'burn': 15, 'flavor': 30, 'overall_experience': 20}


def weighted_score(body):
    return sum((Decimal(body[key]) * weight / 10 for key, weight in RATING_WEIGHTS.items()), Decimal(0))


class NotFound(ValueError): pass
class Conflict(ValueError): pass


@contextmanager
def transaction():
    conn = get_db_conn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def one(cur, sql, args, message="Record not found"):
    cur.execute(sql, args)
    row = cur.fetchone()
    if not row:
        raise NotFound(message)
    return dict(row)


def page(cur, sql, args, limit, offset):
    cur.execute(sql + " LIMIT %s OFFSET %s", (*args, limit, offset))
    items = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT count(*) AS n FROM (" + sql.split(" ORDER BY ")[0] + ") count_rows", args)
    return {"items": items, "total": cur.fetchone()["n"], "limit": limit, "offset": offset}


def labeled_page(result):
    for item in result["items"]:
        item["display_label"] = variant_label(item)
    return result


def fold(value):
    ascii_like = "".join(char for char in unicodedata.normalize("NFKD",value.casefold()) if not unicodedata.combining(char))
    return " ".join(ascii_like.split())


def cigar(cur, user, id):
    return one(cur, "SELECT * FROM public.humidor_cigars WHERE user_id=%s AND id=%s", (user,id), "Cigar not found")


def location(cur, user, id):
    row = one(cur, "SELECT * FROM public.humidor_locations WHERE user_id=%s AND id=%s FOR UPDATE", (user,id), "Humidor not found")
    if row["archived_at"] is not None: raise Conflict("Humidor is archived")
    return row


def placement(cur, user, id, lock=False):
    return one(cur, "SELECT * FROM public.humidor_placements WHERE user_id=%s AND id=%s" + (" FOR UPDATE" if lock else ""), (user,id), "Placement not found")


def validate_time(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A timezone offset is required")
    if value > datetime.now(timezone.utc):
        raise ValueError("Future stock events are not allowed")


def list_cigars(user, query, limit, offset):
    with transaction() as cur:
        return labeled_page(page(cur, "SELECT c.*,coalesce(sum(p.quantity),0)::integer AS total FROM public.humidor_cigars c LEFT JOIN public.humidor_batches b ON b.user_id=c.user_id AND b.cigar_id=c.id LEFT JOIN public.humidor_placements p ON p.user_id=b.user_id AND p.batch_id=b.id WHERE c.user_id=%s AND c.search_key LIKE %s GROUP BY c.id ORDER BY c.brand,c.name,c.id", (user,"%"+fold(query)+"%"),limit,offset))


def cigar_detail(user, id):
    with transaction() as cur:
        result = one(cur, "SELECT c.*,coalesce(sum(p.quantity),0)::integer AS total FROM public.humidor_cigars c LEFT JOIN public.humidor_batches b ON b.user_id=c.user_id AND b.cigar_id=c.id LEFT JOIN public.humidor_placements p ON p.user_id=b.user_id AND p.batch_id=b.id WHERE c.user_id=%s AND c.id=%s GROUP BY c.id", (user,id), "Cigar not found")
        result["display_label"] = variant_label(result)
        return result


FIELDS = ("brand","line","name","vitola","length","ring","wrapper","binder","filler","origin","strength","flavors","provider","source_id","source_url")
IDENTITY_FIELDS = ("brand","line","name","vitola","length","ring","wrapper","binder","filler","origin","strength")


def variant_key(body):
    normalized = "\x1f".join(fold(str(body.get(key) or "")) for key in IDENTITY_FIELDS)
    return hashlib.sha256(normalized.encode()).hexdigest()


def save_cigar(user, body, id=None):
    if (body.get("provider") is None) != (body.get("source_id") is None) or body.get("provider") not in (None,"cigar_shelf","elite"):
        raise ValueError("Invalid provider source")
    source_url = body.get("source_url")
    if source_url:
        parsed = urlparse(source_url)
        expected = {"cigar_shelf":"www.thecigarshelf.com","elite":"www.elitecigarlibrary.com"}.get(body.get("provider"))
        if parsed.scheme != "https" or parsed.hostname != expected or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Invalid provider source URL")
    with transaction() as cur:
        if id:
            previous = cigar(cur,user,id)
            merged = {k:body.get(k,previous[k]) for k in FIELDS}
            search_key=fold(" ".join(str(merged[k]) for k in ("brand","line","name") if merged[k]))
            cur.execute("UPDATE public.humidor_cigars SET " + ",".join(k+"=%s" for k in FIELDS) + ",search_key=%s,variant_key=%s,source_edited=CASE WHEN provider IS NOT NULL THEN true ELSE source_edited END,updated_at=now() WHERE user_id=%s AND id=%s RETURNING *", (*[merged[k] for k in FIELDS],search_key,variant_key(merged),user,id))
        else:
            search_key=fold(" ".join(str(body[k]) for k in ("brand","line","name") if body.get(k)))
            cur.execute("INSERT INTO public.humidor_cigars(user_id,"+",".join(FIELDS)+",source_license,source_edited,search_key,variant_key) VALUES (%s,"+",".join(["%s"]*len(FIELDS)) + ",%s,%s,%s,%s) RETURNING *", (user,*[body.get(k) for k in FIELDS],"CC BY 4.0" if body.get("provider")=="cigar_shelf" else None,body.get("source_edited",False),search_key,variant_key(body)))
        result = dict(cur.fetchone())
        result["display_label"] = variant_label(result)
        cur.execute("SELECT coalesce(sum(p.quantity),0)::integer AS total FROM public.humidor_batches b JOIN public.humidor_placements p ON p.user_id=b.user_id AND p.batch_id=b.id WHERE b.user_id=%s AND b.cigar_id=%s", (user,result["id"]))
        result["total"] = cur.fetchone()["total"]
        return result


def list_locations(user):
    with transaction() as cur:
        cur.execute("SELECT l.*,coalesce(sum(p.quantity),0)::integer AS total FROM public.humidor_locations l LEFT JOIN public.humidor_placements p ON p.user_id=l.user_id AND p.location_id=l.id WHERE l.user_id=%s AND l.archived_at IS NULL GROUP BY l.id ORDER BY l.name",(user,))
        return [dict(r) for r in cur.fetchall()]


def save_location(user, body, id=None):
    with transaction() as cur:
        if id:
            location(cur,user,id)
            cur.execute("UPDATE public.humidor_locations SET name=%s,travel=%s,notes=%s WHERE user_id=%s AND id=%s RETURNING *",(body["name"],body["travel"],body.get("notes"),user,id))
        else:
            cur.execute("INSERT INTO public.humidor_locations(user_id,name,travel,notes) VALUES (%s,%s,%s,%s) RETURNING *",(user,body["name"],body["travel"],body.get("notes")))
        return dict(cur.fetchone())


def archive_location(user,id):
    with transaction() as cur:
        location(cur,user,id)
        cur.execute("SELECT 1 FROM public.humidor_placements WHERE user_id=%s AND location_id=%s AND quantity>0 LIMIT 1",(user,id))
        if cur.fetchone(): raise Conflict("Move or remove stock before archiving")
        cur.execute("UPDATE public.humidor_locations SET archived_at=now() WHERE user_id=%s AND id=%s",(user,id))
        return {"archived":True}


def inventory(user, cigar_id=None, location_id=None, q="", min_age_days=0, min_rest_days=0, wrapper="", strength="", limit=100, offset=0):
    with transaction() as cur:
        return labeled_page(page(cur,"SELECT p.*,b.cigar_id,b.acquired_on,b.original_count,c.brand,c.name,c.line,c.vitola,c.length,c.ring,c.wrapper,c.strength,c.origin,c.binder,c.filler,l.name AS location_name,(CURRENT_DATE-b.acquired_on) AS age_days,(CURRENT_DATE-p.placed_at::date) AS rest_days,sum(p.quantity) OVER(PARTITION BY c.id)::integer AS variant_total FROM public.humidor_placements p JOIN public.humidor_batches b ON b.user_id=p.user_id AND b.id=p.batch_id JOIN public.humidor_cigars c ON c.user_id=b.user_id AND c.id=b.cigar_id JOIN public.humidor_locations l ON l.user_id=p.user_id AND l.id=p.location_id WHERE p.user_id=%s AND p.quantity>0 AND (%s::uuid IS NULL OR b.cigar_id=%s::uuid) AND (%s::uuid IS NULL OR p.location_id=%s::uuid) AND c.search_key LIKE %s AND CURRENT_DATE-b.acquired_on >= %s AND CURRENT_DATE-p.placed_at::date >= %s AND (%s='' OR c.wrapper ILIKE %s) AND (%s='' OR c.strength ILIKE %s) ORDER BY c.brand,c.name,b.acquired_on,p.placed_at,p.id",(user,cigar_id,cigar_id,location_id,location_id,"%"+fold(q)+"%",min_age_days,min_rest_days,wrapper,"%"+wrapper+"%",strength,"%"+strength+"%"),limit,offset))


def batches(user,cigar_id):
    with transaction() as cur:
        cigar(cur,user,cigar_id)
        cur.execute("SELECT b.*,coalesce(sum(p.quantity),0)::integer AS remaining_count FROM public.humidor_batches b LEFT JOIN public.humidor_placements p ON p.user_id=b.user_id AND p.batch_id=b.id WHERE b.user_id=%s AND b.cigar_id=%s GROUP BY b.id ORDER BY b.acquired_on,b.id",(user,cigar_id))
        return [dict(r) for r in cur.fetchall()]


def batch_placements(user,batch_id):
    with transaction() as cur:
        one(cur,"SELECT id FROM public.humidor_batches WHERE user_id=%s AND id=%s",(user,batch_id),"Batch not found")
        cur.execute("SELECT p.*,l.name AS location_name FROM public.humidor_placements p JOIN public.humidor_locations l ON l.user_id=p.user_id AND l.id=p.location_id WHERE p.user_id=%s AND p.batch_id=%s ORDER BY p.placed_at,p.id",(user,batch_id))
        return [dict(r) for r in cur.fetchall()]


def history(user,limit=100,offset=0):
    with transaction() as cur:
        return labeled_page(page(cur,"SELECT e.*,c.brand,c.line,c.name,c.vitola,c.length,c.ring,c.wrapper,c.strength,c.origin,c.binder,c.filler,fl.name AS from_location,tl.name AS to_location FROM public.humidor_events e JOIN public.humidor_batches b ON b.user_id=e.user_id AND b.id=e.batch_id JOIN public.humidor_cigars c ON c.user_id=b.user_id AND c.id=b.cigar_id LEFT JOIN public.humidor_placements fp ON fp.user_id=e.user_id AND fp.id=e.from_placement_id LEFT JOIN public.humidor_locations fl ON fl.user_id=e.user_id AND fl.id=fp.location_id LEFT JOIN public.humidor_placements tp ON tp.user_id=e.user_id AND tp.id=e.to_placement_id LEFT JOIN public.humidor_locations tl ON tl.user_id=e.user_id AND tl.id=tp.location_id WHERE e.user_id=%s ORDER BY e.occurred_at DESC,e.id DESC",(user,),limit,offset))


def add(user,body):
    at=body["placed_at"]; validate_time(at)
    if at.date()<body["acquired_on"]: raise ValueError("Placement precedes acquisition")
    with transaction() as cur:
        cigar(cur,user,body["cigar_id"]); location(cur,user,body["location_id"])
        cur.execute("INSERT INTO public.humidor_batches(user_id,cigar_id,original_count,acquired_on,notes) VALUES (%s,%s,%s,%s,%s) RETURNING *",(user,body["cigar_id"],body["quantity"],body["acquired_on"],body.get("notes")))
        batch=dict(cur.fetchone())
        cur.execute("INSERT INTO public.humidor_placements(user_id,batch_id,location_id,quantity,placed_at) VALUES (%s,%s,%s,%s,%s) RETURNING *",(user,batch["id"],body["location_id"],body["quantity"],at))
        p=dict(cur.fetchone())
        cur.execute("INSERT INTO public.humidor_events(user_id,batch_id,kind,quantity,to_placement_id,occurred_at,notes) VALUES (%s,%s,'add',%s,%s,%s,%s)",(user,batch["id"],body["quantity"],p["id"],at,body.get("notes")))
        return {"batch":batch,"placement":p}


def last_time(cur,user,p):
    cur.execute("SELECT max(occurred_at) AS at FROM public.humidor_events WHERE user_id=%s AND (from_placement_id=%s OR to_placement_id=%s)",(user,p["id"],p["id"]))
    return cur.fetchone()["at"] or p["placed_at"]


def present_smoke(row):
    item=dict(row)
    item.pop("request_hash",None)
    item.pop("user_id",None)
    legacy = item.pop('rating', None)
    exact = item.pop('score_100', None)
    item['score'] = exact if exact is not None else legacy * 10
    item["display_label"] = variant_label(item["cigar_snapshot"])
    return item


def move(user,kind,body):
    at=body["occurred_at"];validate_time(at)
    with transaction() as cur:
        p=placement(cur,user,body["placement_id"],True)
        if at<last_time(cur,user,p): raise Conflict("Movement precedes placement history")
        delta=body["delta"] if kind=="adjust" else -body["quantity"]
        try: remaining=humidor_rules.stock_after(p["quantity"],delta)
        except ValueError as exc: raise Conflict(str(exc)) from exc
        if p["quantity"]==0 and delta>0: raise Conflict("Closed placement cannot be increased")
        destination=None
        if kind=="transfer":
            location(cur,user,body["destination_id"])
            if str(p["location_id"])==str(body["destination_id"]): raise ValueError("Choose another humidor")
            cur.execute("INSERT INTO public.humidor_placements(user_id,batch_id,location_id,quantity,placed_at) VALUES (%s,%s,%s,%s,%s) RETURNING *",(user,p["batch_id"],body["destination_id"],body["quantity"],at))
            destination=dict(cur.fetchone())
        cur.execute("UPDATE public.humidor_placements SET quantity=%s,closed_at=CASE WHEN %s=0 THEN %s ELSE NULL END WHERE user_id=%s AND id=%s",(remaining,remaining,at,user,p["id"]))
        cur.execute("INSERT INTO public.humidor_events(user_id,batch_id,kind,quantity,from_placement_id,to_placement_id,occurred_at,notes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",(user,p["batch_id"],kind,body.get("quantity",delta),p["id"],destination["id"] if destination else None,at,body.get("notes")))
        return {"event":dict(cur.fetchone()),"remaining":remaining,"destination":destination}


def smoke(user,body):
    at=body["smoked_at"];validate_time(at)
    score = weighted_score(body)
    legacy_projection = (score / 10).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
    fingerprint=hashlib.sha256(json.dumps(body,sort_keys=True,default=str).encode()).hexdigest()
    with transaction() as cur:
        # Serializes retries before any stock mutation, including concurrent requests.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(str(user)+":"+str(body["idempotency_key"]),))
        cur.execute("SELECT * FROM public.humidor_smokes WHERE user_id=%s AND idempotency_key=%s",(user,body["idempotency_key"]))
        existing=cur.fetchone()
        if existing:
            if existing["request_hash"]!=fingerprint: raise Conflict("Idempotency key has different content")
            return present_smoke(existing)
        p=placement(cur,user,body["placement_id"],True)
        if p["quantity"]<1: raise Conflict("Placement is empty")
        if at<last_time(cur,user,p): raise Conflict("Smoking precedes placement history")
        batch=one(cur,"SELECT * FROM public.humidor_batches WHERE user_id=%s AND id=%s",(user,p["batch_id"]))
        age=humidor_rules.age_days(batch["acquired_on"],at)
        c=cigar(cur,user,batch["cigar_id"])
        snapshot={k:c[k] for k in ("brand","line","name","vitola","length","ring","wrapper","binder","filler","origin","strength","flavors")}
        cur.execute("UPDATE public.humidor_placements SET quantity=quantity-1,closed_at=CASE WHEN quantity=1 THEN %s ELSE NULL END WHERE user_id=%s AND id=%s",(at,user,p["id"]))
        cur.execute("INSERT INTO public.humidor_smokes(user_id,cigar_id,batch_id,placement_id,idempotency_key,request_hash,smoked_at,age_days_at_smoking,rating,score_100,appearance,construction,draw,burn,flavor,overall_experience,tasting_notes,flavors,other_notes,cigar_snapshot,remaining_in_placement) VALUES (" + ','.join(['%s'] * 21) + ") RETURNING *",(user,c["id"],batch["id"],p["id"],body["idempotency_key"],fingerprint,at,age,legacy_projection,score,*(body[key] for key in RATING_WEIGHTS),body.get("tasting_notes"),body.get("flavors",[]),body.get("other_notes"),Json(snapshot),p["quantity"]-1))
        result=dict(cur.fetchone())
        cur.execute("INSERT INTO public.humidor_events(user_id,batch_id,kind,quantity,from_placement_id,occurred_at) VALUES (%s,%s,'smoke',1,%s,%s)",(user,batch["id"],p["id"],at))
        result["remaining_in_placement"]=p["quantity"]-1
        return present_smoke(result)


def smokes(user,cigar_id=None,limit=100,offset=0):
    with transaction() as cur:
        result=page(cur,"SELECT * FROM public.humidor_smokes WHERE user_id=%s AND (%s::uuid IS NULL OR cigar_id=%s::uuid) ORDER BY smoked_at DESC,id DESC",(user,cigar_id,cigar_id),limit,offset)
        result["items"]=[present_smoke(row) for row in result["items"]]
        return result


def dashboard(user):
    with transaction() as cur:
        cur.execute("SELECT coalesce(sum(quantity),0)::integer AS total,coalesce(sum(quantity) FILTER (WHERE placed_at::date<=CURRENT_DATE-180),0)::integer AS resting_180_days FROM public.humidor_placements WHERE user_id=%s",(user,))
        stock=dict(cur.fetchone())
        cur.execute("SELECT count(*) AS smoke_count,round(avg(coalesce(score_100,rating*10)),2) AS personal_rating FROM public.humidor_smokes WHERE user_id=%s",(user,))
        stock.update(cur.fetchone())
        cur.execute("SELECT c.id,c.brand,c.line,c.name,c.vitola,c.length,c.ring,c.wrapper,c.strength,c.origin,c.binder,c.filler,round(avg(coalesce(s.score_100,s.rating*10)),2) AS score,count(*) AS smoked FROM public.humidor_smokes s JOIN public.humidor_cigars c ON c.user_id=s.user_id AND c.id=s.cigar_id WHERE s.user_id=%s GROUP BY c.id ORDER BY score DESC,smoked DESC LIMIT 5",(user,))
        stock["highest_rated"]=[dict(r) for r in cur.fetchall()]
        cur.execute("SELECT e.kind,e.occurred_at,e.batch_id,c.brand,c.line,c.name,c.vitola,c.length,c.ring,c.wrapper,c.strength,c.origin,c.binder,c.filler FROM public.humidor_events e JOIN public.humidor_batches b ON b.user_id=e.user_id AND b.id=e.batch_id JOIN public.humidor_cigars c ON c.user_id=b.user_id AND c.id=b.cigar_id WHERE e.user_id=%s AND e.kind IN ('add','smoke') ORDER BY e.occurred_at DESC LIMIT 10",(user,))
        stock["recent"]=[dict(r) for r in cur.fetchall()]
        for item in (*stock["highest_rated"], *stock["recent"]):
            item["display_label"] = variant_label(item)
        cur.execute("SELECT l.*,coalesce(sum(p.quantity),0)::integer AS total FROM public.humidor_locations l LEFT JOIN public.humidor_placements p ON p.user_id=l.user_id AND p.location_id=l.id WHERE l.user_id=%s AND l.archived_at IS NULL GROUP BY l.id ORDER BY l.name",(user,))
        stock["locations"]=[dict(r) for r in cur.fetchall()]
        return stock
