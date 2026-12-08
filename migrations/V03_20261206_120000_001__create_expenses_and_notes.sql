CREATE TABLE expenses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    garden_id uuid NOT NULL REFERENCES gardens (id) ON DELETE CASCADE,
    title text NOT NULL CHECK (length(btrim(title)) > 0),
    category text NOT NULL DEFAULT '',
    quantity numeric(18, 3) NOT NULL CHECK (quantity > 0),
    unit text NOT NULL CHECK (length(btrim(unit)) > 0),
    price numeric(18, 2) NOT NULL CHECK (price >= 0),
    total_cents bigint NOT NULL CHECK (total_cents >= 0),
    date date NOT NULL
);

CREATE INDEX expenses_garden_date_idx ON expenses (garden_id, date DESC);
CREATE INDEX expenses_garden_category_idx ON expenses (garden_id, category);

CREATE TABLE tree_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tree_id uuid NOT NULL REFERENCES trees (id) ON DELETE CASCADE,
    text text NOT NULL CHECK (length(btrim(text)) > 0),
    created_at timestamptz NOT NULL DEFAULT NOW()
);

CREATE INDEX tree_notes_tree_created_idx ON tree_notes (tree_id, created_at DESC);