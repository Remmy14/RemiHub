-- These replacements fail transactionally while weekly challenges or zero-mile
-- entries exist. Keep the additive schema on application rollback.
ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_challenge_type_check;
ALTER TABLE public.fitness_challenges ADD CONSTRAINT fitness_challenges_challenge_type_check
    CHECK (challenge_type IN ('cumulative_distance'));

ALTER TABLE public.fitness_challenge_entries DROP CONSTRAINT fitness_challenge_entries_distance_miles_check;
ALTER TABLE public.fitness_challenge_entries ADD CONSTRAINT fitness_challenge_entries_distance_miles_check
    CHECK (distance_miles > 0);

ALTER TABLE public.fitness_challenges DROP CONSTRAINT fitness_challenges_type_configuration_check;
ALTER TABLE public.fitness_challenges
    DROP COLUMN activity_description,
    DROP COLUMN required_workouts_per_week;
ALTER TABLE public.fitness_challenge_entries DROP COLUMN workout_details;
