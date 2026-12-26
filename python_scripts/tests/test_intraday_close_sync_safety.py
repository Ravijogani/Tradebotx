"""Source-level regression guards for broker-confirmed Intraday close sync."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "intraday.py").read_text(encoding="utf-8")


class IntradayCloseSyncSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        start = SOURCE.index("def update_closed_trades():")
        end = SOURCE.index("\ndef check_emergency_conditions", start)
        cls.body = SOURCE[start:end]

    def test_unavailable_position_lookup_preserves_state(self):
        self.assertIn("if live_position is None:", self.body)
        self.assertIn("retaining state", self.body)

    def test_partial_close_does_not_finalize_trade(self):
        self.assertIn("if len(live_position) > 0:", self.body)
        self.assertIn("Partial close", self.body)

    def test_close_requires_exact_position_id_and_symbol(self):
        self.assertIn('getattr(deal, "position_id", None) == ticket', self.body)
        self.assertIn('getattr(deal, "symbol", None) == symbol', self.body)
        self.assertIn("DEAL_ENTRY_OUT_BY", self.body)

    def test_realised_pnl_is_updated_only_after_full_close_confirmation(self):
        broker_check = self.body.index("if len(live_position) > 0:")
        pnl_update = self.body.index("state.daily_pnl += profit")
        self.assertLess(broker_check, pnl_update)
        self.assertIn('db_manager.update_trade_close(ticket, close_price, profit, "Intraday_Close")', self.body)

    def test_local_state_is_removed_only_after_close_reconciliation(self):
        persist = self.body.index("db_manager.update_trade_close(")
        remove = self.body.index("state.open_positions.pop(ticket, None)")
        self.assertLess(persist, remove)
        self.assertIn("state.position_open_times.pop(ticket, None)", self.body)

    def test_database_close_failure_preserves_state_for_retry(self):
        self.assertIn("def update_trade_close(", SOURCE)
        db_start = SOURCE.index("def update_trade_close(")
        db_end = SOURCE.index("\n    def send_heartbeat", db_start)
        db_body = SOURCE[db_start:db_end]
        self.assertIn("return True", db_body)
        self.assertIn("return False", db_body)
        self.assertIn("if not db_manager.update_trade_close(", self.body)
        self.assertIn("retaining state", self.body)

    def test_optional_analytics_run_after_state_is_cleared(self):
        remove = self.body.index("state.open_positions.pop(ticket, None)")
        analytics = self.body.index("edge_engine.update_mode(")
        self.assertLess(remove, analytics)

    def test_direct_close_keeps_state_when_database_write_fails(self):
        start = SOURCE.index("def close_position(")
        end = SOURCE.index("\ndef recover_existing_positions", start)
        body = SOURCE[start:end]
        self.assertIn("if not db_manager.update_trade_close(", body)
        failure = body.index("if not db_manager.update_trade_close(")
        removal = body.index("state.open_positions.pop(ticket, None)")
        self.assertLess(failure, removal)
        self.assertIn("retaining state for reconciliation", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
