-- The revision is committed (or rolled back) together with the changed data.
CREATE TABLE sync_revision (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO sync_revision DEFAULT VALUES;

CREATE FUNCTION advance_sync_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE sync_revision SET revision = gen_random_uuid() WHERE singleton;
    RETURN NULL;
END;
$$;

DO $$
DECLARE
    relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY[
        'crops', 'gardens', 'trees', 'zones', 'zone_trees', 'schedules',
        'expenses', 'observations', 'tree_notes', 'settings'
    ] LOOP
        EXECUTE format(
            'CREATE TRIGGER sync_changed AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
             ON %I FOR EACH STATEMENT EXECUTE FUNCTION advance_sync_revision()',
            relation
        );
    END LOOP;
END;
$$;
