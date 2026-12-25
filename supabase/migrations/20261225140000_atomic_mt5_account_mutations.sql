-- Serialize account-vault mutations with strategy starts and enforce one
-- active primary account per user. Existing duplicate active primaries are
-- surfaced as a migration error rather than silently choosing an account.

UPDATE public.user_mt5_accounts
SET is_primary = false
WHERE is_active IS NOT TRUE AND is_primary IS TRUE;

DO $block$
BEGIN
  IF EXISTS (
    SELECT user_id
    FROM public.user_mt5_accounts
    WHERE is_active IS TRUE AND is_primary IS TRUE
    GROUP BY user_id
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'Duplicate active primary MT5 accounts exist. Resolve them per user before applying the unique primary-account index.';
  END IF;
END;
$block$;

CREATE UNIQUE INDEX IF NOT EXISTS user_mt5_accounts_one_active_primary_per_user
ON public.user_mt5_accounts (user_id)
WHERE is_active IS TRUE AND is_primary IS TRUE;


CREATE OR REPLACE FUNCTION public.create_mt5_account(
  p_user_id uuid,
  p_account_name text,
  p_mt5_account text,
  p_mt5_password text,
  p_mt5_server text,
  p_broker_name text,
  p_account_size numeric,
  p_is_primary boolean DEFAULT false
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $function$
DECLARE
  v_user_id uuid := p_user_id;
  v_make_primary boolean;
  v_account record;
BEGIN
  IF auth.role() <> 'service_role' THEN
    RAISE EXCEPTION 'Account creation must be called through the secure encryption endpoint';
  END IF;
  IF v_user_id IS NULL THEN
    RAISE EXCEPTION 'User ID is required';
  END IF;
  IF NULLIF(trim(p_account_name), '') IS NULL
     OR NULLIF(trim(p_mt5_account), '') IS NULL
     OR NULLIF(trim(p_mt5_password), '') IS NULL
     OR NULLIF(trim(p_mt5_server), '') IS NULL THEN
    RAISE EXCEPTION 'Account name, login, encrypted password and server are required';
  END IF;
  IF p_account_size IS NULL OR p_account_size <= 0 THEN
    RAISE EXCEPTION 'Account size must be greater than zero';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text, 0));

  v_make_primary := COALESCE(p_is_primary, false) OR NOT EXISTS (
    SELECT 1
    FROM public.user_mt5_accounts
    WHERE user_id = v_user_id
      AND is_active IS TRUE
      AND is_primary IS TRUE
  );
  IF v_make_primary THEN
    UPDATE public.user_mt5_accounts
    SET is_primary = false
    WHERE user_id = v_user_id AND is_primary IS TRUE;
  END IF;

  INSERT INTO public.user_mt5_accounts (
    user_id, account_name, mt5_account, mt5_password, mt5_server,
    broker_name, account_size, is_primary, is_active
  )
  VALUES (
    v_user_id, trim(p_account_name), trim(p_mt5_account), p_mt5_password,
    trim(p_mt5_server), NULLIF(trim(COALESCE(p_broker_name, '')), ''),
    p_account_size, v_make_primary, true
  )
  RETURNING id, account_name, mt5_account, mt5_server, broker_name,
            account_size, is_primary, is_active
  INTO v_account;

  RETURN jsonb_build_object(
    'id', v_account.id,
    'account_name', v_account.account_name,
    'mt5_account', v_account.mt5_account,
    'mt5_server', v_account.mt5_server,
    'broker_name', v_account.broker_name,
    'account_size', v_account.account_size,
    'is_primary', v_account.is_primary,
    'is_active', v_account.is_active
  );
END;
$function$;


CREATE OR REPLACE FUNCTION public.set_primary_mt5_account(p_account_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $function$
DECLARE
  v_user_id uuid := auth.uid();
  v_account record;
BEGIN
  IF v_user_id IS NULL OR p_account_id IS NULL THEN
    RAISE EXCEPTION 'Authentication and account ID are required';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text, 0));

  SELECT id, account_name
  INTO v_account
  FROM public.user_mt5_accounts
  WHERE id = p_account_id
    AND user_id = v_user_id
    AND is_active IS TRUE
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Selected MT5 account is not owned by you or is inactive';
  END IF;

  UPDATE public.user_mt5_accounts
  SET is_primary = false
  WHERE user_id = v_user_id AND is_primary IS TRUE;

  UPDATE public.user_mt5_accounts
  SET is_primary = true
  WHERE id = p_account_id AND user_id = v_user_id AND is_active IS TRUE;

  RETURN jsonb_build_object('success', true, 'account_id', p_account_id);
END;
$function$;


CREATE OR REPLACE FUNCTION public.set_mt5_account_active(
  p_account_id uuid,
  p_is_active boolean
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $function$
DECLARE
  v_user_id uuid := auth.uid();
  v_account record;
  v_has_other_active boolean;
BEGIN
  IF v_user_id IS NULL OR p_account_id IS NULL OR p_is_active IS NULL THEN
    RAISE EXCEPTION 'Authentication, account ID and active state are required';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text, 0));

  SELECT id, is_active, is_primary
  INTO v_account
  FROM public.user_mt5_accounts
  WHERE id = p_account_id AND user_id = v_user_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'MT5 account not found';
  END IF;

  IF p_is_active IS TRUE THEN
    UPDATE public.user_mt5_accounts
    SET is_active = true,
        is_primary = CASE
          WHEN NOT EXISTS (
            SELECT 1 FROM public.user_mt5_accounts
            WHERE user_id = v_user_id
              AND id <> p_account_id
              AND is_active IS TRUE
              AND is_primary IS TRUE
          ) THEN true
          ELSE is_primary
        END
    WHERE id = p_account_id AND user_id = v_user_id;
    RETURN jsonb_build_object('success', true, 'account_id', p_account_id, 'is_active', true);
  END IF;

  IF EXISTS (
    SELECT 1
    FROM public.user_strategies
    WHERE user_id = v_user_id
      AND mt5_account_id = p_account_id
      AND (
        is_running IS TRUE
        OR status IN ('starting', 'running', 'stopping', 'crashed')
      )
  ) THEN
    RAISE EXCEPTION 'Stop all strategies using this MT5 account before deactivating it';
  END IF;

  SELECT EXISTS (
    SELECT 1
    FROM public.user_mt5_accounts
    WHERE user_id = v_user_id
      AND id <> p_account_id
      AND is_active IS TRUE
  ) INTO v_has_other_active;

  IF v_account.is_primary IS TRUE AND v_has_other_active THEN
    RAISE EXCEPTION 'Choose another active primary account before deactivating this account';
  END IF;

  UPDATE public.user_mt5_accounts
  SET is_active = false, is_primary = false
  WHERE id = p_account_id AND user_id = v_user_id;

  RETURN jsonb_build_object('success', true, 'account_id', p_account_id, 'is_active', false);
END;
$function$;


CREATE OR REPLACE FUNCTION public.delete_mt5_account(p_account_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $function$
DECLARE
  v_user_id uuid := auth.uid();
  v_account record;
  v_has_other_active boolean;
BEGIN
  IF v_user_id IS NULL OR p_account_id IS NULL THEN
    RAISE EXCEPTION 'Authentication and account ID are required';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text, 0));

  SELECT id, is_primary
  INTO v_account
  FROM public.user_mt5_accounts
  WHERE id = p_account_id AND user_id = v_user_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'MT5 account not found';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM public.user_strategies
    WHERE user_id = v_user_id
      AND mt5_account_id = p_account_id
      AND (
        is_running IS TRUE
        OR status IN ('starting', 'running', 'stopping', 'crashed')
      )
  ) THEN
    RAISE EXCEPTION 'Stop all strategies using this MT5 account before deleting it';
  END IF;

  SELECT EXISTS (
    SELECT 1
    FROM public.user_mt5_accounts
    WHERE user_id = v_user_id
      AND id <> p_account_id
      AND is_active IS TRUE
  ) INTO v_has_other_active;

  IF v_account.is_primary IS TRUE AND v_has_other_active THEN
    RAISE EXCEPTION 'Choose another active primary account before deleting this account';
  END IF;

  DELETE FROM public.user_mt5_accounts
  WHERE id = p_account_id AND user_id = v_user_id;

  -- user_strategies keeps its MT5 account ID and immutable account snapshot
  -- for audit history; it deliberately has no cascading FK to this vault row.
  RETURN jsonb_build_object('success', true, 'account_id', p_account_id);
END;
$function$;


-- Account status/primary changes and deletion are server-controlled. The
-- account-creation and mutation RPCs execute as their owner; browser sessions
-- cannot bypass their validation with direct table writes.
CREATE OR REPLACE FUNCTION public.protect_user_mt5_account_control_fields()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $function$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF current_user IN ('anon', 'authenticated') THEN
      RAISE EXCEPTION 'MT5 vault accounts must be deleted through the secure account endpoint';
    END IF;
    RETURN OLD;
  END IF;

  IF current_user IN ('anon', 'authenticated') THEN
    IF TG_OP = 'INSERT' THEN
      RAISE EXCEPTION 'MT5 vault accounts must be created through the secure account endpoint';
    ELSIF TG_OP = 'UPDATE' THEN
      IF NEW.is_active IS DISTINCT FROM OLD.is_active
         OR NEW.is_primary IS DISTINCT FROM OLD.is_primary
         OR NEW.mt5_account IS DISTINCT FROM OLD.mt5_account
         OR NEW.mt5_server IS DISTINCT FROM OLD.mt5_server
         OR NEW.mt5_password IS DISTINCT FROM OLD.mt5_password THEN
        RAISE EXCEPTION 'MT5 credentials and account control state must be changed through a secure server endpoint';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS protect_user_mt5_account_control_fields
  ON public.user_mt5_accounts;
CREATE TRIGGER protect_user_mt5_account_control_fields
BEFORE INSERT OR UPDATE OR DELETE ON public.user_mt5_accounts
FOR EACH ROW
EXECUTE FUNCTION public.protect_user_mt5_account_control_fields();


REVOKE ALL ON FUNCTION public.create_mt5_account(uuid, text, text, text, text, text, numeric, boolean) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.set_primary_mt5_account(uuid) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.set_mt5_account_active(uuid, boolean) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.delete_mt5_account(uuid) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.create_mt5_account(uuid, text, text, text, text, text, numeric, boolean) TO service_role;
GRANT EXECUTE ON FUNCTION public.set_primary_mt5_account(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.set_mt5_account_active(uuid, boolean) TO authenticated;
GRANT EXECUTE ON FUNCTION public.delete_mt5_account(uuid) TO authenticated;
