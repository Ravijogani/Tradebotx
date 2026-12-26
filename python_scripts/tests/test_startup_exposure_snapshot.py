"""Tests for fail-closed broker startup exposure snapshots."""
import pathlib
import sys
import unittest
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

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


class StartupExposureSnapshotTests(unittest.TestCase):
    def test_empty_successful_snapshot_is_distinct_from_read_failure(self):
        result = read_strategy_exposure_snapshot(SnapshotMT5([], []), 77)
        self.assertTrue(result.ok)
        self.assertEqual(result.positions, ())
        self.assertEqual(result.pending_orders, ())

    def test_unavailable_broker_snapshot_fails_closed(self):
        cases = [
            (SnapshotMT5(None, []), "positions_get returned None"),
            (SnapshotMT5([], None), "orders_get returned None"),
            (SnapshotMT5([], [], positions_error=True), "positions_get failed"),
            (SnapshotMT5([], [], orders_error=True), "orders_get failed"),
        ]
        for client, reason in cases:
            with self.subTest(reason=reason):
                result = read_strategy_exposure_snapshot(client, 77)
                self.assertFalse(result.ok)
                self.assertIn(reason, result.reason)

    def test_positions_remain_available_when_pending_order_query_fails(self):
        client = SnapshotMT5([pos()], None)
        result = read_strategy_exposure_snapshot(client, 77)
        self.assertFalse(result.ok)
        self.assertTrue(result.positions_available)
        self.assertEqual([p.ticket for p in result.positions], [10])

    def test_snapshot_filters_positions_and_orders_by_strategy_magic(self):
        result = read_strategy_exposure_snapshot(
            SnapshotMT5([pos(), pos(ticket=11, magic=88)], [order(), order(ticket=21, magic=88)]),
            77,
        )
        self.assertTrue(result.ok)
        self.assertEqual([p.ticket for p in result.positions], [10])
        self.assertEqual([o.ticket for o in result.pending_orders], [20])

    def test_malformed_strategy_owned_exposure_fails_closed(self):
        cases = [
            (SnapshotMT5([pos(ticket=0)], []), "position"),
            (SnapshotMT5([pos(symbol="")], []), "position"),
            (SnapshotMT5([pos(volume=float("nan"))], []), "position"),
            (SnapshotMT5([], [order(ticket=0)]), "pending order"),
            (SnapshotMT5([], [order(symbol="")]), "pending order"),
            (SnapshotMT5([], [order(volume=0)]), "pending order"),
        ]
        for client, kind in cases:
            with self.subTest(kind=kind):
                result = read_strategy_exposure_snapshot(client, 77)
                self.assertFalse(result.ok)
                self.assertIn(kind, result.reason)

    def test_duplicate_strategy_owned_tickets_fail_closed(self):
        result = read_strategy_exposure_snapshot(SnapshotMT5([pos(), pos()], []), 77)
        self.assertFalse(result.ok)
        self.assertIn("duplicate", result.reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
