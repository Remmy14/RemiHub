CREATE TABLE public.remihub_user_modules (
    user_id uuid NOT NULL
        REFERENCES public.remihub_users(id) ON DELETE CASCADE,
    module_key text NOT NULL,
    granted_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT remihub_user_modules_module_key_check
        CHECK (module_key ~ '^[a-z0-9][a-z0-9_-]{0,63}$'),
    PRIMARY KEY (user_id, module_key)
);

CREATE INDEX idx_remihub_user_modules_module_key
    ON public.remihub_user_modules(module_key);
