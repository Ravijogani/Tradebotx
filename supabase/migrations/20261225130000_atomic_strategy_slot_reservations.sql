-- Serialize strategy starts per user and issue a one-time server-side
-- reservation token. The plan limit is read from the database, never supplied
-- by the browser, so concurrent start requests cannot oversubscribe a plan.

ALTER TABLE public.user_strategies
  ADD COLUMN IF NOT EXISTS mt5_account_id uuid,
  ADD COLUMN IF NOT EXISTS mt5_account_snapshot jsonb,
  ADD COLUMN IF NOT EXISTS start_reservation_token uuid,
  ADD COLUMN IF NOT EXISTS start_reservation_consumed_at timestamptz;

CREATE OR REPLACE FUNCTION public.reserve_strategy_slot(
  p_strategy_id uuid,
  p_mt5_account_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $function$
DECLARE
  v_user_id uuid := auth.uid();
  v_subscription record;
  v_strategy record;
  v_mt5_account record;
  v_existing public.user_strategies%ROWTYPE;
  v_reserved public.user_strategies%ROWTYPE;
  v_active_count integer;
  v_reservation_token uuid := gen_random_uuid();
  v_plan_rank integer;
  v_strategy_rank integer;
BEGIN
  IF v_user_id IS NULL THEN
    RAISE EXCEPTION 'Authentication required to reserve a strategy slot';
  END IF;
  IF p_strategy_id IS NULL OR p_mt5_account_id IS NULL THEN
    RAISE EXCEPTION 'Strategy ID and MT5 account ID are required';
  END IF;

  -- All start requests for one user serialize here, including requests for
  -- different strategy IDs. This lock is held until the transaction commits.
  PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text, 0));

  SELECT
    us.status, us.subscription_ends_at, us.trial_ends_at,
    p.plan_type, p.max_strategies, p.is_active
  INTO v_subscription
  FROM public.user_subscriptions us
  JOIN public.plans p ON p.id = us.plan_id
  WHERE us.user_id = v_user_id
  FOR UPDATE OF us;

  IF NOT FOUND OR v_subscription.is_active IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'No active subscription plan found';
  END IF;
  IF v_subscription.status = 'trial' THEN
    IF v_subscription.trial_ends_at IS NULL OR v_subscription.trial_ends_at <= now() THEN
      RAISE EXCEPTION 'Your plan trial has expired';
    END IF;
  ELSIF v_subscription.status <> 'active' THEN
    RAISE EXCEPTION 'Your subscription is not active';
  END IF;
  IF v_subscription.subscription_ends_at IS NOT NULL
     AND v_subscription.subscription_ends_at <= now() THEN
    RAISE EXCEPTION 'Your subscription has expired';
  END IF;
  IF v_subscription.max_strategies IS NULL OR v_subscription.max_strategies < 0 THEN
    RAISE EXCEPTION 'Your plan has an invalid concurrent strategy limit';
  END IF;

  -- Bind the strategy reservation to the exact account selected in the
  -- account vault. This row lock serializes a concurrent primary/deactivation
  -- update until the reservation transaction commits.
  SELECT id, account_name, mt5_account, mt5_server, broker_name
  INTO v_mt5_account
  FROM public.user_mt5_accounts
  WHERE id = p_mt5_account_id
    AND user_id = v_user_id
    AND is_active IS TRUE
    AND is_primary IS TRUE
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Selected MT5 account is not owned by you, active, and primary';
  END IF;

  v_plan_rank := CASE v_subscription.plan_type
    WHEN 'free' THEN 0 WHEN 'pro' THEN 1 WHEN 'enterprise' THEN 2 ELSE -1
  END;
  IF v_plan_rank < 0 THEN
    RAISE EXCEPTION 'Your subscription plan is unsupported';
  END IF;

  SELECT id, name, plan_type, python_script_path, is_active
  INTO v_strategy
  FROM public.strategies
  WHERE id = p_strategy_id;

  IF NOT FOUND OR v_strategy.is_active IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'This strategy is unavailable or inactive';
  END IF;
  v_strategy_rank := CASE v_strategy.plan_type
    WHEN 'free' THEN 0 WHEN 'pro' THEN 1 WHEN 'enterprise' THEN 2 ELSE -1
  END;
  IF v_strategy_rank < 0 OR v_strategy_rank > v_plan_rank THEN
    RAISE EXCEPTION 'This strategy is not included in your current plan';
  END IF;
  IF v_strategy.python_script_path IS NULL OR v_strategy.python_script_path NOT IN (
    'hybrid_trading_bot_multiuser.py', 'intraday.py', 'structural_swing_pro.py'
  ) THEN
    RAISE EXCEPTION 'This strategy has no valid MT5 engine mapping';
  END IF;

  SELECT *
  INTO v_existing
  FROM public.user_strategies
  WHERE user_id = v_user_id AND strategy_id = p_strategy_id
  FOR UPDATE;

  IF FOUND THEN
    IF v_existing.is_running IS TRUE
       OR v_existing.status IN ('running', 'stopping') THEN
      RAISE EXCEPTION 'This strategy is already running or stopping';
    END IF;
    IF v_existing.status = 'starting'
       AND v_existing.start_reservation_consumed_at IS NOT NULL THEN
      RAISE EXCEPTION 'This strategy start was already dispatched; wait for worker reconciliation';
    END IF;
    IF v_existing.status = 'starting'
       AND v_existing.started_at IS NOT NULL
       AND v_existing.started_at > now() - interval '2 minutes' THEN
      RAISE EXCEPTION 'This strategy is already starting; wait for startup reconciliation';
    END IF;
  END IF;

  SELECT count(*)
  INTO v_active_count
  FROM public.user_strategies
  WHERE user_id = v_user_id
    AND strategy_id <> p_strategy_id
    AND (
      is_running IS TRUE
      OR status IN ('running', 'stopping', 'crashed')
      OR (
        status = 'starting'
        AND (
          start_reservation_consumed_at IS NOT NULL
          OR start_reservation_token IS NULL
          OR started_at IS NULL
          OR started_at > now() - interval '2 minutes'
        )
      )
    );

  IF v_active_count >= v_subscription.max_strategies THEN
    RAISE EXCEPTION 'Your plan allows % concurrent strategy(ies); % other strategy(ies) are active or transitioning',
      v_subscription.max_strategies, v_active_count;
  END IF;

  INSERT INTO public.user_strategies (
    user_id, strategy_id, mt5_account_id, mt5_account_snapshot, is_running, status, started_at,
    stopped_at, bot_pid, start_reservation_token, start_reservation_consumed_at
  )
  VALUES (
    v_user_id, p_strategy_id, v_mt5_account.id,
    jsonb_build_object(
      'account_name', v_mt5_account.account_name,
      'mt5_account', v_mt5_account.mt5_account,
      'mt5_server', v_mt5_account.mt5_server,
      'broker_name', v_mt5_account.broker_name
    ),
    false, 'starting', now(), NULL, NULL, v_reservation_token, NULL
  )
  ON CONFLICT (user_id, strategy_id)
  DO UPDATE SET
    mt5_account_id = EXCLUDED.mt5_account_id,
    mt5_account_snapshot = EXCLUDED.mt5_account_snapshot,
    is_running = false,
    status = 'starting',
    started_at = now(),
    stopped_at = NULL,
    bot_pid = NULL,
    start_reservation_token = EXCLUDED.start_reservation_token,
    start_reservation_consumed_at = NULL
  WHERE user_strategies.is_running IS NOT TRUE
    AND COALESCE(user_strategies.status, '') NOT IN ('running', 'stopping')
    AND (
      user_strategies.status IS DISTINCT FROM 'starting'
      OR user_strategies.started_at IS NULL
      OR user_strategies.started_at <= now() - interval '2 minutes'
    )
  RETURNING * INTO v_reserved;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'A strategy start is already in progress';
  END IF;

  RETURN jsonb_build_object(
    'id', v_reserved.id,
    'user_id', v_reserved.user_id,
    'strategy_id', v_reserved.strategy_id,
    'mt5_account_id', v_reserved.mt5_account_id,
    'mt5_account_snapshot', v_reserved.mt5_account_snapshot,
    'status', v_reserved.status,
    'started_at', v_reserved.started_at,
    'reservation_token', v_reserved.start_reservation_token
  );
END;
$function$;

CREATE OR REPLACE FUNCTION public.consume_strategy_start_reservation(
  p_strategy_id uuid,
  p_mt5_account_id uuid,
  p_reservation_token uuid
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $function$
DECLARE
  v_user_id uuid := auth.uid();
  v_account_id uuid;
  v_consumed boolean := false;
BEGIN
  IF v_user_id IS NULL OR p_strategy_id IS NULL
     OR p_mt5_account_id IS NULL OR p_reservation_token IS NULL THEN
    RETURN false;
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text, 0));

  -- Revalidate and lock the same primary account at token consumption. If a
  -- primary switch won the race after reservation, this start is not sent.
  SELECT id
  INTO v_account_id
  FROM public.user_mt5_accounts
  WHERE id = p_mt5_account_id
    AND user_id = v_user_id
    AND is_active IS TRUE
    AND is_primary IS TRUE
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN false;
  END IF;

  UPDATE public.user_strategies
  SET start_reservation_token = NULL,
      start_reservation_consumed_at = now()
  WHERE user_id = v_user_id
    AND strategy_id = p_strategy_id
    AND mt5_account_id = p_mt5_account_id
    AND start_reservation_token = p_reservation_token
    AND status = 'starting'
    AND is_running IS NOT TRUE
    AND started_at > now() - interval '5 minutes';

  v_consumed := FOUND;
  RETURN v_consumed;
END;
$function$;


-- Users may read their own strategy rows, but the account binding and
-- reservation fields are control-plane state. Only the SECURITY DEFINER RPC
-- or service-role operations may create/change them.
CREATE OR REPLACE FUNCTION public.protect_user_strategy_reservation_fields()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $function$
BEGIN
  IF current_user IN ('anon', 'authenticated') THEN
    IF TG_OP = 'INSERT' THEN
      IF NEW.mt5_account_id IS NOT NULL
         OR NEW.mt5_account_snapshot IS NOT NULL
         OR NEW.start_reservation_token IS NOT NULL
         OR NEW.start_reservation_consumed_at IS NOT NULL THEN
        RAISE EXCEPTION 'Strategy account binding and reservation fields are server-managed';
      END IF;
    ELSIF TG_OP = 'UPDATE' THEN
      IF NEW.mt5_account_id IS DISTINCT FROM OLD.mt5_account_id
         OR NEW.mt5_account_snapshot IS DISTINCT FROM OLD.mt5_account_snapshot
         OR NEW.start_reservation_token IS DISTINCT FROM OLD.start_reservation_token
         OR NEW.start_reservation_consumed_at IS DISTINCT FROM OLD.start_reservation_consumed_at THEN
        RAISE EXCEPTION 'Strategy account binding and reservation fields are server-managed';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS protect_user_strategy_reservation_fields
  ON public.user_strategies;
CREATE TRIGGER protect_user_strategy_reservation_fields
BEFORE INSERT OR UPDATE ON public.user_strategies
FOR EACH ROW
EXECUTE FUNCTION public.protect_user_strategy_reservation_fields();

REVOKE ALL ON FUNCTION public.reserve_strategy_slot(uuid, uuid) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.consume_strategy_start_reservation(uuid, uuid, uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.reserve_strategy_slot(uuid, uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.consume_strategy_start_reservation(uuid, uuid, uuid) TO authenticated;
