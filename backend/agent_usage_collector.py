"""Optional worker-side Codex quota collector. Run with the worker's Codex home.

This entrypoint never runs in the web API process. No model turn is started.
"""
from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing as mp
import os
import queue
import signal
import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.core.agent_usage import normalize_quota
from backend.core.agent_quota_alerts import quota_alerts
from backend.notifications.notifications import insert_notification

logger = logging.getLogger("remihub.codex_quota")
SOURCE = "codex_app_server_account_rateLimits_read"


class RateLimits(BaseModel):
    model_config = ConfigDict(extra="allow")
    rateLimits: dict | None = None
    rateLimitsByLimitId: dict | None = None


def _verified_account_id(account_read: dict) -> str | None:
    """Use only explicit IDs from the authenticated ChatGPT account read."""
    account = account_read.get("account")
    if not isinstance(account, dict) or account.get("type") != "chatgpt":
        raise ValueError("ChatGPT subscription authentication unavailable")
    candidates = (account_read.get("accountId"), account.get("accountId"), account.get("id"))
    ids = {value.strip() for value in candidates if isinstance(value, str) and value.strip()}
    if len(ids) > 1:
        raise ValueError("Authenticated Codex account IDs disagree")
    return next(iter(ids), None)


def _probe(codex_bin: str, output) -> None:
    try:
        # Codex inherits this private process group. The parent can stop the
        # whole probe tree on timeout, including the app-server subprocess.
        os.setsid()

        def _terminate(_signum, _frame):
            raise SystemExit("Codex quota probe timed out")

        signal.signal(signal.SIGTERM, _terminate)
        from openai_codex import CodexConfig
        from openai_codex.client import CodexClient
        client = CodexClient(CodexConfig(codex_bin=codex_bin, cwd="/tmp"))
        try:
            client.start()
            client.initialize()
            account = client.account_read({"refreshToken": False}).model_dump(mode="json")
            account_id = _verified_account_id(account)
            response = client.request("account/rateLimits/read",
                                      {"excludeResetCreditDetails": False},
                                      response_model=RateLimits)
            output.put(("available", normalize_quota(response.model_dump(mode="json"),
                                                      verified_account_id=account_id)))
        finally:
            client.close()
    except Exception as exc:
        output.put(("collection_failed", type(exc).__name__))


def _stop_probe_tree(process) -> None:
    """Stop the dedicated probe process group and reap the Python probe."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        # The child may have timed out before it established its new group.
        if process.is_alive():
            process.terminate()
    process.join(2)
    try:
        # A surviving app-server can outlive the probe after graceful close.
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if process.is_alive():
        process.kill()
    process.join(2)


def collect_once(codex_bin: str, *, timeout_seconds: int = 15) -> tuple[str, object]:
    if timeout_seconds < 1 or timeout_seconds > 60:
        raise ValueError("Collector timeout must be between 1 and 60 seconds")
    path = Path(codex_bin)
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        return "collection_failed", "CodexBinaryUnavailable"
    ctx = mp.get_context("spawn")
    output = ctx.Queue(maxsize=1)
    process = ctx.Process(target=_probe, args=(str(path), output), daemon=True)
    process.start()
    try:
        return _receive_probe(process, output, timeout_seconds)
    finally:
        output.close()


def _receive_probe(process, output, timeout_seconds: float) -> tuple[str, object]:
    """Drain the pipe before joining; a large valid result can block child exit."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _stop_probe_tree(process)
            return "collection_failed", "Timeout"
        try:
            result = output.get(timeout=min(remaining, 0.1))
            process.join(max(0, deadline - time.monotonic()))
            if process.is_alive():
                _stop_probe_tree(process)
                return "collection_failed", "Timeout"
            return result
        except queue.Empty:
            if not process.is_alive():
                return "collection_failed", "CodexProcessExited"


def persist_snapshot(status: str, value: object, *, now: datetime | None = None) -> None:
    from backend.services.agent_worker_service import get_db_conn, put_db_conn
    now = now or datetime.now(timezone.utc)
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            # Serialize quota comparison and insertion even if two collector
            # instances briefly overlap during a service replacement.
            cur.execute("SELECT pg_advisory_xact_lock(9246721001)")
            cur.execute("""
                SELECT status, payload, collected_at,
                       last_success_payload, last_success_at, pending_exhaustion
                FROM agent.codex_quota_snapshots WHERE slot = 'worker'
            """)
            previous_row = cur.fetchone()
            previous = previous_row[3] if previous_row and isinstance(previous_row[3], dict) else None
            previous_collected_at = previous_row[4] if previous else None
            if previous is None and previous_row and previous_row[0] == "available" and isinstance(previous_row[1], dict):
                previous, previous_collected_at = previous_row[1], previous_row[2]
            pending = previous_row[5] if previous_row and isinstance(previous_row[5], dict) else {}
            if status == "available" and isinstance(value, dict):
                notices, pending = quota_alerts(
                    value, previous, previous_collected_at=previous_collected_at,
                    now=now, pending_exhaustion=pending)
            else:
                notices = []
            if notices:
                cur.execute("""
                    SELECT id FROM public.remihub_users
                    WHERE role = 'admin' AND is_active = TRUE
                """)
                admin_ids = [str(row[0]) for row in cur.fetchall()]
                for event, notice in notices:
                    for user_id in admin_ids:
                        event_key = hashlib.sha256(json.dumps(
                            [value["account_id"], event, user_id], separators=(",", ":")
                        ).encode("utf-8")).hexdigest()
                        cur.execute("""
                            SELECT 1 FROM public.notifications
                            WHERE data->>'type' = 'codex_quota_alert'
                              AND data->>'event_key' = %s
                        """, (event_key,))
                        if cur.fetchone():
                            continue
                        insert_notification(notice.model_copy(update={"data": {
                            **notice.data, "event_key": event_key, "user_id": user_id,
                        }}), conn=conn)
            cur.execute("""
                INSERT INTO agent.codex_quota_snapshots
                    (slot, source, status, payload, collected_at, error_code,
                     last_success_payload, last_success_at, pending_exhaustion)
                VALUES ('worker', %s, %s, %s::jsonb,
                        CASE WHEN %s = 'available' THEN CURRENT_TIMESTAMP ELSE NULL END, %s,
                        %s::jsonb, CASE WHEN %s = 'available' THEN CURRENT_TIMESTAMP ELSE NULL END,
                        %s::jsonb)
                ON CONFLICT (slot) DO UPDATE SET
                    source = EXCLUDED.source,
                    status = EXCLUDED.status,
                    payload = EXCLUDED.payload,
                    collected_at = CASE WHEN EXCLUDED.status = 'available' THEN CURRENT_TIMESTAMP
                                        ELSE NULL END,
                    last_success_payload = CASE WHEN EXCLUDED.status = 'available'
                                                THEN EXCLUDED.last_success_payload
                                                ELSE COALESCE(agent.codex_quota_snapshots.last_success_payload,
                                                    CASE WHEN agent.codex_quota_snapshots.status = 'available'
                                                         THEN agent.codex_quota_snapshots.payload END) END,
                    last_success_at = CASE WHEN EXCLUDED.status = 'available'
                                           THEN CURRENT_TIMESTAMP
                                           ELSE COALESCE(agent.codex_quota_snapshots.last_success_at,
                                               CASE WHEN agent.codex_quota_snapshots.status = 'available'
                                                    THEN agent.codex_quota_snapshots.collected_at END) END,
                    pending_exhaustion = CASE WHEN EXCLUDED.status = 'available'
                                              THEN EXCLUDED.pending_exhaustion
                                              ELSE agent.codex_quota_snapshots.pending_exhaustion END,
                    last_attempt_at = CURRENT_TIMESTAMP,
                    error_code = EXCLUDED.error_code
            """, (SOURCE, status, json.dumps(value) if status == "available" else None,
                  status, value if status == "collection_failed" else None,
                  json.dumps(value) if status == "available" else None, status,
                  json.dumps(pending)))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    codex_bin = os.environ.get("REMIHUB_CODEX_BIN", "")
    if not codex_bin:
        raise SystemExit("REMIHUB_CODEX_BIN is required")
    interval = 300
    while True:
        status, value = collect_once(codex_bin)
        try:
            persist_snapshot(status, value)
        except Exception as exc:
            logger.warning("Quota snapshot persistence failed: %s", type(exc).__name__)
        time.sleep(interval)


if __name__ == "__main__":
    main()
