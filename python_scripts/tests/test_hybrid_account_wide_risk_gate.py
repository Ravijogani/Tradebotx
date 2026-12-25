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


if __name__ == "__main__":
    unittest.main(verbosity=2)
