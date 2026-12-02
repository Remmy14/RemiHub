ALTER TABLE public.fitness_challenges
    ADD COLUMN weekly_checkin_day smallint CHECK (weekly_checkin_day BETWEEN 0 AND 6),
    ADD COLUMN target_weight_loss_percent numeric(5,2) CHECK (target_weight_loss_percent > 0 AND target_weight_loss_percent <= 100);

ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_challenge_type_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_challenge_type_check
    CHECK (challenge_type IN ('cumulative_distance', 'weekly_workouts', 'percentage_weight_loss'));
ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_type_configuration_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_type_configuration_check CHECK (
    (challenge_type = 'cumulative_distance' AND required_workouts_per_week IS NULL
        AND activity_description IS NULL AND weekly_checkin_day IS NULL AND target_weight_loss_percent IS NULL)
    OR (challenge_type = 'weekly_workouts' AND activity = 'Workout'
        AND target_distance_miles = 1 AND required_workouts_per_week IS NOT NULL
        AND weekly_checkin_day IS NULL AND target_weight_loss_percent IS NULL)
    OR (challenge_type = 'percentage_weight_loss' AND activity = 'Weight check-in'
        AND target_distance_miles = 1 AND required_workouts_per_week IS NULL
        AND activity_description IS NULL AND weekly_checkin_day IS NOT NULL)
);

CREATE TABLE public.fitness_challenge_weighins (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    challenge_id uuid NOT NULL REFERENCES public.fitness_challenges(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE RESTRICT,
    checkin_date date NOT NULL,
    weight_lb numeric(8,2) NOT NULL CHECK (weight_lb > 0 AND weight_lb <= 1000),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (challenge_id, user_id, checkin_date),
    UNIQUE (challenge_id, id)
);
CREATE INDEX fitness_challenge_weighins_owner_idx ON public.fitness_challenge_weighins(challenge_id, user_id, checkin_date);

-- Deleting membership removes every sharing choice. Private history is retained
-- and stays inaccessible until the administrator restores membership.
CREATE TABLE public.fitness_challenge_weight_consent (
    challenge_id uuid NOT NULL,
    user_id uuid NOT NULL,
    share_percentage boolean NOT NULL DEFAULT false,
    share_current_weight boolean NOT NULL DEFAULT false,
    share_absolute_change boolean NOT NULL DEFAULT false,
    PRIMARY KEY (challenge_id, user_id),
    FOREIGN KEY (challenge_id, user_id) REFERENCES public.fitness_challenge_memberships(challenge_id, user_id) ON DELETE CASCADE
);

CREATE TABLE public.fitness_challenge_weighin_photos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    challenge_id uuid NOT NULL,
    weighin_id uuid NOT NULL,
    storage_key uuid NOT NULL UNIQUE,
    content_type text NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png', 'image/webp')),
    byte_size integer NOT NULL CHECK (byte_size > 0),
    share_photo boolean NOT NULL DEFAULT false,
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (challenge_id, weighin_id) REFERENCES public.fitness_challenge_weighins(challenge_id, id) ON DELETE CASCADE
);
CREATE INDEX fitness_challenge_weighin_photos_entry_idx ON public.fitness_challenge_weighin_photos(weighin_id, uploaded_at, id);
