"""Demo-only MT5 account gate tests for forward-testing preparation."""
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import risk_limits

def test_demo_account_is_allowed_by_default():
    ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=0))
    assert ok
    assert "demo" in reason.lower()

def test_real_account_is_rejected_even_with_environment_override(monkeypatch=None):
    import os
    os.environ["TRADEBOTX_ALLOW_LIVE_TRADING"] = "1"
    try:
        ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=2))
        assert ok is False
        assert "real" in reason.lower()
    finally:
        os.environ.pop("TRADEBOTX_ALLOW_LIVE_TRADING", None)

def test_contest_account_is_rejected():
    ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=1))
    assert not ok
    assert "contest" in reason.lower()

def test_missing_account_metadata_fails_closed():
    assert risk_limits.validate_demo_account(None)[0] is False
    assert risk_limits.validate_demo_account(SimpleNamespace(login=123))[0] is False
    assert risk_limits.validate_demo_account(SimpleNamespace(trade_mode="unknown"))[0] is False

def test_all_engines_check_mode_at_startup_and_during_runtime():
    for filename in ("hybrid_trading_bot_multiuser.py", "intraday.py", "structural_swing_pro.py"):
        source = (ROOT / filename).read_text(encoding="utf-8")
        assert source.count("risk_limits.validate_demo_account(account_info)") >= 2
        assert "[DEMO SAFETY]" in source
        assert "Runtime account-mode change detected" in source

def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    failures = []
    for test in tests:
        try:
            test()
            print("PASS:", test.__name__)
        except Exception as exc:
            failures.append((test.__name__, exc))
            print("FAIL:", test.__name__, type(exc).__name__, exc)
    print(len(tests) - len(failures), "passed,", len(failures), "failed")
    return 1 if failures else 0

if __name__ == "__main__":
    raise SystemExit(main())
