-- Run in a transaction on the authorized Field Planner PostgreSQL database.
-- Provisioning sets a transaction-local target. Standalone application covers all store schemas.
DO $migration$
DECLARE workspace_schema text;
BEGIN
    FOR workspace_schema IN
        SELECT n.nspname FROM pg_namespace n
        JOIN pg_class c ON c.relnamespace = n.oid
        WHERE n.nspname ~ '^fp_[a-z0-9_]+$'
          AND (nullif(current_setting('field_planner.gps_target', true), '') IS NULL
               OR n.nspname = current_setting('field_planner.gps_target', true))
          AND c.relname = 'stores' AND c.relkind = 'r'
    LOOP
        EXECUTE format($ddl$
            CREATE TABLE IF NOT EXISTS %1$I.gps_batches (
                id bigserial PRIMARY KEY,
                actor integer NOT NULL,
                at timestamptz NOT NULL DEFAULT now(),
                filename text NOT NULL,
                fingerprint text NOT NULL,
                parser text NOT NULL,
                profile_id text NOT NULL,
                profile jsonb NOT NULL,
                layout jsonb NOT NULL,
                receipt jsonb NOT NULL,
                content bytea,
                removed_at timestamptz,
                removed_by integer,
                CHECK ((removed_at IS NULL) = (content IS NOT NULL))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS gps_current_fingerprint
                ON %1$I.gps_batches (fingerprint) WHERE removed_at IS NULL;
            CREATE TABLE IF NOT EXISTS %1$I.gps_rows (
                batch_id bigint REFERENCES %1$I.gps_batches(id),
                row_num integer NOT NULL,
                raw jsonb NOT NULL,
                outcome text NOT NULL,
                reason text,
                PRIMARY KEY (batch_id, row_num)
            );
            CREATE TABLE IF NOT EXISTS %1$I.gps_events (
                id text PRIMARY KEY,
                identity_key text UNIQUE NOT NULL,
                start_at timestamptz NOT NULL,
                end_at timestamptz,
                evidence jsonb NOT NULL
            );
            CREATE INDEX IF NOT EXISTS gps_events_period ON %1$I.gps_events (start_at, end_at);
            CREATE TABLE IF NOT EXISTS %1$I.gps_support (
                batch_id bigint NOT NULL,
                row_num integer NOT NULL,
                event_id text REFERENCES %1$I.gps_events(id),
                PRIMARY KEY (batch_id, row_num, event_id),
                FOREIGN KEY (batch_id, row_num) REFERENCES %1$I.gps_rows(batch_id,row_num) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS gps_event_lineage ON %1$I.gps_support (event_id);
            CREATE TABLE IF NOT EXISTS %1$I.gps_analysis (
                id bigserial PRIMARY KEY,
                actor integer NOT NULL,
                at timestamptz NOT NULL DEFAULT now(),
                kind text NOT NULL,
                data jsonb NOT NULL
            );
            CREATE INDEX IF NOT EXISTS gps_history ON %1$I.gps_analysis (kind,id);
        $ddl$, workspace_schema);
    END LOOP;
END
$migration$;
