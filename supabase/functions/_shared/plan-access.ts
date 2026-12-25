import type { SupabaseClient } from "npm:@supabase/supabase-js@2";

type PlanRow = {
  plan_type: string;
  max_strategies: number;
  is_active: boolean;
};

type StrategyRow = {
  name: string;
  plan_type: string;
  python_script_path: string;
  is_active: boolean;
};

export type StrategyAccess = {
  planType: string;
  maxStrategies: number;
  strategyName: string;
  scriptPath: string;
};

const PLAN_RANK: Record<string, number> = {
  free: 0,
  pro: 1,
  enterprise: 2,
};

/**
 * Server-side subscription and strategy entitlement check.
 * This is deliberately shared by both start-trading-bot and trigger-bot:
 * invoking the lower-level Edge Function directly must not bypass plan gates.
 */
export async function assertStrategyAccess(
  client: SupabaseClient,
  userId: string,
  strategyId: string,
): Promise<StrategyAccess> {
  const { data: subscription, error: subscriptionError } = await client
    .from("user_subscriptions")
    .select("status, subscription_ends_at, trial_ends_at, plans(plan_type, max_strategies, is_active)")
    .eq("user_id", userId)
    .maybeSingle();

  if (subscriptionError) throw new Error("Unable to verify subscription: " + subscriptionError.message);
  if (!subscription) throw new Error("No subscription found. Please select a plan.");

  const plan = subscription.plans as PlanRow | null;
  if (!plan || !plan.is_active || !(plan.plan_type in PLAN_RANK)) {
    throw new Error("Your subscription plan is inactive or unsupported.");
  }

  const now = Date.now();
  if (subscription.status === "trial") {
    if (!subscription.trial_ends_at || new Date(subscription.trial_ends_at).getTime() <= now) {
      throw new Error("Your plan trial has expired. Please renew to start trading.");
    }
  } else if (subscription.status !== "active") {
    throw new Error("Your subscription is not active.");
  }

  if (
    subscription.subscription_ends_at &&
    new Date(subscription.subscription_ends_at).getTime() <= now
  ) {
    throw new Error("Your subscription has expired. Please renew to start trading.");
  }

  const { data: strategy, error: strategyError } = await client
    .from("strategies")
    .select("name, plan_type, python_script_path, is_active")
    .eq("id", strategyId)
    .maybeSingle();

  if (strategyError) throw new Error("Unable to verify strategy: " + strategyError.message);
  const selected = strategy as StrategyRow | null;
  if (!selected || !selected.is_active) {
    throw new Error("This strategy is unavailable or inactive.");
  }

  if (!(selected.plan_type in PLAN_RANK)) {
    throw new Error("This strategy has an unsupported plan requirement.");
  }
  if (PLAN_RANK[selected.plan_type] > PLAN_RANK[plan.plan_type]) {
    throw new Error("This strategy is not included in your current plan. Please upgrade.");
  }

  const allowedScripts = new Set([
    "hybrid_trading_bot_multiuser.py",
    "intraday.py",
    "structural_swing_pro.py",
  ]);
  if (!selected.python_script_path || !allowedScripts.has(selected.python_script_path)) {
    throw new Error("This strategy has no valid MT5 engine mapping. Please contact support.");
  }

  const maxStrategies = Number(plan.max_strategies);
  if (!Number.isFinite(maxStrategies)) {
    throw new Error("Your plan has an invalid strategy limit. Trading is blocked for safety.");
  }
  if (maxStrategies >= 0) {
    const { data: strategyStates, error: countError } = await client
      .from("user_strategies")
      .select("id, is_running, status, started_at, start_reservation_token, start_reservation_consumed_at")
      .eq("user_id", userId)
      .neq("strategy_id", strategyId);

    if (countError) throw new Error("Unable to verify active strategy limit: " + countError.message);
    const staleStartCutoff = now - 120_000;
    const activeCount = (strategyStates ?? []).filter((row) => {
      if (row.is_running || row.status === "running" || row.status === "stopping" || row.status === "crashed") return true;
      if (row.status !== "starting") return false;
      // A consumed reservation may already have reached the worker, so keep
      // counting it until heartbeat/operator reconciliation changes status.
      if (row.start_reservation_consumed_at || !row.start_reservation_token || !row.started_at) return true;
      // Only an unconsumed reservation can expire automatically after two
      // minutes; it is safe to retry because no worker dispatch was authorized.
      return new Date(row.started_at).getTime() > staleStartCutoff;
    }).length;
    if (activeCount >= maxStrategies) {
      throw new Error(`Your ${plan.plan_type} plan allows ${maxStrategies} concurrent strategy(ies). Stop another bot or upgrade your plan.`);
    }
  }

  return {
    planType: plan.plan_type,
    maxStrategies,
    strategyName: selected.name,
    scriptPath: selected.python_script_path,
  };
}
