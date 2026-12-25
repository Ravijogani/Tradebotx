"""Static contract checks for server-side plan/strategy entitlements."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parent
ACCESS = (REPO / "supabase/functions/_shared/plan-access.ts").read_text(encoding="utf-8")
START = (REPO / "supabase/functions/start-trading-bot/index.ts").read_text(encoding="utf-8")
TRIGGER = (REPO / "supabase/functions/trigger-bot/index.ts").read_text(encoding="utf-8")
STOP = (REPO / "supabase/functions/stop-trading-bot/index.ts").read_text(encoding="utf-8")
STRATEGY_UI = (REPO / "src/components/dashboard/StrategySelection.tsx").read_text(encoding="utf-8")
RLS = (REPO / "supabase/migrations/20261225090000_plan_entitlement_hierarchy_and_expiry.sql").read_text(encoding="utf-8")
RESERVATION = (REPO / "supabase/migrations/20261225130000_atomic_strategy_slot_reservations.sql").read_text(encoding="utf-8")
UI = (REPO / "src/components/dashboard/StrategySelection.tsx").read_text(encoding="utf-8")


def test_both_start_paths_enforce_shared_server_entitlements():
    assert 'assertStrategyAccess' in START
    assert 'assertStrategyAccess' in TRIGGER


def test_subscription_expiry_and_trial_expiry_are_checked():
    assert 'subscription.status === "trial"' in ACCESS
    assert 'subscription.trial_ends_at' in ACCESS
    assert 'subscription.subscription_ends_at' in ACCESS
    assert 'subscription.status !== "active"' in ACCESS


def test_plan_hierarchy_and_strategy_engine_allowlist_are_explicit():
    assert 'free: 0' in ACCESS
    assert 'pro: 1' in ACCESS
    assert 'enterprise: 2' in ACCESS
    assert '"hybrid_trading_bot_multiuser.py"' in ACCESS
    assert '"intraday.py"' in ACCESS
    assert '"structural_swing_pro.py"' in ACCESS


def test_concurrent_strategy_limit_is_checked_server_side():
    assert '.from("user_strategies")' in ACCESS
    assert 'start_reservation_token' in ACCESS
    assert 'start_reservation_consumed_at' in ACCESS
    assert 'activeCount >= maxStrategies' in ACCESS
    assert "pg_advisory_xact_lock" in RESERVATION
    assert "start_reservation_consumed_at IS NOT NULL" in RESERVATION


def test_rls_policy_inherits_lower_tier_strategy_catalogue_and_checks_expiry():
    assert "p.plan_type = 'pro' AND strategies.plan_type IN ('free', 'pro')" in RLS
    assert "p.plan_type = 'enterprise' AND strategies.plan_type IN ('free', 'pro', 'enterprise')" in RLS
    assert "us.subscription_ends_at > now()" in RLS
    assert "us.trial_ends_at > now()" in RLS


def test_dashboard_uses_the_same_plan_inheritance_order():
    assert 'const planOrder = ["free", "pro", "enterprise"] as const' in UI
    assert '.in("plan_type", allowedPlanTypes)' in UI


def test_free_plan_partner_broker_limit_is_enforced_by_worker_endpoint():
    assert "strategyAccess.planType === 'free'" in TRIGGER
    assert "['XM', 'Vantage', 'PepperStone']" in TRIGGER
    assert "Free plan requires an approved partner broker" in TRIGGER


def test_duplicate_start_requests_are_blocked_and_transitional_states_are_visible():
    # The former read-then-upsert check was race-prone. The database RPC now
    # serializes starts and rejects duplicate/transitioning strategy states.
    assert "reserve_strategy_slot" in START
    assert "start_reservation_token" in RESERVATION
    assert "already starting" in RESERVATION
    assert "isStrategyBusy" in STRATEGY_UI
    assert '"stopping"' in STRATEGY_UI
    assert "Starting" in STRATEGY_UI


def test_strategy_start_uses_database_owned_atomic_slot_reservation():
    assert "reserve_strategy_slot" in START
    assert "reservation_token" in START
    assert "reserve_strategy_slot" in RESERVATION
    assert "pg_advisory_xact_lock" in RESERVATION
    assert "count(*)" in RESERVATION
    assert "status IN ('running', 'stopping', 'crashed')" in RESERVATION
    assert "status = 'starting'" in RESERVATION
    assert "start_reservation_consumed_at IS NOT NULL" in RESERVATION
    assert "p.max_strategies" in RESERVATION
    assert "subscription_ends_at" in RESERVATION
    assert "trial_ends_at" in RESERVATION
    assert "p_mt5_account_id: mt5AccountId" in START
    assert "mt5_account_id uuid" in RESERVATION
    assert "public.user_mt5_accounts" in RESERVATION
    assert "is_primary IS TRUE" in RESERVATION
    assert "is_active IS TRUE" in RESERVATION
    assert "protect_user_strategy_reservation_fields" in RESERVATION
    assert "current_user IN ('anon', 'authenticated')" in RESERVATION
    assert "CREATE TRIGGER protect_user_strategy_reservation_fields" in RESERVATION
    assert RESERVATION.count("FOR UPDATE") >= 3
    assert "IF NOT FOUND THEN\n    RETURN false;" in RESERVATION


def test_trigger_requires_single_use_start_reservation():
    assert "reservationToken" in TRIGGER
    assert "consume_strategy_start_reservation" in TRIGGER
    assert "p_mt5_account_id: mt5AccountId" in TRIGGER
    assert "reservationConsumed !== true" in TRIGGER
    assert "start_reservation_token" in RESERVATION
    assert "start_reservation_consumed_at" in RESERVATION
    assert "start_reservation_token = p_reservation_token" in RESERVATION
    assert "already dispatched" in RESERVATION
    assert "REVOKE ALL ON FUNCTION public.reserve_strategy_slot(uuid, uuid) FROM PUBLIC, anon" in RESERVATION
    assert "GRANT EXECUTE ON FUNCTION public.reserve_strategy_slot(uuid, uuid) TO authenticated" in RESERVATION
    assert "REVOKE ALL ON FUNCTION public.consume_strategy_start_reservation(uuid, uuid, uuid) FROM PUBLIC, anon" in RESERVATION
    assert "GRANT EXECUTE ON FUNCTION public.consume_strategy_start_reservation(uuid, uuid, uuid) TO authenticated" in RESERVATION

def test_start_does_not_clear_reservation_on_ambiguous_trigger_failure():
    assert "preserving the start reservation for reconciliation" in START
    assert "Bot start outcome is uncertain" in START
    assert "status: 'stopped'" not in START
    assert "if (action === 'start' && !managerEndpoint)" in TRIGGER

def test_worker_transport_requires_https_before_any_secret_is_sent():
    assert "parsedManagerUrl.protocol !== 'https:'" in TRIGGER
    assert "parsedManagerUrl.username" in TRIGGER
    assert "parsedManagerUrl.password" in TRIGGER
    assert "fetch(managerEndpoint" in TRIGGER
    assert TRIGGER.index("parsedManagerUrl.protocol !== 'https:'") < TRIGGER.index(
        "consume_strategy_start_reservation"
    )
    assert "fetch(`${LIGHTSAIL_BOT_MANAGER_URL}/bot/${action}`" not in TRIGGER

def test_stop_endpoint_also_requires_https_before_sending_manager_secret():
    assert "parsedManagerUrl.protocol !== 'https:'" in STOP
    assert "parsedManagerUrl.username" in STOP
    assert "parsedManagerUrl.password" in STOP
    assert "fetch(stopEndpoint" in STOP
    assert STOP.index("parsedManagerUrl.protocol !== 'https:'") < STOP.index(
        "fetch(stopEndpoint"
    )
    assert "fetch(`${botManagerUrl}/bot/stop`" not in STOP


def main():
    tests = [value for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    failures = []
    for test in tests:
        try:
            test()
            print(f"PASS: {test.__name__}")
        except Exception as exc:
            failures.append((test.__name__, exc))
            print(f"FAIL: {test.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - len(failures)} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
