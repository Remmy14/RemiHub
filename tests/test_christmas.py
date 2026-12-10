"""Focused Christmas calculation, route authorization, and contract checks."""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from backend.core.auth import AuthenticatedPrincipal, require_current_principal
from backend.models import christmas_models as m


def principal(role="member", modules=()):
    return AuthenticatedPrincipal(str(uuid4()), "firebase-user", "user@example.invalid", "User", role, tuple(modules))


class FakeCursor:
    def __init__(self, recipients, sections, gifts):
        self.rows = [dict(year=2026), *[dict(row) for row in recipients],
                     *[dict(row) for row in sections], *[dict(row) for row in gifts]]
        self.recipients = recipients
        self.sections = sections
        self.gifts = gifts

    def execute(self, sql, args=()):
        if "FROM public.christmas_years" in sql:
            self.result = [{"year": 2026}]
        elif "FROM public.christmas_recipients" in sql:
            self.result = self.recipients
        elif "FROM public.christmas_giver_sections" in sql:
            self.result = self.sections
        elif "FROM public.christmas_gifts" in sql:
            self.result = self.gifts
        else:
            raise AssertionError(sql)

    def fetchone(self):
        return self.result[0] if self.result else None

    def fetchall(self):
        return self.result


class ChristmasSummaryTests(unittest.TestCase):
    def test_service_updates_timestamp_without_schema_triggers(self):
        from backend.services import christmas_service as service

        class Cursor:
            def execute(self, sql, args):
                self.sql, self.args = sql, args

            def fetchone(self):
                return {"id": uuid4(), "updated_at": "now"}

        cursor = Cursor()
        service._update(cursor, "christmas_recipients", {"name": "Child"},
                        "year=%s AND id=%s", (2026, uuid4()), ("name",))
        self.assertIn("SET name=%s, updated_at=now()", cursor.sql)
        self.assertEqual(cursor.args[0], "Child")

    def test_budget_price_precedence_missing_and_zero(self):
        from backend.services import christmas_service as service

        child_id, adult_id = uuid4(), uuid4()
        big_id, parent_id, adult_section_id = uuid4(), uuid4(), uuid4()
        recipients = [
            {"id": child_id, "name": "Child", "is_child": True, "is_complete": True},
            {"id": adult_id, "name": "Adult", "is_child": False, "is_complete": False},
        ]
        sections = [
            {"id": big_id, "recipient_id": child_id, "name": "Big Guy", "budget": Decimal("10.00")},
            {"id": parent_id, "recipient_id": child_id, "name": "Mom/Dad", "budget": Decimal("20.00")},
            {"id": adult_section_id, "recipient_id": adult_id, "name": "Gifts", "budget": Decimal("5.00")},
        ]
        gifts = [
            {"section_id": big_id, "status": "Purchased", "estimated_cost": Decimal("4.00"), "actual_cost": Decimal("12.00")},
            {"section_id": parent_id, "status": "Idea", "estimated_cost": Decimal("3.00"), "actual_cost": None},
            {"section_id": parent_id, "status": "Wrapped", "estimated_cost": None, "actual_cost": Decimal("0.00")},
            {"section_id": adult_section_id, "status": "Delivered", "estimated_cost": None, "actual_cost": None},
        ]
        cursor = FakeCursor(recipients, sections, gifts)

        @contextmanager
        def fake_transaction():
            yield cursor

        with patch.object(service, "transaction", fake_transaction):
            data = service.dashboard(2026)
            children = service.children_comparison(2026)
            # A gift moved to Mom/Dad changes spending only in the affected sections.
            gifts[0]["section_id"] = parent_id
            moved = service.dashboard(2026)

        total = data["summary"]
        self.assertEqual(total["budget"], "35.00")
        self.assertEqual(total["actual_spending"], "12.00")
        self.assertEqual(total["projected_spending"], "15.00")
        self.assertEqual(total["remaining_projected"], "20.00")
        self.assertEqual(total["gift_count"], 4)
        self.assertEqual(total["unpriced_gift_count"], 1)
        self.assertEqual(total["missing_actual_count"], 2)
        self.assertEqual(total["status_counts"], dict(Idea=1, Purchased=1, Delivered=1, Wrapped=1))
        self.assertTrue(data["recipients"][0]["is_complete"])
        self.assertEqual(len(children["children"]), 1)
        self.assertEqual([giver["name"] for giver in children["giver_totals"]], ["Big Guy", "Mom/Dad"])
        self.assertTrue(data["recipients"][0]["sections"][0]["summary"]["over_budget_projected"])
        self.assertEqual(moved["recipients"][0]["sections"][0]["summary"]["projected_spending"], "0.00")
        self.assertEqual(moved["recipients"][0]["sections"][1]["summary"]["projected_spending"], "15.00")
        self.assertEqual(moved["recipients"][0]["sections"][0]["summary"]["budget"], "10.00")
        self.assertEqual(moved["summary"], total)

    def test_gift_contract_accepts_only_name_and_section_and_distinguishes_free(self):
        gift = m.GiftCreate(name="Free gift", section_id=uuid4(), actual_cost=Decimal("0"))
        self.assertEqual(gift.status, "Idea")
        self.assertIsNone(gift.estimated_cost)
        self.assertEqual(gift.actual_cost, Decimal("0"))
        with self.assertRaises(ValidationError):
            m.GiftCreate(name="Bad", section_id=uuid4(), actual_cost=Decimal("-1"))


class ChristmasAuthorizationTests(unittest.TestCase):
    def test_missing_token_denied_even_in_transition_and_disabled_modes(self):
        from backend.core.auth import require_current_principal

        for mode in ("required", "transition", "disabled"):
            with self.subTest(mode=mode), patch.dict(os.environ, {"REMIHUB_AUTH_MODE": mode}):
                with self.assertRaises(HTTPException) as failure:
                    require_current_principal(None)
                self.assertEqual(failure.exception.status_code, 401)

    def test_member_requires_christmas_grant_and_admin_has_access(self):
        from backend.routers.christmas import require_christmas_access, router

        self.assertTrue(router.dependencies)
        for user, expected in ((principal(modules=("finance",)), 403),
                               (principal(modules=("christmas",)), 200),
                               (principal(role="admin"), 200)):
            with self.subTest(expected=expected):
                if expected == 403:
                    with self.assertRaises(HTTPException) as failure:
                        require_christmas_access(user)
                    self.assertEqual(failure.exception.status_code, expected)
                else:
                    self.assertIs(require_christmas_access(user), user)


if __name__ == "__main__":
    unittest.main()
