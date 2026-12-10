"""PostgreSQL operations and calendar rules for Adventures."""
from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta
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


def today() -> date:
    name = os.environ.get("REMIHUB_ADVENTURES_TIMEZONE")
    if not name:
        raise ConfigurationError("REMIHUB_ADVENTURES_TIMEZONE is not configured")
    try:
        return datetime.now(ZoneInfo(name)).date()
    except ZoneInfoNotFoundError as exc:
        raise ConfigurationError("REMIHUB_ADVENTURES_TIMEZONE is invalid") from exc


def dates_valid(arrival, departure):
    if isinstance(arrival, str):
        arrival = date.fromisoformat(arrival)
    if isinstance(departure, str):
        departure = date.fromisoformat(departure)
    if (arrival is None) != (departure is None):
        raise ValueError("arrival_date and departure_date must both be set or both be null")
    if arrival is not None and departure < arrival:
        raise ValueError("departure_date must be on or after arrival_date")


def present_trip(row: dict, local_today: date) -> dict:
    item = dict(row)
    arrival, departure, intent = item["arrival_date"], item["departure_date"], item["intent"]
    item["days_until_arrival"] = (arrival - local_today).days if arrival else None
    item["nights"] = (departure - arrival).days if arrival else None
    item["calendar_days"] = item["nights"] + 1 if arrival else None
    item["trip_day"] = (local_today - arrival).days + 1 if arrival and arrival <= local_today <= departure and intent != "Cancelled" else None
    if intent == "Cancelled":
        item["state"], item["classification"] = "Cancelled", "cancelled"
    elif arrival is None:
        item["state"], item["classification"] = intent, "undated"
    elif local_today < arrival:
        item["state"], item["classification"] = intent, "upcoming"
    elif local_today <= departure:
        item["state"], item["classification"] = "In Progress", "active"
    else:
        item["state"], item["classification"] = "Completed", "historical"
    return item


TRIP_COLUMNS = """t.*,t.user_id AS owner_user_id,
 ARRAY[t.user_id] || ARRAY(SELECT a.user_id FROM public.adventures_trip_attendees a
   WHERE a.trip_id=t.id ORDER BY a.user_id) AS attendee_user_ids,
 c.name AS campground_name"""
TRIP_FROM = """FROM public.adventures_trips t
 LEFT JOIN public.adventures_campgrounds c ON c.id=t.campground_id"""
TRIP_SELECT = "SELECT " + TRIP_COLUMNS + " " + TRIP_FROM
# The module-level route dependency checks the caller's current grant. An EXISTS
# keeps each trip in list and aggregate results exactly once.
READABLE_TRIP = """(t.user_id=%s OR EXISTS (
 SELECT 1 FROM public.adventures_trip_attendees a
 WHERE a.trip_id=t.id AND a.user_id=%s))"""


def _read_args(user_id):
    return [user_id, user_id]


def assert_trip_read(cur, user_id, trip_id):
    return _one(cur, TRIP_SELECT + " WHERE t.id=%s AND " + READABLE_TRIP,
                (trip_id, user_id, user_id), "Trip not found")


def _attendees(cur, trip_id, owner_id, attendee_ids):
    if attendee_ids is None:
        return
    requested = {str(value) for value in attendee_ids}
    requested.discard(str(owner_id))
    if requested:
        cur.execute("""SELECT u.id FROM public.remihub_users u WHERE u.id=ANY(%s::uuid[])
          AND u.is_active AND (u.role='admin' OR EXISTS
          (SELECT 1 FROM public.remihub_user_modules m
           WHERE m.user_id=u.id AND m.module_key='adventures'))""", (list(requested),))
        if {str(row["id"]) for row in cur.fetchall()} != requested:
            raise Conflict("Attendees must be active users with Adventures access")
    cur.execute("DELETE FROM public.adventures_trip_attendees WHERE trip_id=%s AND NOT (user_id=ANY(%s::uuid[]))",
                (trip_id, list(requested)))
    for attendee_id in requested:
        cur.execute("""INSERT INTO public.adventures_trip_attendees(trip_id,user_id)
          VALUES (%s,%s) ON CONFLICT DO NOTHING""", (trip_id, attendee_id))


def attendee_choices(user_id):
    with transaction() as cur:
        cur.execute("""SELECT u.id,u.display_name,u.email FROM public.remihub_users u
          WHERE u.is_active AND (u.role='admin' OR EXISTS
          (SELECT 1 FROM public.remihub_user_modules m
           WHERE m.user_id=u.id AND m.module_key='adventures'))
          ORDER BY lower(coalesce(u.display_name,u.email)),u.id""")
        return [dict(row) for row in cur.fetchall()]


STAY_FIELDS = ("campground_id", "campsite_number", "confirmation_number", "reservation_status",
               "check_in_time", "check_out_time", "electricity", "water_hookup", "sewer_hookup",
               "site_length_feet", "access_notes", "booking_website", "reservation_notes")
STAY_FIELDS_SET = frozenset(STAY_FIELDS)
RESERVATION_FIELDS = STAY_FIELDS_SET - {"campground_id", "electricity"}
STAY_ORDER = "arrival_date ASC NULLS LAST,departure_date ASC NULLS LAST,id"
STAY_SELECT = """SELECT s.*,c.name AS campground_name FROM public.adventures_stays s
 JOIN public.adventures_campgrounds c ON c.id=s.campground_id"""


def _one(cur, query, args, message="Resource not found"):
    cur.execute(query, args)
    row = cur.fetchone()
    if row is None:
        raise NotFound(message)
    return dict(row)


def _page(cur, select, where, args, order, limit, offset, projection="*"):
    cur.execute("SELECT count(*) AS count " + select + " WHERE " + where, args)
    total = cur.fetchone()["count"]
    cur.execute("SELECT " + projection + " " + select + " WHERE " + where + " ORDER BY " + order + " LIMIT %s OFFSET %s", (*args, limit, offset))
    return {"items": [dict(row) for row in cur.fetchall()], "total": total, "limit": limit, "offset": offset}


def assert_trip(cur, user_id, trip_id, lock=False):
    suffix = " FOR UPDATE OF t" if lock else ""
    return _one(cur, TRIP_SELECT + " WHERE t.user_id=%s AND t.id=%s" + suffix,
                (user_id, trip_id), "Trip not found")


def assert_campground(cur, user_id, campground_id, lock=None):
    suffix = " FOR " + lock if lock else ""
    return _one(cur, "SELECT * FROM public.adventures_campgrounds WHERE user_id=%s AND id=%s" + suffix,
                (user_id, campground_id), "Campground not found")


def _insert(cur, table, values):
    columns = list(values)
    cur.execute("INSERT INTO public." + table + " (" + ",".join(columns) + ") VALUES (" + ",".join(["%s"] * len(columns)) + ") RETURNING *", list(values.values()))
    return dict(cur.fetchone())


def _update(cur, table, values, where, args):
    required = {
        "adventures_trips": ("title", "intent", "electricity"),
        "adventures_campgrounds": ("name",),
        "adventures_activities": ("title", "completed", "display_order"),
        "adventures_template_items": ("text", "category", "display_order"),
        "adventures_trip_items": ("text", "category", "display_order", "completed"),
        "adventures_memories": ("title",),
        "adventures_photos": ("favorite", "display_order"),
    }
    if any(k in values and values[k] is None for k in required.get(table, ())):
        raise ValueError("Required fields cannot be null")
    if not values:
        return _one(cur, "SELECT * FROM public." + table + " WHERE " + where, args)
    columns = list(values)
    cur.execute("UPDATE public." + table + " SET " + ",".join(c + "=%s" for c in columns) +
                ",updated_at=now() WHERE " + where + " RETURNING *", (*values.values(), *args))
    row = cur.fetchone()
    if row is None:
        raise NotFound("Resource not found")
    return dict(row)


def _delete(cur, table, where, args):
    cur.execute("DELETE FROM public." + table + " WHERE " + where, args)
    if cur.rowcount == 0:
        raise NotFound("Resource not found")


def _check_campground(cur, user_id, values):
    if values.get("campground_id") is not None:
        assert_campground(cur, user_id, values["campground_id"], "KEY SHARE")


def create_trip(user_id, values):
    today()  # Fail before writing if lifecycle timezone is not configured.
    dates_valid(values.get("arrival_date"), values.get("departure_date"))
    with transaction() as cur:
        _check_campground(cur, user_id, values)
        values = dict(values)
        attendees = values.pop("attendee_user_ids", None)
        row = _insert(cur, "adventures_trips", {"user_id": user_id, **values})
        _attendees(cur, row["id"], user_id, attendees)
        if values.get("campground_id"):
            _insert(cur, "adventures_stays", {"user_id": user_id, "trip_id": row["id"],
                    **{k: row[k] for k in (*STAY_FIELDS, "arrival_date", "departure_date")}})
    return get_trip(user_id, row["id"])


def get_trip(user_id, trip_id):
    local_today = today()
    with transaction() as cur:
        return present_trip(assert_trip_read(cur, user_id, trip_id), local_today)


def update_trip(user_id, trip_id, values):
    today()
    with transaction() as cur:
        current = assert_trip(cur, user_id, trip_id, lock=True)
        # The legacy Android trip fields mirror a single stay. A date-only
        # edit must update that mirror too, but never overwrite independent or
        # multiple stays. Compare ISO strings as dates to avoid treating an
        # unchanged Android date in a full patch as a new edit.
        dates_changed = any(
            key in values and
            (date.fromisoformat(values[key]) if isinstance(values[key], str) else values[key]) != current[key]
            for key in ("arrival_date", "departure_date")
        )
        stay_fields_changed = bool(STAY_FIELDS_SET.intersection(values))
        sync_stay = stay_fields_changed or dates_changed
        if sync_stay:
            cur.execute("SELECT id,arrival_date,departure_date FROM public.adventures_stays WHERE trip_id=%s ORDER BY " + STAY_ORDER, (trip_id,))
            stays = cur.fetchall()
            if len(stays) > 1:
                raise Conflict("This trip has multiple stays; edit each stay separately")
            if stays and (current["campground_id"] is None or
                          (stays[0]["arrival_date"], stays[0]["departure_date"]) !=
                          (current["arrival_date"], current["departure_date"])):
                raise Conflict("This stay has independent details; edit the stay separately")
        dates_valid(values.get("arrival_date", current["arrival_date"]),
                    values.get("departure_date", current["departure_date"]))
        _check_campground(cur, user_id, values)
        values = dict(values)
        attendees = values.pop("attendee_user_ids", None)
        row = _update(cur, "adventures_trips", values, "user_id=%s AND id=%s", (user_id, trip_id))
        _attendees(cur, trip_id, user_id, attendees)
        if sync_stay:
            if row["campground_id"] is None:
                if stays:
                    _delete(cur, "adventures_stays", "trip_id=%s AND id=%s", (trip_id, stays[0]["id"]))
            else:
                if stays:
                    # A date-only trip edit must not copy stale legacy
                    # reservation fields over an independently edited stay.
                    stay_values = ({k: row[k] for k in (*STAY_FIELDS, "arrival_date", "departure_date")}
                                   if stay_fields_changed else
                                   {k: row[k] for k in ("arrival_date", "departure_date")})
                    _check_stay_dates(cur, trip_id, stay_values, stays[0]["id"])
                    _update(cur, "adventures_stays", stay_values, "trip_id=%s AND id=%s", (trip_id, stays[0]["id"]))
                else:
                    # A newly recreated legacy stay needs its required
                    # campground and the trip's remaining reservation fields.
                    stay_values = {k: row[k] for k in (*STAY_FIELDS, "arrival_date", "departure_date")}
                    _insert(cur, "adventures_stays", {"user_id": user_id, "trip_id": trip_id, **stay_values})
    return get_trip(user_id, trip_id)


def delete_trip(user_id, trip_id):
    # Queue file removals in the same transaction as relational deletion.
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=True)
        cur.execute("INSERT INTO public.adventures_photo_cleanup(storage_key) SELECT storage_key FROM public.adventures_photos WHERE trip_id=%s ON CONFLICT DO NOTHING", (trip_id,))
        cur.execute("UPDATE public.adventures_trips SET cover_photo_id=NULL WHERE id=%s", (trip_id,))
        _delete(cur, "adventures_trips", "user_id=%s AND id=%s", (user_id, trip_id))


def list_trips(user_id, kind, year, limit, offset):
    local_today = today()
    where, args = [READABLE_TRIP], _read_args(user_id)
    if kind == "upcoming":
        where += ["t.intent <> 'Cancelled' AND t.arrival_date > %s"]
        args.append(local_today)
        order = "t.arrival_date ASC,t.id"
    elif kind == "active":
        where += ["t.intent <> 'Cancelled' AND t.arrival_date <= %s AND t.departure_date >= %s"]
        args += [local_today, local_today]
        order = "t.arrival_date ASC,t.id"
    elif kind == "historical":
        where += ["t.intent <> 'Cancelled' AND t.departure_date < %s"]
        args.append(local_today)
        order = "t.departure_date DESC,t.id"
    elif kind == "cancelled":
        where += ["t.intent = 'Cancelled'"]
        order = "t.updated_at DESC,t.id"
    elif kind == "undated":
        where += ["t.arrival_date IS NULL AND t.intent <> 'Cancelled'"]
        order = "t.created_at DESC,t.id"
    else:
        order = "t.created_at DESC,t.id"
    if year is not None:
        where += ["t.arrival_date >= %s AND t.arrival_date < %s"]
        args += [date(year, 1, 1), date(year + 1, 1, 1)]
    with transaction() as cur:
        page = _page(cur, TRIP_FROM,
                     " AND ".join(where), args, order, limit, offset, TRIP_COLUMNS)
    page["items"] = [present_trip(x, local_today) for x in page["items"]]
    return page


def create_campground(user_id, values):
    with transaction() as cur:
        return _insert(cur, "adventures_campgrounds", {"user_id": user_id, **values})


def get_campground_access(cur, user_id, campground_id):
    return _one(cur, """SELECT c.* FROM public.adventures_campgrounds c
        WHERE c.id=%s AND (c.user_id=%s OR EXISTS (
          SELECT 1 FROM public.adventures_trips t
          WHERE (t.campground_id=c.id OR EXISTS
            (SELECT 1 FROM public.adventures_stays s WHERE s.trip_id=t.id AND s.campground_id=c.id))
          AND """ + READABLE_TRIP + "))", (campground_id,user_id,user_id,user_id), "Campground not found")


def get_campground(user_id, campground_id):
    with transaction() as cur:
        return get_campground_access(cur, user_id, campground_id)


def update_campground(user_id, campground_id, values):
    with transaction() as cur:
        assert_campground(cur, user_id, campground_id)
        return _update(cur, "adventures_campgrounds", values, "user_id=%s AND id=%s", (user_id, campground_id))


def delete_campground(user_id, campground_id):
    with transaction() as cur:
        assert_campground(cur, user_id, campground_id, "UPDATE")
        cur.execute("SELECT 1 FROM public.adventures_trips WHERE user_id=%s AND campground_id=%s LIMIT 1", (user_id, campground_id))
        if cur.fetchone():
            raise Conflict("Campground is referenced by trips")
        cur.execute("SELECT 1 FROM public.adventures_stays WHERE user_id=%s AND campground_id=%s LIMIT 1", (user_id, campground_id))
        if cur.fetchone():
            raise Conflict("Campground is referenced by stays")
        _delete(cur, "adventures_campgrounds", "user_id=%s AND id=%s", (user_id, campground_id))


def list_campgrounds(user_id, limit, offset):
    with transaction() as cur:
        return _page(cur, "FROM public.adventures_campgrounds", "user_id=%s", [user_id], "name,id", limit, offset)


def _stay(cur, trip_id, stay_id):
    return _one(cur, STAY_SELECT + " WHERE s.trip_id=%s AND s.id=%s",
                (trip_id, stay_id), "Stay not found")


def _check_stay_dates(cur, trip_id, values, excluding=None):
    dates_valid(values.get("arrival_date"), values.get("departure_date"))
    arrival, departure = values.get("arrival_date"), values.get("departure_date")
    if arrival is None or arrival == departure:
        return
    cur.execute("""SELECT 1 FROM public.adventures_stays WHERE trip_id=%s AND id IS DISTINCT FROM %s
        AND arrival_date IS NOT NULL AND arrival_date<departure_date
        AND daterange(arrival_date,departure_date,'[)') && daterange(%s::date,%s::date,'[)') LIMIT 1""",
        (trip_id, excluding, arrival, departure))
    if cur.fetchone():
        raise Conflict("Campground stays have conflicting overnight dates")


def _project_legacy_stay(cur, user_id, trip_id):
    cur.execute("SELECT * FROM public.adventures_trips WHERE user_id=%s AND id=%s", (user_id, trip_id))
    current = cur.fetchone()
    if current["campground_id"] is None and (
            current["electricity"] != "unknown" or
            any(current[key] is not None for key in RESERVATION_FIELDS)):
        # Reservation-only legacy records cannot be attached to an existing campground.
        return
    cur.execute("SELECT * FROM public.adventures_stays WHERE trip_id=%s ORDER BY " + STAY_ORDER + " LIMIT 1", (trip_id,))
    stay = cur.fetchone()
    values = {key: (stay[key] if stay else ("unknown" if key == "electricity" else None)) for key in STAY_FIELDS}
    _update(cur, "adventures_trips", values, "user_id=%s AND id=%s", (user_id, trip_id))


def list_stays(user_id, trip_id, limit=100, offset=0):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        return _page(cur, "FROM public.adventures_stays s JOIN public.adventures_campgrounds c ON c.id=s.campground_id",
                     "s.trip_id=%s", [trip_id], "s." + STAY_ORDER.replace(",", ",s."), limit, offset,
                     "s.*,c.name AS campground_name")


def get_stay(user_id, trip_id, stay_id):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        return _stay(cur, trip_id, stay_id)


def create_stay(user_id, trip_id, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=True)
        assert_campground(cur, user_id, values["campground_id"], "KEY SHARE")
        _check_stay_dates(cur, trip_id, values)
        row = _insert(cur, "adventures_stays", {"user_id": user_id, "trip_id": trip_id, **values})
        _project_legacy_stay(cur, user_id, trip_id)
        return _stay(cur, trip_id, row["id"])


def update_stay(user_id, trip_id, stay_id, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=True)
        current = _stay(cur, trip_id, stay_id)
        if "campground_id" in values:
            if values["campground_id"] is None:
                raise ValueError("campground_id cannot be null")
            assert_campground(cur, user_id, values["campground_id"], "KEY SHARE")
        dates = {key: values.get(key, current[key]) for key in ("arrival_date", "departure_date")}
        _check_stay_dates(cur, trip_id, dates, stay_id)
        _update(cur, "adventures_stays", values, "trip_id=%s AND id=%s", (trip_id, stay_id))
        _project_legacy_stay(cur, user_id, trip_id)
        return _stay(cur, trip_id, stay_id)


def delete_stay(user_id, trip_id, stay_id):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=True)
        _delete(cur, "adventures_stays", "trip_id=%s AND id=%s", (trip_id, stay_id))
        _project_legacy_stay(cur, user_id, trip_id)


def get_stay_rating(user_id, trip_id, stay_id):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        _stay(cur, trip_id, stay_id)
        cur.execute("SELECT * FROM public.adventures_stay_ratings WHERE stay_id=%s", (stay_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def upsert_stay_rating(user_id, trip_id, stay_id, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=True)
        _stay(cur, trip_id, stay_id)
        columns = list(values)
        if columns:
            cur.execute("INSERT INTO public.adventures_stay_ratings(stay_id," + ",".join(columns) +
                        ") VALUES (%s," + ",".join(["%s"] * len(columns)) + ") ON CONFLICT (stay_id) DO UPDATE SET " +
                        ",".join(c + "=EXCLUDED." + c for c in columns) + ",updated_at=now()", (stay_id, *values.values()))
        else:
            cur.execute("INSERT INTO public.adventures_stay_ratings(stay_id) VALUES (%s) ON CONFLICT DO NOTHING", (stay_id,))
        row = _one(cur, "SELECT * FROM public.adventures_stay_ratings WHERE stay_id=%s", (stay_id,))
        cur.execute("SELECT count(*) AS count FROM public.adventures_stays WHERE trip_id=%s", (trip_id,))
        if cur.fetchone()["count"] == 1:
            fields = ("overall", "campsite_quality", "facilities", "activities", "family_friendliness", "would_return", "review")
            cur.execute("INSERT INTO public.adventures_ratings(trip_id," + ",".join(fields) +
                        ") VALUES (" + ",".join(["%s"] * (len(fields) + 1)) + ") ON CONFLICT (trip_id) DO UPDATE SET " +
                        ",".join(field + "=EXCLUDED." + field for field in fields) + ",updated_at=now()",
                        (trip_id, *(row[field] for field in fields)))
        return row


def campground_visits(user_id, campground_id, limit, offset):
    local_today = today()
    with transaction() as cur:
        get_campground_access(cur, user_id, campground_id)
        page = _page(cur, "FROM public.adventures_trips t LEFT JOIN public.adventures_campgrounds c ON c.id=t.campground_id",
                     READABLE_TRIP + " AND t.campground_id=%s AND t.intent<>'Cancelled' AND t.departure_date<%s",
                     [user_id, user_id, campground_id, local_today], "t.arrival_date DESC,t.id", limit, offset, TRIP_COLUMNS)
        visits = []
        for trip in page["items"]:
            cur.execute("""SELECT r.* FROM public.adventures_stays s
                JOIN public.adventures_stay_ratings r ON r.stay_id=s.id
                WHERE s.trip_id=%s AND s.campground_id=%s
                AND (SELECT count(*) FROM public.adventures_stays WHERE trip_id=s.trip_id)=1""",
                (trip["id"], campground_id))
            rating = cur.fetchone()
            # The legacy wire model identifies ratings by trip, while attribution
            # comes exclusively from the surviving campground stay.
            if rating:
                rating = {**dict(rating), "trip_id": trip["id"]}
            visits.append({"trip": present_trip(trip, local_today), "rating": rating})
        cur.execute("""SELECT avg(r.overall) AS average,count(r.overall) AS count FROM public.adventures_trips t
            JOIN public.adventures_stays s ON s.trip_id=t.id AND s.campground_id=t.campground_id
            JOIN public.adventures_stay_ratings r ON r.stay_id=s.id
            WHERE """ + READABLE_TRIP + """ AND t.campground_id=%s AND t.intent<>'Cancelled' AND t.departure_date<%s
            AND (SELECT count(*) FROM public.adventures_stays s WHERE s.trip_id=t.id)=1""",
            (user_id, user_id, campground_id, local_today))
        aggregate = cur.fetchone()
    return {"visits": {**page, "items": visits}, "overall_average": aggregate["average"], "overall_recorded_count": aggregate["count"]}


def campground_stay_visits(user_id, campground_id, limit, offset):
    local_today = today()
    with transaction() as cur:
        get_campground_access(cur, user_id, campground_id)
        page = _page(cur, "FROM public.adventures_stays s JOIN public.adventures_trips t ON t.id=s.trip_id",
                     READABLE_TRIP + " AND s.campground_id=%s AND t.intent<>'Cancelled' AND s.departure_date<%s",
                     [user_id, user_id, campground_id, local_today], "s.arrival_date DESC,s.id", limit, offset, "s.id,s.trip_id")
        visits = []
        for item in page["items"]:
            stay = _stay(cur, item["trip_id"], item["id"])
            trip = assert_trip_read(cur, user_id, stay["trip_id"])
            cur.execute("SELECT * FROM public.adventures_stay_ratings WHERE stay_id=%s", (stay["id"],))
            rating = cur.fetchone()
            visits.append({"trip": present_trip(trip, local_today), "stay": stay,
                           "rating": dict(rating) if rating else None})
        cur.execute("""SELECT avg(r.overall) AS average,count(r.overall) AS count
            FROM public.adventures_stays s JOIN public.adventures_trips t ON t.id=s.trip_id
            JOIN public.adventures_stay_ratings r ON r.stay_id=s.id
            WHERE """ + READABLE_TRIP + """ AND s.campground_id=%s AND t.intent<>'Cancelled' AND s.departure_date<%s""",
            (user_id, user_id, campground_id, local_today))
        aggregate = cur.fetchone()
    return {"visits": {**page, "items": visits}, "overall_average": aggregate["average"],
            "overall_recorded_count": aggregate["count"]}


def calendar(user_id, start, end):
    if end < start or (end - start).days > 366:
        raise ValueError("Calendar range must be ordered and at most 367 inclusive days")
    local_today = today()
    with transaction() as cur:
        cur.execute(TRIP_SELECT + " WHERE " + READABLE_TRIP + " AND t.arrival_date<=%s AND t.departure_date>=%s ORDER BY t.arrival_date,t.id LIMIT 1000", (user_id, user_id, end, start))
        rows = [dict(row) for row in cur.fetchall()]
    if len(rows) == 1000:
        raise Conflict("Calendar period contains too many trips; request a shorter range")
    fields = ("id", "title", "arrival_date", "departure_date", "intent", "state", "destination", "campground_name", "cover_photo_id")
    return [{k: present_trip(row, local_today)[k] for k in fields} for row in rows]


def _nights_in_window(intervals, start, end):
    """Count calendar nights in the union of half-open trip and stay ranges."""
    clipped = sorted((max(arrival, start), min(departure, end))
                     for arrival, departure in intervals
                     if arrival is not None and departure is not None
                     and arrival < end and departure > start and arrival < departure)
    total = 0
    last_end = start
    for arrival, departure in clipped:
        if departure > last_end:
            total += (departure - max(arrival, last_end)).days
            last_end = departure
    return total


def _rolling_summaries(cur, user_id, local_today):
    past_start = local_today - relativedelta(months=12)
    future_end = local_today + relativedelta(months=12)
    cur.execute("""SELECT t.id,t.arrival_date,t.departure_date,t.intent,t.destination,t.campground_id,
            s.campground_id AS stay_campground_id,s.arrival_date AS stay_arrival_date,
            s.departure_date AS stay_departure_date
        FROM public.adventures_trips t LEFT JOIN public.adventures_stays s ON s.trip_id=t.id
        WHERE """ + READABLE_TRIP + """ AND t.intent<>'Cancelled' AND (
            (t.arrival_date<%s AND t.departure_date>=%s) OR
            EXISTS (SELECT 1 FROM public.adventures_stays ws WHERE ws.trip_id=t.id
                AND ws.arrival_date<%s AND ws.departure_date>=%s))
        ORDER BY t.id""",
        (user_id, user_id, future_end, past_start, future_end, past_start))
    trips = {}
    for row in cur.fetchall():
        trip = trips.setdefault(row["id"], {"row": row, "stays": []})
        if row["stay_campground_id"] is not None:
            trip["stays"].append((row["stay_campground_id"], row["stay_arrival_date"],
                                  row["stay_departure_date"]))

    completed = planned = booked = considering = past_nights = future_nights = 0
    visited = set()
    destinations = set()
    next_arrival = None
    for trip in trips.values():
        row = trip["row"]
        arrival, departure = row["arrival_date"], row["departure_date"]
        intervals = [(arrival, departure)] + [(a, d) for _, a, d in trip["stays"]]
        past_nights += _nights_in_window(intervals, past_start, local_today)
        future_nights += _nights_in_window(intervals, local_today, future_end)
        if departure is not None and past_start <= departure < local_today:
            completed += 1
        for campground_id, stay_arrival, stay_departure in trip["stays"]:
            if (stay_arrival is not None and stay_arrival < local_today
                    and past_start <= stay_departure < local_today):
                visited.add(campground_id)
        if arrival is None or not local_today <= arrival < future_end:
            continue
        if row["intent"] == "Planned":
            planned += 1
        elif row["intent"] == "Booked":
            booked += 1
        elif row["intent"] == "Considering":
            considering += 1
        if next_arrival is None or arrival < next_arrival:
            next_arrival = arrival
        campgrounds = {campground_id for campground_id, stay_arrival, stay_departure in trip["stays"]
                       if stay_arrival is None or (stay_arrival < future_end and stay_departure >= local_today)}
        if campgrounds:
            destinations.update(("campground", value) for value in campgrounds)
        elif row["campground_id"] is not None:
            destinations.add(("campground", row["campground_id"]))
        elif row["destination"] and row["destination"].strip():
            destinations.add(("text", " ".join(row["destination"].split()).casefold()))
    return (
        {"start_date": past_start, "end_date": local_today, "adventures_completed": completed,
         "nights_away": past_nights, "unique_campgrounds_visited": len(visited)},
        {"start_date": local_today, "end_date": future_end, "planned_adventures": planned,
         "booked_adventures": booked, "adventures_under_consideration": considering,
         "nights_planned": future_nights, "unique_destinations_planned": len(destinations),
         "days_until_next_adventure": (next_arrival - local_today).days if next_arrival else None},
    )


def dashboard(user_id, year, upcoming_limit):
    local_today = today()
    if year is None:
        year = local_today.year
    with transaction() as cur:
        cur.execute(TRIP_SELECT + " WHERE " + READABLE_TRIP + " AND t.intent<>'Cancelled' AND t.arrival_date>%s ORDER BY t.arrival_date,t.id LIMIT %s", (user_id, user_id, local_today, upcoming_limit))
        upcoming = [present_trip(dict(x), local_today) for x in cur.fetchall()]
        cur.execute(TRIP_SELECT + " WHERE " + READABLE_TRIP + " AND t.intent<>'Cancelled' AND t.arrival_date<=%s AND t.departure_date>=%s ORDER BY t.arrival_date,t.id", (user_id, user_id, local_today, local_today))
        active = [present_trip(dict(x), local_today) for x in cur.fetchall()]
        cur.execute("""SELECT count(*) AS total_planned,
            count(*) FILTER (WHERE t.arrival_date>%s) AS upcoming,
            count(*) FILTER (WHERE t.arrival_date<=%s AND t.departure_date>=%s) AS active,
            count(*) FILTER (WHERE t.departure_date<%s) AS completed,
            coalesce(sum(t.departure_date-t.arrival_date) FILTER (WHERE t.departure_date>=%s),0) AS planned_nights,
            coalesce(sum(t.departure_date-t.arrival_date) FILTER (WHERE t.departure_date<%s),0) AS completed_nights,
            (SELECT count(DISTINCT s.campground_id) FROM public.adventures_stays s
             JOIN public.adventures_trips st ON st.id=s.trip_id
             WHERE (st.user_id=%s OR EXISTS (SELECT 1 FROM public.adventures_trip_attendees a
                 WHERE a.trip_id=st.id AND a.user_id=%s))
             AND st.intent<>'Cancelled' AND s.departure_date<%s
             AND s.arrival_date>=%s AND s.arrival_date<%s) AS distinct_visited_campgrounds
            FROM public.adventures_trips t WHERE """ + READABLE_TRIP + """ AND t.intent<>'Cancelled'
            AND t.arrival_date>=%s AND t.arrival_date<%s""",
            (local_today,local_today,local_today,local_today,local_today,local_today,
             user_id,user_id,local_today,date(year,1,1),date(year+1,1,1),
             user_id,user_id,date(year,1,1),date(year+1,1,1)))
        summary = {"year": year, **dict(cur.fetchone())}
        looking_back, looking_ahead = _rolling_summaries(cur, user_id, local_today)
    return {"next_trip": upcoming[0] if upcoming else None, "active": active, "upcoming": upcoming,
            "summary": summary, "looking_back": looking_back, "looking_ahead": looking_ahead}


def list_child(user_id, trip_id, table, order, limit=100, offset=0):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        return _page(cur, "FROM public." + table, "trip_id=%s", [trip_id], order, limit, offset)


def create_child(user_id, trip_id, table, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        return _insert(cur, table, {"trip_id": trip_id, **values})


def get_child(user_id, trip_id, table, child_id):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        return _one(cur, "SELECT * FROM public." + table + " WHERE trip_id=%s AND id=%s", (trip_id, child_id))


def update_child(user_id, trip_id, table, child_id, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        return _update(cur, table, values, "trip_id=%s AND id=%s", (trip_id, child_id))


def delete_child(user_id, trip_id, table, child_id):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        _delete(cur, table, "trip_id=%s AND id=%s", (trip_id, child_id))


def list_template(user_id, limit=200, offset=0):
    with transaction() as cur:
        page = _page(cur, "FROM public.adventures_template_items", "user_id=%s", [user_id], "category,display_order,id", limit, offset)
    for item in page["items"]:
        item["completed"] = False
    return page


def create_template_item(user_id, values):
    with transaction() as cur:
        row = _insert(cur, "adventures_template_items", {"user_id": user_id, **values})
    return {**row, "completed": False}


def get_template_item(user_id, item_id):
    with transaction() as cur:
        row = _one(cur, "SELECT * FROM public.adventures_template_items WHERE user_id=%s AND id=%s", (user_id, item_id))
    return {**row, "completed": False}


def update_template_item(user_id, item_id, values):
    with transaction() as cur:
        row = _update(cur, "adventures_template_items", values, "user_id=%s AND id=%s", (user_id, item_id))
    return {**row, "completed": False}


def delete_template_item(user_id, item_id):
    with transaction() as cur:
        _delete(cur, "adventures_template_items", "user_id=%s AND id=%s", (user_id, item_id))


def instantiate_checklist(user_id, trip_id):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=True)
        cur.execute("INSERT INTO public.adventures_trip_checklists(trip_id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING trip_id", (trip_id,))
        if cur.fetchone():
            cur.execute("""INSERT INTO public.adventures_trip_items(trip_id,text,category,display_order,notes)
                SELECT %s,text,category,display_order,notes FROM public.adventures_template_items WHERE user_id=%s ORDER BY category,display_order,id""", (trip_id,user_id))
    return get_checklist(user_id, trip_id)


def get_checklist(user_id, trip_id):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        cur.execute("SELECT 1 FROM public.adventures_trip_checklists WHERE trip_id=%s", (trip_id,))
        instantiated = bool(cur.fetchone())
        cur.execute("SELECT * FROM public.adventures_trip_items WHERE trip_id=%s ORDER BY category,display_order,id", (trip_id,))
        items = [dict(x) for x in cur.fetchall()]
    count = sum(bool(x["completed"]) for x in items)
    return {"instantiated": instantiated, "items": items, "completed_count": count,
            "total_count": len(items), "percent": round(100 * count / len(items)) if items else 0}


def create_trip_item(user_id, trip_id, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        cur.execute("SELECT 1 FROM public.adventures_trip_checklists WHERE trip_id=%s", (trip_id,))
        if not cur.fetchone():
            raise Conflict("Instantiate the trip checklist first")
        return _insert(cur, "adventures_trip_items", {"trip_id": trip_id, **values})


def reset_checklist(user_id, trip_id):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        cur.execute("UPDATE public.adventures_trip_items SET completed=false,updated_at=now() WHERE trip_id=%s", (trip_id,))
    return get_checklist(user_id, trip_id)


def get_singleton(user_id, trip_id, table):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        cur.execute("SELECT * FROM public." + table + " WHERE trip_id=%s", (trip_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def upsert_singleton(user_id, trip_id, table, values):
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id, lock=table == "adventures_ratings")
        columns = list(values)
        if not columns:
            cur.execute("INSERT INTO public." + table + "(trip_id) VALUES (%s) ON CONFLICT DO NOTHING", (trip_id,))
        else:
            cur.execute("INSERT INTO public." + table + "(trip_id," + ",".join(columns) + ") VALUES (%s," + ",".join(["%s"]*len(columns)) + ") ON CONFLICT (trip_id) DO UPDATE SET " + ",".join(c + "=EXCLUDED." + c for c in columns) + ",updated_at=now()", (trip_id, *values.values()))
        row = _one(cur, "SELECT * FROM public." + table + " WHERE trip_id=%s", (trip_id,))
        if table == "adventures_ratings":
            cur.execute("SELECT id FROM public.adventures_stays WHERE trip_id=%s", (trip_id,))
            stays = cur.fetchall()
            if len(stays) == 1:
                cur.execute("""INSERT INTO public.adventures_stay_ratings
                    (stay_id,overall,campsite_quality,facilities,activities,family_friendliness,would_return,review)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (stay_id) DO UPDATE SET
                    overall=EXCLUDED.overall,campsite_quality=EXCLUDED.campsite_quality,
                    facilities=EXCLUDED.facilities,activities=EXCLUDED.activities,
                    family_friendliness=EXCLUDED.family_friendliness,would_return=EXCLUDED.would_return,
                    review=EXCLUDED.review,updated_at=now()""",
                    (stays[0]["id"], *(row[k] for k in ("overall", "campsite_quality", "facilities",
                      "activities", "family_friendliness", "would_return", "review"))))
        return row


def _memory_photos(cur, trip_id, memory_id, photo_ids):
    if photo_ids is None:
        return
    if len(set(photo_ids)) != len(photo_ids):
        raise ValueError("Duplicate photo IDs")
    if photo_ids:
        cur.execute("SELECT id FROM public.adventures_photos WHERE trip_id=%s AND id=ANY(%s::uuid[])", (trip_id, [str(x) for x in photo_ids]))
        if len(cur.fetchall()) != len(photo_ids):
            raise NotFound("Memory photo not found in trip")
    cur.execute("DELETE FROM public.adventures_memory_photos WHERE memory_id=%s", (memory_id,))
    for photo_id in photo_ids:
        cur.execute("INSERT INTO public.adventures_memory_photos(trip_id,memory_id,photo_id) VALUES (%s,%s,%s)", (trip_id,memory_id,photo_id))


def _present_memory(cur, row):
    cur.execute("SELECT photo_id FROM public.adventures_memory_photos WHERE memory_id=%s ORDER BY photo_id", (row["id"],))
    return {**dict(row), "photo_ids": [x["photo_id"] for x in cur.fetchall()]}


def create_memory(user_id, trip_id, values):
    photos = values.pop("photo_ids", [])
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        row = _insert(cur, "adventures_memories", {"trip_id": trip_id, **values})
        _memory_photos(cur, trip_id, row["id"], photos)
        return _present_memory(cur, row)


def update_memory(user_id, trip_id, memory_id, values):
    photo_ids_supplied = "photo_ids" in values
    photos = values.pop("photo_ids", None)
    if photo_ids_supplied and photos is None:
        photos = []
    with transaction() as cur:
        assert_trip(cur, user_id, trip_id)
        row = _update(cur, "adventures_memories", values, "trip_id=%s AND id=%s", (trip_id, memory_id))
        _memory_photos(cur, trip_id, memory_id, photos)
        return _present_memory(cur, row)


def list_memories(user_id, trip_id, limit, offset):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        page = _page(cur, "FROM public.adventures_memories", "trip_id=%s", [trip_id], "memory_date DESC NULLS LAST,created_at DESC,id", limit, offset)
        page["items"] = [_present_memory(cur, x) for x in page["items"]]
        return page


def get_memory(user_id, trip_id, memory_id):
    with transaction() as cur:
        assert_trip_read(cur, user_id, trip_id)
        return _present_memory(cur, _one(cur, "SELECT * FROM public.adventures_memories WHERE trip_id=%s AND id=%s", (trip_id,memory_id)))
