"""Static contract checks for plan selection and authenticated checkout."""
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[2]
PRICING = (REPO / "src/components/landing/PricingSection.tsx").read_text(encoding="utf-8")
PRICING_PAGE = (REPO / "src/pages/Pricing.tsx").read_text(encoding="utf-8")
SUBSCRIPTIONS = (REPO / "src/components/dashboard/SubscriptionManager.tsx").read_text(encoding="utf-8")
RAZORPAY_UI = (REPO / "src/components/payment/RazorpayDialog.tsx").read_text(encoding="utf-8")
CREATE_ORDER = (REPO / "supabase/functions/create-razorpay-order/index.ts").read_text(encoding="utf-8")
NOSCRIPT = (REPO / "index.html").read_text(encoding="utf-8")


def test_pricing_links_preserve_template_interpolation_and_plan_names():
    assert "${plan.name.toLowerCase().replace(' ', '-')}" in PRICING
    assert "₹{plan.name" not in PRICING
    assert "₹{plan.popular" not in PRICING


def test_signed_in_users_are_not_sent_through_signup_again():
    assert 'navigate("/dashboard", { replace: true })' in PRICING_PAGE
    assert "SignupDialog" in PRICING_PAGE


def test_dashboard_upgrade_uses_razorpay_checkout_for_existing_user():
    assert "RazorpayDialog" in SUBSCRIPTIONS
    assert "setSelectedPlan(plan)" in SUBSCRIPTIONS
    assert "userId={userId}" in SUBSCRIPTIONS
    assert "create-razorpay-order" in RAZORPAY_UI
    assert "verify-razorpay-payment" in RAZORPAY_UI


def test_razorpay_order_uses_active_paid_plan_price_from_database():
    assert "plan.is_active" in CREATE_ORDER
    assert "plan.plan_type === 'free'" in CREATE_ORDER
    assert "expectedAmount" in CREATE_ORDER


def test_noscript_prices_and_claims_do_not_conflict_with_plan_catalogue():
    assert "₹9,999" not in NOSCRIPT
    assert "₹49,999" not in NOSCRIPT
    assert "thousands of successful traders" not in NOSCRIPT
    assert "Backtested strategies with verified results" not in NOSCRIPT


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
