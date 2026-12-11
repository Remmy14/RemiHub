ALTER TABLE public.fitness_challenges
    ADD COLUMN competition_mode text CHECK (competition_mode IN ('most_steps', 'first_to_goal')),
    ADD COLUMN target_steps bigint CHECK (target_steps BETWEEN 1 AND 2147483647);

ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_challenge_type_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_challenge_type_check
    CHECK (challenge_type IN ('cumulative_distance', 'weekly_workouts', 'percentage_weight_loss', 'cumulative_steps'));
ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_type_configuration_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_type_configuration_check CHECK (
    (challenge_type = 'cumulative_distance' AND required_workouts_per_week IS NULL
        AND activity_description IS NULL AND weekly_checkin_day IS NULL AND target_weight_loss_percent IS NULL
        AND competition_mode IS NULL AND target_steps IS NULL)
    OR (challenge_type = 'weekly_workouts' AND activity = 'Workout'
        AND target_distance_miles = 1 AND required_workouts_per_week IS NOT NULL
        AND weekly_checkin_day IS NULL AND target_weight_loss_percent IS NULL
        AND competition_mode IS NULL AND target_steps IS NULL)
    OR (challenge_type = 'percentage_weight_loss' AND activity = 'Weight check-in'
        AND target_distance_miles = 1 AND required_workouts_per_week IS NULL
        AND activity_description IS NULL AND weekly_checkin_day IS NOT NULL
        AND competition_mode IS NULL AND target_steps IS NULL)
    OR (challenge_type = 'cumulative_steps' AND activity = 'Steps'
        AND target_distance_miles = 1 AND required_workouts_per_week IS NULL
        AND activity_description IS NULL AND weekly_checkin_day IS NULL AND target_weight_loss_percent IS NULL
        AND competition_mode IS NOT NULL AND (competition_mode = 'most_steps' OR target_steps IS NOT NULL))
);

ALTER TABLE public.fitness_challenge_entries
    ADD COLUMN step_count bigint CHECK (step_count BETWEEN 0 AND 2147483647);
ALTER TABLE public.fitness_challenge_entries ADD CONSTRAINT fitness_challenge_entries_steps_configuration_check
    CHECK (step_count IS NULL OR (distance_miles = 0 AND workout_details IS NULL));
CREATE UNIQUE INDEX fitness_challenge_entries_steps_day_unique
    ON public.fitness_challenge_entries(challenge_id, user_id, activity_date)
    WHERE step_count IS NOT NULL;
