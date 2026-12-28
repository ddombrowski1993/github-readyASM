-- Apply AFTER asm_store_transfers.sql in one approved maintenance transaction.
-- Inventory remains authoritative. This derived unique index across schemas
-- stores counts only, so an existing overlap never elects a winner.
CREATE TABLE IF NOT EXISTS public.fp_asm_active_keys (
    group_key text NOT NULL,
    store_key text NOT NULL,
    copies integer NOT NULL CHECK (copies >= 1),
    PRIMARY KEY (group_key, store_key)
);

CREATE OR REPLACE FUNCTION public.fp_asm_number(raw text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog AS $$
    WITH parsed AS (
        SELECT CASE WHEN btrim(raw) ~ '^[0-9]+([.]0+)?$' THEN split_part(btrim(raw),'.',1)
                    ELSE substring(regexp_replace(btrim(raw),'[.]0$','') FROM '(?<![0-9.])([0-9]{4,6})(?![0-9.])') END AS digits
    )
    SELECT CASE WHEN digits IS NULL THEN upper(btrim(raw))
                ELSE coalesce(nullif(ltrim(digits,'0'),''),'0') END FROM parsed
$$;

CREATE OR REPLACE FUNCTION public.fp_asm_guard_key() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE previous_key text; next_key text; team text;
BEGIN
    IF TG_OP <> 'INSERT' AND OLD.active THEN previous_key := public.fp_asm_number(OLD.store_number); END IF;
    IF TG_OP <> 'DELETE' AND NEW.active THEN next_key := public.fp_asm_number(NEW.store_number); END IF;
    IF previous_key IS NOT DISTINCT FROM next_key THEN RETURN NULL; END IF;
    SELECT group_key INTO STRICT team FROM public.fp_asm_members WHERE user_id=TG_ARGV[0]::integer FOR SHARE;
    IF previous_key IS NOT NULL THEN
        DELETE FROM public.fp_asm_active_keys WHERE group_key=team AND store_key=previous_key AND copies=1;
        IF NOT FOUND THEN
            UPDATE public.fp_asm_active_keys SET copies=copies-1
                WHERE group_key=team AND store_key=previous_key AND copies>1;
            IF NOT FOUND THEN RAISE EXCEPTION 'Ownership index requires review' USING ERRCODE='23514'; END IF;
        END IF;
    END IF;
    IF next_key IS NOT NULL THEN
        -- The unique insert waits for competing transactions, including direct SQL.
        INSERT INTO public.fp_asm_active_keys VALUES(team, next_key, 1);
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION public.fp_asm_bind(account integer, team text, installing boolean) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE area text; inventory text;
BEGIN
    SELECT 'fp_' || account_slug INTO STRICT area FROM public.app_users WHERE id=account FOR SHARE;
    IF area IS NULL OR area !~ '^fp_[a-z0-9]+(_[a-z0-9]+)*$' OR length(area)>55
       OR (SELECT count(*) FROM public.app_users WHERE 'fp_' || account_slug=area) <> 1 THEN
        RAISE EXCEPTION 'Verify unique enrolled workspace schema' USING ERRCODE='23514';
    END IF;
    inventory := quote_ident(area) || '.stores';
    EXECUTE 'LOCK TABLE ' || inventory || ' IN SHARE ROW EXCLUSIVE MODE';
    EXECUTE 'DROP TRIGGER IF EXISTS fp_asm_active_guard ON ' || inventory;
    IF team IS NULL THEN RETURN; END IF;
    EXECUTE 'CREATE TRIGGER fp_asm_active_guard AFTER INSERT OR UPDATE OF active,store_number OR DELETE ON '
        || inventory || ' FOR EACH ROW EXECUTE FUNCTION public.fp_asm_guard_key(' || quote_literal(account) || ')';
    EXECUTE 'INSERT INTO public.fp_asm_active_keys(group_key,store_key,copies)
             SELECT $1, public.fp_asm_number(store_number), count(*) FROM ' || inventory ||
            ' WHERE active GROUP BY public.fp_asm_number(store_number)' ||
            CASE WHEN installing THEN ' ON CONFLICT(group_key,store_key) DO UPDATE
                SET copies=public.fp_asm_active_keys.copies+excluded.copies' ELSE '' END USING team;
    IF NOT installing AND EXISTS (SELECT FROM public.fp_asm_active_keys WHERE group_key=team AND copies>1) THEN
        RAISE EXCEPTION 'Review existing ownership conflicts before enrollment' USING ERRCODE='23514';
    END IF;
END $$;
REVOKE ALL ON FUNCTION public.fp_asm_bind(integer,text,boolean) FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.fp_asm_enroll() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        IF TG_OP='UPDATE' AND NEW IS NOT DISTINCT FROM OLD THEN RETURN NEW; END IF;
        IF EXISTS (SELECT FROM public.fp_store_transfers WHERE (sender=OLD.user_id OR recipient=OLD.user_id)
                   AND state IN ('pending','available')) THEN
            RAISE EXCEPTION 'Resolve pending transfers first' USING ERRCODE='23514';
        END IF;
        IF EXISTS (SELECT FROM public.fp_asm_active_keys WHERE group_key=OLD.group_key AND copies>1) THEN
            RAISE EXCEPTION 'Resolve existing ownership conflicts first' USING ERRCODE='23514';
        END IF;
        PERFORM public.fp_asm_bind(OLD.user_id,NULL,false);
        EXECUTE 'DELETE FROM public.fp_asm_active_keys WHERE group_key=$1 AND store_key IN
                 (SELECT public.fp_asm_number(store_number) FROM ' ||
                 (SELECT quote_ident('fp_'||account_slug) FROM public.app_users WHERE id=OLD.user_id) ||
                 '.stores WHERE active)' USING OLD.group_key;
    END IF;
    IF TG_OP <> 'DELETE' THEN PERFORM public.fp_asm_bind(NEW.user_id,NEW.group_key,false); END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION public.fp_asm_check_slug() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF OLD.account_slug IS DISTINCT FROM NEW.account_slug AND
       EXISTS (SELECT FROM public.fp_asm_members WHERE user_id=OLD.id) THEN
        RAISE EXCEPTION 'Review ASM membership before changing workspace' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;

LOCK TABLE public.fp_asm_members IN SHARE ROW EXCLUSIVE MODE;
DROP TRIGGER IF EXISTS fp_asm_members_guard ON public.fp_asm_members;
CREATE TRIGGER fp_asm_members_guard AFTER INSERT OR UPDATE OR DELETE ON public.fp_asm_members
    FOR EACH ROW EXECUTE FUNCTION public.fp_asm_enroll();
DROP TRIGGER IF EXISTS fp_asm_slug_guard ON public.app_users;
CREATE TRIGGER fp_asm_slug_guard BEFORE UPDATE OF account_slug ON public.app_users
    FOR EACH ROW EXECUTE FUNCTION public.fp_asm_check_slug();

DO $$
DECLARE item record;
BEGIN
    -- Only the derived index is rebuilt. No store rows or transfer events change.
    DELETE FROM public.fp_asm_active_keys;
    FOR item IN SELECT user_id,group_key FROM public.fp_asm_members ORDER BY user_id LOOP
        PERFORM public.fp_asm_bind(item.user_id,item.group_key,true);
    END LOOP;
END $$;

SELECT group_key, store_key, copies FROM public.fp_asm_active_keys WHERE copies>1 ORDER BY 1,2;
