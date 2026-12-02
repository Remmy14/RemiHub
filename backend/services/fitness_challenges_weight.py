"""Owner-only weigh-ins and explicit, minimal competition projections."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from backend.services import fitness_challenges_service as challenges
from backend.services.fitness_service import current_fitness_date


def assert_weight_challenge(cur, challenge_id, user_id, admin=False):
    row = challenges.assert_challenge(cur, challenge_id, user_id, admin)
    if row["challenge_type"] != "percentage_weight_loss":
        raise challenges.NotFound("Weight challenge not found")
    return row


def assert_owner(cur, challenge_id, user_id):
    # Admin role never grants access to someone else's weight records.
    challenge = assert_weight_challenge(cur, challenge_id, user_id)
    challenges._one(cur, """SELECT 1 FROM public.fitness_challenge_memberships
        WHERE challenge_id=%s AND user_id=%s""", (challenge_id, user_id))
    return challenge


def assert_weighin(cur, challenge_id, weighin_id, user_id):
    assert_owner(cur, challenge_id, user_id)
    return challenges._one(cur, """SELECT * FROM public.fitness_challenge_weighins
        WHERE challenge_id=%s AND id=%s AND user_id=%s""",
        (challenge_id, weighin_id, user_id), "Check-in not found")


def _percent(start, current):
    return round((start - current) * Decimal("100") / start, 1)


def _checkin_status(challenge, dates, today):
    if today < challenge["start_date"]:
        return "upcoming"
    through = min(today, challenge["deadline"])
    # Each check-in period ends on the configured weekday. Off-day entries
    # still count, so the weekly day is a gentle reminder, not a restriction.
    days_until = (challenge["weekly_checkin_day"] - through.weekday()) % 7
    due = through + timedelta(days=days_until)
    period_start = max(challenge["start_date"], due - timedelta(days=6))
    if any(period_start <= day <= through for day in dates):
        return "recorded"
    if today > challenge["deadline"]:
        return "no_checkin_recorded"
    # A new period starts after each configured day. Keep a missed prior
    # period visible until another check-in is recorded or the next due day.
    previous_due = due - timedelta(days=7)
    if through != due and previous_due >= challenge["start_date"]:
        previous_start = max(challenge["start_date"], previous_due - timedelta(days=6))
        if not any(previous_start <= day <= previous_due for day in dates):
            return "no_checkin_recorded"
    return "due"


def _photo_url(challenge_id, weighin_id, photo_id):
    return f"/fitness-challenges/{challenge_id}/weighins/{weighin_id}/photos/{photo_id}"


def rankings(cur, challenge):
    """Only consenting current members appear, with separately consented fields."""
    cur.execute("""SELECT m.user_id,u.display_name,c.share_current_weight,c.share_absolute_change,
            w.id AS weighin_id,w.checkin_date,w.weight_lb
        FROM public.fitness_challenge_memberships m
        JOIN public.fitness_challenge_weight_consent c
            ON c.challenge_id=m.challenge_id AND c.user_id=m.user_id AND c.share_percentage
        JOIN public.remihub_users u ON u.id=m.user_id
        JOIN public.fitness_challenge_weighins w
            ON w.challenge_id=m.challenge_id AND w.user_id=m.user_id
        WHERE m.challenge_id=%s AND w.checkin_date BETWEEN %s AND %s
        ORDER BY m.user_id,w.checkin_date,w.id""",
        (challenge["id"], challenge["start_date"], min(challenge["deadline"], current_fitness_date())))
    groups = {}
    for row in cur.fetchall():
        groups.setdefault(row["user_id"], []).append(row)
    result = []
    for rows in groups.values():
        first, latest = rows[0], rows[-1]
        entry = {"user_id": first["user_id"], "display_name": first["display_name"] or "Participant",
                 "percentage_lost": _percent(first["weight_lb"], latest["weight_lb"])}
        if first["share_current_weight"]:
            entry["current_weight_lb"] = latest["weight_lb"]
        if first["share_absolute_change"]:
            entry["absolute_change_lb"] = first["weight_lb"] - latest["weight_lb"]
        result.append(entry)
    result.sort(key=lambda row: (-row["percentage_lost"], str(row["user_id"])))
    if result:
        cur.execute("""SELECT p.id,p.weighin_id,w.user_id FROM public.fitness_challenge_weighin_photos p
            JOIN public.fitness_challenge_weighins w ON w.id=p.weighin_id AND w.challenge_id=p.challenge_id
            WHERE p.challenge_id=%s AND p.share_photo AND w.user_id=ANY(%s::uuid[])
            ORDER BY p.uploaded_at,p.id""", (challenge["id"], [str(row["user_id"]) for row in result]))
        by_user = {str(row["user_id"]): row for row in result}
        for photo in cur.fetchall():
            base = _photo_url(challenge["id"], photo["weighin_id"], photo["id"])
            by_user[str(photo["user_id"])].setdefault("photos", []).append(
                {"id": photo["id"], "thumbnail_url": base + "/thumbnail", "original_url": base + "/original"})
    return result


def own_history(challenge_id, user_id):
    with challenges.transaction() as cur:
        challenge = assert_owner(cur, challenge_id, user_id)
        cur.execute("""SELECT id,checkin_date,weight_lb FROM public.fitness_challenge_weighins
            WHERE challenge_id=%s AND user_id=%s ORDER BY checkin_date,id""", (challenge_id, user_id))
        rows = [dict(row) for row in cur.fetchall()]
        cur.execute("""SELECT share_percentage,share_current_weight,share_absolute_change
            FROM public.fitness_challenge_weight_consent WHERE challenge_id=%s AND user_id=%s""",
            (challenge_id, user_id))
        consent = cur.fetchone() or {"share_percentage": False, "share_current_weight": False,
                                     "share_absolute_change": False}
        if rows:
            cur.execute("""SELECT id,weighin_id,share_photo FROM public.fitness_challenge_weighin_photos
                WHERE challenge_id=%s AND weighin_id=ANY(%s::uuid[]) ORDER BY uploaded_at,id""",
                (challenge_id, [str(row["id"]) for row in rows]))
            by_id = {row["id"]: row for row in rows}
            for photo in cur.fetchall():
                base = _photo_url(challenge_id, photo["weighin_id"], photo["id"])
                by_id[photo["weighin_id"]].setdefault("photos", []).append({
                    "id": photo["id"], "share_photo": photo["share_photo"],
                    "thumbnail_url": base + "/thumbnail", "original_url": base + "/original"})
        for row in rows:
            row.setdefault("photos", [])
        today = current_fitness_date()
        eligible = [row for row in rows if row["checkin_date"] <= min(today, challenge["deadline"])]
        percentage = _percent(eligible[0]["weight_lb"], eligible[-1]["weight_lb"]) if eligible else None
        return {"weighins": rows, "consent": dict(consent), "percentage_lost": percentage,
                "checkin_status": _checkin_status(challenge, [row["checkin_date"] for row in rows], today)}


def _validate_date(challenge, day):
    if not challenge["start_date"] <= day <= min(challenge["deadline"], current_fitness_date()):
        raise challenges.Conflict("Check-in date must be within the challenge and not in the future")


def save_weighin(challenge_id, user_id, values, weighin_id=None):
    with challenges.transaction() as cur:
        challenge = assert_owner(cur, challenge_id, user_id)
        # Serialize this participant's corrections and creates so the
        # one-check-in-per-day rule returns a conflict instead of a raw unique
        # constraint error under concurrent requests.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (f"weight:{challenge_id}:{user_id}",))
        if weighin_id:
            original = assert_weighin(cur, challenge_id, weighin_id, user_id)
            values = {**original, **values}
        if values.get("checkin_date") is None or values.get("weight_lb") is None:
            raise challenges.Conflict("Date and weight are required")
        _validate_date(challenge, values["checkin_date"])
        if weighin_id:
            cur.execute("""SELECT 1 FROM public.fitness_challenge_weighins
                WHERE challenge_id=%s AND user_id=%s AND checkin_date=%s AND id<>%s""",
                (challenge_id, user_id, values["checkin_date"], weighin_id))
            if cur.fetchone():
                raise challenges.Conflict("A check-in already exists for that date")
            return challenges._one(cur, """UPDATE public.fitness_challenge_weighins
                SET checkin_date=%s,weight_lb=%s,updated_at=now()
                WHERE challenge_id=%s AND id=%s AND user_id=%s RETURNING id,checkin_date,weight_lb""",
                (values["checkin_date"], values["weight_lb"], challenge_id, weighin_id, user_id))
        cur.execute("""SELECT 1 FROM public.fitness_challenge_weighins
            WHERE challenge_id=%s AND user_id=%s AND checkin_date=%s""",
            (challenge_id, user_id, values["checkin_date"]))
        if cur.fetchone():
            raise challenges.Conflict("A check-in already exists for that date")
        return challenges._one(cur, """INSERT INTO public.fitness_challenge_weighins
            (challenge_id,user_id,checkin_date,weight_lb) VALUES (%s,%s,%s,%s)
            RETURNING id,checkin_date,weight_lb""",
            (challenge_id, user_id, values["checkin_date"], values["weight_lb"]))


def delete_weighin(challenge_id, weighin_id, user_id):
    with challenges.transaction() as cur:
        assert_weighin(cur, challenge_id, weighin_id, user_id)
        cur.execute("""INSERT INTO public.fitness_challenge_photo_cleanup(storage_key)
            SELECT storage_key FROM public.fitness_challenge_weighin_photos WHERE weighin_id=%s
            ON CONFLICT DO NOTHING""", (weighin_id,))
        cur.execute("DELETE FROM public.fitness_challenge_weighins WHERE id=%s", (weighin_id,))


def set_consent(challenge_id, user_id, values):
    with challenges.transaction() as cur:
        assert_owner(cur, challenge_id, user_id)
        if not values["share_percentage"]:
            values = {"share_percentage": False, "share_current_weight": False, "share_absolute_change": False}
        result = challenges._one(cur, """INSERT INTO public.fitness_challenge_weight_consent
            (challenge_id,user_id,share_percentage,share_current_weight,share_absolute_change)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (challenge_id,user_id) DO UPDATE SET
                share_percentage=EXCLUDED.share_percentage,
                share_current_weight=EXCLUDED.share_current_weight,
                share_absolute_change=EXCLUDED.share_absolute_change
            RETURNING share_percentage,share_current_weight,share_absolute_change""",
            (challenge_id, user_id, values["share_percentage"], values["share_current_weight"],
             values["share_absolute_change"]))
        if not values["share_percentage"]:
            cur.execute("""UPDATE public.fitness_challenge_weighin_photos p SET share_photo=false
                FROM public.fitness_challenge_weighins w
                WHERE p.weighin_id=w.id AND p.challenge_id=%s AND w.user_id=%s""",
                (challenge_id, user_id))
        return result
