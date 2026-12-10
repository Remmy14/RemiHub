-- The trip owner remains adventures_trips.user_id; only additional readers live here.
CREATE TABLE public.adventures_trip_attendees (
    trip_id uuid NOT NULL REFERENCES public.adventures_trips(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
    added_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trip_id, user_id)
);
CREATE INDEX adventures_trip_attendees_user_trip_idx
    ON public.adventures_trip_attendees(user_id, trip_id);
