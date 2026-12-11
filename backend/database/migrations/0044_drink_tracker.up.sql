-- Shared module data. User references describe the editor, never ownership.
CREATE TABLE public.drink_tracker_drinks (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
 drink_type text CHECK (length(drink_type) <= 100), brand text CHECK (length(brand) <= 200),
 consumed_at timestamptz NOT NULL,
 quantity numeric(10,2) NOT NULL DEFAULT 1 CHECK (quantity > 0 AND quantity <= 10000),
 quantity_unit text NOT NULL DEFAULT 'serving' CHECK (quantity_unit IN ('serving','ml','oz')),
 abv numeric(5,2) CHECK (abv BETWEEN 0 AND 100),
 ingredients text[] NOT NULL DEFAULT '{}', notes text CHECK (length(notes) <= 10000),
 created_by uuid REFERENCES public.remihub_users(id) ON DELETE SET NULL,
 updated_by uuid REFERENCES public.remihub_users(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_drinks_consumed_idx ON public.drink_tracker_drinks(consumed_at DESC,id);

CREATE TABLE public.drink_tracker_reactions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 severity smallint NOT NULL CHECK (severity BETWEEN 0 AND 10),
 symptoms text[] NOT NULL DEFAULT '{}', body_areas text[] NOT NULL DEFAULT '{}',
 onset_at timestamptz, duration_minutes integer CHECK (duration_minutes BETWEEN 0 AND 525600),
 timing_relative_minutes integer CHECK (timing_relative_minutes BETWEEN -525600 AND 525600),
 treatments text[] NOT NULL DEFAULT '{}', notes text CHECK (length(notes) <= 10000),
 created_by uuid REFERENCES public.remihub_users(id) ON DELETE SET NULL,
 updated_by uuid REFERENCES public.remihub_users(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_reactions_onset_idx ON public.drink_tracker_reactions(onset_at DESC,id);
CREATE TABLE public.drink_tracker_reaction_drinks (
 reaction_id uuid NOT NULL REFERENCES public.drink_tracker_reactions(id) ON DELETE CASCADE,
 drink_id uuid NOT NULL REFERENCES public.drink_tracker_drinks(id) ON DELETE CASCADE,
 PRIMARY KEY(reaction_id,drink_id)
);
CREATE INDEX drink_tracker_reaction_drinks_drink_idx ON public.drink_tracker_reaction_drinks(drink_id,reaction_id);

-- Only an explicit assessment can mean that no reaction was observed.
CREATE TABLE public.drink_tracker_no_reactions (
 drink_id uuid PRIMARY KEY REFERENCES public.drink_tracker_drinks(id) ON DELETE CASCADE,
 assessed_at timestamptz NOT NULL DEFAULT now(),
 assessed_by uuid REFERENCES public.remihub_users(id) ON DELETE SET NULL
);

CREATE TABLE public.drink_tracker_photos (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 reaction_id uuid NOT NULL REFERENCES public.drink_tracker_reactions(id) ON DELETE CASCADE,
 storage_key uuid NOT NULL UNIQUE,
 original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),
 content_type text NOT NULL CHECK (content_type IN ('image/jpeg','image/png','image/webp')),
 byte_size integer NOT NULL CHECK (byte_size > 0),
 uploaded_by uuid REFERENCES public.remihub_users(id) ON DELETE SET NULL,
 uploaded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drink_tracker_photos_reaction_idx ON public.drink_tracker_photos(reaction_id,uploaded_at,id);
CREATE TABLE public.drink_tracker_photo_cleanup (
 storage_key uuid PRIMARY KEY, queued_at timestamptz NOT NULL DEFAULT now()
);
