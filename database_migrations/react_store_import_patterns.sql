-- Apply only to the verified Field Planner PostgreSQL instance.
-- Stores one set of named workbook mappings per workspace owner.
CREATE TABLE IF NOT EXISTS public.react_store_import_patterns (
    workspace_user_id integer NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    mapping jsonb NOT NULL CHECK (jsonb_typeof(mapping) = 'object'),
    PRIMARY KEY (workspace_user_id, name)
);
