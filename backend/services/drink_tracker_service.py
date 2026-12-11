"""Shared Drink Tracker V2 persistence; module authorization is at router registration."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from psycopg2.extras import RealDictCursor
from backend.database.database import get_db_conn, put_db_conn

class NotFound(ValueError): pass
class Conflict(ValueError): pass
class ConfigurationError(ValueError): pass

@contextmanager
def transaction():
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

def bounds(start_date: date, end_date: date, timezone: str):
    if end_date < start_date or (end_date - start_date).days > 3660 or end_date == date.max:
        raise ValueError('Choose a valid date range of at most ten years')
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError('Unknown time zone') from exc
    return (datetime.combine(start_date, time.min, zone),
            datetime.combine(end_date + timedelta(days=1), time.min, zone))

def _one(cur, sql, args, message='Record not found'):
    cur.execute(sql, args)
    row = cur.fetchone()
    if row is None: raise NotFound(message)
    return dict(row)

def _page(cur, sql, args, limit, offset):
    cur.execute('SELECT count(*) AS total FROM (' + sql + ') q', args)
    total = cur.fetchone()['total']
    cur.execute(sql + ' LIMIT %s OFFSET %s', (*args, limit, offset))
    return {'items': [dict(row) for row in cur.fetchall()], 'total': total,
            'limit': limit, 'offset': offset}

DRINK_SELECT = 'SELECT d.* FROM public.drink_tracker_catalog_drinks d'
CONSUMPTION_SELECT = '''SELECT c.*, (SELECT count(*) FROM public.drink_tracker_reaction_consumptions l
 WHERE l.consumption_id=c.id)::integer AS reaction_count,
 CASE WHEN EXISTS (SELECT 1 FROM public.drink_tracker_reaction_consumptions l WHERE l.consumption_id=c.id)
 THEN 'reaction' WHEN EXISTS (SELECT 1 FROM public.drink_tracker_assessments a WHERE a.consumption_id=c.id)
 THEN 'no_reaction' ELSE 'not_recorded' END AS reaction_state
 FROM public.drink_tracker_consumptions c'''
REACTION_SELECT = '''SELECT r.*,
 COALESCE((SELECT array_agg(l.consumption_id::text ORDER BY l.consumption_id)
 FROM public.drink_tracker_reaction_consumptions l WHERE l.reaction_id=r.id),'{}'::text[]) AS consumption_ids,
 COALESCE((SELECT array_agg(s.symptom_id::text ORDER BY s.symptom_id)
 FROM public.drink_tracker_reaction_symptoms s WHERE s.reaction_id=r.id),'{}'::text[]) AS symptom_ids
 FROM public.drink_tracker_v2_reactions r'''

def drink(cur, identifier):
    return _one(cur, DRINK_SELECT + ' WHERE d.id=%s', (identifier,), 'Drink not found')
def consumption(cur, identifier):
    return _one(cur, CONSUMPTION_SELECT + ' WHERE c.id=%s', (identifier,), 'Consumption not found')
def reaction(cur, identifier):
    return _one(cur, REACTION_SELECT + ' WHERE r.id=%s', (identifier,), 'Reaction not found')

def _insert(cur, table, values):
    fields = list(values)
    cur.execute('INSERT INTO public.' + table + ' (' + ','.join(fields) + ') VALUES (' +
                ','.join(['%s'] * len(fields)) + ') RETURNING id', tuple(values.values()))
    return cur.fetchone()['id']
def _update(cur, table, identifier, values):
    if values:
        cur.execute('UPDATE public.' + table + ' SET ' + ','.join(k + '=%s' for k in values) +
                    ',updated_at=now() WHERE id=%s', (*values.values(), identifier))

def list_drinks(query, limit, offset):
    pattern = '%' + query.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    with transaction() as cur:
        return _page(cur, DRINK_SELECT + ''' WHERE d.archived_at IS NULL AND
            (d.name ILIKE %s ESCAPE '\\' OR d.brand ILIKE %s ESCAPE '\\' OR d.drink_type ILIKE %s ESCAPE '\\')
            ORDER BY lower(d.name), d.id''', (pattern, pattern, pattern), limit, offset)
def create_drink(values):
    with transaction() as cur:
        return drink(cur, _insert(cur, 'drink_tracker_catalog_drinks', values))
def get_drink(identifier):
    with transaction() as cur: return drink(cur, identifier)
def update_drink(identifier, values):
    with transaction() as cur:
        current = drink(cur, identifier)
        if current['archived_at'] is not None: raise Conflict('Archived drink cannot be edited')
        _update(cur, 'drink_tracker_catalog_drinks', identifier, values)
        return drink(cur, identifier)
def delete_drink(identifier):
    with transaction() as cur:
        drink(cur, identifier)
        cur.execute('UPDATE public.drink_tracker_catalog_drinks SET archived_at=COALESCE(archived_at,now()) WHERE id=%s', (identifier,))

def list_consumptions(start_date, end_date, timezone, limit, offset):
    start, end = bounds(start_date, end_date, timezone)
    with transaction() as cur:
        return _page(cur, CONSUMPTION_SELECT + ' WHERE c.consumed_at >= %s AND c.consumed_at < %s ORDER BY c.consumed_at DESC,c.id DESC', (start, end), limit, offset)
def create_consumption(values):
    with transaction() as cur:
        d = _one(cur, DRINK_SELECT + ' WHERE d.id=%s FOR UPDATE', (str(values['drink_id']),), 'Drink not found')
        if d['archived_at'] is not None: raise Conflict('Drink is archived')
        snapshot = {k: d[k] for k in ('name','brand','drink_type','abv','ingredients','mixers','notes')}
        cur.execute('''INSERT INTO public.drink_tracker_consumptions
            (drink_id,consumed_at,quantity,quantity_unit,notes,drink_snapshot)
            VALUES (%s,%s,%s,%s,%s,%s::jsonb) RETURNING id''',
            (str(values['drink_id']), values['consumed_at'], values['quantity'], values['quantity_unit'],
             values['notes'], json.dumps(snapshot, default=str)))
        return consumption(cur, cur.fetchone()['id'])
def get_consumption(identifier):
    with transaction() as cur: return consumption(cur, identifier)
def update_consumption(identifier, values):
    with transaction() as cur:
        consumption(cur, identifier)
        _update(cur, 'drink_tracker_consumptions', identifier, values)
        return consumption(cur, identifier)
def delete_consumption(identifier):
    with transaction() as cur:
        consumption(cur, identifier)
        cur.execute('SELECT 1 FROM public.drink_tracker_reaction_consumptions WHERE consumption_id=%s LIMIT 1', (identifier,))
        if cur.fetchone(): raise Conflict('Unlink associated reactions before deleting consumption')
        cur.execute('DELETE FROM public.drink_tracker_consumptions WHERE id=%s', (identifier,))
def set_no_reaction(identifier, enabled):
    with transaction() as cur:
        _one(cur, 'SELECT id FROM public.drink_tracker_consumptions WHERE id=%s FOR UPDATE', (identifier,), 'Consumption not found')
        current = consumption(cur, identifier)
        if enabled and current['reaction_count']: raise Conflict('A linked reaction exists')
        if enabled:
            cur.execute('''INSERT INTO public.drink_tracker_assessments(consumption_id) VALUES (%s)
                ON CONFLICT (consumption_id) DO UPDATE SET assessed_at=now()''', (identifier,))
        else:
            cur.execute('DELETE FROM public.drink_tracker_assessments WHERE consumption_id=%s', (identifier,))
        return consumption(cur, identifier)

def list_symptoms():
    with transaction() as cur:
        cur.execute('SELECT id,name FROM public.drink_tracker_symptoms ORDER BY lower(name),id')
        return [dict(row) for row in cur.fetchall()]
def create_symptom(name):
    with transaction() as cur:
        cur.execute('INSERT INTO public.drink_tracker_symptoms(name) VALUES (%s) RETURNING id,name', (name,))
        return dict(cur.fetchone())
def delete_symptom(identifier):
    with transaction() as cur:
        _one(cur, 'SELECT id FROM public.drink_tracker_symptoms WHERE id=%s', (identifier,), 'Symptom not found')
        cur.execute('SELECT 1 FROM public.drink_tracker_reaction_symptoms WHERE symptom_id=%s LIMIT 1', (identifier,))
        if cur.fetchone(): raise Conflict('Symptom is used by a reaction')
        cur.execute('DELETE FROM public.drink_tracker_symptoms WHERE id=%s', (identifier,))

def _set_links(cur, reaction_id, table, column, target_table, ids):
    ids = [str(x) for x in ids]
    if ids:
        cur.execute('SELECT id FROM public.' + target_table + ' WHERE id=ANY(%s::uuid[]) FOR UPDATE', (ids,))
        if len(cur.fetchall()) != len(ids): raise ValueError('One or more selected records do not exist')
    cur.execute('DELETE FROM public.' + table + ' WHERE reaction_id=%s', (reaction_id,))
    for identifier in ids:
        cur.execute('INSERT INTO public.' + table + '(reaction_id,' + column + ') VALUES (%s,%s)', (reaction_id,identifier))
    if column == 'consumption_id' and ids:
        cur.execute('DELETE FROM public.drink_tracker_assessments WHERE consumption_id=ANY(%s::uuid[])', (ids,))
def _reaction_links(cur, identifier, symptom_ids, consumption_ids):
    if symptom_ids is not None:
        _set_links(cur, identifier, 'drink_tracker_reaction_symptoms', 'symptom_id', 'drink_tracker_symptoms', symptom_ids)
    if consumption_ids is not None:
        _set_links(cur, identifier, 'drink_tracker_reaction_consumptions', 'consumption_id', 'drink_tracker_consumptions', consumption_ids)

def list_reactions(start_date, end_date, timezone, limit, offset):
    start, end = bounds(start_date, end_date, timezone)
    with transaction() as cur:
        return _page(cur, REACTION_SELECT + ' WHERE r.occurred_at >= %s AND r.occurred_at < %s ORDER BY r.occurred_at DESC,r.id DESC', (start,end),limit,offset)
def create_reaction(values):
    symptoms = values.pop('symptom_ids', [])
    consumptions = values.pop('consumption_ids', [])
    with transaction() as cur:
        identifier = _insert(cur, 'drink_tracker_v2_reactions', values)
        _reaction_links(cur, identifier, symptoms, consumptions)
        return reaction(cur, identifier)
def get_reaction(identifier):
    with transaction() as cur: return reaction(cur, identifier)
def update_reaction(identifier, values):
    symptoms = values.pop('symptom_ids', None)
    consumptions = values.pop('consumption_ids', None)
    with transaction() as cur:
        reaction(cur, identifier)
        _update(cur, 'drink_tracker_v2_reactions', identifier, values)
        _reaction_links(cur, identifier, symptoms, consumptions)
        return reaction(cur, identifier)
def delete_reaction(identifier):
    with transaction() as cur:
        reaction(cur, identifier)
        cur.execute('''INSERT INTO public.drink_tracker_v2_photo_cleanup(storage_key)
            SELECT storage_key FROM public.drink_tracker_v2_photos WHERE reaction_id=%s ON CONFLICT DO NOTHING''', (identifier,))
        cur.execute('DELETE FROM public.drink_tracker_v2_reactions WHERE id=%s', (identifier,))

def summary(start_date, end_date, timezone):
    start, end = bounds(start_date,end_date,timezone)
    with transaction() as cur:
        cur.execute('''SELECT count(*)::integer AS drink_count,
            count(DISTINCT (c.consumed_at AT TIME ZONE %s)::date)::integer AS drinking_days,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.drink_tracker_reaction_consumptions l WHERE l.consumption_id=c.id))::integer AS drinks_with_reaction,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.drink_tracker_assessments a WHERE a.consumption_id=c.id))::integer AS explicit_no_reaction_count
            FROM public.drink_tracker_consumptions c WHERE c.consumed_at >= %s AND c.consumed_at < %s''', (timezone,start,end))
        counts = dict(cur.fetchone())
        cur.execute('''SELECT count(*)::integer AS reaction_count, avg(severity)::float AS average_recorded_severity,
            max(severity)::integer AS maximum_recorded_severity FROM public.drink_tracker_v2_reactions r
            WHERE r.occurred_at >= %s AND r.occurred_at < %s''', (start,end))
        reactions = dict(cur.fetchone())
    return {'start_date':start_date.isoformat(),'end_date':end_date.isoformat(),**counts,**reactions,
            'not_recorded_count':counts['drink_count']-counts['drinks_with_reaction']-counts['explicit_no_reaction_count']}
