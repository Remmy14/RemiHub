-- Destructive: requires separately approved backup and recovery. Existing
-- weight challenges prevent restoration of the older type CHECK.
DROP TABLE public.fitness_challenge_weighin_photos;
DROP TABLE public.fitness_challenge_weight_consent;
DROP TABLE public.fitness_challenge_weighins;
ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_type_configuration_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_type_configuration_check CHECK (
    (challenge_type = 'cumulative_distance' AND required_workouts_per_week IS NULL AND activity_description IS NULL)
    OR (challenge_type = 'weekly_workouts' AND activity = 'Workout' AND target_distance_miles = 1 AND required_workouts_per_week IS NOT NULL)
);
ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_challenge_type_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_challenge_type_check
    CHECK (challenge_type IN ('cumulative_distance', 'weekly_workouts'));
ALTER TABLE public.fitness_challenges DROP COLUMN weekly_checkin_day, DROP COLUMN target_weight_loss_percent;
