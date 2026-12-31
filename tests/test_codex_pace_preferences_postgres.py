"""Disposable PostgreSQL proof for per-user saves and import races."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

import psycopg2

from backend.database.migration_runner import (
    MIGRATIONS_DIR,
    _ensure_migration_table,
    discover_migrations,
    downgrade,
    upgrade,
)
from backend.services import codex_pace_preferences_service as service


class PacePreferencePostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = Path(os.environ.get("REMIHUB_TEST_POSTGRES_BIN", "/usr/lib/postgresql/16/bin"))
        if not all((cls.bin / name).is_file() for name in ("initdb", "pg_ctl")):
            raise unittest.SkipTest("Disposable PostgreSQL tools unavailable")
        cls.temp = tempfile.TemporaryDirectory(prefix="codex-pace-pg-")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.socket = root / "socket"
        cls.socket.mkdir()
        cls.data = root / "data"
        subprocess.run([str(cls.bin / "initdb"), "-D", str(cls.data), "-U", "pace_fixture",
                        "--auth=trust", "--no-locale", "--encoding=UTF8"], check=True, capture_output=True)
        started = subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-l", str(root / "postgres.log"),
                                  "-o", f"-F -k {cls.socket} -p 55497 -c listen_addresses=''",
                                  "-w", "start"], capture_output=True)
        if started.returncode:
            log = (root / "postgres.log").read_text() if (root / "postgres.log").exists() else ""
            if "Operation not permitted" in log:
                raise unittest.SkipTest("Sandbox blocks disposable PostgreSQL Unix sockets")
            raise RuntimeError(f"Disposable PostgreSQL startup failed: {started.stderr.decode()} {log}")
        cls.addClassCleanup(cls.stop_cluster)
        migrations = discover_migrations(MIGRATIONS_DIR)
        if [(item.version, item.name) for item in migrations[-2:]] != [
            ("0051", "codex_quota_alert_settings"),
            ("0052", "codex_pace_preferences"),
        ] or migrations[-1].down_path is None:
            raise AssertionError("Codex pace migration is not ordered and reversible")
        cls.migration = migrations[-1]
        with cls.connect() as conn, conn.cursor() as cur:
            # Minimal predecessor user contract; the feature tables use shipped SQL.
            cur.execute("CREATE TABLE public.remihub_users (id uuid PRIMARY KEY);")
            cur.execute((MIGRATIONS_DIR / "0036_portal_quick_access.up.sql").read_text(encoding="utf-8"))
        with cls.connect() as conn:
            _ensure_migration_table(conn)
            if upgrade(conn, [cls.migration]) != 1:
                raise AssertionError("Codex pace migration was not applied")

    @classmethod
    def tearDownClass(cls):
        with cls.connect() as conn:
            if downgrade(conn, [cls.migration], 1) != 1:
                raise AssertionError("Codex pace migration was not rolled back")
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.codex_pace_preferences');")
                if cur.fetchone()[0] is not None:
                    raise AssertionError("Codex pace table survived rollback")
                cur.execute("SELECT COUNT(*) FROM public.schema_migrations WHERE version = '0052';")
                if cur.fetchone()[0] != 0:
                    raise AssertionError("Codex pace migration record survived rollback")

    @classmethod
    def connect(cls):
        return psycopg2.connect(host=str(cls.socket), port=55497, user="pace_fixture", dbname="postgres")

    @classmethod
    def stop_cluster(cls):
        subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-m", "immediate", "-w", "stop"],
                       check=True, capture_output=True)

    def test_persistence_isolation_and_shortcut_noninterference(self):
        alice, bob = str(uuid4()), str(uuid4())
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO public.remihub_users (id) VALUES (%s), (%s)", (alice, bob))
            cur.execute("INSERT INTO public.portal_quick_access (user_id, shortcuts) VALUES (%s, %s)",
                        (alice, ["fitness", "race_day", "finance"]))
        with self.connect() as conn:
            self.assertIsNone(service.get_tolerance(alice, conn))
            self.assertEqual(service.save_tolerance(alice, 4, conn=conn), 4)
        with self.connect() as conn:
            self.assertEqual(service.get_tolerance(alice, conn), 4)
            self.assertIsNone(service.get_tolerance(bob, conn))
            self.assertEqual(service.save_tolerance(bob, 0, conn=conn), 0)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT shortcuts FROM public.portal_quick_access WHERE user_id = %s", (alice,))
            self.assertEqual(cur.fetchone()[0], ["fitness", "race_day", "finance"])
            cur.execute("SELECT COUNT(*) FROM public.portal_quick_access WHERE user_id = %s", (bob,))
            self.assertEqual(cur.fetchone()[0], 0)

    def test_conditional_import_cannot_overwrite_saved_or_racing_value(self):
        user_id = str(uuid4())
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO public.remihub_users (id) VALUES (%s)", (user_id,))
        with ThreadPoolExecutor(max_workers=2) as pool:
            def import_value(points):
                with self.connect() as conn:
                    return service.save_tolerance(user_id, points, import_if_unset=True, conn=conn)
            first = pool.submit(import_value, 5)
            second = pool.submit(import_value, 7)
            results = [first.result(), second.result()]
        self.assertEqual(results[0], results[1])
        self.assertIn(results[0], (5, 7))
        with self.connect() as conn:
            self.assertEqual(service.save_tolerance(user_id, 9, conn=conn), 9)
        with self.connect() as conn:
            self.assertEqual(service.save_tolerance(user_id, 3, import_if_unset=True, conn=conn), 9)

    def test_migrated_constraints_and_user_cascade(self):
        user_id = str(uuid4())
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO public.remihub_users (id) VALUES (%s)", (user_id,))
            cur.execute("INSERT INTO public.codex_pace_preferences (user_id, tolerance_points) VALUES (%s, %s)",
                        (user_id, 100))
            cur.execute("SELECT updated_at FROM public.codex_pace_preferences WHERE user_id = %s", (user_id,))
            self.assertIsNotNone(cur.fetchone()[0])
        for invalid in (-1, 101):
            with self.assertRaises(psycopg2.errors.CheckViolation):
                with self.connect() as conn, conn.cursor() as cur:
                    cur.execute("UPDATE public.codex_pace_preferences SET tolerance_points = %s WHERE user_id = %s",
                                (invalid, user_id))
        with self.assertRaises(psycopg2.errors.ForeignKeyViolation):
            with self.connect() as conn, conn.cursor() as cur:
                cur.execute("INSERT INTO public.codex_pace_preferences (user_id, tolerance_points) VALUES (%s, 2)",
                            (str(uuid4()),))
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM public.remihub_users WHERE id = %s", (user_id,))
            cur.execute("SELECT COUNT(*) FROM public.codex_pace_preferences WHERE user_id = %s", (user_id,))
            self.assertEqual(cur.fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
