from __future__ import annotations

from typing import Any

class UserNotFoundError(LookupError):
    pass


class UserConflictError(RuntimeError):
    pass


def _connection(conn=None):
    if conn is not None:
        return conn, False
    from backend.database.database import get_db_conn

    return get_db_conn(), True


def _finish_connection(conn, owns_connection: bool, failed: bool = False):
    if failed:
        conn.rollback()
    else:
        conn.commit()


def _release_connection(conn, owns_connection):
    if owns_connection:
        from backend.database.database import put_db_conn

        put_db_conn(conn)


def _user_dict(row) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "firebase_uid": row[1],
        "email": row[2],
        "display_name": row[3],
        "role": row[4],
        "is_active": row[5],
        "modules": list(row[6] or []),
        "last_login_at": row[7],
    }


def list_users(conn=None) -> list[dict[str, Any]]:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT u.id, u.firebase_uid, u.email, u.display_name, u.role,
                       u.is_active,
                       COALESCE(array_agg(m.module_key ORDER BY m.module_key)
                           FILTER (WHERE m.module_key IS NOT NULL), ARRAY[]::text[]),
                       u.last_login_at
                FROM public.remihub_users AS u
                LEFT JOIN public.remihub_user_modules AS m ON m.user_id = u.id
                GROUP BY u.id
                ORDER BY lower(u.email);
                """
            )
            rows = cur.fetchall()
        result = [_user_dict(row) for row in rows]
    except Exception:
        _finish_connection(connection, owns_connection, failed=True)
        raise
    else:
        _finish_connection(connection, owns_connection)
        return result
    finally:
        _release_connection(connection, owns_connection)


def create_member(firebase_uid: str, email: str, display_name: str | None = None, conn=None):
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.remihub_users
                    (firebase_uid, email, display_name, role, is_active)
                VALUES (%s, %s, %s, 'member', TRUE)
                RETURNING id, firebase_uid, email, display_name, role,
                          is_active, ARRAY[]::text[], last_login_at;
                """,
                (firebase_uid, email, display_name),
            )
            row = cur.fetchone()
        result = _user_dict(row)
    except Exception as exc:
        _finish_connection(connection, owns_connection, failed=True)
        if getattr(exc, "pgcode", None) == "23505":
            raise UserConflictError("Firebase identity or email is already enrolled") from exc
        raise
    else:
        _finish_connection(connection, owns_connection)
        return result
    finally:
        _release_connection(connection, owns_connection)


def update_member_access(
    user_id: str,
    *,
    is_active: bool | None = None,
    modules: list[str] | None = None,
    conn=None,
) -> dict[str, Any]:
    connection, owns_connection = _connection(conn)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT role FROM public.remihub_users WHERE id = %s FOR UPDATE;",
                (user_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise UserNotFoundError(user_id)
            if row[0] != "member":
                raise UserConflictError("Administrator accounts cannot be managed here")

            if is_active is not None:
                cur.execute(
                    "UPDATE public.remihub_users SET is_active = %s WHERE id = %s;",
                    (is_active, user_id),
                )
            if modules is not None:
                cur.execute(
                    "DELETE FROM public.remihub_user_modules WHERE user_id = %s;",
                    (user_id,),
                )
                if modules:
                    cur.executemany(
                        """
                        INSERT INTO public.remihub_user_modules (user_id, module_key)
                        VALUES (%s, %s);
                        """,
                        [(user_id, module) for module in sorted(set(modules))],
                    )

            cur.execute(
                """
                SELECT u.id, u.firebase_uid, u.email, u.display_name, u.role,
                       u.is_active,
                       COALESCE(array_agg(m.module_key ORDER BY m.module_key)
                           FILTER (WHERE m.module_key IS NOT NULL), ARRAY[]::text[]),
                       u.last_login_at
                FROM public.remihub_users AS u
                LEFT JOIN public.remihub_user_modules AS m ON m.user_id = u.id
                WHERE u.id = %s
                GROUP BY u.id;
                """,
                (user_id,),
            )
            result = _user_dict(cur.fetchone())
    except Exception:
        _finish_connection(connection, owns_connection, failed=True)
        raise
    else:
        _finish_connection(connection, owns_connection)
        return result
    finally:
        _release_connection(connection, owns_connection)
