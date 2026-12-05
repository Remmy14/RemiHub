"""Late Plex ownership against an isolated PostgreSQL cluster."""
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg2
from psycopg2 import pool


class OfflinePool:
    def __init__(self, *_args, **_kwargs):
        pass


with patch.object(pool, "ThreadedConnectionPool", OfflinePool):
    from backend.database import database  # noqa: F401 - prevent an external connection

from backend.services import plex_service


class LateOwnershipPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = Path(os.environ.get("REMIHUB_TEST_POSTGRES_BIN", "/usr/lib/postgresql/16/bin"))
        if not all((cls.bin / name).is_file() for name in ("initdb", "pg_ctl")):
            raise unittest.SkipTest("Disposable PostgreSQL tools unavailable")
        cls.temp = tempfile.TemporaryDirectory(prefix="plex-ownership-pg-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.socket = cls.root / "socket"
        cls.socket.mkdir()
        data = cls.root / "data"
        subprocess.run([str(cls.bin / "initdb"), "-D", str(data), "-U", "plex_fixture",
                        "--auth=trust", "--no-locale", "--encoding=UTF8"],
                       check=True, capture_output=True)
        started = subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(data),
                                  "-l", str(cls.root / "postgres.log"), "-o",
                                  f"-F -k {cls.socket} -p 55496 -c listen_addresses=''",
                                  "-w", "start"], capture_output=True)
        if started.returncode:
            log = (cls.root / "postgres.log").read_text()
            if "Operation not permitted" in log:
                raise unittest.SkipTest("Sandbox blocks disposable PostgreSQL Unix sockets")
            raise RuntimeError(f"Disposable PostgreSQL startup failed: {started.stderr.decode()} {log}")
        cls.addClassCleanup(lambda: subprocess.run(
            [str(cls.bin / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop"],
            check=True, capture_output=True))
        migrations = Path(__file__).resolve().parents[1] / "backend/database/migrations"
        with cls.connect() as conn, conn.cursor() as cur:
            cur.execute("""CREATE TABLE public.plex_download_requests (
                id uuid PRIMARY KEY, url text NOT NULL, name text NOT NULL,
                category text NOT NULL, requested_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            for filename in ("0017_plex_jdownloader_tracking.up.sql",
                             "0018_plex_download_lifecycle.up.sql"):
                cur.execute((migrations / filename).read_text())

    @classmethod
    def connect(cls):
        return psycopg2.connect(host=str(cls.socket), port=55496,
                                user="plex_fixture", dbname="postgres")

    def setUp(self):
        self.media = tempfile.TemporaryDirectory(prefix="plex-ownership-media-")
        self.addCleanup(self.media.cleanup)
        root = Path(self.media.name)
        self.source = str(root / "source.mkv")
        self.destination = str(root / "placed.mkv")
        Path(self.destination).write_bytes(b"media")
        self.request = str(uuid4())
        self.receipt = str(uuid4())
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE public.plex_download_events, public.plex_download_files, "
                        "public.plex_download_links, public.plex_download_requests")
        get = patch("backend.database.database.get_db_conn", side_effect=self.connect)
        put = patch("backend.database.database.put_db_conn", side_effect=lambda conn: conn.close())
        get.start()
        put.start()
        self.addCleanup(get.stop)
        self.addCleanup(put.stop)

    def seed(self, *, finished=True, kind="media", source=None, requested="-2 hours"):
        source = source or self.source
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE public.plex_download_events, public.plex_download_files, "
                        "public.plex_download_links, public.plex_download_requests")
            cur.execute("""INSERT INTO public.plex_download_requests
                (id, url, name, category, requested_at, jd2_job_id, submission_outcome)
                VALUES (%s, 'test', 'Movie', 'Movies', CURRENT_TIMESTAMP + %s::interval, 42, 'succeeded')""",
                (self.request, requested))
            cur.execute("""INSERT INTO public.plex_download_links
                (request_id, link_id, jd2_job_id, source_path, name, kind, finished, observed_at)
                VALUES (%s, 7, 42, %s, 'source.mkv', %s, %s,
                        CURRENT_TIMESTAMP - interval '2 minutes')""",
                (self.request, source, kind, finished))
            cur.execute("""INSERT INTO public.plex_download_files
                (id, source_path, source_size, destination_path, state,
                 discovered_at, started_at, completed_at, outcome)
                VALUES (%s, %s, 5, %s, 'completed', CURRENT_TIMESTAMP - interval '1 hour',
                        CURRENT_TIMESTAMP - interval '59 minutes',
                        CURRENT_TIMESTAMP - interval '58 minutes', 'completed')""",
                (self.receipt, self.source, self.destination))
            cur.execute("""INSERT INTO public.plex_download_events (file_id, state)
                           VALUES (%s, 'completed')""", (self.receipt,))

    def owner(self):
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT request_id, jd2_job_id, link_id, outcome FROM "
                        "public.plex_download_files WHERE id = %s", (self.receipt,))
            return cur.fetchone()

    def test_binds_once_and_preserves_original_receipt(self):
        self.seed()
        self.assertEqual(plex_service.reconcile_late_file_ownership(), 1)
        self.assertEqual(plex_service.reconcile_late_file_ownership(), 0)
        owner, job, link, outcome = self.owner()
        self.assertEqual((str(owner), job, link, outcome),
                         (self.request, 42, 7, "completed"))
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT state, request_id FROM public.plex_download_events "
                        "WHERE file_id = %s ORDER BY id", (self.receipt,))
            events = cur.fetchall()
            self.assertEqual([(state, str(owner) if owner else None)
                              for state, owner in events],
                             [("completed", None), ("ownership_bound", self.request)])
            cur.execute("SELECT state FROM public.plex_download_events "
                        "WHERE request_id = %s AND file_id IS NULL", (self.request,))
            self.assertEqual(cur.fetchall(), [("completed",)])

    def test_ambiguous_and_unverified_cases_remain_unowned(self):
        for change in ("source", "destination_missing", "destination_size", "missing_size",
                       "unfinished", "archive", "archive_companion", "later_request",
                       "bad_attempt", "second_receipt", "second_link",
                       "competing_request", "conflicting_link_id", "conflicting_owner",
                       "different_path"):
            with self.subTest(change=change):
                self.seed(finished=change != "unfinished",
                          kind="archive" if change == "archive" else "media",
                          source=self.source + "-other" if change == "different_path" else None,
                          requested="-30 minutes" if change == "later_request" else "-2 hours")
                with self.connect() as conn, conn.cursor() as cur:
                    if change == "second_receipt":
                        cur.execute("""INSERT INTO public.plex_download_files
                            (source_path, state) VALUES (%s, 'failed')""", (self.source,))
                    if change == "archive_companion":
                        cur.execute("""INSERT INTO public.plex_download_links
                            (request_id, link_id, jd2_job_id, source_path, name, kind, finished)
                            VALUES (%s, 8, 42, %s, 'source.rar', 'archive', true)""",
                            (self.request, self.source + ".rar"))
                    if change == "missing_size":
                        cur.execute("UPDATE public.plex_download_files SET source_size = NULL "
                                    "WHERE id = %s", (self.receipt,))
                    if change == "bad_attempt":
                        cur.execute("UPDATE public.plex_download_files SET started_at = NULL "
                                    "WHERE id = %s", (self.receipt,))
                    if change == "second_link":
                        cur.execute("""INSERT INTO public.plex_download_links
                            (request_id, link_id, jd2_job_id, source_path, name, kind, finished)
                            VALUES (%s, 8, 42, %s, 'source.mkv', 'media', true)""",
                            (self.request, self.source))
                    if change in {"competing_request", "conflicting_link_id"}:
                        other = str(uuid4())
                        cur.execute("""INSERT INTO public.plex_download_requests
                            (id, url, name, category, requested_at, jd2_job_id, submission_outcome)
                            VALUES (%s, 'other', 'Other', 'Movies',
                                    CURRENT_TIMESTAMP - interval '2 hours', 43, 'succeeded')""", (other,))
                        cur.execute("""INSERT INTO public.plex_download_links
                            (request_id, link_id, jd2_job_id, source_path, name, kind, finished)
                            VALUES (%s, %s, 43, %s, 'source.mkv', 'media', true)""",
                            (other, 7 if change == "conflicting_link_id" else 8,
                             self.source + "-other" if change == "conflicting_link_id" else self.source))
                    if change == "conflicting_owner":
                        cur.execute("UPDATE public.plex_download_files SET request_id = %s "
                                    "WHERE id = %s", (self.request, self.receipt))
                if change == "source":
                    Path(self.source).write_bytes(b"active")
                elif change == "destination_missing":
                    Path(self.destination).unlink()
                elif change == "destination_size":
                    Path(self.destination).write_bytes(b"wrong size")
                self.assertEqual(plex_service.reconcile_late_file_ownership(), 0)
                if change != "conflicting_owner":
                    self.assertIsNone(self.owner()[0])
                Path(self.source).unlink(missing_ok=True)
                Path(self.destination).write_bytes(b"media")

    def test_concurrent_polls_bind_once(self):
        self.seed()
        outcomes = []
        def reconcile():
            try:
                outcomes.append(plex_service.reconcile_late_file_ownership())
            except Exception as exc:
                outcomes.append(exc)
        threads = [threading.Thread(target=reconcile) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), [0, 1])
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM public.plex_download_events "
                        "WHERE file_id = %s AND state = 'ownership_bound'", (self.receipt,))
            self.assertEqual(cur.fetchone()[0], 1)
