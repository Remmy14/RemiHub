"""Persist the two administrator-controlled public landing page links."""

from backend.services.user_access_service import _connection, _release_connection, _rollback_after_error


DEFAULT_SETTINGS = {"show_race_center": True, "show_race_draft": True}


def get_settings(conn=None) -> dict[str, bool]:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT show_race_center, show_race_draft FROM public.landing_page_settings WHERE id = TRUE;"
            )
            row = cur.fetchone()
        connection.commit()
        return dict(zip(DEFAULT_SETTINGS, row)) if row is not None else DEFAULT_SETTINGS.copy()
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)


def save_settings(show_race_center: bool, show_race_draft: bool, conn=None) -> dict[str, bool]:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.landing_page_settings (id, show_race_center, show_race_draft)
                VALUES (TRUE, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    show_race_center = EXCLUDED.show_race_center,
                    show_race_draft = EXCLUDED.show_race_draft,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING show_race_center, show_race_draft;
                """,
                (show_race_center, show_race_draft),
            )
            row = cur.fetchone()
        connection.commit()
        return dict(zip(DEFAULT_SETTINGS, row))
    except Exception:
        _rollback_after_error(connection)
        raise
    finally:
        _release_connection(connection, owns_connection)
