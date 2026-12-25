"""Broker-derived account-wide exposure gate tests; no live MT5 connection."""
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import risk_limits


class FakeMT5:
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    ORDER_TYPE_BUY_LIMIT = 2
    ORDER_TYPE_SELL_LIMIT = 3
    ORDER_TYPE_BUY_STOP = 4
    ORDER_TYPE_SELL_STOP = 5
    ORDER_TYPE_BUY_STOP_LIMIT = 6
    ORDER_TYPE_SELL_STOP_LIMIT = 7

    def __init__(self, positions=(), orders=(), equity=10000.0,
                 positions_none=False, orders_none=False, calc_none=False):
        self.positions = positions
        self.orders = orders
        self.equity = equity
        self.positions_none = positions_none
        self.orders_none = orders_none
        self.calc_none = calc_none

    def positions_get(self):
        return None if self.positions_none else tuple(self.positions)

    def orders_get(self):
        return None if self.orders_none else tuple(self.orders)

    def account_info(self):
        return SimpleNamespace(equity=self.equity)

    def order_calc_profit(self, side, symbol, volume, entry, stop):
        if self.calc_none:
            return None
        if side == self.ORDER_TYPE_BUY:
            return (stop - entry) * volume * 100000
        return (entry - stop) * volume * 100000


def position(symbol="EURUSD", side="BUY", volume=0.1, entry=1.1, stop=1.09):
    return SimpleNamespace(
        symbol=symbol,
        type=FakeMT5.POSITION_TYPE_BUY if side == "BUY" else FakeMT5.POSITION_TYPE_SELL,
        volume=volume, price_open=entry, sl=stop,
    )


def pending(symbol="EURUSD", side="BUY", volume=0.1, entry=1.1, stop=1.09):
    return SimpleNamespace(
        symbol=symbol,
        type=FakeMT5.ORDER_TYPE_BUY_LIMIT if side == "BUY" else FakeMT5.ORDER_TYPE_SELL_LIMIT,
        volume_current=volume, volume_initial=volume, price_open=entry, sl=stop,
    )


def gate(mt5, symbol="USDJPY", direction="BUY", incoming=1.0, slots=10, cap=5.0):
    return risk_limits.check_account_exposure(
        mt5, symbol, direction, incoming, slots, cap
    )


def test_empty_account_allows_valid_first_trade():
    ok, reason = gate(FakeMT5())
    assert ok, reason


def test_position_and_pending_order_snapshots_fail_closed():
    assert not gate(FakeMT5(positions_none=True))[0]
    assert not gate(FakeMT5(orders_none=True))[0]


def test_missing_stop_loss_fails_closed():
    bad = SimpleNamespace(
        symbol="EURUSD", type=FakeMT5.POSITION_TYPE_BUY,
        volume=0.1, price_open=1.1, sl=0.0,
    )
    ok, reason = gate(FakeMT5(positions=[bad]))
    assert not ok and "stop" in reason.lower(), reason


def test_broker_contract_calculation_failure_fails_closed():
    ok, reason = gate(FakeMT5(positions=[position()], calc_none=True))
    assert not ok and "risk calculation" in reason.lower(), reason


def test_pending_orders_consume_concurrency_slots():
    ok, reason = gate(FakeMT5(orders=[pending(), pending("GBPUSD")]), slots=2)
    assert not ok and "concurrent" in reason.lower(), reason


def test_open_risk_is_calculated_from_broker_stop_and_volume():
    # 0.1 lot EURUSD with a 100-pip stop is $100 risk on $10,000 = 1%.
    ok, reason = gate(FakeMT5(positions=[position()]), incoming=1.0, cap=1.5)
    assert not ok and "open-risk" in reason.lower(), reason


def test_pending_order_risk_is_included_in_account_budget():
    ok, reason = gate(FakeMT5(orders=[pending()]), incoming=1.0, cap=1.5)
    assert not ok and "open-risk" in reason.lower(), reason


def test_currency_concentration_includes_other_workers_positions():
    positions = [
        position("EURUSD", "BUY", volume=0.2, entry=1.1, stop=1.09),
        position("GBPUSD", "BUY", volume=0.2, entry=1.3, stop=1.29),
    ]
    ok, reason = gate(FakeMT5(positions=positions), symbol="AUDUSD", direction="BUY")
    assert not ok and "USD" in reason, reason


def test_currency_concentration_is_weighted_by_actual_stop_risk():
    # Tiny tickets each carry only 0.01% account risk; they must not be
    # treated as full 1.0-unit positions in the currency concentration cap.
    positions = [
        position("EURUSD", "BUY", volume=0.001, entry=1.1, stop=1.09),
        position("GBPUSD", "BUY", volume=0.001, entry=1.3, stop=1.29),
    ]
    ok, reason = gate(
        FakeMT5(positions=positions), symbol="AUDUSD",
        direction="BUY", incoming=0.5, cap=5.0
    )
    assert ok, reason


def test_unknown_position_or_order_direction_fails_closed():
    unknown_position = SimpleNamespace(
        symbol="EURUSD", type=99, volume=0.1, price_open=1.1, sl=1.09
    )
    unknown_order = SimpleNamespace(
        symbol="EURUSD", type=99, volume_current=0.1, price_open=1.1, sl=1.09
    )
    assert not gate(FakeMT5(positions=[unknown_position]))[0]
    assert not gate(FakeMT5(orders=[unknown_order]))[0]


def test_missing_account_equity_fails_closed():
    ok, reason = gate(FakeMT5(equity=0.0))
    assert not ok and "equity" in reason.lower(), reason

def test_all_primary_engines_use_the_shared_account_gate():
    functions = {
        "hybrid_trading_bot_multiuser.py": "place_ai_trade",
        "intraday.py": "place_intraday_trade",
        "structural_swing_pro.py": "place_swing_trade",
    }
    for filename, function_name in functions.items():
        source = (ROOT / filename).read_text(encoding="utf-8")
        tree = __import__("ast").parse(source)
        fn = next(
            node for node in tree.body
            if isinstance(node, __import__("ast").FunctionDef)
            and node.name == function_name
        )
        body = __import__("ast").get_source_segment(source, fn)
        assert "risk_limits.check_account_exposure(" in body, (
            f"{filename}: serialized entry function lacks in-lock account recheck"
        )
        decorator_names = {
            getattr(item, "id", None) for item in fn.decorator_list
        }
        assert "serialized_account_execution" in decorator_names, (
            f"{filename}: entry function is not serialized"
        )
    for filename in ("intraday.py", "structural_swing_pro.py"):
        source = (ROOT / filename).read_text(encoding="utf-8")
        assert "account_equity=account_equity" in source, filename


def test_intraday_rechecks_final_execution_time_risk():
    source = (ROOT / "intraday.py").read_text(encoding="utf-8")
    tree = __import__("ast").parse(source)
    fn = next(
        node for node in tree.body
        if isinstance(node, __import__("ast").FunctionDef)
        and node.name == "place_intraday_trade"
    )
    body = __import__("ast").get_source_segment(source, fn)
    gate_at = body.index("_account_ok, _account_reason = risk_limits.check_account_exposure(")
    assert body.index("actual_risk_percent") < gate_at
    assert "account_equity=account_equity" in body


if __name__ == "__main__":
    tests = [value for name, value in globals().copy().items()
             if name.startswith("test_") and callable(value)]
    failures = []
    for test in tests:
        try:
            test()
            print("PASS:", test.__name__)
        except Exception as exc:
            failures.append((test.__name__, exc))
            print("FAIL:", test.__name__, repr(exc))
    print(f"\n{len(tests) - len(failures)} passed, {len(failures)} failed")
    raise SystemExit(bool(failures))
