-- Optional workspace-local history. Safe to run again after rollback.
DO $migration$
DECLARE area text;
BEGIN
  FOR area IN
    SELECT n.nspname FROM pg_namespace n
    JOIN pg_class c ON c.relnamespace = n.oid
    WHERE n.nspname ~ '^fp_[a-z0-9_]+$' AND c.relname='equipment_reporting_snapshots' AND c.relkind='r'
  LOOP
    IF to_regclass(format('%I.pmt_equipment_review_archive',area)) IS NOT NULL THEN
      EXECUTE format('ALTER TABLE %I.pmt_equipment_review_archive RENAME TO pmt_equipment_review',area);
    END IF;
    EXECUTE format('CREATE TABLE IF NOT EXISTS %1$I.pmt_equipment_review (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      release_month date NOT NULL,
      snapshot_id integer NOT NULL REFERENCES %1$I.equipment_reporting_snapshots(id),
      run_id integer NOT NULL,
      store_id integer,
      action text NOT NULL CHECK (action IN (''Final'', ''Deferred'', ''Investigate'', ''Combine'', ''Return'')),
      details jsonb NOT NULL,
      actor text NOT NULL,
      recorded_at timestamptz NOT NULL DEFAULT now(),
      CHECK ((action=''Final'') = (store_id IS NULL))
    )',area);
    EXECUTE format('CREATE INDEX IF NOT EXISTS pmt_equipment_review_period
      ON %I.pmt_equipment_review (release_month, store_id, id DESC)',area);
  END LOOP;
END
$migration$;
