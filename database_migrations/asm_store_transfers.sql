-- Run once on the Field Planner database after approval. This grants no memberships.
-- Enroll only approved workspace owners in the same sharing group, for example
-- INSERT INTO public.fp_asm_members (user_id, group_key) VALUES (:account_id, :approved_group);
CREATE TABLE IF NOT EXISTS public.fp_asm_members (
    user_id integer PRIMARY KEY REFERENCES public.app_users(id),
    group_key text NOT NULL CHECK (length(trim(group_key)) BETWEEN 1 AND 100)
);
CREATE TABLE IF NOT EXISTS public.fp_store_transfers (
    id uuid PRIMARY KEY,
    group_key text NOT NULL,
    sender integer NOT NULL REFERENCES public.app_users(id),
    recipient integer REFERENCES public.app_users(id),
    state text NOT NULL CHECK (state IN ('pending','available','accepted','claimed','cancelled','declined','returned','reversed')),
    details jsonb NOT NULL,
    events jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (sender <> recipient),
    CHECK (state <> 'available' OR recipient IS NULL),
    CHECK (state NOT IN ('pending','accepted','claimed') OR recipient IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS fp_transfers_group_idx ON public.fp_store_transfers(group_key,state,updated_at);
CREATE INDEX IF NOT EXISTS fp_transfers_sender_idx ON public.fp_store_transfers(sender,updated_at);
CREATE INDEX IF NOT EXISTS fp_transfers_recipient_idx ON public.fp_store_transfers(recipient,updated_at);
