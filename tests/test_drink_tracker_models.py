import unittest
from uuid import uuid4

from pydantic import ValidationError

from backend.models.drink_tracker_models import DrinkCreate, DrinkPatch, ReactionCreate, ReactionPatch


class DrinkTrackerContractTests(unittest.TestCase):
    def test_quick_drink_has_safe_defaults_and_requires_offset(self):
        item = DrinkCreate(name="Beer", consumed_at="2026-12-10T19:30:00-05:00")
        self.assertEqual(item.quantity, 1)
        self.assertEqual(item.quantity_unit, "serving")
        self.assertEqual(item.ingredients, [])
        with self.assertRaises(ValidationError):
            DrinkCreate(name="Beer", consumed_at="2026-12-10T19:30:00")

    def test_drink_limits_and_required_patch_fields(self):
        for changed in ({"quantity": 0}, {"abv": 101}, {"ingredients": [" "]}):
            with self.subTest(changed=changed), self.assertRaises(ValidationError):
                DrinkCreate(name="Beer", consumed_at="2026-12-10T19:30:00Z", **changed)
        with self.assertRaises(ValidationError):
            DrinkPatch(name=None)

    def test_later_reaction_can_link_multiple_drinks_or_none(self):
        ids = [uuid4(), uuid4()]
        item = ReactionCreate(severity=0, onset_at="2026-12-12T09:00:00Z", drink_ids=ids)
        self.assertEqual(item.drink_ids, ids)
        self.assertEqual(ReactionCreate(severity=6).drink_ids, [])
        with self.assertRaises(ValidationError):
            ReactionCreate(severity=11)
        with self.assertRaises(ValidationError):
            ReactionCreate(severity=3, drink_ids=[ids[0], ids[0]])
        with self.assertRaises(ValidationError):
            ReactionPatch(severity=None)


if __name__ == "__main__":
    unittest.main()
