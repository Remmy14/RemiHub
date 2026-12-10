CREATE TABLE public.christmas_years (
    year integer PRIMARY KEY CHECK (year BETWEEN 1900 AND 9999),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.christmas_recipients (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    year integer NOT NULL REFERENCES public.christmas_years(year),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    is_child boolean NOT NULL DEFAULT false,
    is_complete boolean NOT NULL DEFAULT false,
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (year, id),
    UNIQUE (year, name)
);
CREATE INDEX christmas_recipients_year_order_idx ON public.christmas_recipients(year, sort_order, name);

CREATE TABLE public.christmas_giver_sections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    year integer NOT NULL,
    recipient_id uuid NOT NULL,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
    budget numeric(12,2) NOT NULL DEFAULT 0 CHECK (budget >= 0),
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (year, recipient_id, id),
    UNIQUE (recipient_id, name),
    FOREIGN KEY (year, recipient_id) REFERENCES public.christmas_recipients(year, id)
);
CREATE INDEX christmas_sections_year_recipient_idx ON public.christmas_giver_sections(year, recipient_id, sort_order);

CREATE TABLE public.christmas_gifts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    year integer NOT NULL,
    recipient_id uuid NOT NULL,
    section_id uuid NOT NULL,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 300),
    status text NOT NULL DEFAULT 'Idea' CHECK (status IN ('Idea', 'Purchased', 'Delivered', 'Wrapped')),
    estimated_cost numeric(12,2) CHECK (estimated_cost >= 0),
    actual_cost numeric(12,2) CHECK (actual_cost >= 0),
    product_link text,
    retailer text,
    notes text,
    hiding_location text,
    purchased_by_user_id uuid REFERENCES public.remihub_users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (year, recipient_id, section_id)
        REFERENCES public.christmas_giver_sections(year, recipient_id, id)
);
CREATE INDEX christmas_gifts_year_section_idx ON public.christmas_gifts(year, section_id, status);
CREATE INDEX christmas_gifts_year_shopping_idx ON public.christmas_gifts(year, status, retailer, name);
