import unittest
import sys
from datetime import datetime
from types import ModuleType
from unittest.mock import patch

original_database = sys.modules.get("backend.database.database")
fake_database = ModuleType("backend.database.database")
fake_database.get_db_conn = lambda: None
fake_database.put_db_conn = lambda _conn: None
sys.modules["backend.database.database"] = fake_database
from backend.services.race import archive, archive_baseline, draft, leaderboard, race_service
if original_database is None:
    sys.modules.pop("backend.database.database", None)
else:
    sys.modules["backend.database.database"] = original_database


class Cursor:
    def __init__(self, fetchone=None, fetchall=None):
        self.statements = []
        self.fetchone_values = list(fetchone or [])
        self.fetchall_values = list(fetchall or [])
        self.rowcount = 2

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        self.statements.append((sql, params))

    def fetchone(self):
        return self.fetchone_values.pop(0)

    def fetchall(self):
        return self.fetchall_values.pop(0)


class Connection:
    def __init__(self, cursor):
        self.test_cursor = cursor
        self.commits = 0

    def cursor(self):
        return self.test_cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


class RedraftCursor(Cursor):
    def __init__(self):
        super().__init__()
        self.assignments = {"3": "Alex"}
        self.saved_starts = {"3": 12}
        self.cached_standings = True
        self.grid_start = 4
        self.next_row = None
        self.next_rows = []

    def execute(self, sql, params=None):
        super().execute(sql, params)
        if "DELETE FROM indy_pool_draft_starting_positions" in sql:
            self.saved_starts.clear()
        elif "DELETE FROM indy_pool_assignments" in sql:
            self.assignments.clear()
        elif "DELETE FROM indy_pool_standings_cache" in sql:
            self.cached_standings = False
        elif "SELECT sg.driver_name" in sql:
            self.next_row = None if params[0] in self.assignments else ("Scott",)
        elif "INSERT INTO indy_pool_assignments" in sql:
            self.assignments[params[1]] = params[0]
        elif "SELECT participant_name FROM indy_pool_draft_order" in sql:
            self.next_rows = [("Alex",)]
        elif "SELECT COUNT(*) FROM indy_pool_starting_grid" in sql:
            self.next_row = (1,)
        elif "INSERT INTO indy_pool_draft_starting_positions" in sql:
            self.saved_starts = {number: self.grid_start for number in self.assignments}

    def fetchone(self):
        return self.next_row

    def fetchall(self):
        return self.next_rows


class RaceDraftBaselineTest(unittest.TestCase):
    def test_legacy_archive_enriches_completed_cache_without_writes(self):
        pool = {"Alex": [
            {"number": "3", "name": "Scott"}, {"number": "9", "name": "Other"},
        ]}
        cached = [{"name": "Alex", "average_position": 1.5, "drivers": [
            {"number": "3", "name": "Scott", "position": 1},
            {"number": "9", "name": "Other", "position": 2},
        ]}]
        cursor = Cursor(fetchall=[[], [
            (1, "Alex", "3", "Scott", 2, 1),
            (1, "Alex", "9", "Other", 1, 2),
        ]])
        with (patch.object(leaderboard, "load_pool_from_db", return_value=pool),
              patch.object(leaderboard, "get_db_conn", return_value=Connection(cursor)),
              patch.object(leaderboard, "put_db_conn")):
            result = leaderboard.enrich_pool_standings_with_draft_baseline(
                38, cached, "RACE_COMPLETED", "2026-05-24T19:00:00")
        self.assertEqual(1.5, result[0]["original_average_position"])
        self.assertEqual([2, 1], [d["starting_position"] for d in result[0]["drivers"]])
        self.assertEqual(1.5, result[0]["average_position"])
        self.assertNotIn("starting_position", cached[0]["drivers"][0])
        self.assertTrue(all(sql.lstrip().startswith("SELECT") for sql, _ in cursor.statements))
        self.assertEqual((38, 2026, "Indianapolis 500", datetime(2026, 5, 24, 19)),
                         cursor.statements[-1][1])

    def test_archive_resolver_rejects_conflict_missing_and_wrong_identity(self):
        pool = {"Alex": [{"number": "3", "name": "Scott"}, {"number": "9", "name": "Other"}]}
        cached = [{"name": "Alex", "drivers": [
            {"number": "3", "name": "Scott", "position": 1},
            {"number": "9", "name": "Other", "position": 2},
        ]}]
        good = [(1, "Alex", "3", "Scott", 2, 1), (1, "Alex", "9", "Other", 1, 2)]
        for rows in (good + [(2, "Alex", "3", "Scott", 1, 1),
                             (2, "Alex", "9", "Other", 2, 2)],
                     good[:1],
                     [(1, "Alex", "3", "Wrong", 2, 1), good[1]],
                     [(1, "Alex", "3", "Scott", None, 1), good[1]]):
            with self.subTest(rows=rows):
                cursor = Cursor(fetchall=[rows])
                self.assertEqual({}, archive_baseline.verified_archive_starts(
                    cursor, 38, pool, cached, "2026-05-24T19:00:00"))

    def test_matching_cache_and_archive_with_incomplete_finishes_are_rejected(self):
        pool = {"Alex": [{"number": "3", "name": "Scott"}, {"number": "9", "name": "Other"}]}
        for finishes in ((1, 1), (1, 3)):
            with self.subTest(finishes=finishes):
                cached = [{"name": "Alex", "drivers": [
                    {"number": "3", "name": "Scott", "position": finishes[0]},
                    {"number": "9", "name": "Other", "position": finishes[1]},
                ]}]
                cursor = Cursor(fetchall=[[
                    (1, "Alex", "3", "Scott", 2, finishes[0]),
                    (1, "Alex", "9", "Other", 1, finishes[1]),
                ]])
                self.assertEqual({}, archive_baseline.verified_archive_starts(
                    cursor, 38, pool, cached, "2026-05-24T19:00:00"))

    def test_last_pick_captures_start_before_initial_cache(self):
        cursor = Cursor(fetchone=[(2,)], fetchall=[["Alex"]])
        connection = Connection(cursor)
        with (
            patch.object(draft, "get_db_conn", return_value=connection),
            patch.object(draft, "put_db_conn"),
            patch.object(draft, "get_current_draft_status", return_value=(1, 1)),
            patch.object(draft, "seed_leaderboard") as seed,
            patch.object(draft, "save_pool_standings_to_db") as save,
        ):
            draft.advance_draft(7)

        statements = "\n".join(sql for sql, _ in cursor.statements)
        self.assertIn("INSERT INTO indy_pool_draft_starting_positions", statements)
        self.assertIn("event_status = 'PRE_RACE'", statements)
        self.assertEqual(1, connection.commits)
        seed.assert_called_once_with()
        save.assert_called_once_with(7)

    def test_reset_clears_only_the_selected_pool_baseline(self):
        cursor = Cursor()
        connection = Connection(cursor)
        with patch.object(draft, "get_db_conn", return_value=connection), patch.object(draft, "put_db_conn"):
            draft.reset_draft(7, [{"name": "Alex", "position": 1}])

        deletes = [(sql, params) for sql, params in cursor.statements if sql.startswith("DELETE FROM indy_pool_")]
        self.assertEqual([
            (f"DELETE FROM {table} WHERE pool_id = %s", (7,))
            for table in (
                "indy_pool_draft_starting_positions",
                "indy_pool_assignments",
                "indy_pool_standings_cache",
                "indy_pool_draft_order",
                "indy_pool_draft_status",
            )
        ], deletes)

    def test_completed_pool_can_be_reset_picked_and_snapshotted_again(self):
        cursor = RedraftCursor()
        connection = Connection(cursor)
        with (
            patch.object(draft, "get_db_conn", return_value=connection),
            patch.object(draft, "put_db_conn"),
            patch.object(draft, "get_current_draft_status", return_value=(1, 0)),
            patch.object(draft, "seed_leaderboard"),
            patch.object(draft, "save_pool_standings_to_db") as save,
        ):
            self.assertFalse(draft.assign_driver_to_participant(7, "Alex", "3", 1))
            draft.reset_draft(7, [{"name": "Alex", "position": 1}])
            self.assertFalse(cursor.assignments)
            self.assertFalse(cursor.saved_starts)
            self.assertFalse(cursor.cached_standings)
            self.assertTrue(draft.assign_driver_to_participant(7, "Alex", "3", 1))
            draft.advance_draft(7)

        self.assertEqual({"3": 4}, cursor.saved_starts)
        save.assert_called_once_with(7)

    def test_cached_standings_gain_baseline_without_changing_final_average(self):
        cursor = Cursor(fetchall=[[('3', 12), ('4', 6)]])
        connection = Connection(cursor)
        cached = [{
            "name": "Alex",
            "average_position": 4.0,
            "drivers": [
                {"name": "Scott", "number": "3", "position": 3},
                {"name": "Other", "number": "4", "position": 5},
            ],
        }]
        with (
            patch.object(leaderboard, "load_pool_from_db", return_value={
                "Alex": [{"number": "3"}, {"number": "4"}],
            }),
            patch.object(leaderboard, "get_db_conn", return_value=connection),
            patch.object(leaderboard, "put_db_conn"),
        ):
            result = leaderboard.enrich_pool_standings_with_draft_baseline(7, cached)

        self.assertEqual(9.0, result[0]["original_average_position"])
        self.assertEqual(4.0, result[0]["average_position"])
        self.assertEqual(12, result[0]["drivers"][0]["starting_position"])
        self.assertNotIn("starting_position", cached[0]["drivers"][0])

    def test_incomplete_baseline_is_unknown(self):
        cursor = Cursor(fetchall=[[('3', 12)]])
        with (
            patch.object(leaderboard, "load_pool_from_db", return_value={
                "Alex": [{"number": "3"}, {"number": "4"}],
            }),
            patch.object(leaderboard, "get_db_conn", return_value=Connection(cursor)),
            patch.object(leaderboard, "put_db_conn"),
        ):
            result = leaderboard.enrich_pool_standings_with_draft_baseline(7, [{
                "name": "Alex", "average_position": 3.0,
                "drivers": [{"number": "3", "position": 3}],
            }])
        self.assertIsNone(result[0]["original_average_position"])

    def test_leaderboard_response_keeps_existing_fields(self):
        cached = [{"name": "Alex", "average_position": 3.0, "drivers": []}]
        with (
            patch.object(leaderboard, "load_pool_standings_from_db", return_value=(cached, "now")),
            patch.object(leaderboard, "get_pool_race_status", return_value="RACE_COMPLETED"),
            patch.object(leaderboard, "enrich_pool_standings_with_draft_baseline", return_value=cached),
        ):
            result = race_service.get_leaderboard(7)
        self.assertTrue(result["success"])
        self.assertEqual(cached, result["standings"])
        self.assertEqual("now", result["updatedAt"])
        self.assertEqual("RACE_COMPLETED", result["race_status"])

    def test_archive_uses_only_saved_starting_position(self):
        cursor = Cursor(fetchone=[("Indy",), None, (2,), (11,)])
        with patch.object(archive, "get_db_conn", return_value=Connection(cursor)), patch.object(archive, "put_db_conn"):
            result = archive.archive_pool(7, 2026)
        self.assertTrue(result["success"])
        sql = "\n".join(statement for statement, _ in cursor.statements)
        self.assertIn("draft_start.starting_position,", sql)
        self.assertIn("draft_start.pool_id = assignments.pool_id", sql)
        self.assertNotIn("indy_pool_starting_grid", sql)

    def test_archive_without_snapshot_returns_unknown_start_not_current_grid(self):
        cursor = Cursor(fetchone=[(11, 2026, "Indy 500", 7, "Pool", None, None)], fetchall=[[
            ("Alex", "3", "Scott", 1, None, 3, "Running", 200),
        ]])
        with patch.object(archive, "get_db_conn", return_value=Connection(cursor)), patch.object(archive, "put_db_conn"):
            result = archive.get_archive_entries(11)
        self.assertIsNone(result["entries"][0]["starting_position"])


if __name__ == "__main__":
    unittest.main()
