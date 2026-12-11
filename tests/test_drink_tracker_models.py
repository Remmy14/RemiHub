import unittest
from uuid import uuid4
from pydantic import ValidationError
from backend.models.drink_tracker_models import (
    ConsumptionCreate, ConsumptionPatch, DrinkCreate, DrinkPatch,
    ReactionCreate, ReactionPatch, SymptomCreate,
)

class DrinkTrackerContractTests(unittest.TestCase):
    def test_catalog_and_quick_consumption_are_separate(self):
        drink = DrinkCreate(name='Beer', ingredients=['barley'], mixers=[])
        self.assertEqual(drink.name, 'Beer')
        record = ConsumptionCreate(drink_id=uuid4(), consumed_at='2026-12-10T19:30:00-05:00')
        self.assertEqual(record.quantity, 1)
        self.assertEqual(record.quantity_unit, 'serving')
        with self.assertRaises(ValidationError):
            ConsumptionCreate(drink_id=uuid4(), consumed_at='2026-12-10T19:30:00')
        with self.assertRaises(ValidationError):
            DrinkCreate(name='Beer', consumed_at='2026-12-10T19:30:00Z')

    def test_limits_and_patch_rules(self):
        with self.assertRaises(ValidationError): DrinkCreate(name='Beer', abv=101)
        with self.assertRaises(ValidationError): DrinkCreate(name='Beer', ingredients=[' '])
        with self.assertRaises(ValidationError): DrinkPatch(name=None)
        with self.assertRaises(ValidationError): ConsumptionPatch(quantity=None)
        with self.assertRaises(ValidationError): SymptomCreate(name=' ')

    def test_reaction_supports_independent_and_cross_day_records(self):
        ids = [uuid4(), uuid4()]
        item = ReactionCreate(occurred_at='2026-12-12T09:00:00Z', severity=0,
                              consumption_ids=ids, symptom_ids=[uuid4()])
        self.assertEqual(item.consumption_ids, ids)
        self.assertEqual(ReactionCreate(occurred_at='2026-12-12T09:00:00Z', severity=6).consumption_ids, [])
        with self.assertRaises(ValidationError):
            ReactionCreate(occurred_at='2026-12-12T09:00:00Z', severity=11)
        with self.assertRaises(ValidationError):
            ReactionCreate(occurred_at='2026-12-12T09:00:00Z', severity=3, consumption_ids=[ids[0], ids[0]])
        with self.assertRaises(ValidationError): ReactionPatch(severity=None)

if __name__ == '__main__': unittest.main()
