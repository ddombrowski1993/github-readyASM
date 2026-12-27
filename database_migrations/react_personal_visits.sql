-- React provisioning specifies one target. A release migration covers existing workspaces.
DO $migration$
DECLARE workspace_schema text;
BEGIN
    FOR workspace_schema IN
        SELECT n.nspname FROM pg_namespace n
        JOIN pg_class c ON c.relnamespace = n.oid
        WHERE n.nspname ~ '^fp_[a-z0-9_]+$'
          AND (nullif(current_setting('field_planner.visit_target', true), '') IS NULL
               OR n.nspname = current_setting('field_planner.visit_target', true))
          AND c.relname = 'site_visits' AND c.relkind = 'r'
    LOOP
        EXECUTE format($ddl$
            CREATE TABLE IF NOT EXISTS %1$I.personal_routes (
                id serial PRIMARY KEY,
                owner_id integer NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
                version integer NOT NULL DEFAULT 1,
                day date NOT NULL,
                name text NOT NULL,
                plan jsonb NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now(),
                UNIQUE (owner_id, id)
            );
            CREATE TABLE IF NOT EXISTS %1$I.personal_places (
                id serial PRIMARY KEY,
                owner_id integer NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
                place jsonb NOT NULL
            );
            CREATE TABLE IF NOT EXISTS %1$I.personal_checkins (
                visit_id integer PRIMARY KEY REFERENCES %1$I.site_visits(id) ON DELETE CASCADE,
                owner_id integer NOT NULL,
                recorded_by text NOT NULL,
                local_time time NOT NULL,
                route_id integer,
                previous jsonb,
                request_id uuid NOT NULL,
                visit_version timestamp NOT NULL,
                UNIQUE (owner_id, request_id),
                FOREIGN KEY (owner_id, route_id) REFERENCES %1$I.personal_routes(owner_id, id) ON DELETE SET NULL (route_id)
            );
        $ddl$, workspace_schema);
    END LOOP;
END
$migration$;
