"""Shared Drink Tracker persistence. Module access is enforced at router registration."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from psycopg2.extras import RealDictCursor

from backend.database.database import get_db_conn, put_db_conn


class NotFound(ValueError):
    pass


class Conflict(ValueError):
    pass


class ConfigurationError(ValueError):
    pass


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


def bounds(start_date: date, end_date: date, timezone: str):
    if end_date < start_date or (end_date - start_date).days > 3660 or end_date == date.max:
        raise ValueError("Choose a valid date range of at most ten years")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone") from exc
    return (datetime.combine(start_date, time.min, zone),
            datetime.combine(end_date + timedelta(days=1), time.min, zone))


DRINK_SELECT = """SELECT d.*, (SELECT count(*) FROM public.drink_tracker_reaction_drinks l
 WHERE l.drink_id=d.id)::integer AS reaction_count,
 CASE WHEN EXISTS (SELECT 1 FROM public.drink_tracker_reaction_drinks l WHERE l.drink_id=d.id)
 THEN 'reaction' WHEN EXISTS (SELECT 1 FROM public.drink_tracker_no_reactions n WHERE n.drink_id=d.id)
 THEN 'no_reaction' ELSE 'not_recorded' END AS reaction_state
 FROM public.drink_tracker_drinks d"""
REACTION_SELECT = """SELECT r.*, COALESCE((SELECT array_agg(l.drink_id::text ORDER BY l.drink_id)
 FROM public.drink_tracker_reaction_drinks l WHERE l.reaction_id=r.id),'{}'::text[]) AS drink_ids
 FROM public.drink_tracker_reactions r"""


def _one(cur, sql, args, message="Record not found"):
    cur.execute(sql, args)
    row = cur.fetchone()
    if row is None:
        raise NotFound(message)
    return dict(row)


def _page(cur, sql, args, limit, offset):
    cur.execute("SELECT count(*) AS total FROM (" + sql + ") q", args)
    total = cur.fetchone()["total"]
    cur.execute(sql + " LIMIT %s OFFSET %s", (*args, limit, offset))
    return {"items": [dict(row) for row in cur.fetchall()], "total": total,
            "limit": limit, "offset": offset}


def drink(cur, drink_id):
    return _one(cur, DRINK_SELECT + " WHERE d.id=%s", (drink_id,), "Drink not found")


def reaction(cur, reaction_id):
    return _one(cur, REACTION_SELECT + " WHERE r.id=%s", (reaction_id,), "Reaction not found")


def list_drinks(start_date, end_date, timezone, limit, offset):
    start, end = bounds(start_date, end_date, timezone)
    with transaction() as cur:
        return _page(cur, DRINK_SELECT + " WHERE d.consumed_at >= %s AND d.consumed_at < %s"
                     " ORDER BY d.consumed_at DESC,d.id DESC", (start, end), limit, offset)


def remembered_drinks(query, limit):
    # Each entry remains an independent snapshot. Only return the newest entry
    # for each set of reusable details, regardless of the history date filter.
    pattern = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with transaction() as cur:
        cur.execute(DRINK_SELECT + """ WHERE d.id IN (
            SELECT id FROM (
                SELECT id, row_number() OVER (
                    PARTITION BY lower(name), lower(coalesce(brand,'')),
                        lower(coalesce(drink_type,'')), abv, ingredients
                    ORDER BY consumed_at DESC, id DESC) AS rank
                FROM public.drink_tracker_drinks
                WHERE name ILIKE %s ESCAPE '\\' OR brand ILIKE %s ESCAPE '\\'
                    OR drink_type ILIKE %s ESCAPE '\\'
            ) candidates WHERE rank = 1
        ) ORDER BY d.consumed_at DESC, d.id DESC LIMIT %s""",
                    (pattern, pattern, pattern, limit))
        return [dict(row) for row in cur.fetchall()]


def list_reactions(start_date, end_date, timezone, limit, offset):
    start, end = bounds(start_date, end_date, timezone)
    with transaction() as cur:
        return _page(cur, REACTION_SELECT + " WHERE COALESCE(r.onset_at,r.created_at) >= %s"
                     " AND COALESCE(r.onset_at,r.created_at) < %s"
                     " ORDER BY COALESCE(r.onset_at,r.created_at) DESC,r.id DESC",
                     (start, end), limit, offset)


DRINK_FIELDS = {"name", "consumed_at", "drink_type", "brand", "quantity", "quantity_unit", "abv", "ingredients", "notes"}
REACTION_FIELDS = {"severity", "symptoms", "body_areas", "onset_at", "duration_minutes", "timing_relative_minutes", "treatments", "notes"}


def _insert(cur, table, values):
    columns = list(values)
    cur.execute("INSERT INTO public." + table + " (" + ",".join(columns) + ") VALUES (" +
                ",".join(["%s"] * len(columns)) + ") RETURNING id", list(values.values()))
    return cur.fetchone()["id"]


def _update(cur, table, identifier, values):
    if values:
        cur.execute("UPDATE public." + table + " SET " +
                    ",".join(key + "=%s" for key in values) + ",updated_at=now() WHERE id=%s",
                    (*values.values(), identifier))


def create_drink(user_id, values):
    with transaction() as cur:
        identifier = _insert(cur, "drink_tracker_drinks", {**values, "created_by": user_id, "updated_by": user_id})
        return drink(cur, identifier)


def get_drink(drink_id):
    with transaction() as cur:
        return drink(cur, drink_id)


def reactions_for_drink(drink_id, limit, offset):
    with transaction() as cur:
        drink(cur, drink_id)
        return _page(cur, REACTION_SELECT +
                     " JOIN public.drink_tracker_reaction_drinks link ON link.reaction_id=r.id"
                     " WHERE link.drink_id=%s ORDER BY COALESCE(r.onset_at,r.created_at) DESC,r.id DESC",
                     (drink_id,), limit, offset)


def update_drink(user_id, drink_id, values):
    if any(key not in DRINK_FIELDS for key in values):
        raise ValueError("Unknown drink field")
    with transaction() as cur:
        drink(cur, drink_id)
        _update(cur, "drink_tracker_drinks", drink_id, {**values, "updated_by": user_id} if values else {})
        return drink(cur, drink_id)


def _queue_photos(cur, where_sql, args):
    cur.execute("INSERT INTO public.drink_tracker_photo_cleanup(storage_key)"
                " SELECT p.storage_key FROM public.drink_tracker_photos p " + where_sql +
                " ON CONFLICT DO NOTHING", args)


def delete_drink(drink_id):
    with transaction() as cur:
        drink(cur, drink_id)
        # A reaction can be linked to several drinks. Keep it and its photos.
        cur.execute("DELETE FROM public.drink_tracker_drinks WHERE id=%s", (drink_id,))


def _set_links(cur, reaction_id, drink_ids):
    if drink_ids:
        cur.execute("SELECT id FROM public.drink_tracker_drinks WHERE id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE", (drink_ids,))
        if len(cur.fetchall()) != len(drink_ids):
            raise ValueError("One or more linked drinks do not exist")
    cur.execute("DELETE FROM public.drink_tracker_reaction_drinks WHERE reaction_id=%s", (reaction_id,))
    for drink_id in drink_ids:
        cur.execute("INSERT INTO public.drink_tracker_reaction_drinks(reaction_id,drink_id) VALUES (%s,%s)",
                    (reaction_id, drink_id))
    if drink_ids:
        cur.execute("DELETE FROM public.drink_tracker_no_reactions WHERE drink_id=ANY(%s::uuid[])", (drink_ids,))


def create_reaction(user_id, values):
    links = values.pop("drink_ids", [])
    with transaction() as cur:
        identifier = _insert(cur, "drink_tracker_reactions", {**values, "created_by": user_id, "updated_by": user_id})
        _set_links(cur, identifier, links)
        return reaction(cur, identifier)


def get_reaction(reaction_id):
    with transaction() as cur:
        return reaction(cur, reaction_id)


def update_reaction(user_id, reaction_id, values):
    links = values.pop("drink_ids", None)
    if any(key not in REACTION_FIELDS for key in values):
        raise ValueError("Unknown reaction field")
    with transaction() as cur:
        reaction(cur, reaction_id)
        _update(cur, "drink_tracker_reactions", reaction_id, {**values, "updated_by": user_id} if values else {})
        if links is not None:
            _set_links(cur, reaction_id, links)
        return reaction(cur, reaction_id)


def delete_reaction(reaction_id):
    with transaction() as cur:
        reaction(cur, reaction_id)
        _queue_photos(cur, "WHERE p.reaction_id=%s", (reaction_id,))
        cur.execute("DELETE FROM public.drink_tracker_reactions WHERE id=%s", (reaction_id,))


def set_no_reaction(user_id, drink_id, enabled):
    with transaction() as cur:
        _one(cur, "SELECT id FROM public.drink_tracker_drinks WHERE id=%s FOR UPDATE",
             (drink_id,), "Drink not found")
        current = drink(cur, drink_id)
        if enabled and current["reaction_count"]:
            raise Conflict("A linked reaction exists; remove its link before marking no reaction")
        if enabled:
            cur.execute("INSERT INTO public.drink_tracker_no_reactions(drink_id,assessed_by)"
                        " VALUES (%s,%s) ON CONFLICT (drink_id) DO UPDATE SET"
                        " assessed_at=now(),assessed_by=EXCLUDED.assessed_by", (drink_id, user_id))
        else:
            cur.execute("DELETE FROM public.drink_tracker_no_reactions WHERE drink_id=%s", (drink_id,))
        return drink(cur, drink_id)


def summary(start_date, end_date, timezone):
    start, end = bounds(start_date, end_date, timezone)
    with transaction() as cur:
        cur.execute("""SELECT count(*)::integer AS drink_count,
            count(DISTINCT (d.consumed_at AT TIME ZONE %s)::date)::integer AS drinking_days,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.drink_tracker_reaction_drinks l
              WHERE l.drink_id=d.id))::integer AS drinks_with_reaction,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.drink_tracker_no_reactions n
              WHERE n.drink_id=d.id))::integer AS explicit_no_reaction_count
            FROM public.drink_tracker_drinks d WHERE d.consumed_at >= %s AND d.consumed_at < %s""",
                    (timezone, start, end))
        counts = dict(cur.fetchone())
        cur.execute("""SELECT count(*)::integer AS reaction_count,
            avg(severity)::float AS average_recorded_severity
            FROM public.drink_tracker_reactions r
            WHERE COALESCE(r.onset_at,r.created_at) >= %s
              AND COALESCE(r.onset_at,r.created_at) < %s""", (start, end))
        reactions = dict(cur.fetchone())
    return {"start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
            **counts, **reactions,
            "not_recorded_count": counts["drink_count"] - counts["drinks_with_reaction"] - counts["explicit_no_reaction_count"]}
