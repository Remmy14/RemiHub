"""Challenge edit regressions against an isolated local PostgreSQL fixture."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg2
from psycopg2 import pool


class OfflinePool:
    def __init__(self, *_args, **_kwargs):
        pass


with patch.object(pool, "ThreadedConnectionPool", OfflinePool):
    from backend.services import fitness_challenges_service as service


class ChallengePostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = Path(os.environ.get("REMIHUB_TEST_POSTGRES_BIN", "/usr/lib/postgresql/16/bin"))
        if not all((cls.bin / command).is_file() for command in ("initdb", "pg_ctl")):
            raise unittest.SkipTest("Disposable PostgreSQL tools unavailable")
        cls.temp = tempfile.TemporaryDirectory(prefix="fitness-challenges-pg-")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.socket = root / "socket"
        cls.socket.mkdir()
        cls.data = root / "data"
        subprocess.run([str(cls.bin / "initdb"), "-D", str(cls.data), "-U", "challenge_fixture",
                        "--auth=trust", "--no-locale", "--encoding=UTF8"], check=True, capture_output=True)
        started = subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-l", str(root / "postgres.log"),
                                  "-o", f"-F -k {cls.socket} -p 55495 -c listen_addresses=''",
                                  "-w", "start"], capture_output=True)
        if started.returncode:
            log = (root / "postgres.log").read_text() if (root / "postgres.log").exists() else ""
            if "Operation not permitted" in log:
                raise unittest.SkipTest("Sandbox blocks disposable PostgreSQL Unix sockets")
            raise RuntimeError(f"Disposable PostgreSQL startup failed: {started.stderr.decode()} {log}")
        cls.addClassCleanup(cls.stop_cluster)
        with cls.connect() as conn, conn.cursor() as cur:
            # Test-only schema with real UUID columns and relevant foreign keys; no migrations are applied.
            cur.execute("""
                CREATE TABLE public.remihub_users (
                    id uuid PRIMARY KEY, display_name text, email text, is_active boolean NOT NULL);
                CREATE TABLE public.fitness_challenges (
                    id uuid PRIMARY KEY, name text NOT NULL, description text,
                    challenge_type text NOT NULL, activity text NOT NULL, activity_description text,
                    start_date date NOT NULL, deadline date NOT NULL,
                    target_distance_miles numeric NOT NULL, required_workouts_per_week integer,
                    weekly_checkin_day integer, target_weight_loss_percent numeric,
                    updated_at timestamptz DEFAULT now());
                CREATE TABLE public.fitness_challenge_memberships (
                    challenge_id uuid REFERENCES public.fitness_challenges(id),
                    user_id uuid REFERENCES public.remihub_users(id),
                    PRIMARY KEY (challenge_id, user_id));
                CREATE TABLE public.fitness_challenge_entries (
                    id uuid PRIMARY KEY, challenge_id uuid REFERENCES public.fitness_challenges(id),
                    user_id uuid REFERENCES public.remihub_users(id),
                    activity_date date NOT NULL, distance_miles numeric NOT NULL);
                CREATE TABLE public.fitness_challenge_photos (
                    id uuid PRIMARY KEY, challenge_id uuid REFERENCES public.fitness_challenges(id),
                    entry_id uuid REFERENCES public.fitness_challenge_entries(id));
                CREATE TABLE public.fitness_challenge_weighins (
                    id uuid PRIMARY KEY, challenge_id uuid REFERENCES public.fitness_challenges(id),
                    user_id uuid REFERENCES public.remihub_users(id));
                CREATE TABLE public.fitness_challenge_weighin_photos (
                    id uuid PRIMARY KEY, challenge_id uuid REFERENCES public.fitness_challenges(id),
                    weighin_id uuid REFERENCES public.fitness_challenge_weighins(id),
                    share_photo boolean NOT NULL DEFAULT false);
            """)

    @classmethod
    def stop_cluster(cls):
        subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-m", "immediate", "-w", "stop"],
                       check=True, capture_output=True)

    @classmethod
    def connect(cls):
        return psycopg2.connect(host=str(cls.socket), port=55495, user="challenge_fixture", dbname="postgres")

    def setUp(self):
        self.challenge, self.owner, self.other, self.entry, self.photo = (str(uuid4()) for _ in range(5))
        self.patches = [patch.object(service, "get_db_conn", side_effect=self.connect),
                        patch.object(service, "put_db_conn", side_effect=lambda conn: conn.close())]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE public.fitness_challenge_weighin_photos, public.fitness_challenge_weighins, "
                        "public.fitness_challenge_photos, public.fitness_challenge_entries, "
                        "public.fitness_challenge_memberships, public.fitness_challenges, public.remihub_users")
            cur.executemany("INSERT INTO public.remihub_users VALUES (%s,%s,%s,true)",
                            [(self.owner, "Owner", "owner@example.invalid"),
                             (self.other, "Other", "other@example.invalid")])
            cur.execute("""INSERT INTO public.fitness_challenges
                (id,name,challenge_type,activity,start_date,deadline,target_distance_miles)
                VALUES (%s,'Original','cumulative_distance','Walking','2026-12-01','2026-12-31',10)""",
                (self.challenge,))
            cur.execute("INSERT INTO public.fitness_challenge_memberships VALUES (%s,%s)",
                        (self.challenge, self.owner))
            cur.execute("""INSERT INTO public.fitness_challenge_entries VALUES
                (%s,%s,%s,'2026-12-05',3)""", (self.entry, self.challenge, self.owner))
            cur.execute("INSERT INTO public.fitness_challenge_photos VALUES (%s,%s,%s)",
                        (self.photo, self.challenge, self.entry))

    def test_details_edit_after_activity_preserves_progress_and_photo(self):
        updated = service.update(self.challenge, {"name": "Updated", "deadline": date(2027, 1, 5)})
        self.assertEqual(updated["name"], "Updated")
        detail = service.detail(self.challenge, self.owner)
        self.assertEqual(detail["participants"][0]["total_distance_miles"], 3)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM public.fitness_challenge_photos WHERE entry_id=%s", (self.entry,))
            self.assertEqual(str(cur.fetchone()[0]), self.photo)
        with self.assertRaises(service.Conflict):
            service.update(self.challenge, {"start_date": date(2026, 12, 6)})
        self.assertEqual(service.detail(self.challenge, self.owner)["name"], "Updated")

    def test_participant_replacement_uses_admin_lookup_and_retains_history(self):
        with self.assertRaises(service.NotFound):
            service.detail(self.challenge, self.other)
        self.assertEqual(len(service.replace_participants(self.challenge, [self.owner, self.other])["participants"]), 2)
        self.assertEqual([str(item["user_id"]) for item in
                          service.replace_participants(self.challenge, [self.other])["participants"]], [self.other])
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM public.fitness_challenge_entries WHERE id=%s", (self.entry,))
            self.assertEqual(str(cur.fetchone()[0]), self.entry)
            cur.execute("SELECT id FROM public.fitness_challenge_photos WHERE id=%s", (self.photo,))
            self.assertEqual(str(cur.fetchone()[0]), self.photo)
        restored = service.replace_participants(self.challenge, [self.owner, self.other])
        owner = next(item for item in restored["participants"] if str(item["user_id"]) == self.owner)
        self.assertEqual(owner["total_distance_miles"], 3)
