"""Private challenge photos, using the Adventures image and durable-file conventions."""
from __future__ import annotations

import asyncio
import io
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from backend.services import adventures_media as image_conventions
from backend.services import fitness_challenges_service as db
from backend.database.database import get_db_conn, put_db_conn

logger = logging.getLogger("remihub.fitness_challenges.media")
HEIF_TYPES = {"image/heic", "image/heif"}
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis"}


def _heif_brand(raw):
    """Require an HEVC HEIF brand, not just a generic ISO media container."""
    if len(raw) < 20 or raw[4:8] != b"ftyp":
        return False
    box_size = int.from_bytes(raw[:4], "big")
    if box_size < 20 or box_size > min(len(raw), 4096) or box_size % 4:
        return False
    brands = {raw[8:12]} | {raw[pos:pos + 4] for pos in range(16, box_size, 4)}
    return bool(brands & HEIF_BRANDS)


def max_bytes():
    value = os.environ.get("REMIHUB_FITNESS_CHALLENGES_MAX_PHOTO_BYTES", "15728640")
    try:
        size = int(value)
    except ValueError as exc:
        raise db.ConfigurationError("Invalid challenge photo size configuration") from exc
    if not 1024 <= size <= 100 * 1024 * 1024:
        raise db.ConfigurationError("Invalid challenge photo size configuration")
    return size


def storage_root():
    value = os.environ.get("REMIHUB_FITNESS_CHALLENGES_MEDIA_ROOT")
    if not value:
        raise db.ConfigurationError("Challenge media root is not configured")
    root = Path(value)
    project = Path(__file__).resolve().parents[2]
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise db.ConfigurationError("Challenge media root must be a persistent private directory")
    root = root.resolve()
    if (root == project or project in root.parents
            or any(root == temp or temp in root.parents for temp in (Path("/tmp"), Path("/var/tmp"), Path("/run")))):
        raise db.ConfigurationError("Challenge media root must be a persistent private directory")
    if not os.access(root, os.W_OK | os.X_OK):
        raise db.ConfigurationError("Challenge media root is not writable")
    for folder in ("originals", "thumbnails"):
        try:
            image_conventions._ensure_subdirectory(root, folder)
        except ValueError as exc:
            raise db.ConfigurationError("Challenge media subdirectory is unavailable") from exc
    return root


def paths(root, key, mime):
    extension = next(ext for media_type, ext in image_conventions.FORMATS.values() if media_type == mime)
    return root / "originals" / (str(key) + extension), root / "thumbnails" / (str(key) + ".jpg")


def _normalized(raw, claimed_type, limit, *, allow_heif=False):
    if not raw or len(raw) > limit:
        raise ValueError("Photo is empty or exceeds configured byte limit")
    heif = allow_heif and _heif_brand(raw)
    if heif:
        if claimed_type not in HEIF_TYPES | {"", "application/octet-stream"}:
            raise ValueError("Photo format and declared content type do not match")
        try:
            from pillow_heif import register_heif_opener
        except ImportError as exc:
            raise db.ConfigurationError("HEIF decoder is unavailable") from exc
        register_heif_opener()
    try:
        # Probe and verify the uploaded bytes before decoding. The pixel and
        # frame limits match Adventures, but the output limit is checked only
        # after the large image has been resized and compressed.
        with Image.open(io.BytesIO(raw)) as probe:
            fmt = probe.format
            if heif:
                if fmt != "HEIF":
                    raise ValueError("Invalid HEIF image content")
            elif fmt not in image_conventions.FORMATS or claimed_type != image_conventions.FORMATS[fmt][0]:
                raise ValueError("Photo format and declared content type must match JPEG, PNG, or WebP")
            if getattr(probe, "n_frames", 1) != 1 or probe.width * probe.height > image_conventions.MAX_PIXELS:
                raise ValueError("Animated or oversized-dimension images are unsupported")
            probe.verify()
        with Image.open(io.BytesIO(raw)) as decoded:
            image = ImageOps.exif_transpose(decoded)
            image.load()
            image = image.convert("RGB" if fmt in ("JPEG", "HEIF") else "RGBA" if "A" in image.getbands() else "RGB")
            image.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
            original = io.BytesIO()
            output_format = "JPEG" if heif else fmt
            if output_format == "PNG":
                image.save(original, format=fmt, optimize=True)
            else:
                image.save(original, format=output_format, quality=85, optimize=True)
            original_bytes = original.getvalue()
            if len(original_bytes) > limit:
                raise ValueError("Normalized photo exceeds configured byte limit")
            image.thumbnail((480, 480), Image.Resampling.LANCZOS)
            thumb = io.BytesIO()
            image.convert("RGB").save(thumb, format="JPEG", quality=78, optimize=True)
            return image_conventions.FORMATS[output_format][0], original_bytes, thumb.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid or unsafe image content") from exc


def _photo(cur, challenge_id, entry_id, photo_id, user_id, admin=False, owner=False):
    db.assert_entry(cur, challenge_id, entry_id, user_id, admin=admin, owner=owner)
    return db._one(cur, """SELECT * FROM public.fitness_challenge_photos
        WHERE challenge_id=%s AND entry_id=%s AND id=%s""", (challenge_id, entry_id, photo_id), "Photo not found")


async def upload(challenge_id, entry_id, user_id, file: UploadFile):
    with db.transaction() as cur:
        db.assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
    root, limit = storage_root(), max_bytes()
    raw = await file.read(limit + 1)
    mime, original, thumbnail = _normalized(raw, file.content_type or "", limit, allow_heif=True)
    filename = (file.filename or "photo").replace("\\", "/").split("/")[-1]
    filename = "".join(ch for ch in filename if ch.isprintable() and ch not in "\r\n\x00")[:255] or "photo"
    key = uuid4()
    original_path, thumb_path = paths(root, key, mime)
    lock_conn = get_db_conn()
    # The intent is durable before files are published. Reconciliation handles
    # interrupted uploads and ambiguous commits without deleting referenced files.
    try:
        with lock_conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (str(key),))
        lock_conn.commit()
        with db.transaction() as cur:
            db.assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
            cur.execute("INSERT INTO public.fitness_challenge_photo_cleanup(storage_key) VALUES (%s)", (key,))
        try:
            image_conventions._atomic_file(original_path, original)
            image_conventions._atomic_file(thumb_path, thumbnail)
            image_conventions._fsync_directory(original_path.parent)
            image_conventions._fsync_directory(thumb_path.parent)
        except OSError as exc:
            raise db.ConfigurationError("Challenge media storage is unavailable") from exc
        with db.transaction() as cur:
            db.assert_entry(cur, challenge_id, entry_id, user_id, owner=True)
            cur.execute("SELECT 1 FROM public.fitness_challenge_entries WHERE id=%s FOR UPDATE", (entry_id,))
            cur.execute("SELECT count(*) AS count FROM public.fitness_challenge_photos WHERE entry_id=%s", (entry_id,))
            if cur.fetchone()["count"] >= 20:
                raise db.Conflict("An activity supports at most 20 photos")
            row = db._one(cur, """INSERT INTO public.fitness_challenge_photos
                (challenge_id,entry_id,storage_key,original_filename,content_type,byte_size)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,entry_id,uploaded_at""",
                (challenge_id,entry_id,key,filename,mime,len(original)))
            cur.execute("DELETE FROM public.fitness_challenge_photo_cleanup WHERE storage_key=%s", (key,))
        base = f"/fitness-challenges/{challenge_id}/entries/{entry_id}/photos/{row['id']}"
        row["thumbnail_url"] = base + "/thumbnail"
        row["original_url"] = base + "/original"
        return row
    except Exception:
        # The intent remains for retry; an ambiguous successful commit is safe.
        raise
    finally:
        try:
            lock_conn.rollback()
            with lock_conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (str(key),))
            lock_conn.commit()
        finally:
            put_db_conn(lock_conn)


def file_for(challenge_id, entry_id, photo_id, user_id, admin, variant):
    with db.transaction() as cur:
        row = _photo(cur, challenge_id, entry_id, photo_id, user_id, admin)
    original, thumb = paths(storage_root(), row["storage_key"], row["content_type"])
    path = thumb if variant == "thumbnail" else original
    if path.is_symlink() or not path.is_file():
        raise db.NotFound("Photo not found")
    return path, "image/jpeg" if variant == "thumbnail" else row["content_type"]


def delete(challenge_id, entry_id, photo_id, user_id):
    with db.transaction() as cur:
        row = _photo(cur, challenge_id, entry_id, photo_id, user_id, owner=True)
        cur.execute("INSERT INTO public.fitness_challenge_photo_cleanup(storage_key) VALUES (%s) ON CONFLICT DO NOTHING", (row["storage_key"],))
        cur.execute("DELETE FROM public.fitness_challenge_photos WHERE id=%s", (photo_id,))
    try:
        reconcile_cleanup()
    except db.ConfigurationError:
        logger.warning("Challenge photo deletion queued; media root unavailable")


def reconcile_cleanup():
    root = storage_root()
    with db.transaction() as cur:
        cur.execute("SELECT storage_key FROM public.fitness_challenge_photo_cleanup ORDER BY queued_at LIMIT 100 FOR UPDATE SKIP LOCKED")
        for record in cur.fetchall():
            key = record["storage_key"]
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS acquired", (str(key),))
            if not cur.fetchone()["acquired"]:
                continue
            cur.execute("""SELECT 1 FROM public.fitness_challenge_photos WHERE storage_key=%s
                UNION ALL SELECT 1 FROM public.fitness_challenge_weighin_photos WHERE storage_key=%s""", (key, key))
            if cur.fetchone():
                cur.execute("DELETE FROM public.fitness_challenge_photo_cleanup WHERE storage_key=%s", (key,))
                continue
            try:
                for mime, _ in image_conventions.FORMATS.values():
                    original, thumb = paths(root, key, mime)
                    original.unlink(missing_ok=True)
                    thumb.unlink(missing_ok=True)
                for folder in ("originals", "thumbnails"):
                    for pending in (root / folder).glob(f".{key}.*.pending"):
                        pending.unlink(missing_ok=True)
                    image_conventions._fsync_directory(root / folder)
                cur.execute("DELETE FROM public.fitness_challenge_photo_cleanup WHERE storage_key=%s", (key,))
            except OSError:
                logger.exception("Challenge photo cleanup will retry")


async def cleanup_loop():
    while True:
        try:
            await asyncio.to_thread(reconcile_cleanup)
        except Exception:
            logger.exception("Challenge photo cleanup will retry")
        await asyncio.sleep(300)
