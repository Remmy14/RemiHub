ALTER TABLE public.fitness_challenges
    ADD COLUMN activity_description text CHECK (length(activity_description) <= 4000),
    ADD COLUMN required_workouts_per_week integer CHECK (required_workouts_per_week BETWEEN 1 AND 1000);

ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_challenge_type_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_challenge_type_check
    CHECK (challenge_type IN ('cumulative_distance', 'weekly_workouts'));

-- Required legacy columns remain intact. Weekly rows use internal sentinels;
-- API responses expose null for type-inapplicable distance configuration.
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_type_configuration_check CHECK (
    (challenge_type = 'cumulative_distance' AND required_workouts_per_week IS NULL
        AND activity_description IS NULL)
    OR (challenge_type = 'weekly_workouts' AND activity = 'Workout'
        AND target_distance_miles = 1 AND required_workouts_per_week IS NOT NULL)
);

ALTER TABLE public.fitness_challenge_entries
    ADD COLUMN workout_details text CHECK (length(workout_details) <= 4000);
ALTER TABLE public.fitness_challenge_entries DROP CONSTRAINT fitness_challenge_entries_distance_miles_check;
ALTER TABLE public.fitness_challenge_entries ADD CONSTRAINT fitness_challenge_entries_distance_miles_check
    CHECK (distance_miles >= 0);
