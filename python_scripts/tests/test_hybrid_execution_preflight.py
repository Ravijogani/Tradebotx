"""Ensure every self-executing hybrid strategy validates its broker request."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")


def _body(start, end):
    a = SOURCE.index(start)
    b = SOURCE.index(end, a)
    return SOURCE[a:b]


def test_aox_layers_preflight_before_order_send():
    body = _body("def execute_aox_layer(", "\ndef run_aox_layered_entry(")
    assert "mt5.order_check(request)" in body
    assert body.index("mt5.order_check(request)") < body.index("mt5.order_send(request)")


def test_swappy_pending_order_preflights_before_order_send():
    body = _body("def place_swappy_pending_order(", "\ndef check_swappy_expirations(")
    assert "mt5.order_check(request)" in body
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
