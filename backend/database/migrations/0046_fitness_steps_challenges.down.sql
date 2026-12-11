-- Data-preserving downgrade: existing Steps challenges make the old type CHECK fail.
-- Back up and resolve those records separately before attempting this downgrade.
DROP INDEX fitness_challenge_entries_steps_day_unique;
ALTER TABLE public.fitness_challenge_entries DROP CONSTRAINT fitness_challenge_entries_steps_configuration_check;
ALTER TABLE public.fitness_challenge_entries DROP COLUMN step_count;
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
ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_challenge_type_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_challenge_type_check
    CHECK (challenge_type IN ('cumulative_distance', 'weekly_workouts', 'percentage_weight_loss'));
ALTER TABLE public.fitness_challenges DROP COLUMN competition_mode, DROP COLUMN target_steps;
