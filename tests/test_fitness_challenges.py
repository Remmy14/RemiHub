"""Focused offline checks for module, object, and progress boundaries."""
from __future__ import annotations

import unittest
import io
import random
import threading
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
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
from backend.models.fitness_challenges_models import ChallengeCreate, EntryCreate, EntryUpdate
from backend.routers import fitness_challenges as router
from backend.services import fitness_challenges_media as media
from backend.services import fitness_challenges_weight as weight
from backend.services import fitness_challenges_weight_media as weight_media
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

    def executemany(self, query, args):
        self.queries.append((query, args))


class ChallengeTests(unittest.TestCase):
    def test_steps_configuration_and_integer_contract(self):
        base = {"name": "Steps", "challenge_type": "cumulative_steps", "start_date": "2026-12-01",
                "deadline": "2026-12-11", "participant_ids": [USER], "competition_mode": "most_steps"}
        self.assertIsNone(ChallengeCreate(**base).target_steps)
        self.assertEqual(ChallengeCreate(**base, target_steps=10000).target_steps, 10000)
        for changes in ({"competition_mode": "first_to_goal"}, {"target_steps": 0},
                        {"target_steps": 1.5}, {"activity": "Walking"}, {"target_distance_miles": 10}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ChallengeCreate(**{**base, **changes})
        self.assertEqual(ChallengeCreate(**{**base, "competition_mode": "first_to_goal", "target_steps": 1}).target_steps, 1)
        for count in (-1, 1.5, "1", True, 2147483648):
            with self.subTest(count=count), self.assertRaises(ValueError):
                EntryCreate(activity_date="2026-12-01", step_count=count)
        self.assertEqual(EntryCreate(activity_date="2026-12-01", step_count=0).step_count, 0)

    def test_steps_standings_average_missing_zero_ties_and_corrections(self):
        challenge = {"id": CHALLENGE, "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 3),
                     "competition_mode": "most_steps", "target_steps": None}
        members = [{"user_id": USER, "display_name": "User", "email": "u@example.invalid"},
                   {"user_id": OTHER, "display_name": "Other", "email": "o@example.invalid"}]
        entries = {(CHALLENGE, USER): [{"activity_date": date(2026, 12, 1), "step_count": 0},
                                     {"activity_date": date(2026, 12, 3), "step_count": 300}],
                   (CHALLENGE, OTHER): [{"activity_date": date(2026, 12, 2), "step_count": 300}]}
        rows, result = service._steps_standings(challenge, members, entries, date(2026, 12, 4))
        self.assertEqual([row["rank"] for row in rows], [1, 1])
        self.assertEqual(set(result["winner_ids"]), {USER, OTHER})
        self.assertEqual((rows[1]["daily_average_steps"], rows[1]["recorded_days"],
                          rows[1]["zero_step_days"], rows[1]["unreported_elapsed_days"]), (100, 2, 1, 1))
        self.assertIsNone(rows[0]["goal_percent_complete"])
        entries[(CHALLENGE, USER)][1]["step_count"] = 301
        rows, result = service._steps_standings(challenge, members, entries, date(2026, 12, 4))
        self.assertEqual(result["winner_ids"], [USER])
        self.assertEqual(rows[1]["steps_behind_leader"], 1)

    def test_steps_race_uses_activity_date_and_recalculates_winner(self):
        challenge = {"id": CHALLENGE, "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 3),
                     "competition_mode": "first_to_goal", "target_steps": 100}
        members = [{"user_id": USER, "display_name": "User", "email": "u@example.invalid"},
                   {"user_id": OTHER, "display_name": "Other", "email": "o@example.invalid"}]
        entries = {(CHALLENGE, USER): [{"activity_date": date(2026, 12, 1), "step_count": 40},
                                     {"activity_date": date(2026, 12, 2), "step_count": 60}],
                   (CHALLENGE, OTHER): [{"activity_date": date(2026, 12, 2), "step_count": 100}]}
        rows, result = service._steps_standings(challenge, members, entries, date(2026, 12, 2))
        self.assertEqual(set(result["winner_ids"]), {USER, OTHER})
        self.assertEqual(result["winning_date"], date(2026, 12, 2))
        entries[(CHALLENGE, USER)][0]["step_count"] = 100
        rows, result = service._steps_standings(challenge, members, entries, date(2026, 12, 4))
        self.assertEqual(result["winner_ids"], [USER])
        entries[(CHALLENGE, USER)] = []
        entries[(CHALLENGE, OTHER)] = []
        self.assertEqual(service._steps_standings(challenge, members, entries, date(2026, 12, 4))[1]["status"], "no_winner")

    def test_steps_entry_dates_membership_and_shared_photo_guard(self):
        challenge = {"id": CHALLENGE, "challenge_type": "cumulative_steps",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 3)}
        for day in (date(2026, 11, 30), date(2026, 12, 4)):
            cur = Cursor([challenge])
            @contextmanager
            def tx():
                yield cur
            with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 5)):
                with self.assertRaises(service.Conflict):
                    service.create_entry(CHALLENGE, USER, {"activity_date": day, "step_count": 0})
        cur = Cursor([challenge, {"id": ENTRY, "distance_miles": Decimal("0"), "step_count": 0}])
        @contextmanager
        def tx():
            yield cur
        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 5)):
            created = service.create_entry(CHALLENGE, USER, {"activity_date": date(2026, 12, 3), "step_count": 0})
        self.assertIsNone(created["distance_miles"])
        self.assertIn("fitness_challenge_memberships", cur.queries[0][0])
        self.assertIn("step_count", cur.queries[-1][0])
        cur = Cursor([challenge])
        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)):
            with self.assertRaises(service.Conflict):
                service.create_entry(CHALLENGE, USER, {"activity_date": date(2026, 12, 3), "step_count": 5})
        cur = Cursor([challenge, None])
        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 5)):
            with self.assertRaises(service.NotFound):
                media._photo(cur, CHALLENGE, ENTRY, ENTRY, OTHER, owner=True)

    def test_steps_migration_has_persistence_uniqueness(self):
        from pathlib import Path
        migration = (Path(__file__).resolve().parents[1] / "backend/database/migrations/0046_fitness_steps_challenges.up.sql").read_text()
        self.assertIn("CREATE UNIQUE INDEX fitness_challenge_entries_steps_day_unique", migration)
        self.assertIn("ON public.fitness_challenge_entries(challenge_id, user_id, activity_date)", migration)
        self.assertIn("WHERE step_count IS NOT NULL", migration)

    def test_steps_duplicate_index_violation_becomes_conflict(self):
        class Duplicate(Exception):
            diag = type("Diag", (), {"constraint_name": "fitness_challenge_entries_steps_day_unique"})()

        cur = Cursor([])
        with patch.object(service, "UniqueViolation", Duplicate), patch.object(service, "_one", side_effect=Duplicate):
            with self.assertRaisesRegex(service.Conflict, "already exists"):
                service._step_write(cur, "INSERT INTO entries VALUES (%s)", [1])

    def test_steps_entry_correction_preserves_owner_and_rejects_future(self):
        challenge = {"id": CHALLENGE, "challenge_type": "cumulative_steps",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 3)}
        entry = {"id": ENTRY, "user_id": USER, "activity_date": date(2026, 12, 3),
                 "distance_miles": Decimal("0"), "step_count": 0, "workout_details": None}
        cur = Cursor([challenge, challenge, entry, {**entry, "step_count": 100}])

        @contextmanager
        def tx():
            yield cur

        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 5)):
            corrected = service.update_entry(CHALLENGE, ENTRY, USER, {"step_count": 100})
        self.assertEqual(corrected["step_count"], 100)
        self.assertIsNone(corrected["distance_miles"])
        self.assertIn("e.user_id=%s", cur.queries[2][0])
        cur = Cursor([challenge, challenge, entry])
        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)):
            with self.assertRaises(service.Conflict):
                service.update_entry(CHALLENGE, ENTRY, USER, {"step_count": 100})

    def test_steps_detail_uses_shared_membership_and_entries(self):
        challenge = {"id": UUID(CHALLENGE), "challenge_type": "cumulative_steps",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 3),
                     "activity": "Steps", "target_distance_miles": Decimal("1"),
                     "competition_mode": "most_steps", "target_steps": None}
        member = {"user_id": UUID(USER), "email": "user@example.invalid",
                  "display_name": "User", "total_distance_miles": Decimal("0")}
        entry = {"challenge_id": UUID(CHALLENGE), "user_id": UUID(USER),
                 "activity_date": date(2026, 12, 3), "step_count": 1234}
        cur = Cursor([challenge, [member], [entry]])

        @contextmanager
        def tx():
            yield cur

        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 4)):
            result = service.detail(CHALLENGE, USER)
        self.assertEqual(result["participants"][0]["total_steps"], 1234)
        self.assertEqual(result["competition_result"]["winner_ids"], [UUID(USER)])
        self.assertIsNone(result["target_distance_miles"])
        self.assertIn("fitness_challenge_memberships", cur.queries[0][0])
        self.assertIn("step_count IS NOT NULL", cur.queries[-1][0])

    def test_entry_duration_contract_accepts_exact_seconds_and_optional_duration(self):
        base = {"activity_date": "2026-12-02", "distance_miles": "1.25"}
        self.assertIsNone(EntryCreate(**base).duration_seconds)
        self.assertEqual(EntryCreate(**base, duration_seconds=3723).duration_seconds, 3723)
        self.assertEqual(EntryCreate(**base, duration_seconds=1).duration_seconds, 1)
        self.assertEqual(EntryUpdate(duration_seconds=3723).model_dump(exclude_unset=True),
                         {"duration_seconds": 3723})
        self.assertEqual(EntryUpdate(duration_seconds=None).model_dump(exclude_unset=True),
                         {"duration_seconds": None})
        for invalid in (0, 864001):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                EntryCreate(**base, duration_seconds=invalid)

    def test_entry_create_and_history_keep_seconds_without_rounding(self):
        challenge = {"id": CHALLENGE, "challenge_type": "cumulative_distance",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31)}
        entry = {"id": ENTRY, "challenge_id": CHALLENGE, "user_id": USER,
                 "activity_date": date(2026, 12, 2), "distance_miles": Decimal("1.25"),
                 "duration_seconds": 3723, "workout_details": None, "notes": None}
        cur = Cursor([challenge, entry, challenge, [entry], []])

        @contextmanager
        def tx():
            yield cur

        with patch.object(service, "transaction", tx):
            created = service.create_entry(CHALLENGE, USER, EntryCreate(
                activity_date="2026-12-02", distance_miles="1.25",
                duration_seconds=3723).model_dump())
            history = service.list_entries(CHALLENGE, USER)
        self.assertEqual(cur.queries[1][1][5], 3723)
        self.assertEqual(created["duration_seconds"], 3723)
        self.assertEqual(history[0]["duration_seconds"], 3723)

    def test_entry_update_preserves_exact_seconds_and_can_clear_duration(self):
        challenge = {"id": CHALLENGE, "challenge_type": "cumulative_distance",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31)}
        original = {"id": ENTRY, "activity_date": date(2026, 12, 2),
                    "distance_miles": Decimal("1.25"), "workout_details": None,
                    "duration_seconds": 3600}

        @contextmanager
        def tx():
            yield cur

        for duration in (3723, None):
            with self.subTest(duration=duration):
                cur = Cursor([challenge, challenge, original,
                              {**original, "duration_seconds": duration}])
                with patch.object(service, "transaction", tx):
                    updated = service.update_entry(CHALLENGE, ENTRY, USER,
                        EntryUpdate(duration_seconds=duration).model_dump(exclude_unset=True))
                self.assertEqual(cur.queries[-1][1], [duration, ENTRY])
                self.assertEqual(updated["duration_seconds"], duration)

    def test_participant_replacement_never_uses_empty_user_id(self):
        cur = Cursor([{"id": UUID(CHALLENGE)}, [{"id": UUID(USER)}]])
        @contextmanager
        def tx():
            yield cur
        with patch.object(service, "transaction", tx), patch.object(service, "detail", return_value={}) as detail:
            service.replace_participants(CHALLENGE, [USER])
        self.assertEqual(cur.queries[0][1], (CHALLENGE,))
        self.assertNotIn("fitness_challenge_memberships", cur.queries[0][0])
        detail.assert_called_once_with(CHALLENGE, None, True)

    def test_weight_contract_requires_weekday_and_rejects_distance_fields(self):
        payload = {"name": "Personal progress", "challenge_type": "percentage_weight_loss",
                   "start_date": "2026-12-01", "deadline": "2026-12-31",
                   "participant_ids": [USER], "weekly_checkin_day": 2}
        self.assertEqual(ChallengeCreate(**payload).target_weight_loss_percent, None)
        with self.assertRaises(ValueError):
            ChallengeCreate(**{**payload, "weekly_checkin_day": None})
        with self.assertRaises(ValueError):
            ChallengeCreate(**{**payload, "target_distance_miles": "10"})
        with self.assertRaises(ValueError):
            ChallengeCreate(**{**payload, "target_weight_loss_percent": "101"})

    def test_weight_history_owner_guard_checks_membership_even_for_admin(self):
        cur = Cursor([{"challenge_type": "percentage_weight_loss"}, None])
        with self.assertRaises(service.NotFound):
            weight.assert_owner(cur, CHALLENGE, USER)
        self.assertIn("fitness_challenge_memberships", cur.queries[-1][0])
        self.assertEqual(cur.queries[-1][1], (CHALLENGE, USER))

    def test_weight_detail_hides_nonsharer_roster_from_members(self):
        challenge = {"id": UUID(CHALLENGE), "challenge_type": "percentage_weight_loss",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31)}
        members = [{"user_id": UUID(USER), "display_name": "A", "email": "a@example.invalid"},
                   {"user_id": UUID(OTHER), "display_name": "B", "email": "b@example.invalid"}]
        cur = Cursor([challenge, members])
        @contextmanager
        def tx():
            yield cur
        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)), patch.object(weight, "rankings", return_value=[]):
            result = service.detail(CHALLENGE, USER)
        self.assertEqual([row["user_id"] for row in result["participants"]], [UUID(USER)])
        self.assertNotIn("b@example.invalid", str(result))

    def test_nonmember_admin_gets_roster_but_no_weight_rankings_in_detail_or_list(self):
        challenge = {"id": UUID(CHALLENGE), "challenge_type": "percentage_weight_loss",
                     "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31)}
        member = {"challenge_id": UUID(CHALLENGE), "user_id": UUID(OTHER),
                  "display_name": "B", "email": "b@example.invalid",
                  "total_distance_miles": Decimal("0")}
        cursors = [Cursor([challenge.copy(), [member]]), Cursor([[challenge.copy()], [member]])]
        @contextmanager
        def tx():
            yield cursors.pop(0)
        with patch.object(service, "transaction", tx), patch.object(service, "current_fitness_date", return_value=date(2026, 12, 2)), patch.object(weight, "rankings") as rankings:
            detail = service.detail(CHALLENGE, USER, admin=True)
            listed = service.list_challenges(USER, admin=True)
        rankings.assert_not_called()
        self.assertEqual(detail["rankings"], [])
        self.assertEqual(listed[0]["rankings"], [])
        self.assertEqual(detail["participants"][0]["user_id"], UUID(OTHER))
        self.assertEqual(listed[0]["participants"][0]["user_id"], UUID(OTHER))

    def test_rankings_project_only_separately_consented_fields(self):
        challenge = {"id": CHALLENGE, "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31)}
        rows = [
            {"user_id": UUID(USER), "display_name": "A", "share_current_weight": False,
             "share_absolute_change": False, "weighin_id": ENTRY, "checkin_date": date(2026, 12, 1), "weight_lb": Decimal("200")},
            {"user_id": UUID(USER), "display_name": "A", "share_current_weight": False,
             "share_absolute_change": False, "weighin_id": ENTRY, "checkin_date": date(2026, 12, 8), "weight_lb": Decimal("190")},
        ]
        cur = Cursor([rows, []])
        with patch.object(weight, "current_fitness_date", return_value=date(2026, 12, 9)):
            result = weight.rankings(cur, challenge)
        self.assertEqual(result, [{"user_id": UUID(USER), "display_name": "A", "percentage_lost": Decimal("5.0")}])
        self.assertIn("c.share_percentage", cur.queries[0][0])
        self.assertNotIn("weight_lb", str(result))

    def test_weight_progress_allows_gain_and_completed_window(self):
        self.assertEqual(weight._percent(Decimal("200"), Decimal("210")), Decimal("-5.0"))
        challenge = {"id": CHALLENGE, "start_date": date(2026, 12, 1), "deadline": date(2026, 12, 10)}
        row = {"user_id": UUID(USER), "display_name": "A", "share_current_weight": False,
               "share_absolute_change": False, "weighin_id": ENTRY, "checkin_date": date(2026, 12, 1),
               "weight_lb": Decimal("200")}
        cur = Cursor([[row]])
        with patch.object(weight, "current_fitness_date", return_value=date(2026, 12, 20)):
            result = weight.rankings(cur, challenge)
        self.assertEqual(result[0]["percentage_lost"], Decimal("0.0"))
        self.assertEqual(cur.queries[0][1][-1], date(2026, 12, 10))

    def test_weight_photo_is_denied_without_photo_and_competition_consent(self):
        photo = {"user_id": OTHER, "share_photo": False, "storage_key": ENTRY}
        cur = Cursor([photo])
        with patch.object(weight_media.weight, "assert_owner", return_value={"id": CHALLENGE}):
            with self.assertRaises(service.NotFound):
                weight_media._photo(cur, CHALLENGE, ENTRY, OTHER, USER)
        photo["share_photo"] = True
        cur = Cursor([photo, {"present": True}])
        with patch.object(weight_media.weight, "assert_owner", return_value={"id": CHALLENGE}):
            self.assertEqual(weight_media._photo(cur, CHALLENGE, ENTRY, OTHER, USER)["storage_key"], ENTRY)
        cur = Cursor([photo, None])
        with patch.object(weight_media.weight, "assert_owner", return_value={"id": CHALLENGE}):
            with self.assertRaises(service.NotFound):
                weight_media._photo(cur, CHALLENGE, ENTRY, OTHER, USER)

    def test_administrator_without_membership_cannot_fetch_shared_weight_photo(self):
        cur = Cursor([None])
        with self.assertRaises(service.NotFound):
            weight_media._photo(cur, CHALLENGE, ENTRY, OTHER, USER, admin=True)
        self.assertEqual(len(cur.queries), 1)
        self.assertIn("fitness_challenge_memberships", cur.queries[0][0])
        self.assertEqual(cur.queries[0][1], (CHALLENGE, USER))

    def test_owner_can_fetch_private_weight_photo_while_a_member(self):
        photo = {"user_id": USER, "share_photo": False, "storage_key": ENTRY}
        cur = Cursor([photo])
        with patch.object(weight_media.weight, "assert_owner", return_value={"id": CHALLENGE}):
            self.assertEqual(weight_media._photo(cur, CHALLENGE, ENTRY, OTHER, USER)["storage_key"], ENTRY)
        self.assertEqual(len(cur.queries), 1)

    def test_weekly_status_changes_after_missed_checkin_day(self):
        challenge = {"start_date": date(2026, 12, 1), "deadline": date(2026, 12, 31),
                     "weekly_checkin_day": 2}  # Wednesday
        self.assertEqual(weight._checkin_status(challenge, [], date(2026, 12, 2)), "due")
        self.assertEqual(weight._checkin_status(challenge, [], date(2026, 12, 3)), "no_checkin_recorded")
        self.assertEqual(weight._checkin_status(challenge, [date(2026, 12, 3)], date(2026, 12, 3)), "recorded")
        self.assertEqual(weight._checkin_status(challenge, [], date(2026, 12, 9)), "due")

    def test_opt_out_clears_extra_fields_and_photo_sharing(self):
        cur = Cursor([{"share_percentage": False, "share_current_weight": False,
                       "share_absolute_change": False}])
        @contextmanager
        def tx():
            yield cur
        with patch.object(weight.challenges, "transaction", tx), patch.object(weight, "assert_owner"):
            result = weight.set_consent(CHALLENGE, USER, {"share_percentage": False,
                "share_current_weight": True, "share_absolute_change": True})
        self.assertFalse(result["share_percentage"])
        self.assertIn("INSERT INTO public.fitness_challenge_weight_consent", cur.queries[0][0])
        self.assertIn("SET share_photo=false", cur.queries[1][0])
        self.assertEqual(cur.queries[0][1][-3:], (False, False, False))

    def test_photo_share_then_opt_out_then_opt_in_does_not_restore_photo(self):
        state = {"consent": True, "photo": False}
        consent_lock = threading.Lock()
        share_read = threading.Event()
        release_share = threading.Event()
        opt_out_attempted = threading.Event()
        opt_out_done = threading.Event()
        errors = []

        class SharingCursor:
            def __init__(self):
                self.locked = False
                self.next_row = None

            def execute(self, sql, args):
                if "SELECT 1 FROM public.fitness_challenge_weight_consent" in sql:
                    self.assert_locked_sql(sql)
                    consent_lock.acquire()
                    self.locked = True
                    self.next_row = {"present": True} if state["consent"] else None
                elif "INSERT INTO public.fitness_challenge_weight_consent" in sql:
                    if args[2] is False:
                        opt_out_attempted.set()
                    consent_lock.acquire()
                    self.locked = True
                    state["consent"] = args[2]
                    self.next_row = {"share_percentage": args[2], "share_current_weight": args[3],
                                     "share_absolute_change": args[4]}
                elif "SET share_photo=false" in sql:
                    state["photo"] = False
                elif "SET share_photo=%s" in sql:
                    state["photo"] = args[0]
                else:
                    raise AssertionError(sql)

            @staticmethod
            def assert_locked_sql(sql):
                if "FOR UPDATE" not in sql:
                    raise AssertionError("Photo sharing must lock consent before reading it")

            def fetchone(self):
                if self.next_row and "present" in self.next_row:
                    share_read.set()
                    if not release_share.wait(2):
                        raise AssertionError("Timed out waiting to resume photo sharing")
                return self.next_row

        @contextmanager
        def tx():
            cur = SharingCursor()
            try:
                yield cur
            finally:
                if cur.locked:
                    consent_lock.release()

        def run(fn):
            try:
                fn()
            except Exception as exc:
                errors.append(exc)

        with patch.object(weight.challenges, "transaction", tx), patch.object(weight, "assert_owner"), patch.object(weight_media, "_photo", return_value={"user_id": USER}):
            sharing = threading.Thread(target=lambda: run(lambda: weight_media.set_sharing(CHALLENGE, ENTRY, OTHER, USER, True)))
            opt_out = threading.Thread(target=lambda: run(lambda: (weight.set_consent(CHALLENGE, USER, {
                "share_percentage": False, "share_current_weight": False, "share_absolute_change": False}), opt_out_done.set())))
            sharing.start()
            self.assertTrue(share_read.wait(2))
            opt_out.start()
            self.assertTrue(opt_out_attempted.wait(2))
            self.assertFalse(opt_out_done.is_set())
            release_share.set()
            sharing.join(2)
            opt_out.join(2)
            self.assertFalse(sharing.is_alive() or opt_out.is_alive())
            self.assertEqual(errors, [])
            self.assertFalse(state["photo"])
            weight.set_consent(CHALLENGE, USER, {"share_percentage": True,
                "share_current_weight": False, "share_absolute_change": False})
            self.assertTrue(state["consent"])
            self.assertFalse(state["photo"])

    def test_weight_routes_use_separate_photo_urls(self):
        paths = {route.path for route in router.router.routes}
        self.assertIn("/fitness-challenges/{challenge_id}/weighins", paths)
        self.assertIn("/fitness-challenges/{challenge_id}/weight-consent", paths)
        self.assertIn("/fitness-challenges/{challenge_id}/weighins/{weighin_id}/photos/{photo_id}/original", paths)

    def test_membership_predicate_is_required_for_member_object_lookup(self):
        cur = Cursor([None])
        with self.assertRaises(service.NotFound):
            service.assert_challenge(cur, CHALLENGE, USER)
        sql, args = cur.queries[0]
        self.assertIn("fitness_challenge_memberships", sql)
        self.assertEqual(args, (CHALLENGE, USER))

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

    def test_activity_heif_is_normalized_and_not_accepted_for_weighins(self):
        # Encoding through the pinned decoder produces a genuine HEIF fixture
        # without storing a binary asset in the source tree.
        from pillow_heif import register_heif_opener
        register_heif_opener()
        source = Image.new("RGB", (16, 10), "red")
        exif = Image.Exif()
        exif[274] = 6
        fixture = io.BytesIO()
        source.save(fixture, format="HEIF", exif=exif.tobytes())
        raw = fixture.getvalue()
        self.assertTrue(media._heif_brand(raw))

        for claimed in ("image/heic", "image/heif", ""):
            with self.subTest(claimed=claimed):
                mime, original, thumbnail = media._normalized(raw, claimed, 15 * 1024 * 1024, allow_heif=True)
                self.assertEqual(mime, "image/jpeg")
                with Image.open(io.BytesIO(original)) as large, Image.open(io.BytesIO(thumbnail)) as small:
                    self.assertEqual(large.format, "JPEG")
                    self.assertEqual(large.size, (10, 16))
                    self.assertEqual(small.format, "JPEG")
                    self.assertLessEqual(max(small.size), 480)

        for claimed in ("image/jpeg", "image/png"):
            with self.subTest(claimed=claimed), self.assertRaises(ValueError):
                media._normalized(raw, claimed, 15 * 1024 * 1024, allow_heif=True)
        with self.assertRaises(ValueError):
            media._normalized(raw, "image/heic", 15 * 1024 * 1024)
        with self.assertRaises(ValueError):
            media._normalized(raw, "image/heic", len(raw) - 1, allow_heif=True)
        with self.assertRaises(ValueError):
            media._normalized(raw[:24], "image/heic", 15 * 1024 * 1024, allow_heif=True)

        for frames, width, height in ((2, 16, 10), (1, 40_000_001, 1)):
            with self.subTest(frames=frames, width=width):
                probe = MagicMock()
                probe.__enter__.return_value.format = "HEIF"
                probe.__enter__.return_value.n_frames = frames
                probe.__enter__.return_value.width = width
                probe.__enter__.return_value.height = height
                with patch.object(media.Image, "open", return_value=probe), self.assertRaisesRegex(
                        ValueError, "Animated or oversized-dimension"):
                    media._normalized(raw, "image/heic", 15 * 1024 * 1024, allow_heif=True)

    def test_heif_brand_probe_rejects_malformed_and_unrelated_content(self):
        valid_header = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
        self.assertTrue(media._heif_brand(valid_header))
        for raw in (b"heic", b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00mif1avif",
                    b"\x00\x00\x10\x00ftypheic\x00\x00\x00\x00mif1heic"):
            with self.subTest(raw=raw):
                self.assertFalse(media._heif_brand(raw))
        jpeg = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(jpeg, format="JPEG")
        with self.assertRaises(ValueError):
            media._normalized(jpeg.getvalue(), "image/heic", 15 * 1024 * 1024, allow_heif=True)

    def test_activity_picker_only_advertises_heif(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / "frontend-web" / "src"
        activity = (root / "FitnessChallengesScreen.tsx").read_text(encoding="utf-8")
        weighin = (root / "WeightChallengePanel.tsx").read_text(encoding="utf-8")
        self.assertIn('accept="image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif"', activity)
        self.assertIn('accept="image/jpeg,image/png,image/webp"', weighin)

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
