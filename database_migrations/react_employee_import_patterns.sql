-- Optional. Apply only after approval and a verified backup of the intended instance.
-- Employee templates have different identity fields and may share names with store templates.
CREATE TABLE IF NOT EXISTS public.react_employee_import_patterns (
    workspace_user_id integer NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    mapping jsonb NOT NULL CHECK (jsonb_typeof(mapping) = 'object'),
    PRIMARY KEY (workspace_user_id, name)
);
