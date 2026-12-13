-- Shared library records are retired rather than deleted so trip snapshots keep
-- their canonical ingredient identity and historical provenance.
CREATE TABLE public.adventures_ingredients (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
 category text, retired boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX adventures_ingredients_name_active_idx ON public.adventures_ingredients(lower(btrim(name))) WHERE NOT retired;
CREATE TABLE public.adventures_meals (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
 suggested_type text CHECK (suggested_type IN ('breakfast','lunch','dinner')),
 favorite boolean NOT NULL DEFAULT false, notes text, retired boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX adventures_meals_selection_idx ON public.adventures_meals(retired,favorite DESC,updated_at DESC);
CREATE TABLE public.adventures_meal_ingredients (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), meal_id uuid NOT NULL REFERENCES public.adventures_meals(id) ON DELETE CASCADE,
 ingredient_id uuid NOT NULL REFERENCES public.adventures_ingredients(id) ON DELETE RESTRICT,
 quantity numeric(12,3) CHECK (quantity > 0), unit text, display_order integer NOT NULL DEFAULT 0,
 UNIQUE(meal_id,ingredient_id,unit)
);
CREATE TABLE public.adventures_meal_slots (
 trip_id uuid NOT NULL REFERENCES public.adventures_trips(id) ON DELETE CASCADE,
 meal_date date NOT NULL, meal_type text NOT NULL CHECK (meal_type IN ('breakfast','lunch','dinner')),
 eating_out boolean NOT NULL DEFAULT false, PRIMARY KEY(trip_id,meal_date,meal_type)
);
CREATE TABLE public.adventures_planned_meals (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), trip_id uuid NOT NULL REFERENCES public.adventures_trips(id) ON DELETE CASCADE,
 meal_id uuid REFERENCES public.adventures_meals(id) ON DELETE SET NULL,
 meal_date date NOT NULL, meal_type text NOT NULL CHECK (meal_type IN ('breakfast','lunch','dinner')),
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200), notes text,
 display_order integer NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(trip_id,id)
);
CREATE INDEX adventures_planned_meals_order_idx ON public.adventures_planned_meals(trip_id,meal_date,meal_type,display_order,id);
CREATE INDEX adventures_planned_meals_recent_idx ON public.adventures_planned_meals(meal_id,created_at DESC) WHERE meal_id IS NOT NULL;
CREATE TABLE public.adventures_planned_ingredients (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), trip_id uuid NOT NULL,
 planned_meal_id uuid NOT NULL, ingredient_id uuid NOT NULL REFERENCES public.adventures_ingredients(id) ON DELETE RESTRICT,
 name text NOT NULL, category text, quantity numeric(12,3) CHECK (quantity > 0), unit text,
 display_order integer NOT NULL DEFAULT 0,
 FOREIGN KEY (trip_id,planned_meal_id) REFERENCES public.adventures_planned_meals(trip_id,id) ON DELETE CASCADE
);
CREATE INDEX adventures_planned_ingredients_meal_idx ON public.adventures_planned_ingredients(planned_meal_id,display_order,id);
CREATE TABLE public.adventures_grocery_items (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), trip_id uuid NOT NULL REFERENCES public.adventures_trips(id) ON DELETE CASCADE,
 ingredient_id uuid REFERENCES public.adventures_ingredients(id) ON DELETE RESTRICT,
 name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200), category text,
 manual boolean NOT NULL DEFAULT false, quantity numeric(12,3) CHECK (quantity > 0), unit text,
 required jsonb NOT NULL DEFAULT '[]'::jsonb, checked_required jsonb NOT NULL DEFAULT '[]'::jsonb,
 completed boolean NOT NULL DEFAULT false, updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK ((manual AND ingredient_id IS NULL) OR (NOT manual AND ingredient_id IS NOT NULL))
);
CREATE UNIQUE INDEX adventures_grocery_generated_idx ON public.adventures_grocery_items(trip_id,ingredient_id) WHERE NOT manual;
CREATE INDEX adventures_grocery_trip_idx ON public.adventures_grocery_items(trip_id,category,name,id);
