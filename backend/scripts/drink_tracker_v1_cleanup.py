"""Operator-only cleanup of disposable Drink Tracker V1 data after V2 promotion.

Dry run by default. Requires a verified database/media backup and a stopped V1 writer.
This script must never be called from the automatic migration or application startup.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from uuid import UUID

from backend.database.migration_runner import _connect

OLD_TABLES = (
    'drink_tracker_photo_cleanup', 'drink_tracker_photos', 'drink_tracker_no_reactions',
    'drink_tracker_reaction_drinks', 'drink_tracker_reactions', 'drink_tracker_drinks',
)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--media-root', required=True, type=Path)
    parser.add_argument('--expected-drinks', required=True, type=int)
    parser.add_argument('--expected-reactions', required=True, type=int)
    parser.add_argument('--expected-photos', required=True, type=int)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if os.environ.get('REMIHUB_DATABASE_URL'):
        raise SystemExit('Unset REMIHUB_DATABASE_URL; --config must select the reviewed target')
    root = args.media_root
    if not root.is_absolute() or root.is_symlink() or not root.is_dir() or any(root == p or p in root.parents for p in (Path('/tmp'),Path('/var/tmp'),Path('/run'))):
        raise SystemExit('Media root must be an existing persistent absolute directory')
    folders = [root / 'originals', root / 'thumbnails']
    if any(p.is_symlink() or not p.is_dir() for p in folders):
        raise SystemExit('Media directories are missing or symlinks')
    conn = _connect(args.config)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))', ('remihub_schema_migrations',))
            cur.execute('SELECT to_regclass(%s)::text', ('public.drink_tracker_drinks',))
            if cur.fetchone()[0] is None:
                print('V1 tables already removed')
                conn.rollback()
                return
            # ACCESS EXCLUSIVE prevents V1 writes between verification and cleanup.
            for table in reversed(OLD_TABLES):
                cur.execute('LOCK TABLE public.' + table + ' IN ACCESS EXCLUSIVE MODE')
            cur.execute('SELECT count(*) FROM public.drink_tracker_drinks'); drinks = cur.fetchone()[0]
            cur.execute('SELECT count(*) FROM public.drink_tracker_reactions'); reactions = cur.fetchone()[0]
            cur.execute('SELECT count(*) FROM public.drink_tracker_photos'); photos = cur.fetchone()[0]
            if (drinks,reactions,photos) != (args.expected_drinks,args.expected_reactions,args.expected_photos):
                raise RuntimeError(f'V1 counts changed: drinks={drinks}, reactions={reactions}, photos={photos}')
            cur.execute('''SELECT storage_key::text FROM public.drink_tracker_photos
                UNION SELECT storage_key::text FROM public.drink_tracker_photo_cleanup''')
            keys = [UUID(row[0]) for row in cur.fetchall()]
            cur.execute('SELECT count(*) FROM public.drink_tracker_catalog_drinks'); v2_drinks = cur.fetchone()[0]
            cur.execute('SELECT count(*) FROM public.drink_tracker_v2_photos WHERE storage_key=ANY(%s::uuid[])', ([str(key) for key in keys],))
            if cur.fetchone()[0]: raise RuntimeError('V1 and V2 photo keys overlap')
            print(f'V1: {drinks} drinks, {reactions} reactions, {photos} photos, {len(keys)} media keys; V2 catalog: {v2_drinks}')
            if not args.execute:
                conn.rollback()
                return
            if not os.access(root,os.W_OK|os.X_OK) or any(not os.access(p,os.W_OK|os.X_OK) for p in folders):
                raise RuntimeError('Media root is not writable')
            for key in keys:
                for ext in ('.jpg','.png','.webp'):
                    path = folders[0] / (str(key) + ext)
                    if path.is_symlink(): raise RuntimeError(f'Symlink at {path}')
                    path.unlink(missing_ok=True)
                thumb = folders[1] / (str(key) + '.jpg')
                if thumb.is_symlink(): raise RuntimeError(f'Symlink at {thumb}')
                thumb.unlink(missing_ok=True)
                for folder in folders:
                    for pending in folder.glob('.'+str(key)+'.*.pending'):
                        if pending.is_symlink(): raise RuntimeError(f'Symlink at {pending}')
                        pending.unlink(missing_ok=True)
            for folder in folders:
                fd = os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
                try: os.fsync(fd)
                finally: os.close(fd)
            for table in OLD_TABLES:
                cur.execute('DROP TABLE public.' + table)
        conn.commit()
        print('V1 tables and indexed media removed; V2 tables untouched')
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

if __name__ == '__main__': main()
