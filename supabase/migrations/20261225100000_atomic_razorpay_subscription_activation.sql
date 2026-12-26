-- Atomically record a verified Razorpay payment and activate the purchased
-- subscription. This prevents a successful payment-history insert from
-- permanently blocking a retry when subscription activation fails.

-- Idempotency depends on a database-enforced unique payment identifier.
-- Historical duplicates must be reconciled before this migration can apply;
-- do not silently delete or choose one of them.
CREATE UNIQUE INDEX IF NOT EXISTS payment_history_razorpay_payment_id_uidx
  ON public.payment_history (razorpay_payment_id)
  WHERE razorpay_payment_id IS NOT NULL AND razorpay_payment_id <> '';

CREATE OR REPLACE FUNCTION public.apply_verified_razorpay_payment(
  p_user_id UUID,
  p_plan_id UUID,
  p_amount NUMERIC,
  p_razorpay_order_id TEXT,
  p_razorpay_payment_id TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
  existing_user_id UUID;
  existing_plan_id UUID;
  existing_order_id TEXT;
  inserted_payment_id UUID;
BEGIN
  IF p_user_id IS NULL OR p_plan_id IS NULL
     OR p_amount IS NULL OR p_amount <= 0
     OR p_razorpay_order_id IS NULL OR p_razorpay_order_id = ''
     OR p_razorpay_payment_id IS NULL OR p_razorpay_payment_id = '' THEN
    RAISE EXCEPTION 'Invalid verified payment parameters';
  END IF;

  SELECT user_id, plan_id, razorpay_order_id
    INTO existing_user_id, existing_plan_id, existing_order_id
  FROM public.payment_history
  WHERE razorpay_payment_id = p_razorpay_payment_id
  FOR UPDATE;

  IF FOUND THEN
    IF existing_user_id <> p_user_id
       OR existing_plan_id IS DISTINCT FROM p_plan_id
       OR existing_order_id IS DISTINCT FROM p_razorpay_order_id THEN
      RAISE EXCEPTION 'Payment identifier is already associated with a different transaction';
    END IF;
    RETURN FALSE;
  END IF;

  INSERT INTO public.payment_history (
    user_id, plan_id, amount, currency, status,
    razorpay_order_id, razorpay_payment_id, description
  )
  VALUES (
    p_user_id, p_plan_id, p_amount, 'INR', 'completed',
    p_razorpay_order_id, p_razorpay_payment_id, 'Subscription payment'
  )
  ON CONFLICT DO NOTHING
  RETURNING id INTO inserted_payment_id;

  IF inserted_payment_id IS NULL THEN
    SELECT user_id, plan_id, razorpay_order_id
      INTO existing_user_id, existing_plan_id, existing_order_id
    FROM public.payment_history
    WHERE razorpay_payment_id = p_razorpay_payment_id;

    IF existing_user_id <> p_user_id
       OR existing_plan_id IS DISTINCT FROM p_plan_id
       OR existing_order_id IS DISTINCT FROM p_razorpay_order_id THEN
      RAISE EXCEPTION 'Payment identifier is already associated with a different transaction';
    END IF;
    RETURN FALSE;
  END IF;

  UPDATE public.user_subscriptions
  SET plan_id = p_plan_id,
      status = 'active',
      trial_ends_at = NULL,
      subscription_ends_at = NOW() + INTERVAL '30 days',
      updated_at = NOW()
  WHERE user_id = p_user_id;

  IF NOT FOUND THEN
    INSERT INTO public.user_subscriptions (
      user_id, plan_id, status, trial_ends_at, subscription_ends_at
    )
    VALUES (
      p_user_id, p_plan_id, 'active', NULL, NOW() + INTERVAL '30 days'
    );
  END IF;

  RETURN TRUE;
END;
$function$;

REVOKE ALL ON FUNCTION public.apply_verified_razorpay_payment(UUID, UUID, NUMERIC, TEXT, TEXT)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.apply_verified_razorpay_payment(UUID, UUID, NUMERIC, TEXT, TEXT)
  TO service_role;
