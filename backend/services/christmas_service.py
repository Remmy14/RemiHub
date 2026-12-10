"""Shared Christmas data and budget calculations. No totals are stored."""
from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal

from psycopg2.extras import RealDictCursor

class NotFound(ValueError):
    pass


class Conflict(ValueError):
    pass


@contextmanager
def transaction():
    from backend.database.database import get_db_conn, put_db_conn

    conn = get_db_conn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def _out(row):
    if row is None:
        return None
    return {key: str(value) if isinstance(value, Decimal) else value for key, value in dict(row).items()}


def _one(cur, sql, args=()):
    cur.execute(sql, args)
    row = cur.fetchone()
    if row is None:
        raise NotFound("Christmas resource not found")
    return _out(row)


def _list(cur, sql, args=()):
    cur.execute(sql, args)
    return [_out(row) for row in cur.fetchall()]


def _update(cur, table, values, where, args, allowed):
    if not values:
        raise ValueError("No changes supplied")
    if set(values) - set(allowed):
        raise ValueError("Unsupported field")
    columns = list(values)
    assignment = ", ".join(f"{column}=%s" for column in columns)
    return _one(cur, f"UPDATE public.{table} SET {assignment}, updated_at=now() WHERE {where} RETURNING *",
                [values[column] for column in columns] + list(args))


def _delete(cur, table, where, args):
    _one(cur, f"DELETE FROM public.{table} WHERE {where} RETURNING id", args)


def years():
    with transaction() as cur:
        return _list(cur, "SELECT * FROM public.christmas_years ORDER BY year DESC")


def create_year(year, copy_from_year=None):
    if year == copy_from_year:
        raise Conflict("Source and target years must differ")
    with transaction() as cur:
        if copy_from_year is not None:
            _one(cur, "SELECT year FROM public.christmas_years WHERE year=%s", (copy_from_year,))
        result = _one(cur, "INSERT INTO public.christmas_years(year) VALUES (%s) RETURNING *", (year,))
        if copy_from_year is not None:
            source = _list(cur, "SELECT * FROM public.christmas_recipients WHERE year=%s ORDER BY sort_order,id", (copy_from_year,))
            for recipient in source:
                copied = _one(cur, """INSERT INTO public.christmas_recipients(year,name,is_child,sort_order)
                    VALUES (%s,%s,%s,%s) RETURNING *""",
                    (year, recipient["name"], recipient["is_child"], recipient["sort_order"]))
                sections = _list(cur, """SELECT * FROM public.christmas_giver_sections
                    WHERE year=%s AND recipient_id=%s ORDER BY sort_order,id""", (copy_from_year, recipient["id"]))
                for section in sections:
                    cur.execute("""INSERT INTO public.christmas_giver_sections
                        (year,recipient_id,name,budget,sort_order) VALUES (%s,%s,%s,%s,%s)""",
                        (year, copied["id"], section["name"], section["budget"], section["sort_order"]))
        return result


def get_year(cur, year):
    return _one(cur, "SELECT * FROM public.christmas_years WHERE year=%s", (year,))


def recipients(year):
    with transaction() as cur:
        get_year(cur, year)
        return _list(cur, "SELECT * FROM public.christmas_recipients WHERE year=%s ORDER BY sort_order,name,id", (year,))


def recipient(year, recipient_id):
    with transaction() as cur:
        return _one(cur, "SELECT * FROM public.christmas_recipients WHERE year=%s AND id=%s", (year, recipient_id))


def create_recipient(year, values):
    with transaction() as cur:
        get_year(cur, year)
        result = _one(cur, """INSERT INTO public.christmas_recipients(year,name,is_child,sort_order)
            VALUES (%s,%s,%s,%s) RETURNING *""", (year, values["name"], values["is_child"], values["sort_order"]))
        defaults = ("Big Guy", "Mom/Dad") if values["is_child"] else ("Gifts",)
        for index, name in enumerate(defaults):
            cur.execute("""INSERT INTO public.christmas_giver_sections(year,recipient_id,name,sort_order)
                VALUES (%s,%s,%s,%s)""", (year, result["id"], name, index))
        return result


def update_recipient(year, recipient_id, values):
    with transaction() as cur:
        return _update(cur, "christmas_recipients", values, "year=%s AND id=%s", (year, recipient_id),
                       ("name", "is_child", "is_complete", "sort_order"))


def delete_recipient(year, recipient_id):
    with transaction() as cur:
        _one(cur, "SELECT id FROM public.christmas_recipients WHERE year=%s AND id=%s FOR UPDATE", (year, recipient_id))
        cur.execute("SELECT 1 FROM public.christmas_gifts WHERE year=%s AND recipient_id=%s LIMIT 1", (year, recipient_id))
        if cur.fetchone():
            raise Conflict("Delete the recipient's gifts first")
        cur.execute("DELETE FROM public.christmas_giver_sections WHERE year=%s AND recipient_id=%s", (year, recipient_id))
        _delete(cur, "christmas_recipients", "year=%s AND id=%s", (year, recipient_id))


def sections(year, recipient_id):
    with transaction() as cur:
        _one(cur, "SELECT id FROM public.christmas_recipients WHERE year=%s AND id=%s", (year, recipient_id))
        return _list(cur, """SELECT * FROM public.christmas_giver_sections
            WHERE year=%s AND recipient_id=%s ORDER BY sort_order,name,id""", (year, recipient_id))


def create_section(year, recipient_id, values):
    with transaction() as cur:
        _one(cur, "SELECT id FROM public.christmas_recipients WHERE year=%s AND id=%s", (year, recipient_id))
        return _one(cur, """INSERT INTO public.christmas_giver_sections
            (year,recipient_id,name,budget,sort_order) VALUES (%s,%s,%s,%s,%s) RETURNING *""",
            (year, recipient_id, values["name"], values["budget"], values["sort_order"]))


def update_section(year, recipient_id, section_id, values):
    with transaction() as cur:
        return _update(cur, "christmas_giver_sections", values,
                       "year=%s AND recipient_id=%s AND id=%s", (year, recipient_id, section_id),
                       ("name", "budget", "sort_order"))


def delete_section(year, recipient_id, section_id):
    with transaction() as cur:
        _delete(cur, "christmas_giver_sections", "year=%s AND recipient_id=%s AND id=%s",
                (year, recipient_id, section_id))


GIFT_FIELDS = ("section_id", "name", "status", "estimated_cost", "actual_cost", "product_link",
               "retailer", "notes", "hiding_location", "purchased_by_user_id")


def gifts(year, recipient_id=None, section_id=None, status=None):
    with transaction() as cur:
        get_year(cur, year)
        if recipient_id is not None:
            _one(cur, "SELECT id FROM public.christmas_recipients WHERE year=%s AND id=%s", (year, recipient_id))
        if section_id is not None:
            _one(cur, "SELECT id FROM public.christmas_giver_sections WHERE year=%s AND id=%s", (year, section_id))
        return _list(cur, """SELECT g.*, r.name AS recipient_name, s.name AS giver_name
            FROM public.christmas_gifts g
            JOIN public.christmas_recipients r ON r.id=g.recipient_id
            JOIN public.christmas_giver_sections s ON s.id=g.section_id
            WHERE g.year=%s AND (%s::uuid IS NULL OR g.recipient_id=%s::uuid)
              AND (%s::uuid IS NULL OR g.section_id=%s::uuid)
              AND (%s::text IS NULL OR g.status=%s::text)
            ORDER BY r.sort_order,r.name,s.sort_order,s.name,g.name,g.id""",
            (year, recipient_id, recipient_id, section_id, section_id, status, status))


def gift(year, gift_id):
    with transaction() as cur:
        return _one(cur, "SELECT * FROM public.christmas_gifts WHERE year=%s AND id=%s", (year, gift_id))


def create_gift(year, recipient_id, values):
    with transaction() as cur:
        _one(cur, """SELECT id FROM public.christmas_giver_sections
            WHERE year=%s AND recipient_id=%s AND id=%s""", (year, recipient_id, values["section_id"]))
        return _one(cur, """INSERT INTO public.christmas_gifts
            (year,recipient_id,section_id,name,status,estimated_cost,actual_cost,product_link,
             retailer,notes,hiding_location,purchased_by_user_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (year, recipient_id, *(values[key] for key in GIFT_FIELDS)))


def update_gift(year, gift_id, values):
    with transaction() as cur:
        current = _one(cur, "SELECT * FROM public.christmas_gifts WHERE year=%s AND id=%s FOR UPDATE", (year, gift_id))
        recipient_id = values.get("recipient_id", current["recipient_id"])
        section_id = values.get("section_id", current["section_id"])
        _one(cur, """SELECT id FROM public.christmas_giver_sections
            WHERE year=%s AND recipient_id=%s AND id=%s""", (year, recipient_id, section_id))
        return _update(cur, "christmas_gifts", values, "year=%s AND id=%s", (year, gift_id),
                       GIFT_FIELDS + ("recipient_id",))


def delete_gift(year, gift_id):
    with transaction() as cur:
        _delete(cur, "christmas_gifts", "year=%s AND id=%s", (year, gift_id))


def shopping_list(year, status=None, retailer=None, recipient_id=None):
    items = gifts(year, recipient_id=recipient_id, status=status)
    if retailer is not None:
        items = [item for item in items if (item["retailer"] or "").casefold() == retailer.casefold()]
    return items


STATUSES = ("Idea", "Purchased", "Delivered", "Wrapped")
ZERO = Decimal("0.00")


def _bucket(budget=ZERO):
    return {"budget": Decimal(str(budget)), "actual_spending": ZERO, "projected_spending": ZERO,
            "gift_count": 0, "unpriced_gift_count": 0, "missing_actual_count": 0,
            "status_counts": {status: 0 for status in STATUSES}}


def _add(bucket, gift):
    actual = gift["actual_cost"]
    estimate = gift["estimated_cost"]
    bucket["gift_count"] += 1
    bucket["status_counts"][gift["status"]] += 1
    if actual is None:
        bucket["missing_actual_count"] += 1
    else:
        bucket["actual_spending"] += Decimal(str(actual))
    price = actual if actual is not None else estimate
    if price is None:
        bucket["unpriced_gift_count"] += 1
    else:
        bucket["projected_spending"] += Decimal(str(price))


def _finish(bucket):
    budget = bucket["budget"]
    actual = bucket["actual_spending"]
    projected = bucket["projected_spending"]
    bucket["remaining_actual"] = str(budget - actual)
    bucket["remaining_projected"] = str(budget - projected)
    bucket["over_budget_actual"] = actual > budget
    bucket["over_budget_projected"] = projected > budget
    for key in ("budget", "actual_spending", "projected_spending"):
        bucket[key] = str(bucket[key])
    return bucket


def dashboard(year):
    with transaction() as cur:
        get_year(cur, year)
        recipients = _list(cur, """SELECT * FROM public.christmas_recipients
            WHERE year=%s ORDER BY sort_order,name,id""", (year,))
        sections = _list(cur, """SELECT * FROM public.christmas_giver_sections
            WHERE year=%s ORDER BY sort_order,name,id""", (year,))
        gift_rows = _list(cur, "SELECT section_id,status,estimated_cost,actual_cost FROM public.christmas_gifts WHERE year=%s", (year,))
    total = _bucket()
    by_recipient = {}
    for recipient in recipients:
        recipient["summary"] = _bucket()
        recipient["sections"] = []
        by_recipient[recipient["id"]] = recipient
    by_section = {}
    giver_totals = {}
    for section in sections:
        section["summary"] = _bucket(section["budget"])
        by_section[section["id"]] = section
        parent = by_recipient[section["recipient_id"]]
        parent["sections"].append(section)
        parent["summary"]["budget"] += Decimal(section["budget"])
        total["budget"] += Decimal(section["budget"])
        giver_totals.setdefault(section["name"], _bucket())["budget"] += Decimal(section["budget"])
    for gift_row in gift_rows:
        section = by_section[gift_row["section_id"]]
        _add(section["summary"], gift_row)
        _add(by_recipient[section["recipient_id"]]["summary"], gift_row)
        _add(giver_totals[section["name"]], gift_row)
        _add(total, gift_row)
    for section in sections:
        _finish(section["summary"])
    for recipient in recipients:
        _finish(recipient["summary"])
    return {"year": year, "summary": _finish(total), "recipients": recipients,
            "giver_totals": [{"name": name, "summary": _finish(bucket)}
                             for name, bucket in sorted(giver_totals.items())]}


def children_comparison(year):
    data = dashboard(year)
    children = [recipient for recipient in data["recipients"] if recipient["is_child"]]
    giver_totals = {}
    for recipient in children:
        for section in recipient["sections"]:
            target = giver_totals.setdefault(section["name"], _bucket())
            source = section["summary"]
            for key in ("budget", "actual_spending", "projected_spending"):
                target[key] += Decimal(source[key])
            for key in ("gift_count", "unpriced_gift_count", "missing_actual_count"):
                target[key] += source[key]
            for status in STATUSES:
                target["status_counts"][status] += source["status_counts"][status]
    return {"year": year, "children": children,
            "giver_totals": [{"name": name, "summary": _finish(bucket)}
                             for name, bucket in sorted(giver_totals.items())]}
