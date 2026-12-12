ALTER TABLE public.plex_v2_submissions
    ADD COLUMN processing_phase text NOT NULL DEFAULT 'awaiting_processing'
        CHECK (processing_phase IN ('awaiting_processing', 'processing', 'finalizing', 'error')),
    ADD COLUMN processing_file text,
    ADD COLUMN processing_error text,
    ADD COLUMN processing_updated_at timestamptz;
