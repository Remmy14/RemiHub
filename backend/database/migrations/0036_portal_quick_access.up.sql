CREATE TABLE public.portal_quick_access (
    user_id uuid PRIMARY KEY REFERENCES public.remihub_users(id) ON DELETE CASCADE,
    shortcuts text[] NOT NULL DEFAULT ARRAY[]::text[],
    updated_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT portal_quick_access_limit CHECK (cardinality(shortcuts) <= 6)
);
