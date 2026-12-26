-- Align database-level strategy visibility with the plan hierarchy enforced
-- by the bot-start Edge Functions. Pro inherits Free; Enterprise inherits Pro
-- and Free. Expired/cancelled subscriptions cannot browse gated strategies.
DROP POLICY IF EXISTS "Users can view strategies for their plan" ON public.strategies;

CREATE POLICY "Users can view strategies for their active plan"
  ON public.strategies FOR SELECT
  USING (
    is_active = true
    AND EXISTS (
      SELECT 1
      FROM public.user_subscriptions us
      JOIN public.plans p ON p.id = us.plan_id
      WHERE us.user_id = auth.uid()
        AND p.is_active = true
        AND us.status IN ('active', 'trial')
        AND (
          us.subscription_ends_at IS NULL
          OR us.subscription_ends_at > now()
        )
        AND (
          us.status <> 'trial'
          OR (us.trial_ends_at IS NOT NULL AND us.trial_ends_at > now())
        )
        AND (
          (p.plan_type = 'free' AND strategies.plan_type = 'free')
          OR (p.plan_type = 'pro' AND strategies.plan_type IN ('free', 'pro'))
          OR (p.plan_type = 'enterprise' AND strategies.plan_type IN ('free', 'pro', 'enterprise'))
        )
    )
  );
