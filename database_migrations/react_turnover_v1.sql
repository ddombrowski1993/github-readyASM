-- New Site Turnover Survey v1. One transaction for existing schemas, or
-- field_planner.turnover_target set locally during React account provisioning.
-- Store IDs are historical references. Store deletion, replacement or transfer
-- must never delete an inspection or change the recorded address.
DO $migration$
DECLARE workspace_schema text;
BEGIN
    -- Version 1 is the immutable checked-in source form. Later versions are
    -- append-only, shared across areas and have an administrative author.
    CREATE TABLE IF NOT EXISTS public.react_turnover_templates (
        version integer PRIMARY KEY CHECK (version > 1),
        published_at timestamptz NOT NULL DEFAULT now(),
        published_by integer NOT NULL REFERENCES public.app_users(id),
        form jsonb NOT NULL CHECK (jsonb_typeof(form) = 'object')
    );
    FOR workspace_schema IN
        SELECT n.nspname FROM pg_namespace n
        JOIN pg_class c ON c.relnamespace = n.oid
        WHERE n.nspname ~ '^fp_[a-z0-9_]+$'
          AND (nullif(current_setting('field_planner.turnover_target', true), '') IS NULL
               OR n.nspname = current_setting('field_planner.turnover_target', true))
          AND c.relname = 'stores' AND c.relkind = 'r'
    LOOP
        EXECUTE format($ddl$
            CREATE TABLE IF NOT EXISTS %1$I.turnover_surveys (
                id uuid PRIMARY KEY,
                workspace_id integer NOT NULL REFERENCES public.app_users(id),
                surveyed_by integer NOT NULL REFERENCES public.app_users(id),
                asm text NOT NULL,
                store_id integer,
                store_number text NOT NULL CHECK (store_number ~ '^[0-9]{0,5}$'),
                address text NOT NULL,
                city text NOT NULL,
                state text NOT NULL,
                survey_date date,
                survey_type text NOT NULL CHECK (survey_type IN ('', 'New to Industry', 'Changeover')),
                status text NOT NULL CHECK (status IN ('draft', 'completed')),
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now(),
                completed_at timestamptz,
                template_version integer NOT NULL,
                version integer NOT NULL CHECK (version > 0),
                section integer NOT NULL CHECK (section BETWEEN 0 AND 6),
                answered integer NOT NULL,
                applicable integer NOT NULL,
                answers jsonb NOT NULL CHECK (jsonb_typeof(answers) = 'object'),
                notes jsonb NOT NULL CHECK (jsonb_typeof(notes) = 'object'),
                source_id uuid REFERENCES %1$I.turnover_surveys(id),
                request_id uuid NOT NULL UNIQUE,
                request_digest text NOT NULL,
                CHECK (answered BETWEEN 0 AND applicable),
                CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
                CHECK (status = 'draft' OR (answered = applicable AND length(store_number) = 5
                       AND address <> '' AND survey_date IS NOT NULL AND survey_type <> ''))
            );
            CREATE INDEX IF NOT EXISTS turnover_store_history
                ON %1$I.turnover_surveys (store_number, survey_date DESC);
            CREATE INDEX IF NOT EXISTS turnover_recent
                ON %1$I.turnover_surveys (updated_at DESC, id);
            CREATE INDEX IF NOT EXISTS turnover_completed
                ON %1$I.turnover_surveys (completed_at DESC, id) WHERE status = 'completed';
        $ddl$, workspace_schema);
    END LOOP;
END
$migration$;
