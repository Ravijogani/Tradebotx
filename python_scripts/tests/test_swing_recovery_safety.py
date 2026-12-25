"""Source-level guards for Structural Swing recovery and broker read failures."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "structural_swing_pro.py").read_text(encoding="utf-8")


class SwingRecoverySafetyTests(unittest.TestCase):
    def test_async_broker_position_is_reconstructed_for_management(self):
        self.assertIn("RECOVERED_ASYNC_ACTIVATION", SOURCE)
        self.assertIn("state.open_positions[ticket] = pos_info", SOURCE)
        self.assertIn("state.position_open_times[ticket] = opened_at", SOURCE)

    def test_recovery_preserves_original_broker_open_time(self):
        self.assertIn("datetime.fromtimestamp(pos.time, tz=timezone.utc)", SOURCE)

    def test_missing_position_snapshot_never_marks_positions_closed(self):
        self.assertIn("if live_positions is None:", SOURCE)
        self.assertIn("retaining open state", SOURCE)
        self.assertIn("live_tickets = {", SOURCE)
        self.assertIn('if getattr(p, "magic", None) == MAGIC_NUMBER', SOURCE)
        self.assertIn("closed_tickets = [t for t in list(state.open_positions.keys()) if t not in live_tickets]", SOURCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
