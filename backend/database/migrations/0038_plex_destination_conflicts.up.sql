ALTER TABLE public.plex_download_files
    ADD COLUMN conflict_snapshot jsonb;
