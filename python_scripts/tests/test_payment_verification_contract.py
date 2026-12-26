"""Static release-contract checks for Razorpay verification."""
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[2]
VERIFY = (REPO / "supabase/functions/verify-razorpay-payment/index.ts").read_text(encoding="utf-8")
CREATE = (REPO / "supabase/functions/create-razorpay-order/index.ts").read_text(encoding="utf-8")
MIGRATION = (REPO / "supabase/migrations/20261225100000_atomic_razorpay_subscription_activation.sql").read_text(encoding="utf-8")


def test_order_and_payment_are_retrieved_from_razorpay():
    assert "/v1/orders/" in VERIFY
    assert "/v1/payments/" in VERIFY
    assert "order.status !== 'paid'" in VERIFY
    assert "payment.status !== 'captured'" in VERIFY
    assert "payment.captured !== true" in VERIFY


def test_razorpay_order_notes_bind_payment_to_user_and_plan():
    assert "order.notes?.user_id !== userId" in VERIFY
    assert "order.notes?.plan_id !== planId" in VERIFY
    assert "notes: {" in CREATE
    assert "plan_id: planId" in CREATE
    assert "user_id: userId" in CREATE
    assert "plan.is_active" in CREATE
    assert "plan.plan_type === 'free'" in CREATE


def test_payment_amount_and_currency_are_checked_server_side():
    assert "order.amount !== expectedAmount" in VERIFY
    assert "payment.amount !== expectedAmount" in VERIFY
    assert "order.currency !== 'INR'" in VERIFY
    assert "payment.currency !== 'INR'" in VERIFY


def test_payment_record_and_plan_activation_are_atomic_and_idempotent():
    assert "apply_verified_razorpay_payment" in VERIFY
    assert "ON CONFLICT DO NOTHING" in MIGRATION
    assert "CREATE UNIQUE INDEX IF NOT EXISTS payment_history_razorpay_payment_id_uidx" in MIGRATION
    assert "UPDATE public.user_subscriptions" in MIGRATION
    assert "SET plan_id = p_plan_id" in MIGRATION
    assert "RETURN FALSE" in MIGRATION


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
