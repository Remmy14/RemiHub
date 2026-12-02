"""Store the ordered portal shortcuts for one authenticated account."""

from backend.services.user_access_service import _connection, _finish_connection


def get_shortcuts(user_id: str, conn=None) -> list[str] | None:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT shortcuts FROM public.portal_quick_access WHERE user_id = %s;",
                (user_id,),
            )
            row = cur.fetchone()
        _finish_connection(connection, owns_connection)
        return list(row[0]) if row is not None else None
    except Exception:
        _finish_connection(connection, owns_connection, failed=True)
        raise


def save_shortcuts(user_id: str, shortcuts: list[str], conn=None) -> list[str]:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.portal_quick_access (user_id, shortcuts)
                VALUES (%s, %s)
                ON CONFLICT (user_id) DO UPDATE SET
                    shortcuts = EXCLUDED.shortcuts,
                    updated_at = CURRENT_TIMESTAMP;
                """,
                (user_id, shortcuts),
            )
        _finish_connection(connection, owns_connection)
        return shortcuts
    except Exception:
        _finish_connection(connection, owns_connection, failed=True)
        raise
