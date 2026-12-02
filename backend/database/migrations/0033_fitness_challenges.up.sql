CREATE TABLE public.fitness_challenges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 160),
    description text CHECK (length(description) <= 4000),
    challenge_type text NOT NULL CHECK (challenge_type IN ('cumulative_distance')),
    activity text NOT NULL CHECK (length(btrim(activity)) BETWEEN 1 AND 100),
    start_date date NOT NULL,
    deadline date NOT NULL,
    target_distance_miles numeric(9,2) NOT NULL CHECK (target_distance_miles > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (deadline >= start_date)
);
CREATE INDEX fitness_challenges_dates_idx ON public.fitness_challenges(start_date, deadline);

CREATE TABLE public.fitness_challenge_memberships (
    challenge_id uuid NOT NULL REFERENCES public.fitness_challenges(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE RESTRICT,
    joined_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (challenge_id, user_id)
);
CREATE INDEX fitness_challenge_memberships_user_idx ON public.fitness_challenge_memberships(user_id, challenge_id);

CREATE TABLE public.fitness_challenge_entries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    challenge_id uuid NOT NULL REFERENCES public.fitness_challenges(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE RESTRICT,
    activity_date date NOT NULL,
    distance_miles numeric(9,2) NOT NULL CHECK (distance_miles > 0),
    duration_seconds integer CHECK (duration_seconds > 0 AND duration_seconds <= 864000),
    notes text CHECK (length(notes) <= 4000),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (challenge_id, id)
);
CREATE INDEX fitness_challenge_entries_feed_idx ON public.fitness_challenge_entries(challenge_id, activity_date DESC, created_at DESC, id DESC);
CREATE INDEX fitness_challenge_entries_total_idx ON public.fitness_challenge_entries(challenge_id, user_id);

CREATE TABLE public.fitness_challenge_photos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    challenge_id uuid NOT NULL,
    entry_id uuid NOT NULL REFERENCES public.fitness_challenge_entries(id) ON DELETE CASCADE,
    storage_key uuid NOT NULL UNIQUE,
    original_filename text NOT NULL,
    content_type text NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png', 'image/webp')),
    byte_size integer NOT NULL CHECK (byte_size > 0),
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (challenge_id, entry_id) REFERENCES public.fitness_challenge_entries(challenge_id, id) ON DELETE CASCADE
);
CREATE INDEX fitness_challenge_photos_entry_idx ON public.fitness_challenge_photos(entry_id, uploaded_at, id);
CREATE TABLE public.fitness_challenge_photo_cleanup (
    storage_key uuid PRIMARY KEY,
    queued_at timestamptz NOT NULL DEFAULT now()
);
