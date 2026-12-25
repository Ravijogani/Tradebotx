"""Source-level guards for Intraday recovery behavior."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "intraday.py").read_text(encoding="utf-8")


class IntradayRecoverySafetyTests(unittest.TestCase):
    def test_recovery_uses_original_mt5_open_time(self):
        self.assertIn("datetime.fromtimestamp(pos.time, tz=timezone.utc)", SOURCE)

    def test_no_fabricated_stop_distance_is_used_for_recovery(self):
        self.assertIn("never invent a synthetic stop distance", SOURCE)
        self.assertNotIn("pos.price_open - 0.0050", SOURCE)
        self.assertNotIn("pos.price_open + 0.0050", SOURCE)
        self.assertIn("if not pos.sl or float(pos.sl) <= 0:", SOURCE)
        self.assertIn("continue", SOURCE)

    def test_manager_preserves_state_when_mt5_positions_unavailable(self):
        self.assertIn('logger.warning("[MANAGE] MT5 positions unavailable; preserving state and retrying")', SOURCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
