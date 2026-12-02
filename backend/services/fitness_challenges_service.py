"""Challenge persistence and object access. Every object query is scoped to a challenge."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from psycopg2.extras import RealDictCursor

from backend.database.database import get_db_conn, put_db_conn
from backend.services.fitness_service import current_fitness_date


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


def _one(cur, sql, params, message="Challenge not found"):
    cur.execute(sql, params)
    row = cur.fetchone()
    if row is None:
        raise NotFound(message)
    return dict(row)


def assert_challenge(cur, challenge_id, user_id, admin=False):
    return _one(cur, """
        SELECT c.* FROM public.fitness_challenges c
        WHERE c.id=%s AND (%s OR EXISTS (
            SELECT 1 FROM public.fitness_challenge_memberships m
            WHERE m.challenge_id=c.id AND m.user_id=%s))
        """, (challenge_id, admin, user_id))


def assert_entry(cur, challenge_id, entry_id, user_id, admin=False, owner=False):
    assert_challenge(cur, challenge_id, user_id, admin)
    return _one(cur, """
        SELECT e.* FROM public.fitness_challenge_entries e
        WHERE e.challenge_id=%s AND e.id=%s AND (%s=false OR e.user_id=%s)
        """, (challenge_id, entry_id, owner, user_id), "Entry not found")


def _validate_members(cur, ids):
    ids = list(dict.fromkeys(str(value) for value in ids))
    if not ids:
        raise Conflict("At least one participant is required")
    cur.execute("SELECT id FROM public.remihub_users WHERE id = ANY(%s::uuid[]) AND is_active", (ids,))
    if len(cur.fetchall()) != len(ids):
        raise Conflict("Participants must be active enrolled RemiHub users")
    return ids


def create(values, participants):
    with transaction() as cur:
        ids = _validate_members(cur, participants)
        row = _one(cur, """
            INSERT INTO public.fitness_challenges
                (name, description, challenge_type, activity, start_date, deadline, target_distance_miles)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """, (values["name"], values.get("description"), values["challenge_type"],
                  values["activity"], values["start_date"], values["deadline"],
                  values["target_distance_miles"]))
        cur.executemany("INSERT INTO public.fitness_challenge_memberships(challenge_id,user_id) VALUES (%s,%s)",
                        [(row["id"], member) for member in ids])
    return row


def update(challenge_id, values):
    if any(value is None for key, value in values.items() if key != "description"):
        raise Conflict("Required challenge fields cannot be cleared")
    with transaction() as cur:
        original = _one(cur, "SELECT * FROM public.fitness_challenges WHERE id=%s FOR UPDATE", (challenge_id,))
        merged = {**original, **values}
        if merged["deadline"] < merged["start_date"]:
            raise Conflict("Deadline must be on or after start date")
        if "start_date" in values or "deadline" in values:
            cur.execute("""SELECT 1 FROM public.fitness_challenge_entries
                WHERE challenge_id=%s AND (activity_date<%s OR activity_date>%s) LIMIT 1""",
                (challenge_id, merged["start_date"], merged["deadline"]))
            if cur.fetchone():
                raise Conflict("Challenge dates must include existing activities")
        if "challenge_type" in values and values["challenge_type"] != original["challenge_type"]:
            raise Conflict("Challenge type cannot change after creation")
        if not values:
            return original
        columns = list(values)
        assignments = ", ".join(f"{column}=%s" for column in columns)
        return _one(cur, f"UPDATE public.fitness_challenges SET {assignments},updated_at=now() WHERE id=%s RETURNING *",
                    [values[column] for column in columns] + [challenge_id])


def replace_participants(challenge_id, participants):
    with transaction() as cur:
        assert_challenge(cur, challenge_id, "", True)
        ids = _validate_members(cur, participants)
        cur.execute("DELETE FROM public.fitness_challenge_memberships WHERE challenge_id=%s AND NOT (user_id = ANY(%s::uuid[]))",
                    (challenge_id, ids))
        cur.executemany("""INSERT INTO public.fitness_challenge_memberships(challenge_id,user_id)
                           VALUES (%s,%s) ON CONFLICT DO NOTHING""",
                        [(challenge_id, member) for member in ids])
    return detail(challenge_id, "", True)


def list_challenges(user_id, admin=False):
    with transaction() as cur:
        cur.execute("""SELECT c.* FROM public.fitness_challenges c
            WHERE %s OR EXISTS (SELECT 1 FROM public.fitness_challenge_memberships m
                WHERE m.challenge_id=c.id AND m.user_id=%s)
            ORDER BY c.start_date DESC,c.id""", (admin, user_id))
        rows = [dict(row) for row in cur.fetchall()]
        today = current_fitness_date()
        by_id = {row["id"]: row for row in rows}
        for row in rows:
            row["status"] = "upcoming" if today < row["start_date"] else "completed" if today > row["deadline"] else "active"
            row["participants"] = []
        if rows:
            cur.execute("""SELECT m.challenge_id,u.id AS user_id,u.display_name,u.email,
                    COALESCE(sum(e.distance_miles),0) AS total_distance_miles
                FROM public.fitness_challenge_memberships m
                JOIN public.remihub_users u ON u.id=m.user_id
                LEFT JOIN public.fitness_challenge_entries e ON e.challenge_id=m.challenge_id AND e.user_id=m.user_id
                WHERE m.challenge_id=ANY(%s::uuid[]) GROUP BY m.challenge_id,u.id
                ORDER BY m.challenge_id,lower(u.email)""", ([str(row["id"]) for row in rows],))
            for member in cur.fetchall():
                challenge = by_id[member["challenge_id"]]
                challenge["participants"].append(_progress(member, challenge, today))
        return rows


def _progress(record, challenge, today):
    row = dict(record)
    row.pop("challenge_id", None)
    total = row["total_distance_miles"]
    target = challenge["target_distance_miles"]
    remaining = max(Decimal("0"), target - total)
    days = max(0, (challenge["deadline"] - max(today, challenge["start_date"])).days + 1)
    row.update(percent_complete=round(total * 100 / target, 1), remaining_miles=remaining,
               average_daily_miles_needed=(round(remaining / days, 2) if days else
                                           Decimal("0") if remaining == 0 else None))
    return row


def detail(challenge_id, user_id, admin=False):
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id, admin)
        cur.execute("""SELECT u.id AS user_id,u.display_name,u.email,
                COALESCE(sum(e.distance_miles),0) AS total_distance_miles
            FROM public.fitness_challenge_memberships m
            JOIN public.remihub_users u ON u.id=m.user_id
            LEFT JOIN public.fitness_challenge_entries e ON e.challenge_id=m.challenge_id AND e.user_id=m.user_id
            WHERE m.challenge_id=%s GROUP BY u.id ORDER BY lower(u.email)""", (challenge_id,))
        today = current_fitness_date()
        challenge["participants"] = [_progress(record, challenge, today) for record in cur.fetchall()]
        challenge["status"] = "upcoming" if today < challenge["start_date"] else "completed" if today > challenge["deadline"] else "active"
        return challenge


def list_entries(challenge_id, user_id, admin=False, limit=50, offset=0):
    with transaction() as cur:
        assert_challenge(cur, challenge_id, user_id, admin)
        cur.execute("""SELECT e.*,u.display_name,u.email FROM public.fitness_challenge_entries e
            JOIN public.remihub_users u ON u.id=e.user_id WHERE e.challenge_id=%s
            ORDER BY e.activity_date DESC,e.created_at DESC,e.id DESC LIMIT %s OFFSET %s""",
                    (challenge_id, limit, offset))
        entries = [dict(row) for row in cur.fetchall()]
        if entries:
            cur.execute("""SELECT id,entry_id,uploaded_at FROM public.fitness_challenge_photos
                WHERE entry_id=ANY(%s::uuid[]) ORDER BY uploaded_at,id""", ([str(row["id"]) for row in entries],))
            photos = {}
            for photo in cur.fetchall():
                base = f"/fitness-challenges/{challenge_id}/entries/{photo['entry_id']}/photos/{photo['id']}"
                photos.setdefault(photo["entry_id"], []).append({"id": photo["id"], "thumbnail_url": base + "/thumbnail", "original_url": base + "/original"})
            for entry in entries:
                entry["photos"] = photos.get(entry["id"], [])
        return entries


def create_entry(challenge_id, user_id, values):
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id)
        if not challenge["start_date"] <= values["activity_date"] <= challenge["deadline"]:
            raise Conflict("Activity date must be within challenge dates")
        return _one(cur, """INSERT INTO public.fitness_challenge_entries
            (challenge_id,user_id,activity_date,distance_miles,duration_seconds,notes)
            VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
            (challenge_id,user_id,values["activity_date"],values["distance_miles"],values.get("duration_seconds"),values.get("notes")))


def update_entry(challenge_id, entry_id, user_id, values):
    if any(values.get(key) is None for key in ("activity_date", "distance_miles") if key in values):
        raise Conflict("Activity date and distance cannot be cleared")
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id)
        entry = assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
        if "activity_date" in values and not challenge["start_date"] <= values["activity_date"] <= challenge["deadline"]:
            raise Conflict("Activity date must be within challenge dates")
        if not values:
            return entry
        columns = list(values)
        assignments = ", ".join(f"{column}=%s" for column in columns)
        return _one(cur, f"UPDATE public.fitness_challenge_entries SET {assignments},updated_at=now() WHERE id=%s RETURNING *",
                    [values[column] for column in columns] + [entry_id])


def delete_entry(challenge_id, entry_id, user_id):
    with transaction() as cur:
        assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
        cur.execute("""INSERT INTO public.fitness_challenge_photo_cleanup(storage_key)
            SELECT storage_key FROM public.fitness_challenge_photos WHERE entry_id=%s ON CONFLICT DO NOTHING""", (entry_id,))
        cur.execute("DELETE FROM public.fitness_challenge_entries WHERE id=%s", (entry_id,))
