"""Demo-only MT5 startup gate tests for forward-testing preparation."""
import os
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import risk_limits


def test_demo_account_is_allowed_by_default(monkeypatch):
    monkeypatch.delenv("TRADEBOTX_ALLOW_LIVE_TRADING", raising=False)
    ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=0))
    assert ok
    assert "demo" in reason.lower()


def test_real_account_is_rejected_by_default(monkeypatch):
    monkeypatch.delenv("TRADEBOTX_ALLOW_LIVE_TRADING", raising=False)
    ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=2))
    assert not ok
    assert "real" in reason.lower()


def test_contest_account_is_not_mistaken_for_demo(monkeypatch):
    monkeypatch.delenv("TRADEBOTX_ALLOW_LIVE_TRADING", raising=False)
    ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=1))
    assert not ok
    assert "contest" in reason.lower()


def test_missing_account_metadata_fails_closed(monkeypatch):
    monkeypatch.delenv("TRADEBOTX_ALLOW_LIVE_TRADING", raising=False)
    assert risk_limits.validate_demo_account(None)[0] is False
    assert risk_limits.validate_demo_account(SimpleNamespace(login=123))[0] is False
    assert risk_limits.validate_demo_account(SimpleNamespace(trade_mode="unknown"))[0] is False


def test_live_account_requires_explicit_operator_override(monkeypatch):
    monkeypatch.setenv("TRADEBOTX_ALLOW_LIVE_TRADING", "1")
    ok, reason = risk_limits.validate_demo_account(SimpleNamespace(trade_mode=2))
    assert ok
    assert "explicitly enabled" in reason


def test_all_mt5_engines_apply_demo_gate_during_initialization():
    for filename in (
        "hybrid_trading_bot_multiuser.py",
        "intraday.py",
        "structural_swing_pro.py",
    ):
        source = (ROOT / filename).read_text(encoding="utf-8")
        assert "risk_limits.validate_demo_account(account_info)" in source, filename
        assert "[DEMO SAFETY]" in source, filename
