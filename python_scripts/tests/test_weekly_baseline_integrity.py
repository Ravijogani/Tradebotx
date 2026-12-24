"""Corrupt weekly loss baselines must stop all trading engines."""
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import risk_limits

ENGINES = [
    "hybrid_trading_bot_multiuser.py",
    "intraday.py",
    "structural_swing_pro.py",
]


def _must_raise_baseline_error(call):
    try:
        call()
    except risk_limits.BaselineIntegrityError:
        return True
    return False


def test_missing_weekly_baseline_is_initialized_once():
    with tempfile.TemporaryDirectory() as folder:
        baseline, week = risk_limits.load_or_init_weekly_baseline(folder, 10000.0, "2099-W01")
        assert baseline == 10000.0
        again, _ = risk_limits.load_or_init_weekly_baseline(folder, 8500.0, "2099-W01")
        assert again == 10000.0


def test_corrupt_json_does_not_reset_weekly_loss_allowance():
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(risk_limits._weekly_baseline_path(folder))
        path.write_text("{corrupt json", encoding="utf-8")
        assert _must_raise_baseline_error(
            lambda: risk_limits.load_or_init_weekly_baseline(folder, 8000.0, "2099-W01")
        )


def test_invalid_baseline_values_fail_closed():
    for invalid in (0, -1, float("nan"), float("inf"), True, "10000", None):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(risk_limits._weekly_baseline_path(folder))
            path.write_text(json.dumps({"week": "2099-W01", "baseline": invalid}), encoding="utf-8")
            assert _must_raise_baseline_error(
                lambda: risk_limits.load_or_init_weekly_baseline(folder, 8000.0, "2099-W01")
            ), invalid


def test_new_week_rollover_requires_valid_previous_record():
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(risk_limits._weekly_baseline_path(folder))
        path.write_text(json.dumps({"week": "2098-W52", "baseline": 10000.0}), encoding="utf-8")
        new_baseline, new_week = risk_limits.load_or_init_weekly_baseline(folder, 9100.0, "2099-W01")
        assert new_baseline == 9100.0
        assert new_week == "2099-W01"


def test_all_engines_halt_on_weekly_baseline_integrity_failure():
    for filename in ENGINES:
        source = (ROOT / filename).read_text(encoding="utf-8")
        assert "except risk_limits.BaselineIntegrityError" in source, filename
        assert "[RISK HALT] Weekly baseline cannot be trusted" in source, filename
        assert "break" in source[source.index("except risk_limits.BaselineIntegrityError"):source.index("except risk_limits.BaselineIntegrityError") + 700]
    for filename in ("intraday.py", "structural_swing_pro.py"):
        source = (ROOT / filename).read_text(encoding="utf-8")
        assert "[RISK HALT] Durable daily equity baseline unavailable at startup" in source
        assert "Durable daily equity baseline unavailable; stopping" in source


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
