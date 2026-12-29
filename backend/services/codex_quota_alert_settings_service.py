"""Persist the shared administrator Codex usage reset alert threshold."""

from backend.services.user_access_service import _connection, _release_connection, _rollback_after_error


DEFAULT_THRESHOLD_PERCENT = 95


def get_settings(conn=None) -> dict[str, int]:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT threshold_percent FROM public.codex_quota_alert_settings WHERE id = TRUE;"
            )
            row = cur.fetchone()
        connection.commit()
        return {"threshold_percent": row[0] if row is not None else DEFAULT_THRESHOLD_PERCENT}
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)


def save_settings(threshold_percent: int, conn=None) -> dict[str, int]:
    if type(threshold_percent) is not int or not 1 <= threshold_percent <= 100:
        raise ValueError("threshold_percent must be a whole percentage from 1 to 100")
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.codex_quota_alert_settings (id, threshold_percent)
                VALUES (TRUE, %s)
                ON CONFLICT (id) DO UPDATE SET
                    threshold_percent = EXCLUDED.threshold_percent,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING threshold_percent;
                """,
                (threshold_percent,),
            )
            row = cur.fetchone()
        connection.commit()
        return {"threshold_percent": row[0]}
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)
