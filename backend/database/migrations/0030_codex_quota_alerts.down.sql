SET LOCAL search_path = public, pg_catalog;
DROP INDEX IF EXISTS notifications_codex_quota_event_uidx;

ALTER TABLE agent.codex_quota_snapshots
    DROP COLUMN pending_exhaustion,
    DROP COLUMN last_success_at,
    DROP COLUMN last_success_payload;
