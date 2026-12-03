CREATE TABLE IF NOT EXISTS public.landing_page_settings (
    id boolean PRIMARY KEY DEFAULT TRUE CHECK (id),
    show_race_center boolean NOT NULL DEFAULT TRUE,
    show_race_draft boolean NOT NULL DEFAULT TRUE,
    updated_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP
);
