"""Pure Humidor count and historical-age rules."""
from datetime import date, datetime


def stock_after(current: int, delta: int) -> int:
    if delta == 0 or current + delta < 0:
        raise ValueError("Insufficient stock or zero adjustment")
    return current + delta


def age_days(acquired_on: date, at: datetime) -> int:
    age = (at.date() - acquired_on).days
    if age < 0:
        raise ValueError("Smoking precedes acquisition")
    return age
