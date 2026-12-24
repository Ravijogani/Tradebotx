"""Unit tests for fail-closed MT5 execution result classification/reconciliation."""
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from execution_reconciliation import (
    ExecutionStatus,
    classify_market_order_result,
    reconcile_market_order_position,
    read_execution_latch,
    write_execution_latch,
)


class FakeMT5:
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_REJECT = 10006

    def __init__(self, deals=None, positions=None, raise_history=False, raise_positions=False):
        self.deals = deals
        self.positions = positions
        self.raise_history = raise_history
        self.raise_positions = raise_positions

    def history_deals_get(self, ticket):
        if self.raise_history:
            raise RuntimeError("history unavailable")
        return self.deals

    def positions_get(self, ticket):
        if self.raise_positions:
            raise RuntimeError("positions unavailable")
        return self.positions


def test_null_result_is_unknown():
    outcome = classify_market_order_result(None, FakeMT5())
    assert outcome.status == ExecutionStatus.UNKNOWN


def test_rejected_result_is_not_a_fill():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=FakeMT5.TRADE_RETCODE_REJECT, order=0, deal=0), FakeMT5()
    )
    assert outcome.status == ExecutionStatus.REJECTED
    assert outcome.position_ticket is None


def test_timeout_or_unknown_retcode_is_not_a_clean_rejection():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10012, order=511, deal=0), FakeMT5()
    )
    assert outcome.status == ExecutionStatus.UNKNOWN


def test_full_fill_requires_deal_identity():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=501, deal=701, volume=0.2, price=1.25),
        FakeMT5(),
    )
    assert outcome.status == ExecutionStatus.FILLED
    assert outcome.order_ticket == 501
    assert outcome.deal_ticket == 701
    assert outcome.position_ticket is None


def test_partial_fill_is_explicit():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10010, order=502, deal=702, volume=0.07, price=1.26),
        FakeMT5(),
    )
    assert outcome.status == ExecutionStatus.PARTIALLY_FILLED
    assert outcome.filled_volume == 0.07


def test_fill_without_valid_execution_price_is_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=512, deal=712, volume=0.1, price=0.0),
        FakeMT5(),
    )
    assert outcome.status == ExecutionStatus.UNRECONCILED


def test_fill_without_deal_is_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=503, deal=0, volume=0.1, price=1.2),
        FakeMT5(),
    )
    assert outcome.status == ExecutionStatus.UNRECONCILED


def test_fill_with_invalid_volume_is_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=503, deal=703, volume=float("nan"), price=1.2),
        FakeMT5(),
    )
    assert outcome.status == ExecutionStatus.UNRECONCILED


def test_exact_deal_position_mapping_succeeds():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=504, deal=704, volume=0.1, price=1.2),
        FakeMT5(),
    )
    mt5 = FakeMT5(
        deals=[SimpleNamespace(position_id=804)],
        positions=[SimpleNamespace(ticket=804, symbol="EURUSD", magic=1234, volume=0.1)],
    )
    reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
    assert reconciled.status == ExecutionStatus.FILLED
    assert reconciled.position_ticket == 804


def test_missing_history_is_unreconciled_not_guessed_by_symbol():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=505, deal=705, volume=0.1, price=1.2),
        FakeMT5(),
    )
    mt5 = FakeMT5(
        deals=None,
        positions=[SimpleNamespace(ticket=805, symbol="EURUSD", magic=1234, volume=0.1)],
    )
    reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
    assert reconciled.status == ExecutionStatus.UNRECONCILED
    assert reconciled.position_ticket is None


def test_delayed_position_visibility_is_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10010, order=506, deal=706, volume=0.04, price=1.2),
        FakeMT5(),
    )
    mt5 = FakeMT5(deals=[SimpleNamespace(position_id=806)], positions=None)
    reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
    assert reconciled.status == ExecutionStatus.UNRECONCILED


def test_multiple_deal_rows_are_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=507, deal=707, volume=0.1, price=1.2),
        FakeMT5(),
    )
    mt5 = FakeMT5(
        deals=[SimpleNamespace(position_id=807), SimpleNamespace(position_id=808)],
        positions=[SimpleNamespace(ticket=807, symbol="EURUSD", magic=1234, volume=0.1)],
    )
    reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
    assert reconciled.status == ExecutionStatus.UNRECONCILED


def test_wrong_symbol_or_magic_is_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=508, deal=708, volume=0.1, price=1.2),
        FakeMT5(),
    )
    for symbol, magic in (("GBPUSD", 1234), ("EURUSD", 9999)):
        mt5 = FakeMT5(
            deals=[SimpleNamespace(position_id=808)],
            positions=[SimpleNamespace(ticket=808, symbol=symbol, magic=magic, volume=0.1)],
        )
        reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
        assert reconciled.status == ExecutionStatus.UNRECONCILED
        assert reconciled.position_ticket is None


def test_live_volume_below_fill_is_unreconciled():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10010, order=509, deal=709, volume=0.08, price=1.2),
        FakeMT5(),
    )
    mt5 = FakeMT5(
        deals=[SimpleNamespace(position_id=809)],
        positions=[SimpleNamespace(ticket=809, symbol="EURUSD", magic=1234, volume=0.03)],
    )
    reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
    assert reconciled.status == ExecutionStatus.UNRECONCILED


def test_position_lookup_exception_fails_closed():
    outcome = classify_market_order_result(
        SimpleNamespace(retcode=10009, order=510, deal=710, volume=0.1, price=1.2),
        FakeMT5(),
    )
    mt5 = FakeMT5(deals=[SimpleNamespace(position_id=810)], raise_positions=True)
    reconciled = reconcile_market_order_position(mt5, outcome, "EURUSD", 1234)
    assert reconciled.status == ExecutionStatus.UNRECONCILED


def test_execution_latch_persists_and_is_account_scoped():
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        assert read_execution_latch(directory, 12345, "Demo-Server") is None
        assert write_execution_latch(
            directory, 12345, "Demo-Server", "EURUSD",
            "timeout after submit", 101, 202, 0.03
        )
        latch = read_execution_latch(directory, 12345, "Demo-Server")
        assert latch["status"] == "UNRESOLVED"
        assert latch["symbol"] == "EURUSD"
        assert latch["order_ticket"] == 101
        assert latch["deal_ticket"] == 202
        assert read_execution_latch(directory, 54321, "Demo-Server") is None


def test_corrupt_execution_latch_fails_closed():
    import tempfile
    from execution_reconciliation import execution_latch_path
    with tempfile.TemporaryDirectory() as directory:
        path = execution_latch_path(directory, 12345, "Demo-Server")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{corrupt")
        latch = read_execution_latch(directory, 12345, "Demo-Server")
        assert latch and latch["status"] == "UNRESOLVED"


def test_all_market_entry_engines_use_reconciliation_and_latch():
    for filename, signature in (
        ("hybrid_trading_bot_multiuser.py", "def place_ai_trade("),
        ("hybrid_trading_bot_multiuser.py", "def execute_aox_layer("),
        ("intraday.py", "def place_intraday_trade("),
        ("structural_swing_pro.py", "def place_swing_trade("),
    ):
        source = (ROOT / filename).read_text(encoding="utf-8")
        start = source.index(signature)
        next_def = source.find("\\ndef ", start + len(signature))
        body = source[start: next_def if next_def >= 0 else len(source)]
        assert "read_execution_latch(" in body, (filename, signature)
        assert "classify_market_order_result(" in body, (filename, signature)
        assert "reconcile_market_order_position(" in body, (filename, signature)


def test_swappy_pending_entry_obeys_account_execution_latch():
    source = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
    start = source.index("def place_swappy_pending_order(")
    next_def = source.find("\\ndef ", start + 10)
    body = source[start: next_def if next_def >= 0 else len(source)]
    assert "read_execution_latch(" in body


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
