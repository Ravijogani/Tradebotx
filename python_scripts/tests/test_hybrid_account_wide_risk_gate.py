"""Regression guards for Hybrid integration with shared account risk gate."""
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
    def test_hybrid_delegates_to_shared_broker_derived_gate(self):
        self.assertIn("risk_limits.check_account_exposure(", BODY)
        self.assertIn("config.MAX_CONCURRENT_TRADES", BODY)
        self.assertIn("risk_limits.PLATFORM_MAX_DAILY_LOSS_PERCENT", BODY)

    def test_missing_direction_fails_closed(self):
        self.assertIn("if not direction:", BODY)
        self.assertIn("refusing to infer account exposure", BODY)

    def test_shared_gate_is_not_bypassed_by_local_magic_filter(self):
        self.assertNotIn("getattr(p, 'magic', None) == MAGIC_NUMBER", BODY)
        self.assertNotIn("len(state.open_positions)", BODY)

    def test_correlation_gate_still_runs_before_account_gate(self):
        self.assertIn("correlation_tracker.should_allow_trade(symbol)", BODY)
        self.assertLess(
            BODY.index("correlation_tracker.should_allow_trade(symbol)"),
            BODY.index("risk_limits.check_account_exposure("),
        )

    def test_primary_hybrid_entry_rechecks_correlation_inside_execution_lock(self):
        node = next(
            item for item in TREE.body
            if isinstance(item, ast.FunctionDef) and item.name == "place_ai_trade"
        )
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("correlation_tracker.should_allow_trade(symbol)", body)
        self.assertIn("risk_limits.check_account_exposure(", body)
        self.assertLess(
            body.index("correlation_tracker.should_allow_trade(symbol)"),
            body.index("risk_limits.check_account_exposure("),
        )
        self.assertTrue(any(
            getattr(decorator, "id", None) == "serialized_account_execution"
            for decorator in node.decorator_list
        ))

    def test_aox_gate_uses_final_broker_projected_layer_risk(self):
        node = next(
            item for item in TREE.body
            if isinstance(item, ast.FunctionDef) and item.name == "execute_aox_layer"
        )
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("_aox_projected_loss = mt5.order_calc_profit(", body)
        self.assertIn("float(lot_size), float(price), float(sl)", body)
        self.assertIn("_aox_actual_risk_pct", body)
        self.assertLess(body.index("_aox_projected_loss = mt5.order_calc_profit("),
                        body.index("portfolio_risk_gates_allow("))

    def test_swappy_uses_broker_sizing_and_final_pending_order_risk(self):
        node = next(
            item for item in TREE.body
            if isinstance(item, ast.FunctionDef) and item.name == "place_swappy_pending_order"
        )
        body = ast.get_source_segment(SOURCE, node)
        self.assertIn("_swappy_risk_per_lot = mt5.order_calc_profit(", body)
        self.assertIn("_swappy_projected_loss = mt5.order_calc_profit(", body)
        self.assertIn("_swappy_actual_risk_pct", body)
        self.assertIn("portfolio_risk_gates_allow(", body)
        self.assertNotIn("sl_dist * 10", body)
        self.assertLess(body.index("_swappy_projected_loss = mt5.order_calc_profit("),
                        body.index("portfolio_risk_gates_allow("))

    def test_aox_and_swappy_entry_functions_are_serialized(self):
        for function_name in ("execute_aox_layer", "place_swappy_pending_order"):
            node = next(
                item for item in TREE.body
                if isinstance(item, ast.FunctionDef) and item.name == function_name
            )
            decorators = {
                getattr(decorator, "id", None) for decorator in node.decorator_list
            }
            self.assertIn("serialized_account_execution", decorators, function_name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
