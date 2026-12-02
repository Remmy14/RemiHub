"""Challenge persistence and object access. Every object query is scoped to a challenge."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, timedelta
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


def _public_challenge(row):
    result = dict(row)
    if result["challenge_type"] in ("weekly_workouts", "percentage_weight_loss"):
        result["activity"] = None
        result["target_distance_miles"] = None
    return result


def _public_entry(row, challenge_type):
    result = dict(row)
    if challenge_type == "weekly_workouts":
        result["distance_miles"] = None
    return result


def assert_challenge(cur, challenge_id, user_id, admin=False):
    if admin:
        return _one(cur, "SELECT c.* FROM public.fitness_challenges c WHERE c.id=%s", (challenge_id,))
    return _one(cur, """
        SELECT c.* FROM public.fitness_challenges c
        WHERE c.id=%s AND EXISTS (
            SELECT 1 FROM public.fitness_challenge_memberships m
            WHERE m.challenge_id=c.id AND m.user_id=%s)
        """, (challenge_id, user_id))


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
                (name, description, challenge_type, activity, activity_description, start_date, deadline,
                 target_distance_miles, required_workouts_per_week, weekly_checkin_day, target_weight_loss_percent)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """, (values["name"], values.get("description"), values["challenge_type"],
                  "Workout" if values["challenge_type"] == "weekly_workouts" else "Weight check-in" if values["challenge_type"] == "percentage_weight_loss" else values["activity"],
                  values.get("activity_description"), values["start_date"], values["deadline"],
                  Decimal("1") if values["challenge_type"] != "cumulative_distance" else values["target_distance_miles"],
                  values.get("required_workouts_per_week"), values.get("weekly_checkin_day"), values.get("target_weight_loss_percent")))
        cur.executemany("INSERT INTO public.fitness_challenge_memberships(challenge_id,user_id) VALUES (%s,%s)",
                        [(row["id"], member) for member in ids])
    return _public_challenge(row)


def update(challenge_id, values):
    with transaction() as cur:
        original = _one(cur, "SELECT * FROM public.fitness_challenges WHERE id=%s FOR UPDATE", (challenge_id,))
        merged = {**original, **values}
        if any(merged[key] is None for key in ("name", "start_date", "deadline")):
            raise Conflict("Required challenge fields cannot be cleared")
        if original["challenge_type"] == "cumulative_distance":
            if merged["activity"] is None or merged["target_distance_miles"] is None or merged["required_workouts_per_week"] is not None or merged["activity_description"] is not None or merged.get("weekly_checkin_day") is not None or merged.get("target_weight_loss_percent") is not None:
                raise Conflict("Invalid distance challenge configuration")
        elif original["challenge_type"] == "weekly_workouts" and (merged["required_workouts_per_week"] is None or "activity" in values or "target_distance_miles" in values or "weekly_checkin_day" in values or "target_weight_loss_percent" in values):
            raise Conflict("Invalid weekly workout configuration")
        elif original["challenge_type"] == "percentage_weight_loss" and (merged.get("weekly_checkin_day") is None or any(key in values for key in ("activity", "activity_description", "target_distance_miles", "required_workouts_per_week"))):
            raise Conflict("Invalid weight challenge configuration")
        if merged["deadline"] < merged["start_date"]:
            raise Conflict("Deadline must be on or after start date")
        if "start_date" in values or "deadline" in values:
            cur.execute("""SELECT 1 FROM public.fitness_challenge_entries
                WHERE challenge_id=%s AND (activity_date<%s OR activity_date>%s) LIMIT 1""",
                (challenge_id, merged["start_date"], merged["deadline"]))
            if cur.fetchone():
                raise Conflict("Challenge dates must include existing activities")
            if original["challenge_type"] == "percentage_weight_loss":
                cur.execute("""SELECT 1 FROM public.fitness_challenge_weighins
                    WHERE challenge_id=%s AND (checkin_date<%s OR checkin_date>%s) LIMIT 1""",
                    (challenge_id, merged["start_date"], merged["deadline"]))
                if cur.fetchone():
                    raise Conflict("Challenge dates must include existing check-ins")
        if not values:
            return _public_challenge(original)
        columns = list(values)
        assignments = ", ".join(f"{column}=%s" for column in columns)
        return _public_challenge(_one(cur, f"UPDATE public.fitness_challenges SET {assignments},updated_at=now() WHERE id=%s RETURNING *",
                    [values[column] for column in columns] + [challenge_id]))


def replace_participants(challenge_id, participants):
    with transaction() as cur:
        assert_challenge(cur, challenge_id, None, True)
        ids = _validate_members(cur, participants)
        # Membership deletion cascades consent first. Clearing photo flags
        # afterwards keeps the lock order consistent with photo sharing and
        # prevents rejoining from restoring an earlier photo choice.
        cur.execute("DELETE FROM public.fitness_challenge_memberships WHERE challenge_id=%s AND NOT (user_id = ANY(%s::uuid[]))",
                    (challenge_id, ids))
        cur.execute("""UPDATE public.fitness_challenge_weighin_photos p SET share_photo=false
            FROM public.fitness_challenge_weighins w
            WHERE p.weighin_id=w.id AND p.challenge_id=%s
            AND NOT (w.user_id = ANY(%s::uuid[]))""", (challenge_id, ids))
        cur.executemany("""INSERT INTO public.fitness_challenge_memberships(challenge_id,user_id)
                           VALUES (%s,%s) ON CONFLICT DO NOTHING""",
                        [(challenge_id, member) for member in ids])
    return detail(challenge_id, None, True)


def list_challenges(user_id, admin=False):
    from backend.services import fitness_challenges_weight as weight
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
            row["today"] = today
            row["participants"] = []
        if rows:
            cur.execute("""SELECT m.challenge_id,u.id AS user_id,u.display_name,u.email,
                    COALESCE(sum(e.distance_miles),0) AS total_distance_miles
                FROM public.fitness_challenge_memberships m
                JOIN public.remihub_users u ON u.id=m.user_id
                LEFT JOIN public.fitness_challenge_entries e ON e.challenge_id=m.challenge_id AND e.user_id=m.user_id
                WHERE m.challenge_id=ANY(%s::uuid[]) GROUP BY m.challenge_id,u.id
                ORDER BY m.challenge_id,lower(u.email)""", ([str(row["id"]) for row in rows],))
            members = cur.fetchall()
            member_keys = {(str(member["challenge_id"]), str(member["user_id"])) for member in members}
            counts = _weekly_counts_for_challenges(cur, [row["id"] for row in rows if row["challenge_type"] == "weekly_workouts"])
            for member in members:
                challenge = by_id[member["challenge_id"]]
                if challenge["challenge_type"] == "percentage_weight_loss":
                    if admin or str(member["user_id"]) == str(user_id):
                        challenge["participants"].append({key: member[key] for key in ("user_id", "display_name", "email")})
                else:
                    challenge["participants"].append(_progress(member, challenge, today) if challenge["challenge_type"] == "cumulative_distance" else _weekly_progress(member, challenge, today, counts.get((challenge["id"], member["user_id"]), {}), False))
            for challenge in rows:
                if challenge["challenge_type"] == "percentage_weight_loss":
                    challenge["rankings"] = (weight.rankings(cur, challenge)
                        if (str(challenge["id"]), str(user_id)) in member_keys else [])
        return [_public_challenge(row) for row in rows]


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


def _weekly_counts_for_challenges(cur, challenge_ids):
    if not challenge_ids:
        return {}
    cur.execute("""SELECT challenge_id,user_id,activity_date,count(*) AS workouts
        FROM public.fitness_challenge_entries WHERE challenge_id=ANY(%s::uuid[])
        GROUP BY challenge_id,user_id,activity_date""", ([str(value) for value in challenge_ids],))
    counts = {}
    for row in cur.fetchall():
        counts.setdefault((row["challenge_id"], row["user_id"]), {})[row["activity_date"]] = row["workouts"]
    return counts


def _weekly_progress(record, challenge, today, daily_counts, include_history=True):
    """Completed weeks end after their last eligible local date; open weeks never enter streaks."""
    row = {key: value for key, value in dict(record).items() if key not in ("challenge_id", "total_distance_miles")}
    start, end = challenge["start_date"], challenge["deadline"]
    goal = challenge["required_workouts_per_week"]
    week_start = start - timedelta(days=start.weekday())
    history = []
    current = None
    total_workouts = sum(daily_counts.values())
    longest = streak = 0
    while week_start <= end and week_start <= today:
        week_end = week_start + timedelta(days=6)
        eligible_start, eligible_end = max(start, week_start), min(end, week_end)
        days = (eligible_end - eligible_start).days + 1
        required = max(1, (goal * days + 6) // 7)
        count = sum(amount for day, amount in daily_counts.items() if eligible_start <= day <= eligible_end)
        result = {"week_start": week_start, "week_end": week_end,
                  "eligible_start": eligible_start, "eligible_end": eligible_end,
                  "required_workouts": required, "workout_count": count,
                  "percent_complete": min(100, round(count * 100 / required, 1)),
                  "successful": count >= required and eligible_end < today}
        if eligible_end < today:
            history.append(result)
            streak = streak + 1 if result["successful"] else 0
            longest = max(longest, streak)
        elif eligible_start <= today <= eligible_end:
            current = result
        week_start += timedelta(days=7)
    successes = sum(result["successful"] for result in history)
    row.update(current_week=current, successful_weeks=successes,
               completed_weeks=len(history), success_percentage=round(successes * 100 / len(history), 1) if history else 0,
               current_success_streak=streak, longest_success_streak=longest,
               total_workouts=total_workouts)
    if include_history:
        row["weekly_results"] = history
    return row


def detail(challenge_id, user_id, admin=False):
    from backend.services import fitness_challenges_weight as weight
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id, admin)
        cur.execute("""SELECT u.id AS user_id,u.display_name,u.email,
                COALESCE(sum(e.distance_miles),0) AS total_distance_miles
            FROM public.fitness_challenge_memberships m
            JOIN public.remihub_users u ON u.id=m.user_id
            LEFT JOIN public.fitness_challenge_entries e ON e.challenge_id=m.challenge_id AND e.user_id=m.user_id
            WHERE m.challenge_id=%s GROUP BY u.id ORDER BY lower(u.email)""", (challenge_id,))
        today = current_fitness_date()
        members = cur.fetchall()
        counts = _weekly_counts_for_challenges(cur, [challenge["id"]] if challenge["challenge_type"] == "weekly_workouts" else [])
        if challenge["challenge_type"] == "percentage_weight_loss":
            challenge["participants"] = [{key: record[key] for key in ("user_id", "display_name", "email")}
                for record in members if admin or str(record["user_id"]) == str(user_id)]
            challenge["rankings"] = (weight.rankings(cur, challenge)
                if any(str(record["user_id"]) == str(user_id) for record in members) else [])
        else:
            challenge["participants"] = [
                _progress(record, challenge, today) if challenge["challenge_type"] == "cumulative_distance"
                else _weekly_progress(record, challenge, today, counts.get((challenge["id"], record["user_id"]), {}))
                for record in members]
        challenge["status"] = "upcoming" if today < challenge["start_date"] else "completed" if today > challenge["deadline"] else "active"
        challenge["today"] = today
        return _public_challenge(challenge)


def list_entries(challenge_id, user_id, admin=False, limit=50, offset=0):
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id, admin)
        if challenge["challenge_type"] == "percentage_weight_loss":
            raise NotFound("Activity feed is unavailable for this challenge")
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
        return [_public_entry(entry, challenge["challenge_type"]) for entry in entries]


def create_entry(challenge_id, user_id, values):
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id)
        if challenge["challenge_type"] == "percentage_weight_loss":
            raise NotFound("Activity feed is unavailable for this challenge")
        if not challenge["start_date"] <= values["activity_date"] <= challenge["deadline"]:
            raise Conflict("Activity date must be within challenge dates")
        if challenge["challenge_type"] == "weekly_workouts":
            if values["activity_date"] > current_fitness_date():
                raise Conflict("Workout date cannot be in the future")
            if values.get("distance_miles") is not None:
                raise Conflict("Weekly workouts do not have distance")
        elif values.get("distance_miles") is None or values.get("workout_details") is not None:
            raise Conflict("Distance activities require distance and do not have workout details")
        return _public_entry(_one(cur, """INSERT INTO public.fitness_challenge_entries
            (challenge_id,user_id,activity_date,distance_miles,workout_details,duration_seconds,notes)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (challenge_id,user_id,values["activity_date"],Decimal("0") if challenge["challenge_type"] == "weekly_workouts" else values["distance_miles"],values.get("workout_details"),values.get("duration_seconds"),values.get("notes"))), challenge["challenge_type"])


def update_entry(challenge_id, entry_id, user_id, values):
    if "activity_date" in values and values["activity_date"] is None:
        raise Conflict("Activity date cannot be cleared")
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id)
        if challenge["challenge_type"] == "percentage_weight_loss":
            raise NotFound("Activity feed is unavailable for this challenge")
        entry = assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
        merged = {**entry, **values}
        if challenge["challenge_type"] == "weekly_workouts":
            if merged["activity_date"] > current_fitness_date():
                raise Conflict("Workout date cannot be in the future")
            if "distance_miles" in values:
                raise Conflict("Weekly workouts do not have distance")
        elif merged["distance_miles"] is None or merged["workout_details"] is not None:
            raise Conflict("Distance activities require distance and do not have workout details")
        if "activity_date" in values and not challenge["start_date"] <= values["activity_date"] <= challenge["deadline"]:
            raise Conflict("Activity date must be within challenge dates")
        if not values:
            return _public_entry(entry, challenge["challenge_type"])
        columns = list(values)
        assignments = ", ".join(f"{column}=%s" for column in columns)
        return _public_entry(_one(cur, f"UPDATE public.fitness_challenge_entries SET {assignments},updated_at=now() WHERE id=%s RETURNING *",
                    [values[column] for column in columns] + [entry_id]), challenge["challenge_type"])


def delete_entry(challenge_id, entry_id, user_id):
    with transaction() as cur:
        challenge = assert_challenge(cur, challenge_id, user_id)
        if challenge["challenge_type"] == "percentage_weight_loss":
            raise NotFound("Activity feed is unavailable for this challenge")
        assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
        cur.execute("""INSERT INTO public.fitness_challenge_photo_cleanup(storage_key)
            SELECT storage_key FROM public.fitness_challenge_photos WHERE entry_id=%s ON CONFLICT DO NOTHING""", (entry_id,))
        cur.execute("DELETE FROM public.fitness_challenge_entries WHERE id=%s", (entry_id,))
