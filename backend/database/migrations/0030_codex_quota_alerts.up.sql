-- Reuse the existing notification queue while making each quota alert one-time.
ALTER TABLE agent.codex_quota_snapshots
    ADD COLUMN last_success_payload jsonb,
    ADD COLUMN last_success_at timestamptz,
    ADD COLUMN pending_exhaustion jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE UNIQUE INDEX notifications_codex_quota_event_uidx
    ON public.notifications ((data->>'event_key'))
    WHERE data->>'type' = 'codex_quota_alert' AND data ? 'event_key';
