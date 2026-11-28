"""Decide which Codex quota changes merit an administrator notification."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backend.notifications.notifications import Notification


def _time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _local_time(value: datetime) -> str:
    return value.astimezone(ZoneInfo("America/New_York")).strftime("%b %-d, %-I:%M %p %Z")


def _credit_name(credit: dict) -> str:
    title = credit.get("title")
    return title.strip() if isinstance(title, str) and title.strip() else "Codex reset"


def _windows(payload: dict) -> dict[tuple[str, int], dict]:
    result = {}
    for index, bucket in enumerate(payload.get("buckets", [])):
        if not isinstance(bucket, dict) or not isinstance(bucket.get("windows"), list):
            continue
        bucket_id = bucket.get("limit_id")
        if not isinstance(bucket_id, str) or not bucket_id:
            bucket_id = f"legacy-{index}"
        for window in bucket["windows"]:
            if isinstance(window, dict) and window.get("duration_minutes") in (300, 10080):
                result[(bucket_id, window["duration_minutes"])] = window
    return result


def quota_alerts(current: dict, previous: dict | None, *,
                 previous_collected_at: datetime | None, now: datetime,
                 pending_exhaustion: dict | None = None) -> tuple[list[tuple[str, Notification]], dict]:
    """Return notices and durable exhaustion state without inferring missing data."""
    account_id = current.get("account_id")
    if not isinstance(account_id, str) or not account_id:
        return [], {}
    if previous is not None and previous.get("account_id") != account_id:
        previous = None
    pending = (dict(pending_exhaustion.get("windows", {}))
               if isinstance(pending_exhaustion, dict)
               and pending_exhaustion.get("account_id") == account_id
               and isinstance(pending_exhaustion.get("windows"), dict) else {})
    notices = []
    credits = current.get("reset_credits")
    old_credits = previous.get("reset_credits") if previous else None
    has_prior_credit_observation = previous is not None and "reset_credits" in previous
    old_ids = {credit.get("id") for credit in old_credits if isinstance(credit, dict)} if isinstance(old_credits, list) else set()
    if isinstance(credits, list):
        for credit in credits:
            if not isinstance(credit, dict) or credit.get("status") != "available":
                continue
            credit_id = credit.get("id")
            if not isinstance(credit_id, str) or not credit_id:
                continue
            expires = _time(credit.get("expires_at"))
            label = _credit_name(credit)
            expiry_text = f" Expires {_local_time(expires)}." if expires else ""
            if (has_prior_credit_observation and credit_id not in old_ids
                    and (expires is None or expires > now)):
                notices.append((f"grant:{credit_id}", Notification(
                    title="Codex reset received", body=f"{label}.{expiry_text}",
                    module="Agent", data={"type": "codex_quota_alert"})))
            if expires and now < expires <= now + timedelta(hours=72):
                notices.append((f"expiring:{credit_id}", Notification(
                    title="Codex reset expiring soon",
                    body=f"{label} expires {_local_time(expires)}.",
                    module="Agent", data={"type": "codex_quota_alert"})))

    current_windows = _windows(current)
    old_windows = _windows(previous) if previous else {}
    for (bucket_id, duration), old_window in old_windows.items():
        reset = _time(old_window.get("reset_at"))
        if old_window.get("used_percent") == 100 and reset:
            key = json.dumps([bucket_id, duration], separators=(",", ":"))
            pending.setdefault(key, reset.isoformat())
    # A restored window does not unblock work if another known window is empty
    # or its utilization is unavailable.
    usable = (bool(current_windows) and old_windows.keys() <= current_windows.keys()
              and current.get("ordinary_usage_allowed") is True and all(
                  type(window.get("used_percent")) is int and 0 <= window["used_percent"] < 100
                  for window in current_windows.values()))
    for (bucket_id, duration), window in current_windows.items():
        key = json.dumps([bucket_id, duration], separators=(",", ":"))
        old_reset = _time(pending.get(key))
        new_reset = _time(window.get("reset_at"))
        used = window.get("used_percent")
        if old_reset and type(used) is int and 0 <= used < 100 and now < old_reset:
            # Capacity returned before the recorded reset, so that pending
            # reset cannot later be described as the cause of recovery.
            pending.pop(key, None)
            old_reset = None
        if usable and old_reset and new_reset and old_reset <= now < new_reset:
            name = "5-hour" if duration == 300 else "weekly"
            notices.append((f"recovered:{bucket_id}:{duration}:{old_reset.isoformat()}", Notification(
                title="Codex usage reset",
                body=f"The {name} usage window has reset. Agents can resume on their next scheduled retry.",
                module="Agent", data={"type": "codex_quota_alert"})))
            pending.pop(key, None)
        if used == 100 and new_reset:
            prior_window = old_windows.get((bucket_id, duration))
            prior_used = prior_window.get("used_percent") if prior_window else None
            if key not in pending or (type(prior_used) is int and prior_used < 100
                                      and old_reset and new_reset > old_reset):
                # Only an observed period of capacity establishes a new
                # exhaustion cycle. Repeated 100% polls keep the first reset.
                pending[key] = new_reset.isoformat()
    return notices, {"account_id": account_id, "windows": pending}
