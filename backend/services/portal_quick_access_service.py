"""Store the ordered portal shortcuts for one authenticated account."""

from backend.services.user_access_service import _connection, _release_connection, _rollback_after_error


def get_shortcuts(user_id: str, conn=None) -> list[str] | None:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT shortcuts FROM public.portal_quick_access WHERE user_id = %s;",
                (user_id,),
            )
            row = cur.fetchone()
        result = list(row[0]) if row is not None else None
        connection.commit()
        return result
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)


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
        connection.commit()
        return shortcuts
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)
