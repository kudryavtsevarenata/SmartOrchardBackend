CREATE TABLE IF NOT EXISTS zones (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    garden_id uuid NOT NULL REFERENCES gardens (id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    color smallint NOT NULL CHECK (color IN (0, 1, 2)),
    CONSTRAINT zones_garden_name_unique UNIQUE (garden_id, name)
);

CREATE INDEX IF NOT EXISTS zones_garden_id_idx ON zones (garden_id);

CREATE TABLE IF NOT EXISTS zone_trees (
    zone_id uuid NOT NULL REFERENCES zones (id) ON DELETE CASCADE,
    tree_id uuid PRIMARY KEY REFERENCES trees (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS zone_trees_zone_id_idx ON zone_trees (zone_id);

CREATE TABLE IF NOT EXISTS schedules (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    garden_id uuid NOT NULL REFERENCES gardens (id) ON DELETE CASCADE,
    zone_id uuid NOT NULL REFERENCES zones (id) ON DELETE CASCADE,
    start_time timestamp without time zone NOT NULL,
    end_time timestamp without time zone NOT NULL,
    CONSTRAINT schedules_start_before_end CHECK (end_time > start_time)
);

CREATE INDEX IF NOT EXISTS schedules_garden_id_idx ON schedules (garden_id);
CREATE INDEX IF NOT EXISTS schedules_zone_id_idx ON schedules (zone_id);
CREATE INDEX IF NOT EXISTS schedules_start_time_idx ON schedules (start_time);

CREATE TABLE IF NOT EXISTS settings (
    id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    current_garden_id uuid REFERENCES gardens (id) ON DELETE SET NULL,
    printer_device text
);

INSERT INTO settings (id, current_garden_id, printer_device)
VALUES (1, NULL, NULL)
ON CONFLICT (id) DO NOTHING;
