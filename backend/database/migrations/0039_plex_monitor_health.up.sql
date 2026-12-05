CREATE TABLE public.plex_monitor_health (
    singleton_id boolean PRIMARY KEY DEFAULT true CHECK (singleton_id),
    last_seen_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_completed_poll_at timestamptz,
    completed_poll_count bigint NOT NULL DEFAULT 0,
    last_library_scan_at timestamptz,
    library_scan_count bigint NOT NULL DEFAULT 0,
    last_failure_at timestamptz,
    last_failure_kind text
);

CREATE INDEX plex_download_files_pending_age_idx
    ON public.plex_download_files (discovered_at)
    WHERE state IN ('queued_for_plex', 'processing');
