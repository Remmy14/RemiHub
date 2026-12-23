CREATE TABLE public.humidor_cigars (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 brand text NOT NULL CHECK (length(btrim(brand)) BETWEEN 1 AND 200), line text, name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
 vitola text, length text, ring integer CHECK (ring BETWEEN 1 AND 100), wrapper text, binder text, filler text,
 origin text, strength text, flavors text[] NOT NULL DEFAULT '{}', search_key text NOT NULL, variant_key text NOT NULL,
 provider text CHECK (provider IN ('cigar_shelf','elite')), source_id text, source_url text,
 source_license text, source_edited boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(user_id,id), CHECK ((provider IS NULL AND source_id IS NULL) OR (provider IS NOT NULL AND source_id IS NOT NULL))
);
CREATE UNIQUE INDEX humidor_cigars_source_uidx ON public.humidor_cigars(user_id,provider,source_id) WHERE provider IS NOT NULL;
CREATE UNIQUE INDEX humidor_cigars_variant_uidx ON public.humidor_cigars(user_id,variant_key);
CREATE INDEX humidor_cigars_search_idx ON public.humidor_cigars(user_id,lower(brand),lower(name));
CREATE TABLE public.humidor_locations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200), travel boolean NOT NULL DEFAULT false,
 notes text, archived_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(user_id,id)
);
CREATE TABLE public.humidor_batches (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 cigar_id uuid NOT NULL, original_count integer NOT NULL CHECK (original_count > 0), acquired_on date NOT NULL,
 notes text, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(user_id,id),
 FOREIGN KEY(user_id,cigar_id) REFERENCES public.humidor_cigars(user_id,id) ON DELETE RESTRICT
);
CREATE INDEX humidor_batches_cigar_idx ON public.humidor_batches(user_id,cigar_id,acquired_on);
CREATE TABLE public.humidor_placements (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 batch_id uuid NOT NULL, location_id uuid NOT NULL, quantity integer NOT NULL CHECK (quantity >= 0),
 placed_at timestamptz NOT NULL, closed_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(user_id,id),
 CHECK (closed_at IS NULL OR closed_at >= placed_at),
 FOREIGN KEY(user_id,batch_id) REFERENCES public.humidor_batches(user_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(user_id,location_id) REFERENCES public.humidor_locations(user_id,id) ON DELETE RESTRICT
);
CREATE INDEX humidor_placements_active_idx ON public.humidor_placements(user_id,location_id,batch_id) WHERE quantity > 0;
CREATE TABLE public.humidor_events (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 batch_id uuid NOT NULL, kind text NOT NULL CHECK (kind IN ('add','remove','adjust','transfer','smoke')),
 quantity integer NOT NULL CHECK (quantity <> 0), from_placement_id uuid, to_placement_id uuid,
 occurred_at timestamptz NOT NULL, notes text, created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(user_id,batch_id) REFERENCES public.humidor_batches(user_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(user_id,from_placement_id) REFERENCES public.humidor_placements(user_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(user_id,to_placement_id) REFERENCES public.humidor_placements(user_id,id) ON DELETE RESTRICT
);
CREATE INDEX humidor_events_history_idx ON public.humidor_events(user_id,occurred_at DESC,id DESC);
CREATE TABLE public.humidor_smokes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 cigar_id uuid NOT NULL, batch_id uuid NOT NULL, placement_id uuid NOT NULL,
 idempotency_key uuid NOT NULL, request_hash text NOT NULL,
 smoked_at timestamptz NOT NULL, age_days_at_smoking integer NOT NULL CHECK(age_days_at_smoking >= 0),
 rating numeric(3,1) NOT NULL CHECK(rating BETWEEN 0 AND 10), tasting_notes text, flavors text[] NOT NULL DEFAULT '{}',
 other_notes text, cigar_snapshot jsonb NOT NULL, remaining_in_placement integer NOT NULL CHECK(remaining_in_placement >= 0), created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(user_id,id), UNIQUE(user_id,idempotency_key),
 FOREIGN KEY(user_id,cigar_id) REFERENCES public.humidor_cigars(user_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(user_id,batch_id) REFERENCES public.humidor_batches(user_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(user_id,placement_id) REFERENCES public.humidor_placements(user_id,id) ON DELETE RESTRICT
);
CREATE INDEX humidor_smokes_cigar_idx ON public.humidor_smokes(user_id,cigar_id,smoked_at DESC);
CREATE TABLE public.humidor_photos (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES public.remihub_users(id) ON DELETE CASCADE,
 smoke_id uuid NOT NULL, content_type text NOT NULL CHECK(content_type IN ('image/jpeg','image/png','image/webp')),
 image_bytes bytea NOT NULL, thumbnail_bytes bytea NOT NULL, byte_size integer NOT NULL CHECK(byte_size BETWEEN 1 AND 5242880),
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(user_id,id),
 FOREIGN KEY(user_id,smoke_id) REFERENCES public.humidor_smokes(user_id,id) ON DELETE CASCADE
);
CREATE INDEX humidor_photos_smoke_idx ON public.humidor_photos(user_id,smoke_id,created_at);
