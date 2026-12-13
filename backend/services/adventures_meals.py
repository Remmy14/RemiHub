"""Shared meal library and trip-scoped meal and grocery state."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from psycopg2.extras import Json

from backend.services import adventures_service as db

TYPES = ("breakfast", "lunch", "dinner")


def _one(cur, query, args, message="Resource not found"):
    return db._one(cur, query, args, message)


def _ingredient(cur, ingredient_id, active=True):
    return _one(cur, "SELECT * FROM public.adventures_ingredients WHERE id=%s" +
                (" AND NOT retired" if active else ""), (ingredient_id,), "Ingredient not found")


def _meal(cur, meal_id):
    return _one(cur, "SELECT * FROM public.adventures_meals WHERE id=%s AND NOT retired", (meal_id,), "Meal not found")


def list_ingredients(query=""):
    with db.transaction() as cur:
        cur.execute("""SELECT id,name,category FROM public.adventures_ingredients
          WHERE NOT retired AND name ILIKE %s
          ORDER BY CASE WHEN lower(btrim(name))=lower(btrim(%s)) THEN 0 ELSE 1 END,lower(name),id LIMIT 200""",
          (f"%{query}%", query))
        return [dict(row) for row in cur.fetchall()]


def save_ingredient(ingredient_id, values):
    with db.transaction() as cur:
        if ingredient_id:
            _ingredient(cur, ingredient_id)
            row = db._update(cur, "adventures_ingredients", values, "id=%s AND NOT retired", (ingredient_id,))
        else:
            cur.execute("""SELECT id FROM public.adventures_ingredients
              WHERE retired AND lower(btrim(name))=lower(btrim(%s)) ORDER BY created_at LIMIT 1 FOR UPDATE""",
              (values["name"],))
            retired = cur.fetchone()
            if retired:
                row = db._update(cur, "adventures_ingredients", {**values, "retired": False}, "id=%s", (retired["id"],))
            else:
                row = db._insert(cur, "adventures_ingredients", values)
        return {key: row[key] for key in ("id", "name", "category")}


def retire_ingredient(ingredient_id):
    with db.transaction() as cur:
        _ingredient(cur, ingredient_id)
        cur.execute("UPDATE public.adventures_ingredients SET retired=true,updated_at=now() WHERE id=%s", (ingredient_id,))


def _meal_out(cur, row):
    cur.execute("""SELECT mi.id,mi.ingredient_id,mi.quantity,mi.unit,i.name,i.category
      FROM public.adventures_meal_ingredients mi JOIN public.adventures_ingredients i ON i.id=mi.ingredient_id
      WHERE mi.meal_id=%s ORDER BY mi.display_order,mi.id""", (row["id"],))
    return {**dict(row), "ingredients": [dict(x) for x in cur.fetchall()]}


def list_meals(user_id, query="", favorite=False, meal_type=None):
    with db.transaction() as cur:
        cur.execute("""SELECT m.*,r.recently_used_at FROM public.adventures_meals m
          LEFT JOIN LATERAL (SELECT max(pm.created_at) AS recently_used_at
            FROM public.adventures_planned_meals pm JOIN public.adventures_trips t ON t.id=pm.trip_id
            WHERE pm.meal_id=m.id AND """ + db.READABLE_TRIP + """) r ON true
          WHERE NOT m.retired AND m.name ILIKE %s AND (%s=false OR m.favorite)
            AND (%s::text IS NULL OR m.suggested_type=%s)
          ORDER BY m.favorite DESC,r.recently_used_at DESC NULLS LAST,lower(m.name),m.id LIMIT 200""",
          (user_id, user_id, f"%{query}%", favorite, meal_type, meal_type))
        return [_meal_out(cur, row) for row in cur.fetchall()]


def get_meal(meal_id):
    with db.transaction() as cur:
        return _meal_out(cur, _meal(cur, meal_id))


def _replace_meal_ingredients(cur, meal_id, ingredients):
    cur.execute("SELECT ingredient_id FROM public.adventures_meal_ingredients WHERE meal_id=%s", (meal_id,))
    retained_ids = {UUID(str(row["ingredient_id"])) for row in cur.fetchall()}
    normalized = [(UUID(str(spec["ingredient_id"])), spec) for spec in ingredients]
    for ingredient_id, _ in normalized:
        _ingredient(cur, ingredient_id, active=ingredient_id not in retained_ids)
    cur.execute("DELETE FROM public.adventures_meal_ingredients WHERE meal_id=%s", (meal_id,))
    for order, (ingredient_id, spec) in enumerate(normalized):
        db._insert(cur, "adventures_meal_ingredients", {"meal_id": meal_id,
          "ingredient_id": ingredient_id, "quantity": spec.get("quantity"),
          "unit": spec.get("unit") or None, "display_order": order})


def save_meal(meal_id, values):
    with db.transaction() as cur:
        values = dict(values)
        ingredients = values.pop("ingredients", None)
        if meal_id:
            _meal(cur, meal_id)
            row = db._update(cur, "adventures_meals", values, "id=%s AND NOT retired", (meal_id,))
        else:
            row = db._insert(cur, "adventures_meals", values)
        if ingredients is not None:
            _replace_meal_ingredients(cur, row["id"], ingredients)
        return _meal_out(cur, row)


def retire_meal(meal_id):
    with db.transaction() as cur:
        _meal(cur, meal_id)
        cur.execute("UPDATE public.adventures_meals SET retired=true,updated_at=now() WHERE id=%s", (meal_id,))


def _bounds(cur, trip):
    cur.execute("SELECT arrival_date,departure_date FROM public.adventures_stays WHERE trip_id=%s", (trip["id"],))
    spans = [(x["arrival_date"], x["departure_date"]) for x in cur.fetchall()]
    spans.append((trip["arrival_date"], trip["departure_date"]))
    spans = [(start, end) for start, end in spans if start is not None and end is not None]
    return (min(x[0] for x in spans), max(x[1] for x in spans)) if spans else (None, None)


def _require_date(cur, trip, meal_date):
    if isinstance(meal_date, str):
        meal_date = date.fromisoformat(meal_date)
    start, end = _bounds(cur, trip)
    if start is None or not start <= meal_date <= end:
        raise db.Conflict("Meal date is outside the adventure date range")


def _planned_out(cur, row):
    cur.execute("""SELECT id,ingredient_id,name,category,quantity,unit FROM public.adventures_planned_ingredients
      WHERE planned_meal_id=%s ORDER BY display_order,id""", (row["id"],))
    return {**dict(row), "ingredients": [dict(x) for x in cur.fetchall()]}


def _planned(cur, trip_id, planned_id, lock=False):
    return _one(cur, "SELECT * FROM public.adventures_planned_meals WHERE trip_id=%s AND id=%s" +
                (" FOR UPDATE" if lock else ""), (trip_id, planned_id), "Planned meal not found")


def _copy_ingredients(cur, trip_id, planned_id, specs, snapshots=None):
    for order, spec in enumerate(specs):
        item = _ingredient(cur, spec["ingredient_id"], active=False)
        previous = snapshots.get(item["id"], []) if snapshots is not None else []
        snapshot = previous.pop(0) if previous else item
        db._insert(cur, "adventures_planned_ingredients", {"trip_id": trip_id,
          "planned_meal_id": planned_id, "ingredient_id": item["id"], "name": snapshot["name"],
          "category": snapshot["category"], "quantity": spec.get("quantity"),
          "unit": spec.get("unit") or None, "display_order": order})


def _add_planned(cur, trip_id, meal, meal_date, meal_type, specs=None):
    row = db._insert(cur, "adventures_planned_meals", {"trip_id": trip_id, "meal_id": meal["id"],
      "meal_date": meal_date, "meal_type": meal_type, "name": meal["name"], "notes": meal["notes"]})
    if specs is None:
        cur.execute("""SELECT ingredient_id,quantity,unit FROM public.adventures_meal_ingredients
          WHERE meal_id=%s ORDER BY display_order,id""", (meal["id"],))
        specs = [dict(x) for x in cur.fetchall()]
    _copy_ingredients(cur, trip_id, row["id"], specs)
    return row


def add_planned(user_id, trip_id, values):
    with db.transaction() as cur:
        values = dict(values)
        values["meal_date"] = date.fromisoformat(values["meal_date"]) if isinstance(values["meal_date"], str) else values["meal_date"]
        trip = db.assert_trip(cur, user_id, trip_id, lock=True)
        _require_date(cur, trip, values["meal_date"])
        meal = _meal(cur, values["meal_id"])
        row = _add_planned(cur, trip_id, meal, values["meal_date"], values["meal_type"])
        cur.execute("""INSERT INTO public.adventures_meal_slots(trip_id,meal_date,meal_type,eating_out)
          VALUES (%s,%s,%s,false) ON CONFLICT (trip_id,meal_date,meal_type)
          DO UPDATE SET eating_out=false""", (trip_id, values["meal_date"], values["meal_type"]))
        _reconcile(cur, trip_id)
        return _planned_out(cur, row)


def update_planned(user_id, trip_id, planned_id, values):
    with db.transaction() as cur:
        trip = db.assert_trip(cur, user_id, trip_id, lock=True)
        current = _planned(cur, trip_id, planned_id, lock=True)
        values = dict(values)
        if isinstance(values.get("meal_date"), str):
            values["meal_date"] = date.fromisoformat(values["meal_date"])
        specs = values.pop("ingredients", None)
        if values.get("meal_date") is not None:
            _require_date(cur, trip, values["meal_date"])
        row = db._update(cur, "adventures_planned_meals", values, "trip_id=%s AND id=%s", (trip_id, planned_id))
        if specs is not None:
            cur.execute("""SELECT ingredient_id,name,category FROM public.adventures_planned_ingredients
              WHERE planned_meal_id=%s ORDER BY display_order,id""", (planned_id,))
            snapshots = defaultdict(list)
            for ingredient in cur.fetchall():
                snapshots[ingredient["ingredient_id"]].append(ingredient)
            cur.execute("DELETE FROM public.adventures_planned_ingredients WHERE planned_meal_id=%s", (planned_id,))
            _copy_ingredients(cur, trip_id, planned_id, specs, snapshots)
        if row["meal_date"] != current["meal_date"] or row["meal_type"] != current["meal_type"]:
            cur.execute("""INSERT INTO public.adventures_meal_slots(trip_id,meal_date,meal_type,eating_out)
              VALUES (%s,%s,%s,false) ON CONFLICT (trip_id,meal_date,meal_type)
              DO UPDATE SET eating_out=false""", (trip_id, row["meal_date"], row["meal_type"]))
        _reconcile(cur, trip_id)
        return _planned_out(cur, row)


def remove_planned(user_id, trip_id, planned_id):
    with db.transaction() as cur:
        db.assert_trip(cur, user_id, trip_id, lock=True)
        _planned(cur, trip_id, planned_id)
        cur.execute("DELETE FROM public.adventures_planned_meals WHERE trip_id=%s AND id=%s", (trip_id, planned_id))
        _reconcile(cur, trip_id)


def copy_planned(user_id, trip_id, planned_id, meal_date=None, meal_type=None):
    with db.transaction() as cur:
        trip = db.assert_trip(cur, user_id, trip_id, lock=True)
        source = _planned(cur, trip_id, planned_id)
        target_date = meal_date or source["meal_date"]
        target_type = meal_type or source["meal_type"]
        _require_date(cur, trip, target_date)
        row = db._insert(cur, "adventures_planned_meals", {"trip_id": trip_id,
          "meal_id": source["meal_id"], "meal_date": target_date, "meal_type": target_type,
          "name": source["name"], "notes": source["notes"]})
        cur.execute("SELECT ingredient_id,name,category,quantity,unit,display_order FROM public.adventures_planned_ingredients WHERE planned_meal_id=%s", (planned_id,))
        for spec in cur.fetchall():
            db._insert(cur, "adventures_planned_ingredients", {"trip_id": trip_id,
              "planned_meal_id": row["id"], **dict(spec)})
        cur.execute("""INSERT INTO public.adventures_meal_slots(trip_id,meal_date,meal_type,eating_out)
          VALUES (%s,%s,%s,false) ON CONFLICT (trip_id,meal_date,meal_type)
          DO UPDATE SET eating_out=false""", (trip_id,target_date,target_type))
        _reconcile(cur, trip_id)
        return _planned_out(cur, row)


def set_slot(user_id, trip_id, meal_date, meal_type, eating_out):
    with db.transaction() as cur:
        trip = db.assert_trip(cur, user_id, trip_id, lock=True)
        _require_date(cur, trip, meal_date)
        if eating_out:
            cur.execute("SELECT 1 FROM public.adventures_planned_meals WHERE trip_id=%s AND meal_date=%s AND meal_type=%s LIMIT 1",
                        (trip_id, meal_date, meal_type))
            if cur.fetchone():
                raise db.Conflict("Remove planned dishes before marking Eating Out")
        cur.execute("""INSERT INTO public.adventures_meal_slots(trip_id,meal_date,meal_type,eating_out)
          VALUES (%s,%s,%s,%s) ON CONFLICT (trip_id,meal_date,meal_type)
          DO UPDATE SET eating_out=EXCLUDED.eating_out""", (trip_id,meal_date,meal_type,eating_out))
        return {"meal_type": meal_type, "eating_out": eating_out, "meals": []}


def get_plan(user_id, trip_id):
    with db.transaction() as cur:
        trip = db.assert_trip_read(cur, user_id, trip_id)
        start, end = _bounds(cur, trip)
        cur.execute("""SELECT s.arrival_date,s.departure_date,c.name FROM public.adventures_stays s
          JOIN public.adventures_campgrounds c ON c.id=s.campground_id
          WHERE s.trip_id=%s ORDER BY s.arrival_date,s.id""", (trip_id,))
        stays = [dict(x) for x in cur.fetchall()]
        cur.execute("SELECT * FROM public.adventures_meal_slots WHERE trip_id=%s", (trip_id,))
        slots = {(x["meal_date"],x["meal_type"]): x["eating_out"] for x in cur.fetchall()}
        cur.execute("""SELECT * FROM public.adventures_planned_meals WHERE trip_id=%s
          ORDER BY meal_date,meal_type,display_order,id""", (trip_id,))
        planned = defaultdict(list)
        outside = []
        for row in cur.fetchall():
            meal = _planned_out(cur, row)
            if start is None or not start <= row["meal_date"] <= end:
                meal["outside_dates"] = True
                outside.append(meal)
            else:
                planned[(row["meal_date"],row["meal_type"])].append(meal)
        days = []
        day = start
        while day is not None and day <= end:
            days.append({"date": day,
              "stays": [s["name"] for s in stays if s["arrival_date"] and s["arrival_date"] <= day <= s["departure_date"]],
              "arrivals": [s["name"] for s in stays if s["arrival_date"] == day],
              "departures": [s["name"] for s in stays if s["departure_date"] == day],
              "slots": [{"meal_type": kind, "eating_out": slots.get((day,kind),False),
                         "meals": planned[(day,kind)]} for kind in TYPES]})
            day += timedelta(days=1)
        return {"days": days, "outside_dates": outside}


def copy_plan(user_id, trip_id, source_trip_id):
    with db.transaction() as cur:
        target = db.assert_trip(cur, user_id, trip_id, lock=True)
        source = db.assert_trip_read(cur, user_id, source_trip_id)
        source_start, _ = _bounds(cur, source)
        target_start, target_end = _bounds(cur, target)
        if source_start is None or target_start is None:
            raise db.Conflict("Both adventures need dates before copying a meal plan")
        if str(trip_id) == str(source_trip_id):
            raise db.Conflict("Choose a different source adventure")
        cur.execute("SELECT * FROM public.adventures_meal_slots WHERE trip_id=%s", (source_trip_id,))
        source_slots = [dict(x) for x in cur.fetchall()]
        cur.execute("SELECT * FROM public.adventures_planned_meals WHERE trip_id=%s ORDER BY meal_date,display_order,id", (source_trip_id,))
        source_meals = [dict(x) for x in cur.fetchall()]
        mapped = [(row, target_start + (row["meal_date"] - source_start)) for row in source_meals]
        mapped_slots = [(row, target_start + (row["meal_date"] - source_start)) for row in source_slots]
        if any(day > target_end or day < target_start for _,day in mapped + mapped_slots):
            raise db.Conflict("The destination adventure does not cover all copied meal days")
        for row,day in mapped_slots:
            cur.execute("""SELECT 1 FROM public.adventures_planned_meals
              WHERE trip_id=%s AND meal_date=%s AND meal_type=%s LIMIT 1""",
              (trip_id,day,row["meal_type"]))
            if cur.fetchone():
                cur.execute("""UPDATE public.adventures_meal_slots SET eating_out=false
                  WHERE trip_id=%s AND meal_date=%s AND meal_type=%s AND eating_out""",
                  (trip_id,day,row["meal_type"]))
                continue
            cur.execute("""INSERT INTO public.adventures_meal_slots(trip_id,meal_date,meal_type,eating_out)
              VALUES (%s,%s,%s,%s) ON CONFLICT (trip_id,meal_date,meal_type) DO NOTHING""",
              (trip_id,day,row["meal_type"],row["eating_out"]))
        for row,day in mapped:
            new = db._insert(cur, "adventures_planned_meals", {"trip_id": trip_id,"meal_id": row["meal_id"],
              "meal_date": day,"meal_type": row["meal_type"],"name": row["name"],"notes": row["notes"],
              "display_order": row["display_order"]})
            cur.execute("SELECT ingredient_id,name,category,quantity,unit,display_order FROM public.adventures_planned_ingredients WHERE planned_meal_id=%s", (row["id"],))
            for spec in cur.fetchall():
                db._insert(cur, "adventures_planned_ingredients", {"trip_id": trip_id,
                  "planned_meal_id": new["id"], **dict(spec)})
            cur.execute("""INSERT INTO public.adventures_meal_slots(trip_id,meal_date,meal_type,eating_out)
              VALUES (%s,%s,%s,false) ON CONFLICT (trip_id,meal_date,meal_type)
              DO UPDATE SET eating_out=false""", (trip_id,day,row["meal_type"]))
        _reconcile(cur, trip_id)
    return get_plan(user_id, trip_id)


def save_variation(user_id, trip_id, planned_id):
    with db.transaction() as cur:
        db.assert_trip(cur, user_id, trip_id)
        source = _planned(cur, trip_id, planned_id)
        meal = db._insert(cur, "adventures_meals", {"name": source["name"],
          "suggested_type": source["meal_type"], "notes": source["notes"]})
        cur.execute("SELECT ingredient_id,quantity,unit,display_order FROM public.adventures_planned_ingredients WHERE planned_meal_id=%s ORDER BY display_order,id", (planned_id,))
        for spec in cur.fetchall():
            db._insert(cur, "adventures_meal_ingredients", {"meal_id": meal["id"], **dict(spec)})
        return _meal_out(cur, meal)


def _normalize_unit(value):
    return " ".join(value.lower().split()) if value else None


def _totals(requirements):
    totals = defaultdict(Decimal)
    unspecified = defaultdict(int)
    for requirement in requirements:
        unit = _normalize_unit(requirement.get("unit"))
        quantity = requirement.get("quantity")
        if quantity is None:
            unspecified[unit] += 1
        else:
            totals[unit] += Decimal(str(quantity))
    return totals, unspecified


def _additional(required, checked):
    current, current_unknown = _totals(required)
    previous, previous_unknown = _totals(checked)
    return any(value > previous[unit] for unit,value in current.items()) or any(
        value > previous_unknown[unit] for unit,value in current_unknown.items())


def _reconcile(cur, trip_id):
    cur.execute("""SELECT pi.ingredient_id,pi.name,pi.category,pi.quantity,pi.unit,
      p.id AS planned_meal_id,p.name AS meal_name FROM public.adventures_planned_ingredients pi
      JOIN public.adventures_planned_meals p ON p.id=pi.planned_meal_id
      WHERE p.trip_id=%s ORDER BY p.meal_date,p.meal_type,p.display_order,p.id,pi.display_order,pi.id""", (trip_id,))
    groups = defaultdict(list)
    for row in cur.fetchall():
        groups[str(row["ingredient_id"])].append(dict(row))
    cur.execute("SELECT * FROM public.adventures_grocery_items WHERE trip_id=%s AND NOT manual FOR UPDATE", (trip_id,))
    current = {str(row["ingredient_id"]): dict(row) for row in cur.fetchall()}
    for ingredient_id, rows in groups.items():
        first = rows[0]
        requirements = [{"quantity": str(row["quantity"]) if row["quantity"] is not None else None,
          "unit": _normalize_unit(row["unit"]), "planned_meal_id": str(row["planned_meal_id"]),
          "meal_name": row["meal_name"]} for row in rows]
        if ingredient_id in current:
            cur.execute("""UPDATE public.adventures_grocery_items SET required=%s,name=%s,category=%s,updated_at=now()
              WHERE id=%s""", (Json(requirements),first["name"],first["category"],current[ingredient_id]["id"]))
        else:
            db._insert(cur, "adventures_grocery_items", {"trip_id": trip_id,
              "ingredient_id": UUID(ingredient_id), "name": first["name"],"category": first["category"],
              "required": Json(requirements)})
    for ingredient_id,row in current.items():
        if ingredient_id not in groups:
            if row["completed"]:
                cur.execute("UPDATE public.adventures_grocery_items SET required='[]'::jsonb,updated_at=now() WHERE id=%s", (row["id"],))
            else:
                cur.execute("DELETE FROM public.adventures_grocery_items WHERE id=%s", (row["id"],))


def _grocery_out(row):
    item = dict(row)
    item["requirements"] = item.pop("required")
    item["additional_needed"] = bool(item["completed"] and _additional(item["requirements"],item.pop("checked_required")))
    sums, unspecified = _totals(item["requirements"])
    item["totals"] = [{"quantity": value, "unit": unit, "unspecified_count": unspecified.pop(unit, 0)}
                      for unit,value in sorted(sums.items(), key=lambda pair: pair[0] or "")]
    item["totals"] += [{"quantity": None, "unit": unit, "unspecified_count": count}
                       for unit,count in sorted(unspecified.items(), key=lambda pair: pair[0] or "")]
    return item


def get_groceries(user_id, trip_id):
    with db.transaction() as cur:
        db.assert_trip_read(cur, user_id, trip_id)
        cur.execute("SELECT * FROM public.adventures_grocery_items WHERE trip_id=%s ORDER BY category NULLS LAST,lower(name),id", (trip_id,))
        items = [_grocery_out(row) for row in cur.fetchall()]
        return {"items": items, "completed_count": sum(item["completed"] for item in items), "total_count": len(items)}


def add_grocery(user_id, trip_id, values):
    with db.transaction() as cur:
        db.assert_trip(cur, user_id, trip_id, lock=True)
        row = db._insert(cur, "adventures_grocery_items", {"trip_id": trip_id,"manual": True, **values})
        return _grocery_out(row)


def update_grocery(user_id, trip_id, grocery_id, values):
    with db.transaction() as cur:
        db.assert_trip(cur, user_id, trip_id, lock=True)
        row = _one(cur, "SELECT * FROM public.adventures_grocery_items WHERE trip_id=%s AND id=%s FOR UPDATE",
                   (trip_id,grocery_id), "Grocery item not found")
        values = dict(values)
        if not row["manual"] and any(key != "completed" for key in values):
            raise db.Conflict("Generated grocery details come from planned meals")
        if values.get("completed") is True:
            values["checked_required"] = Json(row["required"])
        elif values.get("completed") is False:
            values["checked_required"] = Json([])
        row = db._update(cur, "adventures_grocery_items", values, "trip_id=%s AND id=%s", (trip_id,grocery_id))
        return _grocery_out(row)


def remove_grocery(user_id, trip_id, grocery_id):
    with db.transaction() as cur:
        db.assert_trip(cur, user_id, trip_id, lock=True)
        row = _one(cur, "SELECT manual FROM public.adventures_grocery_items WHERE trip_id=%s AND id=%s",
                   (trip_id,grocery_id), "Grocery item not found")
        if not row["manual"]:
            raise db.Conflict("Generated grocery items are removed by editing the meal plan")
        db._delete(cur, "adventures_grocery_items", "trip_id=%s AND id=%s", (trip_id,grocery_id))
