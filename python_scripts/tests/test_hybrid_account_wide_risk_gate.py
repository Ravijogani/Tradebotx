"""Regression guards for Hybrid account-wide, fail-closed exposure gates."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "hybrid_trading_bot_multiuser.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
NODE = next(
    node for node in TREE.body
    if isinstance(node, ast.FunctionDef) and node.name == "portfolio_risk_gates_allow"
)
BODY = ast.get_source_segment(SOURCE, NODE)


class HybridAccountWideRiskGateTests(unittest.TestCase):
    def test_reads_both_account_positions_and_pending_orders(self):
        self.assertIn("_account_positions = mt5.positions_get()", BODY)
        self.assertIn("_account_orders = mt5.orders_get()", BODY)

    def test_unavailable_broker_books_fail_closed(self):
        self.assertIn("if _account_positions is None:", BODY)
        self.assertIn("if _account_orders is None:", BODY)
        self.assertIn("return False", BODY)
        self.assertNotIn("mt5.positions_get() or []", BODY)
        self.assertNotIn("mt5.orders_get() or []", BODY)

    def test_no_strategy_magic_filter_excludes_other_workers(self):
        self.assertNotIn("getattr(p, 'magic', None) == MAGIC_NUMBER", BODY)
        self.assertIn("for p in _account_positions", BODY)

    def test_pending_orders_count_as_committed_account_exposure(self):
        self.assertIn("open_count = len(_account_positions) + len(_account_orders)", BODY)
        self.assertIn("positions + pending orders", BODY)

    def test_pending_orders_participate_in_currency_concentration(self):
        self.assertIn("for _order in _account_orders:", BODY)
        self.assertIn("_currency_book.append({'symbol': _order.symbol, 'direction': 'BUY'})", BODY)
        self.assertIn("_currency_book.append({'symbol': _order.symbol, 'direction': 'SELL'})", BODY)

    def test_currency_and_risk_calculation_errors_block_new_entries(self):
        self.assertIn("currency exposure could not be verified; refusing new exposure", BODY)
        self.assertIn("account portfolio risk could not be verified; refusing new exposure", BODY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
