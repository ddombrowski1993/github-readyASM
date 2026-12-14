-- Retain all decisions for recovery. Restore with pmt_equipment_review.sql.
DO $migration$
DECLARE area text;
BEGIN
  FOR area IN
    SELECT n.nspname FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
    WHERE n.nspname ~ '^fp_[a-z0-9_]+$' AND c.relname='pmt_equipment_review' AND c.relkind='r'
  LOOP
    EXECUTE format('ALTER TABLE %I.pmt_equipment_review RENAME TO pmt_equipment_review_archive',area);
  END LOOP;
END
$migration$;
