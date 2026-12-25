"""Tests for fail-closed broker startup exposure snapshots."""
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest

from execution_reconciliation import read_strategy_exposure_snapshot


class SnapshotMT5:
    def __init__(self, positions=None, orders=None, positions_error=False, orders_error=False):
        self._positions = positions
        self._orders = orders
        self.positions_error = positions_error
        self.orders_error = orders_error

    def positions_get(self):
        if self.positions_error:
            raise RuntimeError("terminal unavailable")
        return self._positions

    def orders_get(self):
        if self.orders_error:
            raise RuntimeError("trade server unavailable")
        return self._orders


def pos(ticket=10, magic=77, symbol="EURUSD", volume=0.1):
    return SimpleNamespace(ticket=ticket, magic=magic, symbol=symbol, volume=volume)


def order(ticket=20, magic=77, symbol="GBPUSD", volume=0.2):
    return SimpleNamespace(ticket=ticket, magic=magic, symbol=symbol, volume=volume)


def test_empty_successful_snapshot_is_distinct_from_read_failure():
    result = read_strategy_exposure_snapshot(SnapshotMT5([], []), 77)
    assert result.ok
    assert result.positions == ()
    assert result.pending_orders == ()


@pytest.mark.parametrize("client,reason", [
    (SnapshotMT5(None, []), "positions_get returned None"),
    (SnapshotMT5([], None), "orders_get returned None"),
    (SnapshotMT5([], [], positions_error=True), "positions_get failed"),
    (SnapshotMT5([], [], orders_error=True), "orders_get failed"),
])
def test_unavailable_broker_snapshot_fails_closed(client, reason):
    result = read_strategy_exposure_snapshot(client, 77)
    assert not result.ok
    assert reason in result.reason


def test_snapshot_filters_positions_and_orders_by_strategy_magic():
    result = read_strategy_exposure_snapshot(
        SnapshotMT5([pos(), pos(ticket=11, magic=88)], [order(), order(ticket=21, magic=88)]),
        77,
    )
    assert result.ok
    assert [p.ticket for p in result.positions] == [10]
    assert [o.ticket for o in result.pending_orders] == [20]


@pytest.mark.parametrize("record,kind", [
    (pos(ticket=0), "position"),
    (pos(symbol=""), "position"),
    (pos(volume=float("nan")), "position"),
    (order(ticket=0), "pending order"),
    (order(symbol=""), "pending order"),
    (order(volume=0), "pending order"),
])
def test_malformed_strategy_owned_exposure_fails_closed(record, kind):
    client = SnapshotMT5([record], []) if kind == "position" else SnapshotMT5([], [record])
    result = read_strategy_exposure_snapshot(client, 77)
    assert not result.ok
    assert kind in result.reason


def test_duplicate_strategy_owned_tickets_fail_closed():
    result = read_strategy_exposure_snapshot(
        SnapshotMT5([pos(), pos()], []), 77
    )
    assert not result.ok
    assert "duplicate" in result.reason
