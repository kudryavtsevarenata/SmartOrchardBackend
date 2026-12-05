-- ENUM для статуса дерева
CREATE TYPE tree_status AS ENUM ('healthy', 'diseased', 'treated', 'unknown');

-- Таблица Observations
CREATE TABLE observations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid()
  , garden_id uuid NOT NULL
  , tree_id uuid NOT NULL
  , created_at timestamptz NOT NULL DEFAULT NOW()
  , -- Поля из модели Observation
    status tree_status NOT NULL
  , comment text NOT NULL DEFAULT ''
  , diagnosis text NOT NULL DEFAULT ''
  , recommendations text NOT NULL DEFAULT ''
  , sample_photo boolean NOT NULL DEFAULT false
  , photo_path text
  , -- NULLABLE
    original_ai jsonb -- NULLABLE
);

-- Индекс для быстрой сортировки
CREATE INDEX idx_observations_tree_created
ON observations (tree_id, created_at DESC);