CREATE TABLE public.codex_quota_alert_settings (
    id boolean PRIMARY KEY DEFAULT TRUE CHECK (id),
    threshold_percent integer NOT NULL DEFAULT 95 CHECK (threshold_percent BETWEEN 1 AND 100),
    updated_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP
);
