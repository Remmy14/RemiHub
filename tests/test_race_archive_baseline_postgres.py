"""Legacy Race Day recovery against an isolated, disposable PostgreSQL cluster."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import ModuleType
from unittest.mock import patch

import psycopg2

original_database = sys.modules.get("backend.database.database")
fake_database = ModuleType("backend.database.database")
fake_database.get_db_conn = lambda: None
fake_database.put_db_conn = lambda _conn: None
sys.modules["backend.database.database"] = fake_database
from backend.services.race import leaderboard, pool, race_service
if original_database is None:
    sys.modules.pop("backend.database.database", None)
else:
    sys.modules["backend.database.database"] = original_database


class RaceArchiveBaselinePostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pg_bin = Path(os.environ.get("REMIHUB_TEST_POSTGRES_BIN", "/usr/lib/postgresql/16/bin"))
        if not (cls.pg_bin / "initdb").is_file():
            raise unittest.SkipTest("Disposable PostgreSQL tools unavailable")
        cls.temp = tempfile.TemporaryDirectory(prefix="race-baseline-pg-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.socket = cls.root / "socket"
        cls.socket.mkdir(mode=0o700)
        cls.data = cls.root / "data"
        subprocess.run([str(cls.pg_bin / "initdb"), "-D", str(cls.data), "-U", "race_fixture",
                        "--auth=trust", "--no-locale", "--encoding=UTF8"], check=True, capture_output=True)
        started = subprocess.run([str(cls.pg_bin / "pg_ctl"), "-D", str(cls.data),
                                  "-l", str(cls.root / "postgres.log"),
                                  "-o", f"-F -k {cls.socket} -p 55494 -c listen_addresses=''",
                                  "-w", "start"], capture_output=True)
        if started.returncode:
            log = (cls.root / "postgres.log").read_text() if (cls.root / "postgres.log").exists() else ""
            if "could not bind Unix address" in log and "Operation not permitted" in log:
                raise unittest.SkipTest("Sandbox prohibits disposable PostgreSQL Unix sockets")
            raise RuntimeError(f"Disposable PostgreSQL startup failed: {started.stderr.decode()} {log}")
        cls.addClassCleanup(cls.stop_cluster)
        with cls.connect() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE indy_pool_assignments (
                    pool_id integer, participant_name text, car_number text, driver_name text);
                CREATE TABLE indy_pool_draft_status (pool_id integer, event_status text);
                CREATE TABLE indy_pool_standings_cache (
                    pool_id integer, standings_json jsonb, updated_at timestamp);
                CREATE TABLE indy_pool_archives (
                    id integer PRIMARY KEY, pool_id integer, year integer,
                    race_name text, archived_at timestamp);
                CREATE TABLE indy_pool_archive_entries (
                    archive_id integer, participant_name text, car_number text,
                    driver_name text, starting_position integer, finishing_position integer);
            """)
            cur.execute((Path(__file__).resolve().parents[1] /
                         "backend/database/migrations/0031_indy_draft_starting_positions.up.sql").read_text())

    @classmethod
    def connect(cls):
        return psycopg2.connect(host=str(cls.socket), port=55494,
                                user="race_fixture", dbname="postgres")

    @classmethod
    def stop_cluster(cls):
        subprocess.run([str(cls.pg_bin / "pg_ctl"), "-D", str(cls.data),
                        "-m", "immediate", "-w", "stop"], check=True, capture_output=True)

    def setUp(self):
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE indy_pool_assignments, indy_pool_draft_status, "
                        "indy_pool_standings_cache, indy_pool_archives, "
                        "indy_pool_archive_entries, indy_pool_draft_starting_positions")
        for module in (pool, leaderboard):
            getter = patch.object(module, "get_db_conn", side_effect=self.connect)
            putter = patch.object(module, "put_db_conn", side_effect=lambda conn: conn.close())
            getter.start(); putter.start()
            self.addCleanup(getter.stop); self.addCleanup(putter.stop)

    def seed_pool(self, pool_id, archive_id, *, archive=True):
        standings = []
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO indy_pool_draft_status VALUES (%s, 'RACE_COMPLETED')", (pool_id,))
            for index in range(1, 34):
                participant = f"Participant {index % 5}"
                car = str(index)
                driver = "Scott McLaughlin" if index == 3 else f"Driver {index}"
                finish = 3 if index == 3 else (9 if index == 9 else index)
                start = 9 if index == 3 else (3 if index == 9 else index)
                cur.execute("INSERT INTO indy_pool_assignments VALUES (%s, %s, %s, %s)",
                            (pool_id, participant, car, driver))
                if archive:
                    cur.execute("INSERT INTO indy_pool_archive_entries VALUES (%s, %s, %s, %s, %s, %s)",
                                (archive_id, participant, car, driver, start, finish))
                entry = next((item for item in standings if item["name"] == participant), None)
                if entry is None:
                    entry = {"name": participant, "drivers": [], "average_position": 0.0}
                    standings.append(entry)
                entry["drivers"].append({"name": driver, "number": car, "position": finish})
            for entry in standings:
                entry["average_position"] = round(sum(d["position"] for d in entry["drivers"]) /
                                                  len(entry["drivers"]), 2)
            cur.execute("INSERT INTO indy_pool_standings_cache VALUES (%s, %s::jsonb, %s)",
                        (pool_id, json.dumps(standings), "2026-05-24 19:00:00"))
            if archive:
                cur.execute("INSERT INTO indy_pool_archives VALUES (%s, %s, 2026, 'Indianapolis 500', %s)",
                            (archive_id, pool_id, "2026-05-26 12:00:00"))
        return standings

    def response(self, pool_id):
        result = race_service.get_leaderboard(pool_id)
        self.assertTrue(result["success"], result)
        return result

    def test_two_legacy_pools_recover_all_starts_without_get_writes(self):
        originals = {38: self.seed_pool(38, 1), 39: self.seed_pool(39, 2)}
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM indy_pool_draft_starting_positions")
            self.assertEqual(0, cur.fetchone()[0])
        for pool_id in (38, 39):
            result = self.response(pool_id)
            self.assertEqual("2026-05-24T19:00:00", result["updatedAt"])
            self.assertEqual("RACE_COMPLETED", result["race_status"])
            by_name = {entry["name"]: entry for entry in result["standings"]}
            for original in originals[pool_id]:
                entry = by_name[original["name"]]
                starts = [driver["starting_position"] for driver in entry["drivers"]]
                self.assertTrue(all(start is not None for start in starts))
                self.assertEqual(round(sum(starts) / len(starts), 2), entry["original_average_position"])
                self.assertEqual(original["average_position"], entry["average_position"])
            drivers = {d["number"]: d for e in result["standings"] for d in e["drivers"]}
            self.assertEqual((9, 3), (drivers["3"]["starting_position"], drivers["3"]["position"]))
            self.assertEqual((3, 9), (drivers["9"]["starting_position"], drivers["9"]["position"]))
            self.assertEqual((1, 1), (drivers["1"]["starting_position"], drivers["1"]["position"]))
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM indy_pool_draft_starting_positions")
            self.assertEqual(0, cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM indy_pool_archive_entries")
            self.assertEqual(66, cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM indy_pool_assignments")
            self.assertEqual(66, cur.fetchone()[0])

    def test_snapshot_is_authoritative_even_when_partial(self):
        self.seed_pool(38, 1)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO indy_pool_draft_starting_positions VALUES (38, '3', 12)")
        result = self.response(38)
        drivers = {d["number"]: d for e in result["standings"] for d in e["drivers"]}
        self.assertEqual(12, drivers["3"]["starting_position"])
        self.assertIsNone(drivers["1"]["starting_position"])
        self.assertTrue(all(e["original_average_position"] is None for e in result["standings"]))

    def test_matching_archive_and_cache_with_duplicate_finishes_are_rejected(self):
        self.seed_pool(38, 1)
        self.seed_pool(39, 2)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT standings_json FROM indy_pool_standings_cache WHERE pool_id=38")
            cached = cur.fetchone()[0]
            for entry in cached:
                for driver in entry["drivers"]:
                    if driver["number"] == "9":
                        driver["position"] = 3
            cur.execute("UPDATE indy_pool_standings_cache SET standings_json=%s::jsonb WHERE pool_id=38",
                        (json.dumps(cached),))
            cur.execute("UPDATE indy_pool_archive_entries SET finishing_position=3 "
                        "WHERE archive_id=1 AND car_number='9'")
        result = self.response(38)
        self.assertTrue(all(e["original_average_position"] is None for e in result["standings"]))
        self.assertTrue(all(d["starting_position"] is None for e in result["standings"] for d in e["drivers"]))
        self.assertTrue(all(d["starting_position"] is not None
                            for e in self.response(39)["standings"] for d in e["drivers"]))

    def test_missing_incomplete_conflicting_and_other_race_evidence(self):
        mutations = [
            "DELETE FROM indy_pool_archive_entries WHERE archive_id=1",
            "UPDATE indy_pool_archive_entries SET starting_position=NULL WHERE archive_id=1 AND car_number='3'",
            "UPDATE indy_pool_archive_entries SET driver_name='Other' WHERE archive_id=1 AND car_number='3'",
            "UPDATE indy_pool_archive_entries SET finishing_position=4 WHERE archive_id=1 AND car_number='3'",
            "UPDATE indy_pool_archives SET race_name='Other Race' WHERE id=1",
            "UPDATE indy_pool_archives SET year=2025 WHERE id=1",
            "UPDATE indy_pool_archives SET archived_at='2026-05-23' WHERE id=1",
            "UPDATE indy_pool_assignments SET driver_name='Changed' WHERE pool_id=38 AND car_number='3'",
            "UPDATE indy_pool_standings_cache SET updated_at='2026-05-27' WHERE pool_id=38",
        ]
        for sql in mutations:
            with self.subTest(sql=sql):
                with self.connect() as conn, conn.cursor() as cur:
                    cur.execute("TRUNCATE indy_pool_assignments, indy_pool_draft_status, "
                                "indy_pool_standings_cache, indy_pool_archives, "
                                "indy_pool_archive_entries, indy_pool_draft_starting_positions")
                self.seed_pool(38, 1)
                self.seed_pool(39, 2)
                with self.connect() as conn, conn.cursor() as cur:
                    cur.execute(sql)
                result = self.response(38)
                self.assertTrue(all(e["original_average_position"] is None for e in result["standings"]))
                self.assertTrue(all(d["starting_position"] is None for e in result["standings"] for d in e["drivers"]))
                self.assertTrue(all(d["starting_position"] is not None for e in self.response(39)["standings"] for d in e["drivers"]))

    def test_duplicate_evidence_must_agree_and_status_must_be_completed(self):
        self.seed_pool(38, 1)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO indy_pool_archives SELECT 3, pool_id, year, race_name, archived_at FROM indy_pool_archives WHERE id=1")
            cur.execute("INSERT INTO indy_pool_archive_entries SELECT 3, participant_name, car_number, driver_name, starting_position, finishing_position FROM indy_pool_archive_entries WHERE archive_id=1")
        self.assertTrue(all(e["original_average_position"] is not None for e in self.response(38)["standings"]))
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE indy_pool_archive_entries SET starting_position=10 WHERE archive_id=3 AND car_number='3'")
        self.assertTrue(all(e["original_average_position"] is None for e in self.response(38)["standings"]))
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE indy_pool_archive_entries SET starting_position=9 WHERE archive_id=3 AND car_number='3'")
            cur.execute("UPDATE indy_pool_draft_status SET event_status='PRE_RACE' WHERE pool_id=38")
        self.assertTrue(all(e["original_average_position"] is None for e in self.response(38)["standings"]))


if __name__ == "__main__":
    unittest.main()
