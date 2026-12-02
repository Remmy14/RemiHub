"""Focused offline checks for module, object, and progress boundaries."""
from __future__ import annotations

import unittest
import io
import random
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID

from fastapi import HTTPException
from psycopg2 import pool
from PIL import Image


class OfflinePool:
    def __init__(self, *_args, **_kwargs):
        pass

    def getconn(self):
        raise RuntimeError("No database in offline challenge tests")

    def putconn(self, _conn):
        pass


pool.ThreadedConnectionPool = OfflinePool

from backend.core.auth import AuthenticatedPrincipal, require_module_access
from backend.models.fitness_challenges_models import ChallengeCreate
from backend.routers import fitness_challenges as router
from backend.services import fitness_challenges_media as media
from backend.services import adventures_media as image_conventions
from backend.services import fitness_challenges_service as service
from backend.services.fitness_service import current_fitness_date


CHALLENGE = "11111111-1111-4111-8111-111111111111"
ENTRY = "22222222-2222-4222-8222-222222222222"
USER = "33333333-3333-4333-8333-333333333333"
OTHER = "44444444-4444-4444-8444-444444444444"


def principal(user_id=USER, role="member", modules=("fitness_challenges",)):
    return AuthenticatedPrincipal(user_id, "firebase", "user@example.invalid", "User", role, tuple(modules))


class Cursor:
    def __init__(self, rows):
        self.rows = list(rows)
        self.queries = []

    def execute(self, query, args):
        self.queries.append((query, args))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        return self.rows.pop(0) if self.rows else []


class ChallengeTests(unittest.TestCase):
    def test_membership_predicate_is_required_for_member_object_lookup(self):
        cur = Cursor([None])
        with self.assertRaises(service.NotFound):
            service.assert_challenge(cur, CHALLENGE, USER)
        sql, args = cur.queries[0]
        self.assertIn("fitness_challenge_memberships", sql)
        self.assertEqual(args, (CHALLENGE, False, USER))

    def test_entry_write_requires_ownership(self):
        cur = Cursor([{"id": CHALLENGE}, None])
        with self.assertRaises(service.NotFound):
            service.assert_entry(cur, CHALLENGE, ENTRY, USER, owner=True)
        sql, args = cur.queries[-1]
        self.assertIn("e.user_id=%s", sql)
        self.assertEqual(args, (CHALLENGE, ENTRY, True, USER))

    def test_photo_lookup_checks_entry_access_before_photo_metadata(self):
        cur = Cursor([])
        with patch.object(service, "assert_entry", side_effect=service.NotFound("Entry not found")):
            with self.assertRaises(service.NotFound):
                media._photo(cur, CHALLENGE, ENTRY, OTHER, USER)
        self.assertEqual(cur.queries, [])

    def test_photo_normalization_resizes_and_makes_thumbnail(self):
        source = io.BytesIO()
        Image.new("RGB", (3000, 1200), "blue").save(source, format="JPEG")
        mime, original, thumbnail = media._normalized(source.getvalue(), "image/jpeg", 15 * 1024 * 1024)
        self.assertEqual(mime, "image/jpeg")
        with Image.open(io.BytesIO(original)) as large, Image.open(io.BytesIO(thumbnail)) as small:
            self.assertLessEqual(max(large.size), 2560)
            self.assertLessEqual(max(small.size), 480)

    def test_photo_can_shrink_before_normalized_size_limit(self):
        noisy = Image.frombytes("RGB", (3400, 2000), random.Random(7).randbytes(3400 * 2000 * 3))
        source = io.BytesIO()
        noisy.save(source, format="JPEG", quality=35)
        raw = source.getvalue()
        limit = 3_500_000
        self.assertLess(len(raw), limit)
        with self.assertRaisesRegex(ValueError, "Normalized photo exceeds"):
            image_conventions._encode(raw, "image/jpeg", limit)
        mime, original, thumbnail = media._normalized(raw, "image/jpeg", limit)
        self.assertEqual(mime, "image/jpeg")
        self.assertLess(len(original), limit)
        with Image.open(io.BytesIO(original)) as large, Image.open(io.BytesIO(thumbnail)) as small:
            self.assertLessEqual(max(large.size), 2560)
            self.assertLessEqual(max(small.size), 480)

    def test_progress_uses_inclusive_deadline_and_remaining_distance(self):
        challenge = {"id": UUID(CHALLENGE), "challenge_type": "cumulative_distance", "start_date": date(2026, 12, 1),
                     "deadline": date(2026, 12, 5), "target_distance_miles": Decimal("50.00")}
        participant = {"user_id": UUID(USER), "email": "user@example.invalid",
                       "display_name": "User", "total_distance_miles": Decimal("20.00")}
        cur = Cursor([challenge, [participant]])

        @contextmanager
        def tx():
            yield cur

        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)):
            result = service.detail(CHALLENGE, USER)
        progress = result["participants"][0]
        self.assertEqual(progress["percent_complete"], Decimal("40.0"))
        self.assertEqual(progress["remaining_miles"], Decimal("30.00"))
        self.assertEqual(progress["average_daily_miles_needed"], Decimal("7.50"))
        expired = service._progress(participant, challenge, date(2026, 12, 6))
        self.assertIsNone(expired["average_daily_miles_needed"])

    def test_weekly_goals_prorate_boundary_weeks_and_do_not_carry_surplus(self):
        challenge = {"start_date": date(2026, 11, 4), "deadline": date(2026, 11, 17),
                     "required_workouts_per_week": 3}
        counts = {date(2026, 11, 4): 1, date(2026, 11, 5): 1,
                  date(2026, 11, 6): 1, date(2026, 11, 8): 1,
                  date(2026, 11, 9): 1, date(2026, 11, 16): 1}
        result = service._weekly_progress({"user_id": USER}, challenge, date(2026, 11, 18), counts)
        weeks = result["weekly_results"]
        self.assertEqual([(week["required_workouts"], week["workout_count"], week["successful"])
                          for week in weeks], [(3, 4, True), (3, 1, False), (1, 1, True)])
        self.assertEqual((weeks[0]["week_start"], weeks[0]["week_end"]),
                         (date(2026, 11, 2), date(2026, 11, 8)))
        self.assertEqual((result["successful_weeks"], result["success_percentage"],
                          result["current_success_streak"], result["longest_success_streak"],
                          result["total_workouts"]), (2, 66.7, 1, 1, 6))

    def test_open_week_excluded_from_success_history_and_zero_weeks_count(self):
        challenge = {"start_date": date(2026, 12, 28), "deadline": date(2027, 1, 10),
                     "required_workouts_per_week": 2}
        result = service._weekly_progress({"user_id": USER}, challenge, date(2027, 1, 4),
                                          {date(2027, 1, 4): 3})
        self.assertEqual(result["completed_weeks"], 1)
        self.assertEqual(result["successful_weeks"], 0)
        self.assertEqual(result["current_week"]["week_start"], date(2027, 1, 4))
        self.assertEqual(result["current_week"]["workout_count"], 3)
        self.assertEqual(result["current_week"]["percent_complete"], 100)
        self.assertEqual(result["total_workouts"], 3)

    def test_weekly_detail_uses_shared_membership_and_entry_tables(self):
        challenge = {"id": UUID(CHALLENGE), "challenge_type": "weekly_workouts",
                     "start_date": date(2026, 11, 30), "deadline": date(2026, 12, 13),
                     "required_workouts_per_week": 2}
        member = {"user_id": UUID(USER), "email": "user@example.invalid",
                  "display_name": "User", "total_distance_miles": Decimal("0")}
        workout = {"challenge_id": UUID(CHALLENGE), "user_id": UUID(USER),
                   "activity_date": date(2026, 12, 1), "workouts": 2}
        cur = Cursor([challenge, [member], [workout]])

        @contextmanager
        def tx():
            yield cur

        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 8)):
            result = service.detail(CHALLENGE, USER)
        progress = result["participants"][0]
        self.assertEqual(result["today"], date(2026, 12, 8))
        self.assertEqual((progress["completed_weeks"], progress["successful_weeks"],
                          progress["current_success_streak"], progress["total_workouts"]), (1, 1, 1, 2))
        self.assertIn("fitness_challenge_memberships", cur.queries[0][0])
        self.assertIn("fitness_challenge_entries", cur.queries[-1][0])

    def test_timezone_transitions_select_local_calendar_date(self):
        with patch.dict("os.environ", {"REMIHUB_FITNESS_TIMEZONE": "America/New_York"}):
            self.assertEqual(current_fitness_date(datetime(2026, 3, 8, 4, 30, tzinfo=timezone.utc)), date(2026, 3, 7))
            self.assertEqual(current_fitness_date(datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc)), date(2026, 3, 8))
            self.assertEqual(current_fitness_date(datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)), date(2026, 11, 1))
            self.assertEqual(current_fitness_date(datetime(2026, 11, 2, 4, 30, tzinfo=timezone.utc)), date(2026, 11, 1))

    def test_weekly_create_contract_rejects_distance_fields(self):
        base = {"name": "Workouts", "challenge_type": "weekly_workouts", "start_date": "2026-12-01",
                "deadline": "2026-12-31", "required_workouts_per_week": 3, "participant_ids": [USER]}
        self.assertEqual(ChallengeCreate(**base).required_workouts_per_week, 3)
        with self.assertRaises(ValueError):
            ChallengeCreate(**base, target_distance_miles="5")

    def test_weekly_entry_reuses_member_guard_and_rejects_future_or_distance(self):
        challenge = {"id": CHALLENGE, "challenge_type": "weekly_workouts",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31)}
        values = {"activity_date": date(2026, 12, 2), "workout_details": "Strength"}
        cur = Cursor([challenge, {"id": ENTRY}])

        @contextmanager
        def tx():
            yield cur

        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)):
            created = service.create_entry(CHALLENGE, USER, values)
            self.assertEqual(created["id"], ENTRY)
            self.assertIsNone(created["distance_miles"])
        self.assertIn("fitness_challenge_memberships", cur.queries[0][0])
        self.assertIn("workout_details", cur.queries[-1][0])
        self.assertEqual(cur.queries[-1][1][3], Decimal("0"))
        for invalid in ({**values, "activity_date": date(2026, 12, 3)},
                        {**values, "distance_miles": Decimal("1")}):
            cur = Cursor([challenge])
            with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)):
                with self.assertRaises(service.Conflict):
                    service.create_entry(CHALLENGE, USER, invalid)

    def test_weekly_database_sentinels_stay_out_of_public_contract(self):
        challenge = service._public_challenge({"challenge_type": "weekly_workouts",
                                               "activity": "Workout", "target_distance_miles": Decimal("1")})
        entry = service._public_entry({"distance_miles": Decimal("0")}, "weekly_workouts")
        self.assertIsNone(challenge["activity"])
        self.assertIsNone(challenge["target_distance_miles"])
        self.assertIsNone(entry["distance_miles"])

    def test_challenge_dates_are_validated(self):
        payload = {"name": "Walking", "challenge_type": "cumulative_distance", "activity": "Walking",
                   "start_date": "2026-12-05", "deadline": "2026-12-01", "target_distance_miles": "50",
                   "participant_ids": [USER]}
        with self.assertRaises(ValueError):
            ChallengeCreate(**payload)

    def test_router_module_gate_and_photo_route(self):
        gate = require_module_access("fitness_challenges")
        with self.assertRaises(HTTPException) as denied:
            gate(principal(modules=()))
        self.assertEqual(denied.exception.status_code, 403)
        self.assertEqual(gate(principal()).id, USER)
        paths = {route.path for route in router.router.routes}
        self.assertIn("/fitness-challenges/{challenge_id}/entries/{entry_id}/photos/{photo_id}/thumbnail", paths)
        self.assertIn("/fitness-challenges/{challenge_id}/entries/{entry_id}/photos/{photo_id}/original", paths)


if __name__ == "__main__":
    unittest.main()
