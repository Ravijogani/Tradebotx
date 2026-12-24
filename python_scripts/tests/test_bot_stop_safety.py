"""Static regression checks for remote-stop truthfulness and independence."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
STOP_SOURCE = (ROOT.parent / "supabase/functions/stop-trading-bot/index.ts").read_text(encoding="utf-8")
TRIGGER_SOURCE = (ROOT.parent / "supabase/functions/trigger-bot/index.ts").read_text(encoding="utf-8")
ACCESS_SOURCE = (ROOT.parent / "supabase/functions/_shared/plan-access.ts").read_text(encoding="utf-8")


def test_stop_requires_remote_confirmation_before_database_state_change():
    remote_call = STOP_SOURCE.index("fetch(`${botManagerUrl}/bot/stop`,")
    database_stop = STOP_SOURCE.index("status: 'stopped'")
    assert remote_call < database_stop
    assert "Dashboard status was not changed" in STOP_SOURCE
    assert "status: 'stopped'" in STOP_SOURCE


def test_stop_does_not_require_mt5_password_decryption_or_setup_approval():
    stop_branch = TRIGGER_SOURCE.index("if (action === 'stop')")
    start_branch = TRIGGER_SOURCE.index("} else {", stop_branch)
    start_credentials = TRIGGER_SOURCE.index(".from('user_setup')", start_branch)
    assert stop_branch < start_credentials
    assert "decryptedPassword" in TRIGGER_SOURCE[start_credentials:]
    stop_config = TRIGGER_SOURCE[stop_branch:start_branch]
    assert "user_id: user.id" in stop_config
    assert "strategy_id: strategyId" in stop_config
    assert "mt5_password" not in stop_config


def test_missing_strategy_engine_mapping_fails_closed():
    assert "Strategy has no valid trading-engine mapping" in TRIGGER_SOURCE
    assert "strategy?.python_script_path || 'hybrid_trading_bot_multiuser.py'" not in TRIGGER_SOURCE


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
