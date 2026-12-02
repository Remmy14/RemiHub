"""Private weigh-in photos, sharing storage and cleanup with challenge media."""
from __future__ import annotations

from uuid import uuid4

from fastapi import UploadFile

from backend.database.database import get_db_conn, put_db_conn
from backend.services import adventures_media as files
from backend.services import fitness_challenges_media as media
from backend.services import fitness_challenges_service as db
from backend.services import fitness_challenges_weight as weight


def _photo(cur, challenge_id, weighin_id, photo_id, viewer_id, admin=False, owner=False):
    # Photo bytes require current membership even for administrators. Their
    # implicit module and challenge access must not bypass this privacy rule.
    weight.assert_owner(cur, challenge_id, viewer_id)
    row = db._one(cur, """SELECT p.*,w.user_id FROM public.fitness_challenge_weighin_photos p
        JOIN public.fitness_challenge_weighins w ON w.id=p.weighin_id AND w.challenge_id=p.challenge_id
        WHERE p.challenge_id=%s AND p.weighin_id=%s AND p.id=%s""",
        (challenge_id, weighin_id, photo_id), "Photo not found")
    if str(row["user_id"]) != str(viewer_id):
        if owner:
            raise db.NotFound("Photo not found")
        cur.execute("""SELECT 1 FROM public.fitness_challenge_weight_consent
            WHERE challenge_id=%s AND user_id=%s AND share_percentage""",
            (challenge_id, row["user_id"]))
        if not row["share_photo"] or not cur.fetchone():
            raise db.NotFound("Photo not found")
    return row


async def upload(challenge_id, weighin_id, user_id, file: UploadFile):
    with db.transaction() as cur:
        weight.assert_weighin(cur, challenge_id, weighin_id, user_id)
    root, limit = media.storage_root(), media.max_bytes()
    mime, original, thumbnail = media._normalized(await file.read(limit + 1), file.content_type or "", limit)
    key = uuid4()
    original_path, thumb_path = media.paths(root, key, mime)
    lock_conn = get_db_conn()
    try:
        with lock_conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (str(key),))
        lock_conn.commit()
        with db.transaction() as cur:
            weight.assert_weighin(cur, challenge_id, weighin_id, user_id)
            cur.execute("INSERT INTO public.fitness_challenge_photo_cleanup(storage_key) VALUES (%s)", (key,))
        try:
            files._atomic_file(original_path, original)
            files._atomic_file(thumb_path, thumbnail)
            files._fsync_directory(original_path.parent)
            files._fsync_directory(thumb_path.parent)
        except OSError as exc:
            raise db.ConfigurationError("Challenge media storage is unavailable") from exc
        with db.transaction() as cur:
            weight.assert_weighin(cur, challenge_id, weighin_id, user_id)
            cur.execute("SELECT 1 FROM public.fitness_challenge_weighins WHERE id=%s FOR UPDATE", (weighin_id,))
            cur.execute("SELECT count(*) AS count FROM public.fitness_challenge_weighin_photos WHERE weighin_id=%s", (weighin_id,))
            if cur.fetchone()["count"] >= 20:
                raise db.Conflict("A check-in supports at most 20 photos")
            row = db._one(cur, """INSERT INTO public.fitness_challenge_weighin_photos
                (challenge_id,weighin_id,storage_key,content_type,byte_size)
                VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                (challenge_id, weighin_id, key, mime, len(original)))
            cur.execute("DELETE FROM public.fitness_challenge_photo_cleanup WHERE storage_key=%s", (key,))
        base = weight._photo_url(challenge_id, weighin_id, row["id"])
        return {"id": row["id"], "share_photo": False,
                "thumbnail_url": base + "/thumbnail", "original_url": base + "/original"}
    finally:
        try:
            lock_conn.rollback()
            with lock_conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (str(key),))
            lock_conn.commit()
        finally:
            put_db_conn(lock_conn)


def set_sharing(challenge_id, weighin_id, photo_id, user_id, share_photo):
    with db.transaction() as cur:
        _photo(cur, challenge_id, weighin_id, photo_id, user_id, owner=True)
        if share_photo:
            cur.execute("""SELECT 1 FROM public.fitness_challenge_weight_consent
                WHERE challenge_id=%s AND user_id=%s AND share_percentage FOR UPDATE""",
                (challenge_id, user_id))
            if not cur.fetchone():
                raise db.Conflict("Join the percentage ranking before sharing a photo")
        cur.execute("""UPDATE public.fitness_challenge_weighin_photos SET share_photo=%s
            WHERE id=%s""", (share_photo, photo_id))
    return {"share_photo": share_photo}


def file_for(challenge_id, weighin_id, photo_id, viewer_id, admin, variant):
    with db.transaction() as cur:
        row = _photo(cur, challenge_id, weighin_id, photo_id, viewer_id, admin)
    original, thumb = media.paths(media.storage_root(), row["storage_key"], row["content_type"])
    path = thumb if variant == "thumbnail" else original
    if path.is_symlink() or not path.is_file():
        raise db.NotFound("Photo not found")
    return path, "image/jpeg" if variant == "thumbnail" else row["content_type"]


def delete(challenge_id, weighin_id, photo_id, user_id):
    with db.transaction() as cur:
        row = _photo(cur, challenge_id, weighin_id, photo_id, user_id, owner=True)
        cur.execute("""INSERT INTO public.fitness_challenge_photo_cleanup(storage_key)
            VALUES (%s) ON CONFLICT DO NOTHING""", (row["storage_key"],))
        cur.execute("DELETE FROM public.fitness_challenge_weighin_photos WHERE id=%s", (photo_id,))
