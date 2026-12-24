"""Regression tests for intraday adaptive sizing and validation side effects."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "intraday.py").read_text(encoding="utf-8")


def _function_body(source, signature, next_signature):
    start = source.index(signature)
    end = source.index(next_signature, start)
    return source[start:end]


def test_validation_reprojects_after_portfolio_and_confidence_tapers():
    body = _function_body(
        SOURCE,
        "def validate_trade_risk(",
        "\ndef ai_validate_intraday_trade(",
    )
    assert "effective_risk_target = risk_percent" in body
    assert "portfolio_manager.check_exposure_limits" in body
    assert "ConfidenceController.get_risk_multiplier" in body
    assert "symbol, entry_price, stop_loss, effective_risk_target" in body
    assert "signal['_validated_risk_percent'] = effective_risk_target" in body


def test_execution_uses_the_validated_effective_risk_target():
    body = _function_body(
        SOURCE,
        "def place_intraday_trade(",
        "\n# =============================================================================\n# POSITION MANAGEMENT",
    )
    assert "signal.get('_validated_risk_percent')" in body
    assert "actual_risk_percent > config.MAX_RISK_PER_TRADE_PERCENT" in body


def test_failed_validation_does_not_consume_narrative_stack_capacity():
    body = _function_body(
        SOURCE,
        "def validate_trade_risk(",
        "\ndef ai_validate_intraday_trade(",
    )
    assert "register_stack_trade" not in body


def test_narrative_stack_is_registered_only_after_confirmed_order():
    body = _function_body(
        SOURCE,
        "def place_intraday_trade(",
        "\n# =============================================================================\n# POSITION MANAGEMENT",
    )
    order_success = body.index("if result and result.retcode == mt5.TRADE_RETCODE_DONE:")
    stack_register = body.index("state.register_stack_trade(")
    assert stack_register > order_success


def test_daily_loss_projection_does_not_count_daily_profit_as_loss():
    body = _function_body(
        SOURCE,
        "def validate_trade_risk(",
        "\ndef ai_validate_intraday_trade(",
    )
    assert "max(0.0, -state.daily_pnl)" in body

def test_intraday_order_requires_successful_mt5_preflight():
    body = _function_body(
        SOURCE,
        "def place_intraday_trade(",
        "\n# =============================================================================\n# POSITION MANAGEMENT",
    )
    assert "check = mt5.order_check(request)" in body
    assert 'getattr(check, "retcode", None) != 0' in body
    assert body.index("mt5.order_check(request)") < body.index("mt5.order_send(request)")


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
    print(f"\\n{len(tests) - len(failures)} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
