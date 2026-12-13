"""Meal planning rules without a database or external service dependency."""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from psycopg2 import pool


class OfflinePool:
    def __init__(self, *_args, **_kwargs):
        pass
    def getconn(self):
        raise RuntimeError("No database access in offline meal tests")
    def putconn(self, _conn):
        pass


pool.ThreadedConnectionPool = OfflinePool

from backend.services import adventures_meals as meals
from backend.services import adventures_service as db
from backend.models import adventures_models as models


TRIP = str(uuid4())
OWNER = str(uuid4())
MILK = uuid4()


class Cursor:
    def __init__(self, stays=None, planned=None, groceries=None):
        self.stays = stays or []
        self.planned = planned or []
        self.groceries = groceries or []
        self.queries = []
        self.query = ""

    def execute(self, sql, args=()):
        self.query = sql
        self.queries.append((sql, args))

    def fetchall(self):
        if "SELECT arrival_date,departure_date FROM public.adventures_stays" in self.query:
            return self.stays
        if "FROM public.adventures_planned_ingredients pi" in self.query:
            return self.planned
        if "FROM public.adventures_grocery_items" in self.query:
            return self.groceries
        return []


class PlanCursor(Cursor):
    def fetchall(self):
        if "SELECT arrival_date,departure_date FROM public.adventures_stays" in self.query:
            return self.stays
        if "SELECT s.arrival_date,s.departure_date,c.name" in self.query:
            return [{**row, "name": f"Campground {index + 1}"} for index, row in enumerate(self.stays)]
        return []


class MealRulesTests(TestCase):
    def test_response_contracts_filter_database_columns(self):
        meal = models.MealOut.model_validate({"id": uuid4(), "name": "Biscuits & Gravy",
            "favorite": True, "ingredients": [], "retired": False, "created_at": "2027-01-01T00:00:00Z"})
        grocery = models.GroceryOut.model_validate({"id": uuid4(), "trip_id": uuid4(),
            "ingredient_id": MILK, "name": "Milk", "manual": False, "completed": True,
            "additional_needed": False, "requirements": [], "totals": [], "updated_at": "2027-01-01T00:00:00Z"})
        self.assertNotIn("retired", meal.model_dump())
        self.assertNotIn("trip_id", grocery.model_dump())

    def test_copy_plan_maps_source_day_offset_and_copies_snapshot(self):
        source_id = str(uuid4())
        source_meal = uuid4()
        source = {"id": source_id, "arrival_date": date(2027, 1, 1), "departure_date": date(2027, 1, 4)}
        target = {"id": TRIP, "arrival_date": date(2027, 3, 5), "departure_date": date(2027, 3, 9)}
        class CopyCursor(Cursor):
            def fetchall(self):
                if "SELECT * FROM public.adventures_planned_meals" in self.query:
                    return [{"id": source_meal, "meal_id": uuid4(), "meal_date": date(2027, 1, 3),
                             "meal_type": "dinner", "name": "Biscuits & Gravy", "notes": "old notes", "display_order": 0}]
                if "SELECT ingredient_id,name,category,quantity,unit,display_order" in self.query:
                    return [{"ingredient_id": MILK, "name": "Milk", "category": "Dairy",
                             "quantity": Decimal("2"), "unit": "cup", "display_order": 0}]
                return []
        cursor = CopyCursor()
        inserted = []
        @contextmanager
        def transaction():
            yield cursor
        def insert(_cur, table, values):
            inserted.append((table, dict(values)))
            return {"id": uuid4(), **values}
        with patch.object(db, "transaction", transaction), patch.object(db, "assert_trip", return_value=target), \
             patch.object(db, "assert_trip_read", return_value=source), patch.object(db, "_insert", side_effect=insert), \
             patch.object(meals, "_reconcile"), patch.object(meals, "get_plan", return_value={"days": []}):
            meals.copy_plan(OWNER, TRIP, source_id)
        planned = next(values for table, values in inserted if table == "adventures_planned_meals")
        snapshot = next(values for table, values in inserted if table == "adventures_planned_ingredients")
        self.assertEqual(planned["meal_date"], date(2027, 3, 7))
        self.assertEqual(snapshot["name"], "Milk")
        self.assertEqual(snapshot["quantity"], Decimal("2"))

    def test_copy_plan_keeps_destination_dish_visible_when_source_eats_out(self):
        source_id = str(uuid4())
        source = {"id": source_id, "arrival_date": date(2027, 1, 1), "departure_date": date(2027, 1, 3)}
        target = {"id": TRIP, "arrival_date": date(2027, 3, 5), "departure_date": date(2027, 3, 7)}
        class CopyCursor(Cursor):
            def __init__(self, occupied):
                super().__init__()
                self.occupied = occupied
            def fetchall(self):
                if "SELECT * FROM public.adventures_meal_slots" in self.query:
                    return [{"meal_date": date(2027, 1, 2), "meal_type": "dinner", "eating_out": True}]
                return []
            def fetchone(self):
                return {"exists": True} if self.occupied else None
        for occupied in (True, False):
            with self.subTest(destination_has_dish=occupied):
                cursor = CopyCursor(occupied)
                @contextmanager
                def transaction():
                    yield cursor
                with patch.object(db, "transaction", transaction), patch.object(db, "assert_trip", return_value=target), \
                     patch.object(db, "assert_trip_read", return_value=source), patch.object(meals, "_reconcile"), \
                     patch.object(meals, "get_plan", return_value={"days": []}):
                    meals.copy_plan(OWNER, TRIP, source_id)
                writes = [(sql, args) for sql, args in cursor.queries if sql.startswith(("UPDATE", "INSERT", "DELETE"))]
                if occupied:
                    self.assertEqual(len(writes), 1)
                    self.assertIn("SET eating_out=false", writes[0][0])
                else:
                    self.assertEqual(len(writes), 1)
                    self.assertIn("INSERT INTO public.adventures_meal_slots", writes[0][0])
                    self.assertTrue(writes[0][1][-1])
                self.assertEqual(writes[0][1][1], date(2027, 3, 6))

    def test_plan_has_three_slots_per_day_across_multiple_stays(self):
        cursor = PlanCursor(stays=[{"arrival_date": date(2027, 1, 3), "departure_date": date(2027, 1, 5)},
                                   {"arrival_date": date(2027, 1, 5), "departure_date": date(2027, 1, 7)}])
        trip = {"id": TRIP, "arrival_date": date(2027, 1, 3), "departure_date": date(2027, 1, 4)}
        @contextmanager
        def transaction():
            yield cursor
        with patch.object(db, "transaction", transaction), patch.object(db, "assert_trip_read", return_value=trip):
            result = meals.get_plan(OWNER, TRIP)
        self.assertEqual(len(result["days"]), 5)
        self.assertEqual([x["meal_type"] for x in result["days"][0]["slots"]], list(meals.TYPES))
        self.assertEqual(result["days"][2]["arrivals"], ["Campground 2"])
        self.assertEqual(result["days"][2]["departures"], ["Campground 1"])

    def test_full_range_includes_stays_beyond_legacy_trip_dates(self):
        cursor = Cursor(stays=[{"arrival_date": date(2027, 1, 3), "departure_date": date(2027, 1, 5)},
                               {"arrival_date": date(2027, 1, 5), "departure_date": date(2027, 1, 8)}])
        bounds = meals._bounds(cursor, {"id": TRIP, "arrival_date": date(2027, 1, 4), "departure_date": date(2027, 1, 5)})
        self.assertEqual(bounds, (date(2027, 1, 3), date(2027, 1, 8)))
        with self.assertRaises(db.Conflict):
            meals._require_date(cursor, {"id": TRIP, "arrival_date": date(2027, 1, 4), "departure_date": date(2027, 1, 5)}, date(2027, 1, 9))

    def test_grocery_quantities_share_identity_but_keep_incompatible_units(self):
        requirements = [
            {"quantity": "1.5", "unit": "cup"}, {"quantity": "2", "unit": " Cup "},
            {"quantity": "1", "unit": "litre"}, {"quantity": None, "unit": None},
        ]
        totals, unknown = meals._totals(requirements)
        self.assertEqual(totals["cup"], Decimal("3.5"))
        self.assertEqual(totals["litre"], Decimal("1"))
        self.assertEqual(unknown[None], 1)
        self.assertNotIn("ml", totals)

    def test_checked_baseline_flags_only_new_or_increased_requirements(self):
        checked = [{"quantity": "2", "unit": "cup"}, {"quantity": None, "unit": None}]
        self.assertFalse(meals._additional([{"quantity": "1", "unit": "cup"}], checked))
        self.assertTrue(meals._additional([{"quantity": "3", "unit": "cup"}], checked))
        self.assertTrue(meals._additional(checked + [{"quantity": "1", "unit": "litre"}], checked))
        self.assertTrue(meals._additional(checked + [{"quantity": None, "unit": None}], checked))

    def test_reconcile_keeps_completed_rows_when_requirement_disappears(self):
        cursor = Cursor(groceries=[{"id": uuid4(), "ingredient_id": MILK, "completed": True}])
        meals._reconcile(cursor, TRIP)
        self.assertTrue(any("SET required='[]'::jsonb" in sql for sql, _ in cursor.queries))
        self.assertFalse(any(sql.startswith("DELETE") for sql, _ in cursor.queries))

    def test_reconcile_deduplicates_milk_by_ingredient_id(self):
        cursor = Cursor(planned=[
            {"ingredient_id": MILK, "name": "Milk", "category": "Dairy", "quantity": Decimal("1"), "unit": "cup", "planned_meal_id": uuid4(), "meal_name": "Biscuits & Gravy"},
            {"ingredient_id": MILK, "name": "Milk", "category": "Dairy", "quantity": Decimal("2"), "unit": "cup", "planned_meal_id": uuid4(), "meal_name": "Pancakes"},
        ])
        inserted = []
        with patch.object(db, "_insert", side_effect=lambda cur, table, values: inserted.append((table, values))):
            meals._reconcile(cursor, TRIP)
        self.assertEqual(len(inserted), 1)
        self.assertEqual(inserted[0][1]["ingredient_id"], MILK)
        requirements = inserted[0][1]["required"].adapted
        self.assertEqual(len(requirements), 2)
        self.assertEqual(meals._totals(requirements)[0]["cup"], Decimal("3"))

    def test_plan_write_checks_owner_before_changing_data(self):
        cursor = Cursor()
        @contextmanager
        def transaction():
            yield cursor
        with patch.object(db, "transaction", transaction), patch.object(db, "assert_trip", side_effect=db.NotFound("Trip not found")):
            with self.assertRaises(db.NotFound):
                meals.remove_planned("attendee", TRIP, str(uuid4()))
        self.assertEqual(cursor.queries, [])

    def test_trip_snapshot_uses_library_values_at_add_time(self):
        cursor = Cursor()
        ingredient = {"id": MILK, "name": "Milk", "category": "Dairy"}
        saved = []
        with patch.object(meals, "_ingredient", return_value=ingredient), patch.object(db, "_insert", side_effect=lambda cur, table, values: saved.append((table, dict(values)))):
            meals._copy_ingredients(cursor, TRIP, uuid4(), [{"ingredient_id": MILK, "quantity": "1", "unit": "cup"}])
        ingredient["name"] = "Renamed later"
        self.assertEqual(saved[0][1]["name"], "Milk")
        self.assertEqual(saved[0][1]["quantity"], "1")

    def test_retired_ingredient_can_remain_on_existing_meal_but_cannot_be_added(self):
        meal_id = uuid4()
        other_retired = uuid4()
        class IngredientCursor(Cursor):
            def fetchall(self):
                if "SELECT ingredient_id FROM public.adventures_meal_ingredients" in self.query:
                    return [{"ingredient_id": MILK}]
                return []
        cursor = IngredientCursor()
        inserted = []
        def ingredient(_cur, ingredient_id, active=True):
            if active and ingredient_id in (MILK, other_retired):
                raise db.NotFound("Ingredient not found")
            return {"id": ingredient_id}
        retained_input = models.MealPatch.model_validate({"ingredients": [
            {"ingredient_id": str(MILK), "quantity": "2", "unit": "cup"}]})
        retained_specs = retained_input.model_dump(mode="json", exclude_unset=True)["ingredients"]
        self.assertEqual(retained_specs[0]["ingredient_id"], str(MILK))
        with patch.object(meals, "_ingredient", side_effect=ingredient), \
             patch.object(db, "_insert", side_effect=lambda _cur, _table, values: inserted.append(dict(values))):
            meals._replace_meal_ingredients(cursor, meal_id, retained_specs)
            self.assertEqual(inserted[0]["ingredient_id"], MILK)
            before = len(cursor.queries)
            with self.assertRaises(db.NotFound):
                meals._replace_meal_ingredients(cursor, meal_id, [{"ingredient_id": str(MILK)},
                                                                  {"ingredient_id": str(other_retired)}])
            self.assertFalse(any(sql.startswith("DELETE") for sql, _ in cursor.queries[before:]))

    def test_editing_trip_ingredients_keeps_existing_snapshot_details(self):
        flour = uuid4()
        planned_id = uuid4()
        current = {"id": planned_id, "meal_date": date(2027, 1, 3), "meal_type": "breakfast"}
        class EditCursor(Cursor):
            def fetchall(self):
                if "SELECT ingredient_id,name,category FROM public.adventures_planned_ingredients" in self.query:
                    return [{"ingredient_id": MILK, "name": "Milk", "category": "Dairy"}]
                return []
        cursor = EditCursor()
        saved = []
        @contextmanager
        def transaction():
            yield cursor
        library = {MILK: {"id": MILK, "name": "Renamed milk", "category": "Other"},
                   flour: {"id": flour, "name": "Flour", "category": "Baking"}}
        with patch.object(db, "transaction", transaction), patch.object(db, "assert_trip", return_value={"id": TRIP}), \
             patch.object(meals, "_planned", return_value=current), patch.object(db, "_update", return_value=current), \
             patch.object(meals, "_ingredient", side_effect=lambda _cur, ingredient_id, active=False: library[ingredient_id]), \
             patch.object(db, "_insert", side_effect=lambda _cur, _table, values: saved.append(dict(values))), \
             patch.object(meals, "_reconcile"):
            meals.update_planned(OWNER, TRIP, planned_id, {"ingredients": [
                {"ingredient_id": MILK, "quantity": "2", "unit": "cup"},
                {"ingredient_id": flour, "quantity": "1", "unit": "bag"}]})
        self.assertEqual([(item["name"], item["category"], item["quantity"]) for item in saved],
                         [("Milk", "Dairy", "2"), ("Flour", "Baking", "1")])
        self.assertLess(next(i for i, (sql, _) in enumerate(cursor.queries) if sql.startswith("SELECT ingredient_id,name,category")),
                        next(i for i, (sql, _) in enumerate(cursor.queries) if sql.startswith("DELETE FROM public.adventures_planned_ingredients")))
