"""Per-user Codex pace tolerance; independent of Quick Access ordering."""

from backend.services.user_access_service import _connection, _release_connection, _rollback_after_error

DEFAULT_TOLERANCE_POINTS = 2


def get_tolerance(user_id: str, conn=None) -> int | None:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT tolerance_points FROM public.codex_pace_preferences WHERE user_id = %s;",
                (user_id,),
            )
            row = cur.fetchone()
        connection.commit()
        return row[0] if row else None
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)


def save_tolerance(user_id: str, points: int, *, import_if_unset: bool = False, conn=None) -> int:
    if type(points) is not int or not 0 <= points <= 100:
        raise ValueError("tolerance_points must be a whole number from 0 to 100")
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            if import_if_unset:
                cur.execute(
                    """INSERT INTO public.codex_pace_preferences (user_id, tolerance_points)
                       VALUES (%s, %s) ON CONFLICT (user_id) DO NOTHING;""",
                    (user_id, points),
                )
            else:
                cur.execute(
                    """INSERT INTO public.codex_pace_preferences (user_id, tolerance_points)
                       VALUES (%s, %s) ON CONFLICT (user_id) DO UPDATE SET
                       tolerance_points = EXCLUDED.tolerance_points,
                       updated_at = CURRENT_TIMESTAMP;""",
                    (user_id, points),
                )
            cur.execute(
                "SELECT tolerance_points FROM public.codex_pace_preferences WHERE user_id = %s;",
                (user_id,),
            )
            saved = cur.fetchone()[0]
        connection.commit()
        return saved
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)
