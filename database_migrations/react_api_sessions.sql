CREATE TABLE IF NOT EXISTS public.fp_react_sessions (
    token_digest text PRIMARY KEY,
    user_id integer NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
    password_version text NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS fp_react_sessions_expires_at_idx
    ON public.fp_react_sessions (expires_at);
