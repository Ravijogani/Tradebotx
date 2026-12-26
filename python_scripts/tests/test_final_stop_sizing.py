"""Final-stop sizing regression tests for the hybrid MT5 execution path."""
import sys
from types import SimpleNamespace
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

from backtest.bot_loader import import_bot_module

bot = import_bot_module()


def main():
    old_calc = bot.mt5.order_calc_profit
    old_validate = bot.validate_lot_size
    old_tick = bot.mt5.symbol_info_tick
    try:
        # Deterministic contract model: 1.0 price unit costs $1,000 per lot.
        bot.mt5.order_calc_profit = (
            lambda order_type, symbol, volume, entry, stop:
            -abs(float(entry) - float(stop)) * 1000.0 * float(volume)
        )
        bot.validate_lot_size = lambda symbol, raw: (
            round(float(raw) // 0.01 * 0.01, 2) if float(raw) >= 0.01 else 0.0
        )

        # A wider final stop must reduce volume while keeping the dollar
        # risk budget unchanged.
        narrow = bot.calculate_verified_order_volume(
            "TEST", "BUY", 100.0, 99.0, risk_money=100.0, account_equity=10_000.0
        )
        wide = bot.calculate_verified_order_volume(
            "TEST", "BUY", 100.0, 98.0, risk_money=100.0, account_equity=10_000.0
        )
        assert narrow["accepted"] is True, narrow
        assert wide["accepted"] is True, wide
        assert narrow["lot_size"] == 0.10, narrow
        assert wide["lot_size"] == 0.05, wide
        assert abs(narrow["actual_risk_percent"] - 1.0) < 1e-9, narrow
        assert abs(wide["actual_risk_percent"] - 1.0) < 1e-9, wide

        # A budget that cannot buy the broker minimum is rejected, never
        # rounded upward into an oversized trade.
        too_small = bot.calculate_verified_order_volume(
            "TEST", "BUY", 100.0, 98.0, risk_money=1.0, account_equity=10_000.0
        )
        assert too_small["accepted"] is False, too_small
        assert too_small["lot_size"] == 0.0, too_small

        # Wrong-side stops and invalid directions must be rejected before
        # contract calculation; abs(entry-stop) must not hide a bad thesis.
        wrong_buy_stop = bot.calculate_verified_order_volume(
            "TEST", "BUY", 100.0, 101.0, risk_money=100.0, account_equity=10_000.0
        )
        wrong_sell_stop = bot.calculate_verified_order_volume(
            "TEST", "SELL", 100.0, 99.0, risk_money=100.0, account_equity=10_000.0
        )
        invalid_side = bot.calculate_verified_order_volume(
            "TEST", "LONG", 100.0, 99.0, risk_money=100.0, account_equity=10_000.0
        )
        assert not wrong_buy_stop["accepted"] and "wrong side" in wrong_buy_stop["reason"], wrong_buy_stop
        assert not wrong_sell_stop["accepted"] and "wrong side" in wrong_sell_stop["reason"], wrong_sell_stop
        assert not invalid_side["accepted"] and "direction" in invalid_side["reason"], invalid_side

        # The legacy spread helper is not used by the primary entry path,
        # but it must not become fail-open if a future caller reuses it.
        bot.mt5.symbol_info_tick = lambda symbol: SimpleNamespace(bid=1.1000, ask=1.1002)
        assert bot.is_spread_safe("EURUSD", 0.002) is True
        assert bot.is_spread_safe("EURUSD", 0.0) is False
        bot.mt5.symbol_info_tick = lambda symbol: None
        assert bot.is_spread_safe("EURUSD", 0.002) is False
        bot.mt5.symbol_info_tick = lambda symbol: SimpleNamespace(bid=1.1002, ask=1.1000)
        assert bot.is_spread_safe("EURUSD", 0.002) is False

        # If neither broker P&L nor broker tick values are available, fail closed.
        bot.mt5.order_calc_profit = lambda *args: None
        bot.mt5.symbol_info = lambda symbol: None
        unknown = bot.calculate_verified_order_volume(
            "UNKNOWN", "BUY", 100.0, 99.0, risk_money=100.0, account_equity=10_000.0
        )
        assert unknown["accepted"] is False, unknown
        assert "unavailable" in unknown["reason"], unknown

        print("PASS: widened final stop recalculates volume")
        print("PASS: actual risk remains within the original cash budget")
        print("PASS: unaffordable broker minimum is rejected")
        print("PASS: legacy spread helper rejects invalid/missing market data")
        print("PASS: wrong-side stops and invalid directions fail closed")
        print("PASS: unknown contract value fails closed")
        print("ALL FINAL-STOP SIZING TESTS PASSED")
    finally:
        bot.mt5.order_calc_profit = old_calc
        bot.validate_lot_size = old_validate
        bot.mt5.symbol_info_tick = old_tick


if __name__ == "__main__":
    main()
