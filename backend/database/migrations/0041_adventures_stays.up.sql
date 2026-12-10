-- Trip dates and legacy campground columns remain for deployed Android clients.
CREATE TABLE public.adventures_stays (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 trip_id uuid NOT NULL, user_id uuid NOT NULL, campground_id uuid NOT NULL,
 arrival_date date, departure_date date,
 campsite_number text, confirmation_number text, reservation_status text,
 check_in_time time, check_out_time time,
 electricity text NOT NULL DEFAULT 'unknown' CHECK (electricity IN ('50A','30A','20A','none','unknown')),
 water_hookup boolean, sewer_hookup boolean,
 site_length_feet numeric(7,2) CHECK (site_length_feet > 0),
 access_notes text, booking_website text, reservation_notes text,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (trip_id,id),
 FOREIGN KEY (user_id,trip_id) REFERENCES public.adventures_trips(user_id,id) ON DELETE CASCADE,
 FOREIGN KEY (user_id,campground_id) REFERENCES public.adventures_campgrounds(user_id,id) ON DELETE RESTRICT,
 CONSTRAINT adventures_stay_dates CHECK ((arrival_date IS NULL AND departure_date IS NULL) OR
  (arrival_date IS NOT NULL AND departure_date IS NOT NULL AND departure_date >= arrival_date))
);
CREATE INDEX adventures_stays_order_idx ON public.adventures_stays(trip_id,arrival_date,departure_date,id);
CREATE INDEX adventures_stays_history_idx ON public.adventures_stays(user_id,campground_id,departure_date DESC,id);

CREATE TABLE public.adventures_stay_ratings (
 stay_id uuid PRIMARY KEY REFERENCES public.adventures_stays(id) ON DELETE CASCADE,
 overall smallint CHECK (overall BETWEEN 1 AND 5),
 campsite_quality smallint CHECK (campsite_quality BETWEEN 1 AND 5),
 facilities smallint CHECK (facilities BETWEEN 1 AND 5),
 activities smallint CHECK (activities BETWEEN 1 AND 5),
 family_friendliness smallint CHECK (family_friendliness BETWEEN 1 AND 5),
 would_return text CHECK (would_return IN ('yes','no','undecided')), review text,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.adventures_stays
 (trip_id,user_id,campground_id,arrival_date,departure_date,campsite_number,
  confirmation_number,reservation_status,check_in_time,check_out_time,electricity,
  water_hookup,sewer_hookup,site_length_feet,access_notes,booking_website,
  reservation_notes,created_at,updated_at)
SELECT id,user_id,campground_id,arrival_date,departure_date,campsite_number,
 confirmation_number,reservation_status,check_in_time,check_out_time,electricity,
 water_hookup,sewer_hookup,site_length_feet,access_notes,booking_website,
 reservation_notes,created_at,updated_at
FROM public.adventures_trips WHERE campground_id IS NOT NULL;

INSERT INTO public.adventures_stay_ratings
 (stay_id,overall,campsite_quality,facilities,activities,family_friendliness,
  would_return,review,created_at,updated_at)
SELECT s.id,r.overall,r.campsite_quality,r.facilities,r.activities,
 r.family_friendliness,r.would_return,r.review,r.created_at,r.updated_at
FROM public.adventures_stays s JOIN public.adventures_ratings r ON r.trip_id=s.trip_id;
