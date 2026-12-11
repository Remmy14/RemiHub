-- Additive replacement. The operator removes disposable V1 tables separately.
CREATE TABLE public.drink_tracker_catalog_drinks (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
 brand text CHECK (length(brand) <= 200),
 drink_type text CHECK (length(drink_type) <= 100),
 abv numeric(5,2) CHECK (abv BETWEEN 0 AND 100),
 ingredients text[] NOT NULL DEFAULT '{}', mixers text[] NOT NULL DEFAULT '{}',
 notes text CHECK (length(notes) <= 10000),
 archived_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_catalog_search_idx ON public.drink_tracker_catalog_drinks (lower(name),id);

CREATE TABLE public.drink_tracker_consumptions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 drink_id uuid NOT NULL REFERENCES public.drink_tracker_catalog_drinks(id) ON DELETE RESTRICT,
 consumed_at timestamptz NOT NULL,
 quantity numeric(10,2) NOT NULL DEFAULT 1 CHECK (quantity > 0 AND quantity <= 10000),
 quantity_unit text NOT NULL DEFAULT 'serving' CHECK (quantity_unit IN ('serving','ml','oz')),
 notes text CHECK (length(notes) <= 10000),
 -- Historical definition captured at logging time; catalog edits never rewrite it.
 drink_snapshot jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_consumptions_time_idx ON public.drink_tracker_consumptions(consumed_at DESC,id);
CREATE INDEX drink_tracker_consumptions_drink_idx ON public.drink_tracker_consumptions(drink_id);

CREATE TABLE public.drink_tracker_symptoms (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200)
);
CREATE UNIQUE INDEX drink_tracker_symptoms_name_idx ON public.drink_tracker_symptoms(lower(btrim(name)));

CREATE TABLE public.drink_tracker_v2_reactions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 occurred_at timestamptz NOT NULL,
 severity smallint NOT NULL CHECK (severity BETWEEN 0 AND 10),
 onset_at timestamptz, duration_minutes integer CHECK (duration_minutes BETWEEN 0 AND 525600),
 body_areas text[] NOT NULL DEFAULT '{}', treatment text,
 notes text CHECK (length(notes) <= 10000),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_v2_reactions_time_idx ON public.drink_tracker_v2_reactions(occurred_at DESC,id);
CREATE TABLE public.drink_tracker_reaction_symptoms (
 reaction_id uuid NOT NULL REFERENCES public.drink_tracker_v2_reactions(id) ON DELETE CASCADE,
 symptom_id uuid NOT NULL REFERENCES public.drink_tracker_symptoms(id) ON DELETE RESTRICT,
 PRIMARY KEY(reaction_id,symptom_id)
);
CREATE TABLE public.drink_tracker_reaction_consumptions (
 reaction_id uuid NOT NULL REFERENCES public.drink_tracker_v2_reactions(id) ON DELETE CASCADE,
 consumption_id uuid NOT NULL REFERENCES public.drink_tracker_consumptions(id) ON DELETE RESTRICT,
 PRIMARY KEY(reaction_id,consumption_id)
);
CREATE INDEX drink_tracker_reaction_consumptions_record_idx ON public.drink_tracker_reaction_consumptions(consumption_id);
CREATE TABLE public.drink_tracker_assessments (
 consumption_id uuid PRIMARY KEY REFERENCES public.drink_tracker_consumptions(id) ON DELETE CASCADE,
 assessed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.drink_tracker_v2_photos (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 reaction_id uuid NOT NULL REFERENCES public.drink_tracker_v2_reactions(id) ON DELETE CASCADE,
 storage_key uuid NOT NULL UNIQUE,
 original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),
 content_type text NOT NULL CHECK (content_type IN ('image/jpeg','image/png','image/webp')),
 byte_size integer NOT NULL CHECK (byte_size > 0),
 uploaded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_v2_photos_reaction_idx ON public.drink_tracker_v2_photos(reaction_id,uploaded_at,id);
CREATE TABLE public.drink_tracker_v2_photo_cleanup (
 storage_key uuid PRIMARY KEY, queued_at timestamptz NOT NULL DEFAULT now()
);
