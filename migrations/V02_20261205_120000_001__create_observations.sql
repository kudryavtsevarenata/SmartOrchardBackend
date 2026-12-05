CREATE TABLE observations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid()
  , garden_id uuid NOT NULL
  , tree_id uuid NOT NULL
  , created_at timestamptz NOT NULL DEFAULT NOW()
  , status tree_status NOT NULL
  , comment text NOT NULL DEFAULT ''
  , diagnosis text NOT NULL DEFAULT ''
  , recommendations text NOT NULL DEFAULT ''
  , sample_photo boolean NOT NULL DEFAULT false
  , photo_path text
  , -- NULLABLE
    original_ai jsonb -- NULLABLE
);

CREATE INDEX idx_observations_tree_created
ON observations (tree_id, created_at DESC);