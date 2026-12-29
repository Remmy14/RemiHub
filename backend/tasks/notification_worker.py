# Python Imports
import time
import logging
import re
from uuid import UUID

# 3rd Party Imports
import httpx
from google.auth.transport.requests import Request
from google.oauth2 import service_account

# Local Imports
from backend.core.firebase_auth import get_service_account_path
from backend.database.database import PoolAcquisitionTimeout, get_db_conn, put_db_conn


# --- Logging Setup ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

logger = logging.getLogger("notification_worker")


FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
FCM_URL_TEMPLATE = "https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
QUOTA_ALERT_TYPE = "codex_quota_alert"
ACTIVE_ADMINS = "active_admins"
EVENT_KEY_PATTERN = re.compile(r"[0-9a-f]{64}\Z")

def load_credentials():
    credentials = service_account.Credentials.from_service_account_file(
        str(get_service_account_path()),
        scopes=[FCM_SCOPE]
    )
    return credentials


def get_access_token(credentials):
    credentials.refresh(Request())
    return credentials.token


def normalize_notification_data(data: dict | None) -> dict[str, str]:
    if not data:
        return {}
    return {
        str(key): str(value)
        for key, value in data.items()
        if value is not None
    }


def send_fcm_notification(
    title: str,
    body: str,
    fcm_token: str,
    data: dict | None = None,
):
    credentials = load_credentials()
    access_token = get_access_token(credentials)

    project_id = credentials.project_id
    url = FCM_URL_TEMPLATE.format(project_id=project_id)

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }

    payload = {
        "message": {
            "token": fcm_token,
            "notification": {
                "title": title,
                "body": body
            },
            "android": {
                "priority": "HIGH"
            }
        }
    }

    normalized_data = normalize_notification_data(data)
    if normalized_data:
        payload["message"]["data"] = normalized_data

    response = httpx.post(url, headers=headers, json=payload)
    return response


def quota_alert_target(module: str, data: dict | None) -> str | None:
    """Classify a valid quota route; invalid quota rows must fail closed."""
    if module != "Agent" or not isinstance(data, dict):
        return None
    if data.get("type") != QUOTA_ALERT_TYPE:
        return None

    user_id = data.get("user_id")
    if user_id == ACTIVE_ADMINS and data.get("audience") == ACTIVE_ADMINS:
        event_key = data.get("event_key")
        if isinstance(event_key, str) and EVENT_KEY_PATTERN.fullmatch(event_key):
            return ACTIVE_ADMINS
        return None

    if "audience" in data or not isinstance(user_id, str):
        return None
    try:
        if str(UUID(user_id)) == user_id:
            return user_id
    except ValueError:
        pass
    return None


def is_quota_or_reserved_notice(data: dict | None) -> bool:
    return isinstance(data, dict) and (
        data.get("type") == QUOTA_ALERT_TYPE
        or data.get("audience") == ACTIVE_ADMINS
        or data.get("user_id") == ACTIVE_ADMINS
    )


def get_unsent_notifications(conn, *, after: tuple | None = None):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT notifications.id,
                   notifications.title,
                   notifications.body,
                   notifications.data,
                   notifications.module,
                   notifications.created_at
            FROM public.notifications
            WHERE notifications.sent = FALSE
              AND jsonb_typeof(notifications.data) = 'object'
              AND (%s::timestamptz IS NULL OR
                   (notifications.created_at, notifications.id) > (%s::timestamptz, %s))
              AND (
                  (
                      notifications.data->>'type' IS DISTINCT FROM 'codex_quota_alert'
                      AND notifications.data->>'audience' IS DISTINCT FROM 'active_admins'
                      AND notifications.data->>'user_id' IS DISTINCT FROM 'active_admins'
                      AND (
                          NOT (notifications.data ? 'user_id')
                          OR EXISTS (
                              SELECT 1 FROM public.device_push_tokens
                              WHERE device_push_tokens.is_active = TRUE
                                AND device_push_tokens.user_id::text = notifications.data->>'user_id'
                          )
                      )
                  )
                  OR (
                      notifications.data->>'type' = 'codex_quota_alert'
                      AND notifications.module = 'Agent'
                      AND (
                          (
                              notifications.data->>'audience' = 'active_admins'
                              AND notifications.data->>'user_id' = 'active_admins'
                              AND notifications.data->>'event_key' ~ '^[0-9a-f]{64}$'
                          )
                          OR (
                              NOT (notifications.data ? 'audience')
                              AND notifications.data->>'user_id' IS NOT NULL
                              AND notifications.data->>'user_id' <> 'active_admins'
                          )
                      )
                      AND EXISTS (
                          SELECT 1
                          FROM public.device_push_tokens AS token
                          JOIN public.remihub_users AS users ON users.id = token.user_id
                          WHERE token.is_active = TRUE
                            AND users.is_active = TRUE
                            AND users.role = 'admin'
                            AND (
                                notifications.data->>'user_id' = 'active_admins'
                                OR users.id::text = notifications.data->>'user_id'
                            )
                      )
                  )
              )
            ORDER BY notifications.created_at ASC, notifications.id ASC
            LIMIT 10;
        """, (after[0] if after else None,
              after[0] if after else None,
              after[1] if after else None))
        return cur.fetchall()


def get_active_device_tokens(conn, *, user_id: str | None = None,
                             admin_only: bool = False):
    with conn.cursor() as cur:
        if admin_only:
            cur.execute("""
                SELECT token.id, token.device_id, token.fcm_token,
                       token.device_name, token.platform
                FROM public.device_push_tokens AS token
                JOIN public.remihub_users AS users ON users.id = token.user_id
                WHERE token.is_active = TRUE
                  AND users.is_active = TRUE
                  AND users.role = 'admin'
                  AND (%s IS NULL OR users.id::text = %s)
                ORDER BY token.updated_at DESC NULLS LAST, token.created_at DESC;
            """, (user_id, user_id))
        elif user_id:
            cur.execute("""
                SELECT id, device_id, fcm_token, device_name, platform
                FROM public.device_push_tokens
                WHERE is_active = TRUE
                  AND user_id = %s
                ORDER BY updated_at DESC NULLS LAST, created_at DESC;
            """, (user_id,))
        else:
            cur.execute("""
                SELECT id, device_id, fcm_token, device_name, platform
                FROM public.device_push_tokens
                WHERE is_active = TRUE
                ORDER BY updated_at DESC NULLS LAST, created_at DESC;
            """)
        return cur.fetchall()


def mark_notification_sent(conn, notif_id: int):
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE public.notifications
            SET sent = TRUE, sent_at = CURRENT_TIMESTAMP
            WHERE id = %s;
        """, (notif_id,))


def deactivate_device_token(conn, token_id: int):
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE public.device_push_tokens
            SET is_active = FALSE,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s;
        """, (token_id,))


def is_unregistered_token_response(resp) -> bool:
    if resp.status_code in (404, 410):
        return True

    try:
        payload = resp.json()
    except Exception:
        return False

    error = payload.get("error", {})
    status = error.get("status", "")
    message = error.get("message", "")

    if status == "NOT_FOUND":
        return True

    if "UNREGISTERED" in message.upper():
        return True

    return False


def process_notification(
    conn,
    notif_id: int,
    title: str,
    body: str,
    data: dict | None = None,
    module: str | None = None,
):
    if data is not None and not isinstance(data, dict):
        logger.warning("Skipping notification %s with invalid data", notif_id)
        return
    if is_quota_or_reserved_notice(data):
        target_user_id = quota_alert_target(module, data)
        if target_user_id is None:
            logger.warning("Skipping malformed quota notification %s", notif_id)
            return
        device_rows = get_active_device_tokens(
            conn,
            user_id=None if target_user_id == ACTIVE_ADMINS else target_user_id,
            admin_only=True,
        )
        push_data = {"type": QUOTA_ALERT_TYPE}
    else:
        target_user_id = data.get("user_id") if isinstance(data, dict) else None
        device_rows = get_active_device_tokens(conn, user_id=target_user_id)
        push_data = data

    if not device_rows:
        logger.info(f"No active device tokens found for notification {notif_id}")
        return

    success_count = 0

    for token_row in device_rows:
        token_id, device_id, fcm_token, device_name, platform = token_row

        try:
            resp = send_fcm_notification(title, body, fcm_token, data=push_data)
        except Exception as e:
            logger.error(
                f"Error sending notification to device_id={device_id} "
                f"({device_name}, {platform}): {e}"
            )
            continue

        if resp.status_code == 200:
            success_count += 1
            logger.debug(
                f"Notification sent to device_id={device_id} "
                f"({device_name}, {platform})"
            )
            continue

        logger.warning(
            f"Failed to send notification to device_id={device_id} "
            f"({device_name}, {platform}): {resp.status_code} - {resp.text}"
        )

        if is_unregistered_token_response(resp):
            deactivate_device_token(conn, token_id)
            logger.info(
                f"Deactivated stale token for device_id={device_id} "
                f"({device_name}, {platform})"
            )

    if success_count > 0:
        mark_notification_sent(conn, notif_id)
        logger.info(f"Notification marked sent: {title}")
    else:
        logger.warning(f"Notification not marked sent (all sends failed): {title}")


def run_notification_worker():
    logger.info("Notification worker started")
    after = None

    while True:
        try:
            conn = get_db_conn()
        except PoolAcquisitionTimeout:
            time.sleep(10)
            continue
        try:
            rows = get_unsent_notifications(conn, after=after) if after else get_unsent_notifications(conn)
            if not rows and after:
                after = None
                rows = get_unsent_notifications(conn)

            if rows:
                logger.debug(f"Processing {len(rows)} pending notifications")

            for row in rows:
                notif_id, title, body, data, module, created_at = row
                process_notification(conn, notif_id, title, body, data=data, module=module)

            if rows:
                after = (rows[-1][5], rows[-1][0])

            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.error(f"Notification worker error: {e}")
        finally:
            put_db_conn(conn)

        time.sleep(10)


if __name__ == "__main__":
    run_notification_worker()
