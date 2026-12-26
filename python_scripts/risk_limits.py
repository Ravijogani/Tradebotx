# -*- coding: utf-8 -*-
"""
=============================================================================
 RISK LIMITS -- the capital-preservation ceilings, shared by all three bots
=============================================================================
Why this file exists:

The public site (src/components/landing/LivePerformance.tsx) tells every
prospective client, before they have signed up:

    "Maximum risk per trade: 1-2% of account.
     Daily loss limit: 5%. Weekly loss limit: 10%."

What the bots actually enforced before this module:

    hybrid_trading_bot_multiuser.py   daily 25%,  drawdown 30%
    intraday.py                       daily 25%,  drawdown 30%
    structural_swing_pro.py           daily  8%,  drawdown 15%
    weekly limit                      DID NOT EXIST ANYWHERE

So the platform advertised a ceiling five times tighter than the one it
enforced, and advertised a *weekly* limit that was not implemented as a
concept at all -- no weekly baseline, no weekly check, nothing. A client
could lose ~a third of their account in a single day while the marketing
page promised 5%.

This module is the single definition of those ceilings, so the promise and
the enforcement cannot drift apart again. Change a number here and every
bot changes with it.

DESIGN NOTES
------------
* `evaluate_risk_limits()` is pure -- equity numbers in, a verdict out. No
  MT5, no Supabase, no clock. Same discipline as market_intelligence.py,
  and the reason this is unit-testable at all.
* The weekly baseline gets the same restart-safe persistence the daily one
  already has (load_or_init_weekly_baseline): a bot restarted mid-week must
  not silently re-baseline and hand the account a fresh 10% to lose.
* A per-user override may only ever be STRICTER than the platform ceiling
  (see resolve_user_limits). A user cannot raise their own ceiling above
  what the platform advertises -- that would recreate the exact gap this
  module exists to close.
"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, NamedTuple, Optional, Tuple

# The advertised ceilings. These are the numbers on the public pricing/
# landing page; they are the contract with the client, so they live here as
# the default rather than being restated (differently) in three configs.
PLATFORM_MAX_RISK_PER_TRADE_PERCENT: float = 1.5
PLATFORM_MAX_DAILY_LOSS_PERCENT: float = 5.0
PLATFORM_MAX_WEEKLY_LOSS_PERCENT: float = 10.0

# The deeper equity-drawdown backstop. Distinct from the daily loss limit:
# daily loss is measured from today's opening equity, drawdown from the
# account's high-water mark, so a slow bleed across several days trips this
# even when no single day breaches the daily limit.
PLATFORM_MAX_DRAWDOWN_PERCENT: float = 10.0


def validate_demo_account(account_info: Any) -> Tuple[bool, str]:
    """
    Hard demo-only account-mode gate for the forward-testing release.

    MT5 account trade modes are DEMO=0, CONTEST=1, REAL=2. This build
    intentionally has no environment-variable or caller override: real and
    contest accounts are rejected until a separately reviewed release
    explicitly changes the operating policy. Missing metadata fails closed.
    """
    if account_info is None:
        return False, "MT5 account information is unavailable"
    trade_mode = getattr(account_info, "trade_mode", None)
    if trade_mode is None:
        return False, "MT5 account trade mode is unavailable; demo status cannot be verified"
    try:
        mode = int(trade_mode)
    except (TypeError, ValueError, OverflowError):
        return False, "MT5 account trade mode is invalid; demo status cannot be verified"
    if mode == 0:
        return True, "verified MetaTrader 5 demo account"
    labels = {1: "contest", 2: "real"}
    label = labels.get(mode, f"unknown ({mode})")
    return False, f"{label} account rejected: demo-only forward testing is enabled"


class RiskVerdict(NamedTuple):
    breached: bool
    reason: str        # '' when not breached
    detail: str        # human-readable, safe to log / send to Telegram
    worst_usage: float # fraction of the tightest limit used, 0.0-1.0+


def resolve_user_limits(user_settings: Optional[Dict] = None) -> Dict[str, float]:
    """
    Effective limits for one user: the platform ceiling, optionally made
    STRICTER by that user's own settings, never looser.

    `user_settings` is whatever the bot loaded from user_setup (or None).
    A user asking for a 2% daily stop gets 2%. A user (or a stale row, or a
    bad migration) asking for 40% still gets the platform's 5% -- the
    ceiling is a ceiling, and the marketing page is a promise the platform
    makes, not a default a row can override.
    """
    limits = {
        'per_trade': PLATFORM_MAX_RISK_PER_TRADE_PERCENT,
        'daily': PLATFORM_MAX_DAILY_LOSS_PERCENT,
        'weekly': PLATFORM_MAX_WEEKLY_LOSS_PERCENT,
        'drawdown': PLATFORM_MAX_DRAWDOWN_PERCENT,
    }
    if not user_settings:
        return limits
    for key, field in (('per_trade', 'max_risk_per_trade_percent'),
                       ('daily', 'max_daily_loss_percent'),
                       ('weekly', 'max_weekly_loss_percent'),
                       ('drawdown', 'max_drawdown_percent')):
        raw = user_settings.get(field)
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if val > 0:
            limits[key] = min(limits[key], val)  # stricter only
    return limits


def evaluate_risk_limits(current_equity: float,
                         daily_start_equity: float,
                         weekly_start_equity: Optional[float],
                         peak_equity: Optional[float],
                         limits: Dict[str, float]) -> RiskVerdict:
    """
    Pure evaluation of every capital-preservation ceiling at once.

    Deliberately has no "dynamic buffer" that can raise a limit. intraday.py
    previously computed `effective_limit = MAX_DAILY_LOSS_PERCENT +
    (potential_additional_loss * 0.5)` -- i.e. the more open risk was on the
    book, the MORE it was willing to lose before halting, so realized losses
    could legitimately exceed the stated limit. Under a 25% limit that was
    merely alarming; under an advertised 5% limit it would make the promise
    untrue. A ceiling that widens under stress is not a ceiling.

    Returns a RiskVerdict. `worst_usage` is for the approaching-limit
    warnings the bots already emit at 70%.
    """
    if not daily_start_equity or daily_start_equity <= 0:
        # Self-healing rather than dividing by zero -- the same crash-loop
        # this codebase already fixed once in check_emergency_conditions.
        return RiskVerdict(False, '', 'no valid daily baseline yet', 0.0)

    usages = []

    daily_loss_pct = ((daily_start_equity - current_equity) / daily_start_equity) * 100
    usages.append(daily_loss_pct / limits['daily'] if limits['daily'] > 0 else 0.0)
    if daily_loss_pct >= limits['daily']:
        return RiskVerdict(
            True, 'daily_loss_limit',
            (f"daily loss {daily_loss_pct:.2f}% reached the {limits['daily']:.2f}% "
             f"limit (equity ${current_equity:,.2f} vs ${daily_start_equity:,.2f} at open)"),
            max(usages))

    if weekly_start_equity and weekly_start_equity > 0:
        weekly_loss_pct = ((weekly_start_equity - current_equity) / weekly_start_equity) * 100
        usages.append(weekly_loss_pct / limits['weekly'] if limits['weekly'] > 0 else 0.0)
        if weekly_loss_pct >= limits['weekly']:
            return RiskVerdict(
                True, 'weekly_loss_limit',
                (f"weekly loss {weekly_loss_pct:.2f}% reached the {limits['weekly']:.2f}% "
                 f"limit (equity ${current_equity:,.2f} vs ${weekly_start_equity:,.2f} at week open)"),
                max(usages))

    if peak_equity and peak_equity > 0:
        dd_pct = ((peak_equity - current_equity) / peak_equity) * 100
        usages.append(dd_pct / limits['drawdown'] if limits['drawdown'] > 0 else 0.0)
        if dd_pct >= limits['drawdown']:
            return RiskVerdict(
                True, 'max_drawdown',
                (f"drawdown {dd_pct:.2f}% from the ${peak_equity:,.2f} high-water mark "
                 f"reached the {limits['drawdown']:.2f}% limit"),
                max(usages))

    return RiskVerdict(False, '', 'within all limits', max(usages) if usages else 0.0)


# ---------------------------------------------------------------------------
# Shared broker-volume normalization and restart-safe daily baseline
# ---------------------------------------------------------------------------

def floor_volume_to_step(raw_volume: float, volume_step: float,
                         volume_min: float, volume_max: float) -> float:
    """Round volume DOWN to a broker's step; return 0 when min volume is unaffordable.

    This helper deliberately never rounds a requested size up. Callers must
    treat 0 as a hard risk veto; do not replace it with volume_min.
    """
    try:
        raw = float(raw_volume)
        step = float(volume_step)
        minimum = float(volume_min)
        maximum = float(volume_max)
    except (TypeError, ValueError):
        return 0.0
    if not all(math.isfinite(v) for v in (raw, step, minimum, maximum)):
        return 0.0
    if raw <= 0 or step <= 0 or minimum <= 0 or maximum < minimum:
        return 0.0
    if raw + step * 1e-9 < minimum:
        return 0.0
    steps = math.floor((raw + step * 1e-9) / step)
    volume = round(steps * step, 8)
    if volume + step * 1e-9 < minimum:
        return 0.0
    return min(volume, maximum)


def utc_day_key(now: Optional[datetime] = None) -> str:
    """Return the full UTC calendar date (YYYY-MM-DD), never day-of-month only."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc).date().isoformat()


def _daily_baseline_path(data_dir: str) -> str:
    return os.path.join(data_dir, 'daily_equity_baseline.json')


def load_or_init_daily_baseline(data_dir: str, current_equity: float,
                                date_key: Optional[str] = None) -> float:
    """Reuse today's persisted equity baseline after restarts; initialize only on a new UTC day."""
    date_key = date_key or utc_day_key()
    saved = None
    saved_exists = False
    try:
        with open(_daily_baseline_path(data_dir), 'r', encoding='utf-8') as f:
            saved = json.load(f)
            saved_exists = True
    except FileNotFoundError:
        # First boot for this data directory: create today's baseline below.
        pass
    except (json.JSONDecodeError, OSError, TypeError, ValueError):
        # A present but unreadable baseline may contain the only record of
        # today's prior losses. Never replace it with current equity.
        return 0.0

    if saved_exists:
        if not isinstance(saved, dict) or not isinstance(saved.get('date'), str) or not saved.get('date'):
            return 0.0
        try:
            saved_baseline = float(saved.get('baseline'))
        except (TypeError, ValueError):
            return 0.0
        if not math.isfinite(saved_baseline) or saved_baseline <= 0:
            return 0.0
        if saved['date'] == date_key:
            return saved_baseline
        # A valid record for a different date is a genuine UTC day rollover.

    try:
        current_equity = float(current_equity)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(current_equity) or current_equity <= 0:
        return 0.0
    # A baseline that cannot be durably written is not safe to trade against:
    # a restart could otherwise erase the day's loss history.
    if not persist_daily_baseline(data_dir, date_key, current_equity):
        return 0.0
    return float(current_equity)


def persist_daily_baseline(data_dir: str, date_key: str, baseline: float) -> bool:
    """Atomically persist the daily equity baseline using the legacy-compatible file schema."""
    try:
        value = float(baseline)
        if not math.isfinite(value) or value <= 0:
            return False
        os.makedirs(data_dir, exist_ok=True)
        path = _daily_baseline_path(data_dir)
        temp_path = path + '.tmp'
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump({'date': date_key, 'baseline': value}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
        return True
    except (OSError, TypeError, ValueError) as e:
        print(f"[BASELINE] WARNING: could not persist daily equity baseline: {e}")
        return False


# ---------------------------------------------------------------------------
# Restart-safe weekly baseline -- mirrors the existing daily-baseline pattern
# ---------------------------------------------------------------------------

def iso_week_key(now: Optional[datetime] = None) -> str:
    """'2026-W33' -- the ISO year+week this instant falls in (UTC)."""
    now = now or datetime.now(timezone.utc)
    iso = now.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _weekly_baseline_path(data_dir: str) -> str:
    return os.path.join(data_dir, 'weekly_equity_baseline.json')


class BaselineIntegrityError(RuntimeError):
    """Raised when a persisted risk baseline cannot be trusted."""


def load_or_init_weekly_baseline(data_dir: str, current_equity: float,
                                 week_key: Optional[str] = None) -> Tuple[float, str]:
    """
    Restart-safe weekly-loss baseline.

    A missing file is a legitimate first start. A present but unreadable,
    malformed, non-finite or non-positive baseline is NOT a first start:
    silently replacing it would reset the weekly loss allowance. In that case
    callers must halt the engine and require operator review.
    """
    week_key = week_key or iso_week_key()
    if not isinstance(current_equity, (int, float)) or not math.isfinite(current_equity) or current_equity <= 0:
        raise BaselineIntegrityError("current equity is invalid; cannot establish weekly baseline")

    path = _weekly_baseline_path(data_dir)
    try:
        with open(path, 'r', encoding='utf-8') as f:
            saved = json.load(f)
    except FileNotFoundError:
        if not persist_weekly_baseline(data_dir, week_key, float(current_equity)):
            raise BaselineIntegrityError("weekly baseline file is missing and could not be persisted")
        return float(current_equity), week_key
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise BaselineIntegrityError(f"weekly baseline is unreadable or corrupt: {exc}") from exc

    if not isinstance(saved, dict) or not isinstance(saved.get('week'), str):
        raise BaselineIntegrityError("weekly baseline file has an invalid structure")

    baseline = saved.get('baseline')
    if (
        isinstance(baseline, bool)
        or not isinstance(baseline, (int, float))
        or not math.isfinite(baseline)
        or baseline <= 0
    ):
        raise BaselineIntegrityError("weekly baseline value is invalid; refusing to reset loss allowance")

    if saved['week'] == week_key:
        return float(baseline), week_key

    # A structurally valid baseline from an earlier ISO week is a genuine
    # rollover, so it is safe to establish the new week's starting equity.
    if not persist_weekly_baseline(data_dir, week_key, float(current_equity)):
        raise BaselineIntegrityError("new weekly baseline could not be persisted")
    return float(current_equity), week_key


def persist_weekly_baseline(data_dir: str, week_key: str, baseline: float) -> bool:
    """Atomically persist the weekly baseline; never leave a truncated JSON file."""
    try:
        value = float(baseline)
        if not math.isfinite(value) or value <= 0:
            return False
        os.makedirs(data_dir, exist_ok=True)
        path = _weekly_baseline_path(data_dir)
        temp_path = path + '.tmp'
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump({'week': week_key, 'baseline': value}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
        return True
    except (OSError, TypeError, ValueError) as e:
        print(f"[BASELINE] ERROR: could not persist weekly equity baseline: {e}")
        return False


# =============================================================================
# CURRENCY EXPOSURE NETTING
# =============================================================================
# Counting positions, or grouping them by "GOLD"/"EUR_MAJOR"-style buckets,
# both miss what actually hurts a multi-symbol account: several positions that
# are the SAME macro bet wearing different tickers.
#
# Long EURUSD + long GBPUSD + long AUDUSD is three symbols, three different
# correlation groups, and three separate rows in any position count -- but it
# is one short-USD trade at triple size. A single USD rally takes all three
# stops together. Expanding the bots from 4-6 symbols to the full 13 (7 of
# which are USD pairs) makes that the dominant risk rather than a corner case.
#
# Netting also gets the opposite case right, which a group cap cannot: long
# EURUSD + long USDCHF nets USD to zero and is genuinely two independent bets
# (long EUR, short CHF). A naive "max 2 USD positions" rule would refuse the
# second trade for no reason.
#
# intraday.py already tracks risk_per_currency in its PortfolioManager. This
# is the same idea as a small pure function so the other two bots can share it
# and it can be unit-tested without MT5.

DEFAULT_MAX_CURRENCY_EXPOSURE = 2.0


def decompose_symbol(symbol: str) -> Tuple[str, Optional[str]]:
    """
    Split a broker symbol into (base, quote).

      'EURUSDm' -> ('EUR', 'USD')      'XAUUSDm' -> ('XAU', 'USD')
      'BTCUSDm' -> ('BTC', 'USD')      'USOILm'  -> ('USOIL', 'USD')

    Trailing broker suffixes ('m', '.raw', '_i', ...) are stripped by taking
    the leading run of A-Z, so this does not need a hardcoded suffix list.
    """
    core = ''
    for ch in symbol.upper():
        if ch.isalpha() and ch == ch.upper() and ch.isascii():
            core += ch
        else:
            break
    # Non-pair instruments FIRST. 'USOILm' uppercases to 'USOILM', which is six
    # letters and would otherwise be split as ('USO', 'ILM') by the pair rule
    # below -- inventing two currencies that do not exist and silently
    # excluding oil from USD netting. Caught by the unit tests.
    for known in ('USOIL', 'UKOIL', 'XBRUSD', 'XNGUSD'):
        if core.startswith(known):
            return known, 'USD'
    # 'EURUSDM' -> the trailing broker letter is not part of a 6-char pair
    if len(core) == 7:
        core = core[:6]
    if len(core) == 6:
        return core[:3], core[3:]
    return core or symbol.upper(), None


def position_exposure(symbol: str, direction: str, risk: float = 1.0) -> Dict[str, float]:
    """
    Signed currency exposure of one position.

    A BUY is long the base and short the quote; a SELL is the reverse. `risk`
    lets callers weight by actual risk taken rather than counting positions.
    """
    base, quote = decompose_symbol(symbol)
    sign = 1.0 if str(direction).upper().startswith('B') else -1.0
    exposure: Dict[str, float] = {base: sign * risk}
    if quote:
        exposure[quote] = exposure.get(quote, 0.0) - sign * risk
    return exposure


def net_currency_exposure(positions: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    """
    Net signed exposure per currency across open positions.

    Each position needs 'symbol' and 'direction'; 'risk' is optional and
    defaults to 1.0 (i.e. plain position counting).
    """
    net: Dict[str, float] = {}
    for p in positions:
        risk_value = p.get('risk', 1.0)
        if risk_value is None:
            risk_value = 1.0
        risk_value = float(risk_value)
        if not math.isfinite(risk_value) or risk_value < 0:
            raise ValueError("currency exposure risk must be finite and non-negative")
        for cur, amt in position_exposure(
            p.get('symbol', ''), p.get('direction', 'BUY'), risk_value
        ).items():
            net[cur] = net.get(cur, 0.0) + amt
    return net


def check_currency_exposure(symbol: str, direction: str,
                            open_positions: Iterable[Dict[str, Any]],
                            risk: float = 1.0,
                            max_exposure: float = DEFAULT_MAX_CURRENCY_EXPOSURE
                            ) -> Tuple[bool, str]:
    """
    "Would this trade concentrate too much on one currency?"

    Returns (allowed, reason). Only blocks when the NEW trade pushes a
    currency's net exposure further from zero past `max_exposure` -- a trade
    that reduces an existing concentration is always allowed, even while over
    the cap, so the bot can always hedge or scale out of a lopsided book.
    """
    current = net_currency_exposure(open_positions)
    incoming = position_exposure(symbol, direction, risk)

    for cur, amt in incoming.items():
        before = current.get(cur, 0.0)
        after = before + amt
        if abs(after) <= max_exposure + 1e-9:
            continue
        if abs(after) <= abs(before) + 1e-9:
            continue  # moving toward flat -- never block de-risking
        return False, (
            f"{cur} exposure would reach {after:+.1f} (cap {max_exposure:.1f}); "
            f"{symbol} {direction} is the same macro bet as positions already open"
        )
    return True, "currency exposure within limits"


def check_account_exposure(
    mt5_module: Any,
    symbol: str,
    direction: str,
    incoming_risk_percent: float,
    max_concurrent_trades: int,
    max_total_risk_percent: float = PLATFORM_MAX_DAILY_LOSS_PERCENT,
    account_equity: Optional[float] = None,
) -> Tuple[bool, str]:
    """Validate a proposed entry against the complete broker account book.

    Existing position and pending-order risk is recalculated from each
    broker-confirmed entry, stop, volume and contract calculation. Unknown
    snapshots, missing stops, unknown order direction or unavailable contract
    calculations fail closed. Pending orders count because they can activate
    without another strategy decision.
    """
    try:
        incoming = float(incoming_risk_percent)
        total_cap = float(max_total_risk_percent)
        max_count = int(max_concurrent_trades)
        if (not math.isfinite(incoming) or incoming <= 0
                or not math.isfinite(total_cap) or total_cap <= 0
                or max_count <= 0 or not symbol or str(direction).upper() not in ("BUY", "SELL")):
            return False, "invalid account exposure gate inputs"

        positions = mt5_module.positions_get()
        if positions is None:
            return False, "account position snapshot unavailable"
        orders = mt5_module.orders_get()
        if orders is None:
            return False, "account pending-order snapshot unavailable"
        positions, orders = list(positions), list(orders)
        committed_count = len(positions) + len(orders)
        if committed_count >= max_count:
            return False, (
                f"account concurrent exposure limit reached "
                f"({committed_count}/{max_count}, positions + pending orders)"
            )

        if account_equity is None:
            account = mt5_module.account_info()
            account_equity = getattr(account, "equity", 0.0) if account else 0.0
        try:
            equity = float(account_equity or 0.0)
        except (TypeError, ValueError, OverflowError):
            equity = 0.0
        if not math.isfinite(equity) or equity <= 0:
            return False, "valid account equity unavailable for exposure calculation"

        buy_position = getattr(mt5_module, "POSITION_TYPE_BUY", None)
        sell_position = getattr(mt5_module, "POSITION_TYPE_SELL", None)
        buy_order_types = {
            getattr(mt5_module, name) for name in (
                "ORDER_TYPE_BUY_LIMIT", "ORDER_TYPE_BUY_STOP", "ORDER_TYPE_BUY_STOP_LIMIT",
            ) if hasattr(mt5_module, name)
        }
        sell_order_types = {
            getattr(mt5_module, name) for name in (
                "ORDER_TYPE_SELL_LIMIT", "ORDER_TYPE_SELL_STOP", "ORDER_TYPE_SELL_STOP_LIMIT",
            ) if hasattr(mt5_module, name)
        }

        currency_book = []
        total_existing_risk = 0.0

        def add_committed(symbol_value: Any, side: str, volume_value: Any,
                          entry_value: Any, stop_value: Any) -> Optional[str]:
            nonlocal total_existing_risk
            instrument = str(symbol_value or "").strip()
            try:
                volume = float(volume_value)
                entry = float(entry_value)
                stop = float(stop_value)
            except (TypeError, ValueError, OverflowError):
                return "invalid broker exposure values"
            if (not instrument or not all(math.isfinite(v) for v in (volume, entry, stop))
                    or volume <= 0 or entry <= 0 or stop <= 0):
                return f"{instrument or 'unknown symbol'} has missing/invalid volume, entry or stop"
            if (side == "BUY" and stop >= entry) or (side == "SELL" and stop <= entry):
                # A stop beyond entry may be a profitable stop, but we still
                # need broker P/L to prove that. Do not guess from price alone.
                pass
            order_type = getattr(mt5_module, "ORDER_TYPE_BUY" if side == "BUY" else "ORDER_TYPE_SELL", None)
            if order_type is None:
                return "MT5 market-side constants unavailable"
            try:
                projected = mt5_module.order_calc_profit(order_type, instrument, volume, entry, stop)
                if projected is None:
                    return f"broker risk calculation unavailable for {instrument}"
                projected = float(projected)
            except Exception:
                return f"broker risk calculation failed for {instrument}"
            if not math.isfinite(projected):
                return f"broker risk calculation invalid for {instrument}"
            position_risk_amount = max(0.0, -projected)
            total_existing_risk += position_risk_amount
            # Currency concentration is weighted by broker-calculated stop
            # risk as a percentage of equity, not by raw ticket count. A
            # 0.01% micro-position must not count like a 1.5% risk position.
            currency_book.append({
                "symbol": instrument,
                "direction": side,
                "risk": position_risk_amount / equity * 100.0,
            })
            return None

        for position in positions:
            ptype = getattr(position, "type", None)
            if ptype == buy_position:
                side = "BUY"
            elif ptype == sell_position:
                side = "SELL"
            else:
                return False, "unknown account position direction"
            problem = add_committed(
                getattr(position, "symbol", None), side,
                getattr(position, "volume", None),
                getattr(position, "price_open", None),
                getattr(position, "sl", None),
            )
            if problem:
                return False, problem

        for order in orders:
            otype = getattr(order, "type", None)
            if otype in buy_order_types:
                side = "BUY"
            elif otype in sell_order_types:
                side = "SELL"
            else:
                return False, "unknown account pending-order direction"
            volume = getattr(order, "volume_current", None)
            if volume is None or float(volume or 0.0) <= 0:
                volume = getattr(order, "volume_initial", None)
            problem = add_committed(
                getattr(order, "symbol", None), side, volume,
                getattr(order, "price_open", None),
                getattr(order, "sl", None),
            )
            if problem:
                return False, problem

        currency_ok, currency_reason = check_currency_exposure(
            symbol, str(direction).upper(), currency_book, risk=incoming
        )
        if not currency_ok:
            return False, currency_reason

        existing_risk_percent = total_existing_risk / equity * 100.0
        combined_risk_percent = existing_risk_percent + incoming
        if (not math.isfinite(combined_risk_percent)
                or combined_risk_percent > total_cap + 1e-9):
            return False, (
                f"account open-risk budget exceeded "
                f"({combined_risk_percent:.2f}% > {total_cap:.2f}%)"
            )
        return True, (
            f"account exposure verified: {committed_count} committed, "
            f"{combined_risk_percent:.2f}% projected open risk"
        )
    except Exception as exc:
        return False, f"account exposure verification failed: {type(exc).__name__}"
