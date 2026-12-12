ALTER TABLE public.plex_v2_submissions
    DROP COLUMN processing_updated_at,
    DROP COLUMN processing_error,
    DROP COLUMN processing_file,
    DROP COLUMN processing_phase;
