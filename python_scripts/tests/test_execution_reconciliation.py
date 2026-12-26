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
        next_def = source.find("\ndef ", start + len(signature))
        body = source[start: next_def if next_def >= 0 else len(source)]
        assert "read_execution_latch(" in body, (filename, signature)
        assert "classify_market_order_result(" in body, (filename, signature)
        assert "reconcile_market_order_position(" in body, (filename, signature)


def test_swappy_pending_entry_obeys_account_execution_latch():
    source = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
    start = source.index("def place_swappy_pending_order(")
    next_def = source.find("\ndef ", start + 10)
    body = source[start: next_def if next_def >= 0 else len(source)]
    assert "read_execution_latch(" in body






class FakePendingMT5:
    DEAL_ENTRY_IN = 0
    ORDER_STATE_CANCELED = 2
    ORDER_STATE_EXPIRED = 6
    ORDER_STATE_REJECTED = 5

    def __init__(self, deals=None, positions=None, orders=None):
        self.deals = deals
        self.positions = positions
        self.orders = orders

    def history_deals_get(self, date_from, date_to):
        return self.deals

    def history_orders_get(self, ticket):
        return self.orders

    def positions_get(self, ticket):
        return self.positions


def test_pending_order_maps_to_position_through_opening_deal_order_id():
    from execution_reconciliation import reconcile_pending_order_activation
    deal = SimpleNamespace(order=900, position_id=901, entry=0, symbol="EURUSD",
                           magic=1234, volume=0.08, price=1.2345)
    position = SimpleNamespace(ticket=901, symbol="EURUSD", magic=1234, volume=0.08)
    outcome = reconcile_pending_order_activation(
        FakePendingMT5(deals=[deal], positions=[position]), 900,
        "EURUSD", 1234, 0.10,
    )
    assert outcome.status == ExecutionStatus.PARTIALLY_FILLED
    assert outcome.order_ticket == 900
    assert outcome.position_ticket == 901
    assert outcome.filled_volume == 0.08
    assert outcome.fill_price == 1.2345


def test_pending_order_confirmed_expiry_is_not_latched_as_uncertain():
    from execution_reconciliation import reconcile_pending_order_activation
    order = SimpleNamespace(state=FakePendingMT5.ORDER_STATE_EXPIRED)
    outcome = reconcile_pending_order_activation(
        FakePendingMT5(deals=[], orders=[order]), 900,
        "EURUSD", 1234, 0.10,
    )
    assert outcome.status == ExecutionStatus.REJECTED


def test_pending_order_missing_history_remains_unreconciled():
    from execution_reconciliation import reconcile_pending_order_activation
    outcome = reconcile_pending_order_activation(
        FakePendingMT5(deals=None, orders=None), 900,
        "EURUSD", 1234, 0.10,
    )
    assert outcome.status == ExecutionStatus.UNRECONCILED


def test_pending_order_rejects_wrong_symbol_magic_and_position_mismatch():
    from execution_reconciliation import reconcile_pending_order_activation
    good_deal = SimpleNamespace(order=900, position_id=901, entry=0, symbol="EURUSD",
                                magic=1234, volume=0.10, price=1.2345)
    for deal in (
        SimpleNamespace(**{**good_deal.__dict__, "symbol":"GBPUSD"}),
        SimpleNamespace(**{**good_deal.__dict__, "magic":9999}),
    ):
        position = SimpleNamespace(ticket=901, symbol="EURUSD", magic=1234, volume=0.10)
        outcome = reconcile_pending_order_activation(
            FakePendingMT5(deals=[deal], positions=[position]), 900,
            "EURUSD", 1234, 0.10,
        )
        assert outcome.status == ExecutionStatus.UNRECONCILED


def test_pending_order_requires_exact_live_position_and_sufficient_volume():
    from execution_reconciliation import reconcile_pending_order_activation
    deal = SimpleNamespace(order=900, position_id=901, entry=0, symbol="EURUSD",
                           magic=1234, volume=0.10, price=1.2345)
    for position in (
        SimpleNamespace(ticket=902, symbol="EURUSD", magic=1234, volume=0.10),
        SimpleNamespace(ticket=901, symbol="EURUSD", magic=1234, volume=0.05),
    ):
        outcome = reconcile_pending_order_activation(
            FakePendingMT5(deals=[deal], positions=[position]), 900,
            "EURUSD", 1234, 0.10,
        )
        assert outcome.status == ExecutionStatus.UNRECONCILED


def test_account_execution_guard_serializes_same_account_across_threads():
    import tempfile
    import threading
    import time
    from execution_reconciliation import account_execution_guard
    with tempfile.TemporaryDirectory() as lock_root:
        entered, first_inside, release_first = [], threading.Event(), threading.Event()
        def first():
            with account_execution_guard(lock_root, 12345, "Demo-Server"):
                entered.append("first")
                first_inside.set()
                release_first.wait(2)
        def second():
            first_inside.wait(2)
            with account_execution_guard(lock_root, 12345, "Demo-Server"):
                entered.append("second")
        t1, t2 = threading.Thread(target=first), threading.Thread(target=second)
        t1.start(); t2.start()
        assert first_inside.wait(2)
        time.sleep(0.1)
        assert entered == ["first"]
        release_first.set()
        t1.join(3); t2.join(3)
        assert not t1.is_alive() and not t2.is_alive()
        assert entered == ["first", "second"]


def test_account_execution_guard_is_reentrant_for_same_thread():
    import tempfile
    from execution_reconciliation import account_execution_guard
    with tempfile.TemporaryDirectory() as lock_root:
        with account_execution_guard(lock_root, 12345, "Demo-Server"):
            with account_execution_guard(lock_root, 12345, "Demo-Server"):
                pass


def test_account_execution_guard_fails_closed_without_identity():
    import tempfile
    from execution_reconciliation import account_execution_guard
    with tempfile.TemporaryDirectory() as lock_root:
        try:
            with account_execution_guard(lock_root, None, "Demo-Server"):
                raise AssertionError("missing account identity unexpectedly acquired lock")
        except RuntimeError:
            pass


def test_intraday_and_swing_full_close_paths_use_broker_reconciliation():
    for filename in ("intraday.py", "structural_swing_pro.py"):
        source = (ROOT / filename).read_text(encoding="utf-8")
        start = source.index("def close_position(")
        next_def = source.find("\ndef ", start + 10)
        body = source[start: next_def if next_def >= 0 else len(source)]
        assert "reconcile_close_order_result(" in body, filename
        assert "write_execution_latch(" in body, filename
        assert "@serialized_account_execution" in source[max(0, start - 50):start], filename


def test_hybrid_partial_close_uses_broker_reconciliation_and_latch():
    source = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
    start = source.index("def close_partial_position(")
    next_def = source.find("\ndef ", start + 10)
    body = source[start: next_def if next_def >= 0 else len(source)]
    assert "reconcile_close_order_result(" in body
    assert "write_execution_latch(" in body
    assert "@serialized_account_execution" in source[max(0, start - 50):start]


def test_hybrid_close_sync_waits_for_broker_absence_and_aggregates_close_deals():
    source = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
    start = source.index("def update_closed_trades():")
    end = source.index("\ndef analyze_loss_with_ai", start)
    body = source[start:end]
    assert "positions_get(ticket=ticket)" in body
    assert "live_position is None or len(live_position) > 0" in body
    assert "history_deals_get(position=ticket)" in body
    assert "sum(float(getattr(item, \"profit\"" in body


def test_hybrid_managed_full_exits_route_through_safe_close_helper():
    source = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
    helper_start = source.index("def close_position_safely(")
    helper_end = source.find("\ndef ", helper_start + 10)
    helper = source[helper_start: helper_end if helper_end >= 0 else len(source)]
    assert "reconcile_close_order_result(" in helper
    assert "write_execution_latch(" in helper
    assert "@serialized_account_execution" in source[max(0, helper_start - 50):helper_start]

    manage_start = source.index("def manage_all_positions():")
    manage_end = source.find("\ndef ", manage_start + 10)
    manage = source[manage_start: manage_end if manage_end >= 0 else len(source)]
    assert "close_position_safely(pos, \"ExitEng_Exit\")" in manage
    assert "close_position_safely(pos, \"DecEngV2_Exit\")" in manage
    assert "close_position_safely(_pos, \"SpikeGuard_Exit\")" in manage
    assert "mt5.order_send(" not in manage


class FakeProtectionMT5:
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_NO_CHANGES = 10025
    TRADE_RETCODE_REJECT = 10006

    def __init__(self, positions=None, raise_positions=False):
        self.positions = positions
        self.raise_positions = raise_positions

    def positions_get(self, ticket):
        if self.raise_positions:
            raise RuntimeError("position read failed")
        return self.positions


def _protection_position(sl=1.2, tp=1.3, ticket=200, symbol="EURUSD", magic=1234):
    return SimpleNamespace(ticket=ticket, symbol=symbol, magic=magic, sl=sl, tp=tp)


def test_protection_reconciliation_confirms_requested_broker_state():
    from execution_reconciliation import reconcile_position_protection
    outcome = reconcile_position_protection(
        FakeProtectionMT5([_protection_position(sl=1.21, tp=1.31)]),
        SimpleNamespace(retcode=10009), 200, "EURUSD", 1234,
        desired_sl=1.21, desired_tp=1.31, previous_sl=1.2, previous_tp=1.3,
    )
    assert outcome.status == ExecutionStatus.FILLED


def test_protection_reconciliation_confirms_no_changes_when_already_desired():
    from execution_reconciliation import reconcile_position_protection
    outcome = reconcile_position_protection(
        FakeProtectionMT5([_protection_position(sl=1.2, tp=1.3)]),
        SimpleNamespace(retcode=10025), 200, "EURUSD", 1234,
        desired_sl=1.2, desired_tp=1.3, previous_sl=1.2, previous_tp=1.3,
    )
    assert outcome.status == ExecutionStatus.FILLED


def test_protection_reconciliation_marks_ambiguous_but_unchanged_state_retryable():
    from execution_reconciliation import reconcile_position_protection
    outcome = reconcile_position_protection(
        FakeProtectionMT5([_protection_position(sl=1.2, tp=1.3)]),
        None, 200, "EURUSD", 1234,
        desired_sl=1.21, desired_tp=1.31, previous_sl=1.2, previous_tp=1.3,
    )
    assert outcome.status == ExecutionStatus.NOT_APPLIED


def test_protection_reconciliation_latches_unexpected_or_unavailable_state():
    from execution_reconciliation import reconcile_position_protection
    mismatch = reconcile_position_protection(
        FakeProtectionMT5([_protection_position(sl=1.205, tp=1.3)]),
        None, 200, "EURUSD", 1234,
        desired_sl=1.21, desired_tp=1.31, previous_sl=1.2, previous_tp=1.3,
    )
    unavailable = reconcile_position_protection(
        FakeProtectionMT5(None), None, 200, "EURUSD", 1234,
        desired_sl=1.21, desired_tp=1.31, previous_sl=1.2, previous_tp=1.3,
    )
    assert mismatch.status == ExecutionStatus.UNRECONCILED
    assert unavailable.status == ExecutionStatus.UNRECONCILED


def test_protection_reconciliation_rejects_wrong_position_identity():
    from execution_reconciliation import reconcile_position_protection
    outcome = reconcile_position_protection(
        FakeProtectionMT5([_protection_position(ticket=201)]),
        SimpleNamespace(retcode=10009), 200, "EURUSD", 1234,
        desired_sl=1.21, desired_tp=1.31, previous_sl=1.2, previous_tp=1.3,
    )
    assert outcome.status == ExecutionStatus.UNRECONCILED


def test_protection_reconciliation_respects_explicit_broker_rejection():
    from execution_reconciliation import reconcile_position_protection
    outcome = reconcile_position_protection(
        FakeProtectionMT5([_protection_position(sl=1.2, tp=1.3)]),
        SimpleNamespace(retcode=10006), 200, "EURUSD", 1234,
        desired_sl=1.21, desired_tp=1.31, previous_sl=1.2, previous_tp=1.3,
    )
    assert outcome.status == ExecutionStatus.REJECTED


def test_all_integrated_sl_tp_modifiers_verify_broker_state_and_latch():
    for filename, signature in (
        ("hybrid_trading_bot_multiuser.py", "def modify_position("),
        ("intraday.py", "def modify_position_sl("),
        ("structural_swing_pro.py", "def modify_position_sl("),
    ):
        source = (ROOT / filename).read_text(encoding="utf-8")
        start = source.index(signature)
        next_def = source.find("\ndef ", start + 10)
        body = source[start: next_def if next_def >= 0 else len(source)]
        assert "reconcile_position_protection(" in body, filename
        assert "write_execution_latch(" in body, filename
        assert "@serialized_account_execution" in source[max(0, start - 50):start], filename


def test_intraday_partial_close_uses_shared_close_reconciliation():
    source = (ROOT / "intraday.py").read_text(encoding="utf-8")
    start = source.index("def close_intraday_partial_position(")
    end = source.find("\ndef ", start + 10)
    body = source[start: end if end >= 0 else len(source)]
    assert "reconcile_close_order_result(" in body
    assert "write_execution_latch(" in body
    assert "@serialized_account_execution" in source[max(0, start - 50):start]
    assert "close_intraday_partial_position(pos, close_half_volume)" in source


def test_swappy_and_weekend_pending_order_cancellation_reconcile_activation_races():
    source = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
    start = source.index("def order_delete_compat(")
    end = source.find("\ndef ", start + 10)
    cancel = source[start: end if end >= 0 else len(source)]
    assert "reconcile_pending_order_activation(" in cancel
    assert "close_position_safely(" in cancel
    assert "close_if_activated: bool = False" in cancel
    assert "retain strategy state for watcher reconciliation" in cancel
    assert "write_execution_latch(" in cancel
    assert "@serialized_account_execution" in source[max(0, start - 50):start]

    start = source.index("def flatten_for_weekend(")
    end = source.find("\ndef ", start + 10)
    flatten = source[start: end if end >= 0 else len(source)]
    assert "close_position_safely(pos, \"WeekendFlat\")" in flatten
    assert "order_delete_compat(order.ticket, close_if_activated=True)" in flatten
    assert "positions is None" in flatten and "orders is None" in flatten


def _account_lock_process_worker(lock_root, entered, release, attempted, label, hold):
    from execution_reconciliation import account_execution_guard
    attempted.set()
    with account_execution_guard(lock_root, 12345, "Demo-Server", timeout_seconds=5):
        entered.put(label)
        if hold:
            if not release.wait(8):
                raise RuntimeError("test release event timed out")


def test_account_execution_guard_serializes_separate_processes():
    import multiprocessing
    import queue
    import tempfile
    import time

    with tempfile.TemporaryDirectory() as lock_root:
        ctx = multiprocessing.get_context("spawn")
        entered = ctx.Queue()
        release_first = ctx.Event()
        first_attempted, second_attempted = ctx.Event(), ctx.Event()
        first = ctx.Process(
            target=_account_lock_process_worker,
            args=(lock_root, entered, release_first, first_attempted, "first", True),
        )
        second = ctx.Process(
            target=_account_lock_process_worker,
            args=(lock_root, entered, release_first, second_attempted, "second", False),
        )
        first.start()
        assert first_attempted.wait(5)
        assert entered.get(timeout=5) == "first"
        second.start()
        assert second_attempted.wait(5)
        time.sleep(0.1)
        try:
            assert entered.get_nowait() is None
        except queue.Empty:
            pass
        else:
            raise AssertionError("second process entered while first process held account lock")
        release_first.set()
        assert entered.get(timeout=5) == "second"
        first.join(5)
        second.join(5)
        assert first.exitcode == 0
        assert second.exitcode == 0


class FakeCloseMT5:
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_REJECT = 10006
    DEAL_ENTRY_OUT = 1
    DEAL_ENTRY_OUT_BY = 3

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
            raise RuntimeError("position lookup unavailable")
        return self.positions


def _close_result(retcode=10009, order=300, deal=400):
    return SimpleNamespace(retcode=retcode, order=order, deal=deal)


def _close_deal(position_id=200, volume=0.1, entry=1):
    return SimpleNamespace(position_id=position_id, symbol="EURUSD", magic=1234,
                           volume=volume, price=1.2345, entry=entry)


def _close_position(ticket=200, volume=0.1):
    return SimpleNamespace(ticket=ticket, symbol="EURUSD", magic=1234, volume=volume)


def test_close_reconciliation_confirms_full_requested_partial_exit():
    from execution_reconciliation import reconcile_close_order_result
    outcome = reconcile_close_order_result(
        FakeCloseMT5(deals=[_close_deal()], positions=[_close_position(volume=0.1)]),
        _close_result(), 200, "EURUSD", 1234, requested_volume=0.1,
        prior_position_volume=0.2,
    )
    assert outcome.status == ExecutionStatus.FILLED
    assert outcome.filled_volume == 0.1
    assert outcome.remaining_volume == 0.1
    assert outcome.position_ticket == 200


def test_close_reconciliation_confirms_broker_partial_fill_and_remaining_volume():
    from execution_reconciliation import reconcile_close_order_result
    outcome = reconcile_close_order_result(
        FakeCloseMT5(deals=[_close_deal(volume=0.05)],
                     positions=[_close_position(volume=0.15)]),
        _close_result(retcode=10010), 200, "EURUSD", 1234,
        requested_volume=0.1, prior_position_volume=0.2,
    )
    assert outcome.status == ExecutionStatus.PARTIALLY_FILLED
    assert outcome.filled_volume == 0.05
    assert abs(outcome.remaining_volume - 0.15) < 1e-9


def test_close_reconciliation_accepts_confirmed_full_position_exit():
    from execution_reconciliation import reconcile_close_order_result
    outcome = reconcile_close_order_result(
        FakeCloseMT5(deals=[_close_deal(volume=0.1)], positions=[]),
        _close_result(), 200, "EURUSD", 1234,
        requested_volume=0.1, prior_position_volume=0.1,
    )
    assert outcome.status == ExecutionStatus.FILLED


def test_close_reconciliation_never_guesses_unknown_or_missing_deal():
    from execution_reconciliation import reconcile_close_order_result
    unknown = reconcile_close_order_result(
        FakeCloseMT5(), None, 200, "EURUSD", 1234, 0.1, 0.1
    )
    assert unknown.status == ExecutionStatus.UNRECONCILED
    missing = reconcile_close_order_result(
        FakeCloseMT5(deals=None), _close_result(), 200, "EURUSD", 1234, 0.1, 0.1
    )
    assert missing.status == ExecutionStatus.UNRECONCILED


def test_close_reconciliation_validates_deal_identity_and_close_entry():
    from execution_reconciliation import reconcile_close_order_result
    for deal in (
        _close_deal(position_id=201),
        _close_deal(entry=0),
        SimpleNamespace(position_id=200, symbol="GBPUSD", magic=1234,
                         volume=0.1, price=1.2, entry=1),
        SimpleNamespace(position_id=200, symbol="EURUSD", magic=9999,
                         volume=0.1, price=1.2, entry=1),
    ):
        outcome = reconcile_close_order_result(
            FakeCloseMT5(deals=[deal], positions=[]), _close_result(),
            200, "EURUSD", 1234, 0.1, 0.1,
        )
        assert outcome.status == ExecutionStatus.UNRECONCILED


def test_close_reconciliation_checks_exact_remaining_position_volume():
    from execution_reconciliation import reconcile_close_order_result
    mismatch = reconcile_close_order_result(
        FakeCloseMT5(deals=[_close_deal()], positions=[_close_position(volume=0.15)]),
        _close_result(), 200, "EURUSD", 1234, 0.1, 0.2,
    )
    missing = reconcile_close_order_result(
        FakeCloseMT5(deals=[_close_deal()], positions=[]),
        _close_result(), 200, "EURUSD", 1234, 0.1, 0.2,
    )
    assert mismatch.status == ExecutionStatus.UNRECONCILED
    assert missing.status == ExecutionStatus.UNRECONCILED


def test_close_reconciliation_explicit_reject_is_not_retried_as_fill():
    from execution_reconciliation import reconcile_close_order_result
    outcome = reconcile_close_order_result(
        FakeCloseMT5(), _close_result(retcode=10006),
        200, "EURUSD", 1234, 0.1, 0.1,
    )
    assert outcome.status == ExecutionStatus.REJECTED


def test_recovery_comparison_accepts_supabase_dictionary_rows():
    from execution_reconciliation import (
        read_strategy_exposure_snapshot, compare_strategy_exposure,
    )
    broker = SimpleNamespace(ticket=301, symbol="XAUUSD", magic=1234, volume=0.02)
    pending = SimpleNamespace(ticket=401, symbol="EURUSD", magic=1234, volume=0.10)
    snapshot = read_strategy_exposure_snapshot(
        FakeExposureMT5(positions=[broker], orders=[pending]), 1234
    )
    # Supabase .execute().data rows are dictionaries, not MT5-style objects.
    saved_position = {"ticket": 301, "symbol": "XAUUSD", "volume": 0.02}
    saved_order = {"ticket": 401, "symbol": "EURUSD", "volume": 0.10}
    result = compare_strategy_exposure(snapshot, [saved_position], [saved_order])
    assert result.ok is True
    assert result.reason == "broker and persisted exposure match by exact ticket"


def test_recovery_comparison_rejects_malformed_supabase_dictionary_rows():
    from execution_reconciliation import (
        read_strategy_exposure_snapshot, compare_strategy_exposure,
    )
    snapshot = read_strategy_exposure_snapshot(
        FakeExposureMT5(positions=[], orders=[]), 1234
    )
    result = compare_strategy_exposure(
        snapshot, [{"ticket": 501, "symbol": "EURUSD", "volume": "invalid"}], []
    )
    assert result.ok is False
    assert "invalid volume" in result.reason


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


def test_recovery_comparison_detects_broker_only_and_persisted_only_positions():
    from execution_reconciliation import (
        read_strategy_exposure_snapshot, compare_strategy_exposure,
    )
    broker = SimpleNamespace(ticket=101, symbol="EURUSD", magic=1234, volume=0.10)
    pending = SimpleNamespace(ticket=201, symbol="GBPUSD", magic=1234, volume=0.20)
    snapshot = read_strategy_exposure_snapshot(
        FakeExposureMT5(positions=[broker], orders=[pending]), 1234
    )
    saved = SimpleNamespace(ticket=102, symbol="USDJPY", volume=0.15)
    saved_order = SimpleNamespace(ticket=202, symbol="AUDUSD", volume=0.05)
    result = compare_strategy_exposure(snapshot, [saved], [saved_order])
    assert result.ok is False
    assert result.broker_only_positions == (101,)
    assert result.persisted_only_positions == (102,)
    assert result.broker_only_orders == (201,)
    assert result.persisted_only_orders == (202,)


def test_recovery_comparison_detects_exact_ticket_symbol_and_volume_mismatch():
    from execution_reconciliation import (
        read_strategy_exposure_snapshot, compare_strategy_exposure,
    )
    broker = SimpleNamespace(ticket=101, symbol="EURUSD", magic=1234, volume=0.10)
    snapshot = read_strategy_exposure_snapshot(
        FakeExposureMT5(positions=[broker], orders=[]), 1234
    )
    saved = SimpleNamespace(ticket=101, symbol="GBPUSD", volume=0.20)
    result = compare_strategy_exposure(snapshot, [saved], [])
    assert result.ok is False
    assert result.mismatched_positions == (101,)


def test_recovery_comparison_is_idempotently_clean_for_matching_snapshot():
    from execution_reconciliation import (
        read_strategy_exposure_snapshot, compare_strategy_exposure,
    )
    broker = SimpleNamespace(ticket=101, symbol="EURUSD", magic=1234, volume=0.10)
    pending = SimpleNamespace(ticket=201, symbol="GBPUSD", magic=1234, volume=0.20)
    snapshot = read_strategy_exposure_snapshot(
        FakeExposureMT5(positions=[broker], orders=[pending]), 1234
    )
    saved_pos = SimpleNamespace(ticket=101, symbol="EURUSD", volume=0.10)
    saved_order = SimpleNamespace(ticket=201, symbol="GBPUSD", volume=0.20)
    for _ in range(2):
        result = compare_strategy_exposure(snapshot, [saved_pos], [saved_order])
        assert result.ok is True
        assert result.reason == "broker and persisted exposure match by exact ticket"
