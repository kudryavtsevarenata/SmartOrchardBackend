ALTER TABLE crops
    ADD CONSTRAINT crops_unique_spec
    UNIQUE NULLS NOT DISTINCT (name, variety, row_spacing, tree_spacing);

CREATE TABLE gardens (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    crop_id uuid NOT NULL REFERENCES crops (id) ON DELETE RESTRICT,
    area_ha numeric NOT NULL CHECK (area_ha > 0),
    planting_date date NOT NULL,
    places_per_row integer NOT NULL CHECK (places_per_row BETWEEN 1 AND 100),
    initial_tree_count integer NOT NULL CHECK (initial_tree_count BETWEEN 1 AND 10000),
    revenue_cents bigint NOT NULL DEFAULT 0 CHECK (revenue_cents >= 0),
    annual_revenue_cents bigint NOT NULL DEFAULT 0 CHECK (annual_revenue_cents >= 0),
    annual_costs_cents bigint NOT NULL DEFAULT 0 CHECK (annual_costs_cents >= 0)
);

CREATE INDEX gardens_crop_id_idx ON gardens (crop_id);

CREATE TYPE tree_status AS ENUM ('HEALTHY', 'WARNING', 'DEAD', 'UNKNOWN');

CREATE TABLE trees (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    garden_id uuid NOT NULL REFERENCES gardens (id) ON DELETE CASCADE,
    row integer NOT NULL CHECK (row >= 1),
    place integer NOT NULL CHECK (place >= 1),
    status tree_status NOT NULL DEFAULT 'UNKNOWN',
    CONSTRAINT trees_garden_row_place_unique UNIQUE (garden_id, row, place)
);

CREATE INDEX trees_garden_status_idx ON trees (garden_id, status);