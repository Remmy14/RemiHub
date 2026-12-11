"""Private reaction photos and crash-recoverable cleanup."""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from psycopg2.extras import RealDictCursor

from backend.database.database import get_db_conn, put_db_conn
from backend.services import adventures_media as image_tools
from backend.services import drink_tracker_service as db

logger = logging.getLogger("remihub.drink_tracker.media")
MAX_BYTES = 15 * 1024 * 1024


def storage_root():
    raw = os.environ.get("REMIHUB_DRINK_TRACKER_MEDIA_ROOT")
    if not raw:
        raise db.ConfigurationError("REMIHUB_DRINK_TRACKER_MEDIA_ROOT is not configured")
    path = Path(raw)
    project = Path(__file__).resolve().parents[2]
    if (not path.is_absolute() or path.is_symlink() or not path.is_dir() or
            any(path == bad or bad in path.parents for bad in (Path("/tmp"), Path("/var/tmp"), Path("/run"), project))):
        raise db.ConfigurationError("Drink Tracker media root must be an existing persistent directory outside the release")
    path = path.resolve()
    if any(path == bad or bad in path.parents for bad in (Path("/tmp"), Path("/var/tmp"), Path("/run"), project)):
        raise db.ConfigurationError("Drink Tracker media root must be outside temporary and release directories")
    if not os.access(path, os.W_OK | os.X_OK):
        raise db.ConfigurationError("Drink Tracker media root is not writable")
    for folder in ("originals", "thumbnails"):
        try:
            image_tools._ensure_subdirectory(path, folder)
        except image_tools.db.ConfigurationError as exc:
            raise db.ConfigurationError("Drink Tracker media directory is unavailable") from exc
    return path


def _paths(root, key, mime):
    return image_tools._paths(root, key, mime)


def _present(row):
    item = dict(row)
    item.pop("storage_key", None)
    base = f"/drink-tracker/reactions/{item['reaction_id']}/photos/{item['id']}"
    item["original_url"] = base + "/original"
    item["thumbnail_url"] = base + "/thumbnail"
    return item


def photo(cur, reaction_id, photo_id):
    db.reaction(cur, reaction_id)
    return db._one(cur, "SELECT * FROM public.drink_tracker_v2_photos WHERE id=%s AND reaction_id=%s",
                   (photo_id, reaction_id), "Photo not found")


async def upload(user_id, reaction_id, file: UploadFile):
    with db.transaction() as cur:
        db.reaction(cur, reaction_id)
    root = storage_root()
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ValueError("Only JPEG, PNG, and WebP are accepted")
    raw = await file.read(MAX_BYTES + 1)
    mime, original, thumbnail = image_tools._encode(raw, file.content_type, MAX_BYTES)
    supplied = (file.filename or "photo").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in supplied if c.isprintable() and c not in "\r\n\x00")[:255] or "photo"
    key = uuid4()
    original_path, thumbnail_path = _paths(root, key, mime)
    conn = get_db_conn()
    locked = False
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (str(key),))
            locked = True
            db.reaction(cur, reaction_id)
            cur.execute("INSERT INTO public.drink_tracker_v2_photo_cleanup(storage_key) VALUES (%s)", (str(key),))
        conn.commit()
        image_tools._atomic_file(original_path, original)
        image_tools._atomic_file(thumbnail_path, thumbnail)
        image_tools._fsync_directory(original_path.parent)
        image_tools._fsync_directory(thumbnail_path.parent)
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            db.reaction(cur, reaction_id)
            cur.execute("""INSERT INTO public.drink_tracker_v2_photos
                (reaction_id,storage_key,original_filename,content_type,byte_size)
                VALUES (%s,%s,%s,%s,%s) RETURNING *""",
                (reaction_id, str(key), name, mime, len(original)))
            row = cur.fetchone()
            cur.execute("DELETE FROM public.drink_tracker_v2_photo_cleanup WHERE storage_key=%s", (str(key),))
        conn.commit()
        return _present(row)
    except Exception:
        conn.rollback()
        raise
    finally:
        if locked:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (str(key),))
            conn.commit()
        put_db_conn(conn)


def list_photos(reaction_id):
    with db.transaction() as cur:
        db.reaction(cur, reaction_id)
        cur.execute("SELECT * FROM public.drink_tracker_v2_photos WHERE reaction_id=%s ORDER BY uploaded_at,id", (reaction_id,))
        return [_present(row) for row in cur.fetchall()]


def delete_photo(reaction_id, photo_id):
    with db.transaction() as cur:
        row = photo(cur, reaction_id, photo_id)
        cur.execute("INSERT INTO public.drink_tracker_v2_photo_cleanup(storage_key) VALUES (%s) ON CONFLICT DO NOTHING",
                    (str(row["storage_key"]),))
        cur.execute("DELETE FROM public.drink_tracker_v2_photos WHERE id=%s", (photo_id,))
    try:
        reconcile_cleanup()
    except Exception:
        logger.exception("Drink Tracker photo cleanup queued for retry")


def file_for(reaction_id, photo_id, variant):
    with db.transaction() as cur:
        row = photo(cur, reaction_id, photo_id)
    original, thumbnail = _paths(storage_root(), row["storage_key"], row["content_type"])
    path = original if variant == "original" else thumbnail
    if path.is_symlink() or not path.is_file():
        raise db.NotFound("Photo file unavailable")
    return path, row["content_type"] if variant == "original" else "image/jpeg"


def reconcile_cleanup():
    root = storage_root()
    with db.transaction() as cur:
        cur.execute("SELECT storage_key FROM public.drink_tracker_v2_photo_cleanup ORDER BY queued_at LIMIT 100 FOR UPDATE SKIP LOCKED")
        for row in cur.fetchall():
            key = row["storage_key"]
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS acquired", (str(key),))
            if not cur.fetchone()["acquired"]:
                continue
            cur.execute("SELECT 1 FROM public.drink_tracker_v2_photos WHERE storage_key=%s", (str(key),))
            if cur.fetchone():
                cur.execute("DELETE FROM public.drink_tracker_v2_photo_cleanup WHERE storage_key=%s", (str(key),))
                continue
            try:
                for mime, _ in image_tools.FORMATS.values():
                    original, thumbnail = _paths(root, key, mime)
                    original.unlink(missing_ok=True)
                    thumbnail.unlink(missing_ok=True)
                for folder in ("originals", "thumbnails"):
                    for pending in (root / folder).glob(f".{key}.*.pending"):
                        pending.unlink(missing_ok=True)
                    image_tools._fsync_directory(root / folder)
                cur.execute("DELETE FROM public.drink_tracker_v2_photo_cleanup WHERE storage_key=%s", (str(key),))
            except OSError:
                logger.exception("Drink Tracker photo cleanup will retry")


async def cleanup_loop():
    while True:
        try:
            await asyncio.to_thread(reconcile_cleanup)
        except Exception:
            logger.exception("Drink Tracker photo cleanup will retry")
        await asyncio.sleep(300)
