"""Conservative recovery of a completed race's missing draft baseline."""

from datetime import datetime


RACE_NAME = "Indianapolis 500"


def _standings_results(pool: dict, standings: list[dict]) -> dict | None:
    assignments = {
        (participant, str(driver["number"]), driver["name"])
        for participant, drivers in pool.items()
        for driver in drivers
    }
    if not assignments or len(assignments) != sum(map(len, pool.values())):
        return None
    if len({car for _, car, _ in assignments}) != len(assignments):
        return None

    results = {}
    participants = set()
    try:
        for entry in standings:
            if entry["name"] in participants or not entry["drivers"]:
                return None
            participants.add(entry["name"])
            for driver in entry["drivers"]:
                key = (entry["name"], str(driver["number"]), driver["name"])
                finish = driver["position"]
                if key in results or type(finish) is not int or finish <= 0:
                    return None
                results[key] = finish
    except (KeyError, TypeError):
        return None
    if results.keys() != assignments:
        return None
    # A completed race has one result at every rank. Agreement between two
    # incomplete copies of the same results is not independent verification.
    return results if set(results.values()) == set(range(1, len(results) + 1)) else None


def verified_archive_starts(cur, pool_id: int, pool: dict, standings: list[dict], updated_at: str) -> dict:
    """Return starts only when every eligible archive agrees with the full result.

    An archive from a previous use of the pool cannot qualify if its timestamp
    precedes this cache, or its race year, assignments, or results differ.
    """
    results = _standings_results(pool, standings)
    try:
        cached_at = datetime.fromisoformat(updated_at)
    except (TypeError, ValueError):
        return {}
    if results is None:
        return {}

    cur.execute("""
        SELECT a.id, e.participant_name, e.car_number, e.driver_name,
               e.starting_position, e.finishing_position
        FROM indy_pool_archives a
        LEFT JOIN indy_pool_archive_entries e ON e.archive_id = a.id
        WHERE a.pool_id = %s AND a.year = %s AND a.race_name = %s
          AND a.archived_at >= %s
        ORDER BY a.id
    """, (pool_id, cached_at.year, RACE_NAME, cached_at))

    archives = {}
    for archive_id, participant, car, driver, start, finish in cur.fetchall():
        archives.setdefault(archive_id, []).append((participant, car, driver, start, finish))

    agreed = None
    for entries in archives.values():
        starts = {}
        for participant, car, driver, start, finish in entries:
            key = (participant, str(car), driver)
            if (key not in results or key in starts or type(finish) is not int
                    or finish != results[key] or type(start) is not int or start <= 0):
                return {}
            starts[key] = start
        if starts.keys() != results.keys() or set(starts.values()) != set(range(1, len(starts) + 1)):
            return {}
        by_car = {car: start for (_, car, _), start in starts.items()}
        if agreed is not None and by_car != agreed:
            return {}
        agreed = by_car
    return agreed or {}
