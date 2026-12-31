CREATE TABLE public.codex_pace_preferences (
    user_id uuid PRIMARY KEY REFERENCES public.remihub_users(id) ON DELETE CASCADE,
    tolerance_points integer NOT NULL,
    updated_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT codex_pace_preferences_tolerance_check
        CHECK (tolerance_points BETWEEN 0 AND 100)
);
