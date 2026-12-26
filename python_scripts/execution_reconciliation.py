"""Fail-closed MT5 market-entry execution classification and reconciliation.

This module deliberately does not guess a position from symbol alone. MT5
orders, deals and positions have distinct identifiers. A broker response that
cannot be joined through its deal's position_id remains UNCERTAIN and must not
be retried as though no fill occurred.
"""
from dataclasses import dataclass
import hashlib
import json
import os
import tempfile
import sqlite3
import threading
from contextlib import contextmanager
from functools import wraps
from enum import Enum
import math
from typing import Any, Optional


class ExecutionStatus(str, Enum):
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"
    UNRECONCILED = "UNRECONCILED"
    NOT_APPLIED = "NOT_APPLIED"


@dataclass(frozen=True)
class ExecutionOutcome:
    status: ExecutionStatus
    order_ticket: Optional[int] = None
    deal_ticket: Optional[int] = None
    position_ticket: Optional[int] = None
    filled_volume: float = 0.0
    fill_price: Optional[float] = None
    reason: str = ""
    remaining_volume: Optional[float] = None


def _positive_int(value: Any) -> Optional[int]:
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def classify_market_order_result(result: Any, mt5_module: Any) -> ExecutionOutcome:
    """Classify an OrderSend response without assuming a fill or position ID."""
    if result is None:
        return ExecutionOutcome(ExecutionStatus.UNKNOWN, reason="order_send returned no result")

    retcode = getattr(result, "retcode", None)
    done = getattr(mt5_module, "TRADE_RETCODE_DONE", 10009)
    partial = getattr(mt5_module, "TRADE_RETCODE_DONE_PARTIAL", 10010)
    order_ticket = _positive_int(getattr(result, "order", None))
    deal_ticket = _positive_int(getattr(result, "deal", None))

    if retcode not in (done, partial):
        # Only an explicit broker REJECT is definitive. Timeouts, connection
        # failures, PLACED, and unfamiliar retcodes may have an asynchronous
        # or uncertain server-side outcome; never classify those as a clean
        # no-fill that callers may safely retry.
        explicit_reject = getattr(mt5_module, "TRADE_RETCODE_REJECT", 10006)
        status = ExecutionStatus.REJECTED if retcode == explicit_reject else ExecutionStatus.UNKNOWN
        return ExecutionOutcome(
            status,
            order_ticket=order_ticket,
            deal_ticket=deal_ticket,
            reason=f"non-fill/ambiguous broker response (retcode={retcode!r})",
        )

    try:
        volume = float(getattr(result, "volume", 0.0) or 0.0)
        price = float(getattr(result, "price", 0.0) or 0.0)
    except (TypeError, ValueError, OverflowError):
        volume, price = 0.0, 0.0

    if not math.isfinite(volume) or volume <= 0:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=order_ticket,
            deal_ticket=deal_ticket,
            reason="broker reported a fill retcode without a valid filled volume",
        )

    if not math.isfinite(price) or price <= 0:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=order_ticket,
            deal_ticket=deal_ticket,
            filled_volume=volume,
            reason="broker reported filled volume without a valid execution price",
        )

    if not deal_ticket:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=order_ticket,
            filled_volume=volume,
            fill_price=price,
            reason="broker reported filled volume but supplied no deal ticket",
        )

    status = ExecutionStatus.PARTIALLY_FILLED if retcode == partial else ExecutionStatus.FILLED
    return ExecutionOutcome(
        status=status,
        order_ticket=order_ticket,
        deal_ticket=deal_ticket,
        filled_volume=volume,
        fill_price=price if math.isfinite(price) and price > 0 else None,
        reason="fill reported; position identity still requires deal reconciliation",
    )


def reconcile_market_order_position(
    mt5_module: Any,
    outcome: ExecutionOutcome,
    expected_symbol: str,
    expected_magic: int,
) -> ExecutionOutcome:
    """Resolve only via deal.position_id and an exact live position ticket.

    No symbol-only fallback is permitted. Missing history, delayed position
    visibility, duplicate deals, or a symbol/magic mismatch remain unresolved.
    """
    if outcome.status not in (ExecutionStatus.FILLED, ExecutionStatus.PARTIALLY_FILLED):
        return outcome
    if not outcome.deal_ticket:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=outcome.order_ticket,
            deal_ticket=outcome.deal_ticket,
            filled_volume=outcome.filled_volume,
            fill_price=outcome.fill_price,
            reason="cannot resolve position without a broker deal ticket",
        )

    try:
        deals = mt5_module.history_deals_get(ticket=outcome.deal_ticket)
    except Exception as exc:
        deals = None
        lookup_error = type(exc).__name__
    else:
        lookup_error = "no matching deal in history"

    if not deals or len(deals) != 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=outcome.order_ticket,
            deal_ticket=outcome.deal_ticket,
            filled_volume=outcome.filled_volume,
            fill_price=outcome.fill_price,
            reason=lookup_error if deals is None else "deal history is missing or ambiguous",
        )

    deal = deals[0]
    position_ticket = _positive_int(getattr(deal, "position_id", None))
    if not position_ticket:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=outcome.order_ticket,
            deal_ticket=outcome.deal_ticket,
            filled_volume=outcome.filled_volume,
            fill_price=outcome.fill_price,
            reason="deal has no valid position_id",
        )

    try:
        positions = mt5_module.positions_get(ticket=position_ticket)
    except Exception as exc:
        positions = None
        lookup_error = type(exc).__name__
    else:
        lookup_error = "position is not visible yet"

    if not positions or len(positions) != 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=outcome.order_ticket,
            deal_ticket=outcome.deal_ticket,
            filled_volume=outcome.filled_volume,
            fill_price=outcome.fill_price,
            reason=lookup_error if positions is None else "position is missing or ambiguous",
        )

    position = positions[0]
    actual_ticket = _positive_int(getattr(position, "ticket", None))
    if actual_ticket != position_ticket:
        reason = "live position ticket does not match deal.position_id"
    elif getattr(position, "symbol", None) != expected_symbol:
        reason = "live position symbol does not match submitted symbol"
    elif getattr(position, "magic", None) != expected_magic:
        reason = "live position magic does not match strategy magic"
    else:
        try:
            live_volume = float(getattr(position, "volume", 0.0) or 0.0)
        except (TypeError, ValueError, OverflowError):
            live_volume = 0.0
        if not math.isfinite(live_volume) or live_volume <= 0:
            reason = "live position has invalid volume"
        elif live_volume + 1e-9 < outcome.filled_volume:
            reason = "live position volume is below broker-reported fill volume"
        else:
            return ExecutionOutcome(
                status=outcome.status,
                order_ticket=outcome.order_ticket,
                deal_ticket=outcome.deal_ticket,
                position_ticket=actual_ticket,
                filled_volume=outcome.filled_volume,
                fill_price=outcome.fill_price,
                reason="deal and live position reconciled",
            )

    return ExecutionOutcome(
        ExecutionStatus.UNRECONCILED,
        order_ticket=outcome.order_ticket,
        deal_ticket=outcome.deal_ticket,
        filled_volume=outcome.filled_volume,
        fill_price=outcome.fill_price,
        reason=reason,
    )



def reconcile_close_order_result(
    mt5_module: Any,
    result: Any,
    position_ticket: int,
    expected_symbol: str,
    expected_magic: int,
    requested_volume: float,
    prior_position_volume: float,
) -> ExecutionOutcome:
    """Verify an acknowledged close against its exact deal and remaining position.

    Unknown responses remain unresolved: callers must persist a latch and must
    never blindly retry. A confirmed close deal is joined by position_id, and
    the post-close live volume must equal prior volume minus the broker fill.
    """
    ticket = _positive_int(position_ticket)
    try:
        requested = float(requested_volume)
        prior = float(prior_position_volume)
    except (TypeError, ValueError, OverflowError):
        requested, prior = 0.0, 0.0
    if (
        not ticket or not expected_symbol or not math.isfinite(requested)
        or not math.isfinite(prior) or requested <= 0 or prior <= 0
        or requested > prior + 1e-9
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="invalid close identity or requested/prior volume",
        )

    if result is None:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="close order_send returned no result; execution may be uncertain",
        )

    retcode = getattr(result, "retcode", None)
    done = getattr(mt5_module, "TRADE_RETCODE_DONE", 10009)
    partial = getattr(mt5_module, "TRADE_RETCODE_DONE_PARTIAL", 10010)
    rejected = getattr(mt5_module, "TRADE_RETCODE_REJECT", 10006)
    if retcode == rejected:
        return ExecutionOutcome(
            ExecutionStatus.REJECTED, position_ticket=ticket,
            reason="broker explicitly rejected close request",
        )
    if retcode not in (done, partial):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            order_ticket=_positive_int(getattr(result, "order", None)),
            deal_ticket=_positive_int(getattr(result, "deal", None)),
            reason=f"close response is ambiguous (retcode={retcode!r}); do not retry",
        )

    deal_ticket = _positive_int(getattr(result, "deal", None))
    if not deal_ticket:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="acknowledged close has no deal ticket",
        )
    try:
        deals = mt5_module.history_deals_get(ticket=deal_ticket)
    except Exception as exc:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
            reason=f"close deal history lookup failed ({type(exc).__name__})",
        )
    if deals is None or len(deals) != 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
            reason="close deal history is unavailable or ambiguous",
        )

    deal = deals[0]
    close_entries = {
        getattr(mt5_module, "DEAL_ENTRY_OUT", 1),
        getattr(mt5_module, "DEAL_ENTRY_OUT_BY", 3),
    }
    if (
        _positive_int(getattr(deal, "position_id", None)) != ticket
        or getattr(deal, "symbol", None) != expected_symbol
        or getattr(deal, "magic", None) != expected_magic
        or getattr(deal, "entry", None) not in close_entries
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
            reason="close deal does not match expected position, symbol and strategy",
        )
    try:
        filled = float(getattr(deal, "volume", 0.0) or 0.0)
    except (TypeError, ValueError, OverflowError):
        filled = 0.0
    if not math.isfinite(filled) or filled <= 0 or filled > requested + 1e-9 or filled > prior + 1e-9:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
            reason="close deal volume is invalid or exceeds requested volume",
        )

    try:
        positions = mt5_module.positions_get(ticket=ticket)
    except Exception as exc:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
            filled_volume=filled,
            reason=f"post-close position lookup failed ({type(exc).__name__})",
        )
    if positions is None or len(positions) > 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
            filled_volume=filled, reason="post-close position state unavailable or ambiguous",
        )

    expected_remaining = max(0.0, prior - filled)
    if not positions:
        if expected_remaining > 1e-8:
            return ExecutionOutcome(
                ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
                filled_volume=filled,
                reason="position disappeared before the requested remaining volume was reconciled",
            )
    else:
        live = positions[0]
        try:
            live_volume = float(getattr(live, "volume", 0.0) or 0.0)
        except (TypeError, ValueError, OverflowError):
            live_volume = 0.0
        if (
            _positive_int(getattr(live, "ticket", None)) != ticket
            or getattr(live, "symbol", None) != expected_symbol
            or getattr(live, "magic", None) != expected_magic
            or not math.isfinite(live_volume) or live_volume <= 0
            or abs(live_volume - expected_remaining) > 1e-7
        ):
            return ExecutionOutcome(
                ExecutionStatus.UNRECONCILED, position_ticket=ticket, deal_ticket=deal_ticket,
                filled_volume=filled,
                reason="post-close live position does not match expected remaining volume",
            )

    status = (
        ExecutionStatus.PARTIALLY_FILLED
        if filled + 1e-9 < requested else ExecutionStatus.FILLED
    )
    return ExecutionOutcome(
        status, order_ticket=_positive_int(getattr(result, "order", None)),
        deal_ticket=deal_ticket, position_ticket=ticket, filled_volume=filled,
        fill_price=getattr(deal, "price", None),
        reason="close deal and remaining broker position reconciled",
        remaining_volume=expected_remaining,
    )


def reconcile_position_protection(
    mt5_module: Any,
    result: Any,
    position_ticket: int,
    expected_symbol: str,
    expected_magic: int,
    desired_sl: float,
    desired_tp: float,
    previous_sl: Optional[float] = None,
    previous_tp: Optional[float] = None,
    tolerance: float = 1e-6,
) -> ExecutionOutcome:
    """Verify SL/TP against the exact live broker position after a modify request.

    A requested state is successful only when MT5 reports it on the exact
    ticket. An ambiguous response is retryable only when a fresh broker read
    proves both protection values remain exactly at the pre-request state.
    Every other discrepancy is unresolved and must be latched by the caller.
    """
    ticket = _positive_int(position_ticket)
    try:
        desired = (float(desired_sl), float(desired_tp))
        prior = (
            None if previous_sl is None else float(previous_sl),
            None if previous_tp is None else float(previous_tp),
        )
        tol = float(tolerance)
    except (TypeError, ValueError, OverflowError):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="invalid requested or previous SL/TP values",
        )
    if (
        not ticket or not expected_symbol or not math.isfinite(tol) or tol < 0
        or any(not math.isfinite(v) or v < 0 for v in desired)
        or any(v is not None and (not math.isfinite(v) or v < 0) for v in prior)
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="invalid position identity or protection values",
        )

    try:
        positions = mt5_module.positions_get(ticket=ticket)
    except Exception as exc:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason=f"protection verification lookup failed ({type(exc).__name__})",
        )
    if positions is None or len(positions) != 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="protection verification position is unavailable or ambiguous",
        )
    live = positions[0]
    if (
        _positive_int(getattr(live, "ticket", None)) != ticket
        or getattr(live, "symbol", None) != expected_symbol
        or getattr(live, "magic", None) != expected_magic
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="protection verification position identity mismatch",
        )
    try:
        actual = (float(getattr(live, "sl", 0.0) or 0.0),
                  float(getattr(live, "tp", 0.0) or 0.0))
    except (TypeError, ValueError, OverflowError):
        actual = (float("nan"), float("nan"))
    if any(not math.isfinite(v) or v < 0 for v in actual):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, position_ticket=ticket,
            reason="broker returned invalid live SL/TP values",
        )

    matches_desired = all(abs(a - d) <= tol for a, d in zip(actual, desired))
    if matches_desired:
        return ExecutionOutcome(
            ExecutionStatus.FILLED, position_ticket=ticket,
            reason="broker-confirmed SL/TP state matches requested protection",
        )

    matches_previous = (
        prior[0] is not None and prior[1] is not None
        and all(abs(a - p) <= tol for a, p in zip(actual, prior))
    )
    retcode = getattr(result, "retcode", None) if result is not None else None
    rejected = getattr(mt5_module, "TRADE_RETCODE_REJECT", 10006)
    if retcode == rejected:
        return ExecutionOutcome(
            ExecutionStatus.REJECTED, position_ticket=ticket,
            reason="broker explicitly rejected SL/TP modification; previous protection remains",
        )
    done_codes = {
        getattr(mt5_module, "TRADE_RETCODE_DONE", 10009),
        getattr(mt5_module, "TRADE_RETCODE_NO_CHANGES", 10025),
    }
    if matches_previous and retcode not in done_codes:
        return ExecutionOutcome(
            ExecutionStatus.NOT_APPLIED, position_ticket=ticket,
            reason="broker confirms requested SL/TP was not applied; retry is safe",
        )
    return ExecutionOutcome(
        ExecutionStatus.UNRECONCILED, position_ticket=ticket,
        reason="live broker SL/TP matches neither requested nor known previous protection",
    )


def execution_latch_path(data_dir: str, account_login: Any, account_server: str) -> str:
    """Stable per-account latch path; never contains credentials."""
    import hashlib
    identity = f"{account_login}|{account_server}".encode("utf-8")
    key = hashlib.sha256(identity).hexdigest()[:24]
    return os.path.join(data_dir, f"execution_uncertain_{key}.json")


def read_execution_latch(data_dir: str, account_login: Any, account_server: str) -> Optional[dict]:
    """Return the durable unresolved-execution record; corrupt state fails closed."""
    path = execution_latch_path(data_dir, account_login, account_server)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict) or payload.get("status") != "UNRESOLVED":
            return {"status": "UNRESOLVED", "reason": "invalid execution latch contents"}
        return payload
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        return {"status": "UNRESOLVED", "reason": "execution latch unreadable; operator review required"}


def write_execution_latch(
    data_dir: str, account_login: Any, account_server: str,
    symbol: str, reason: str, order_ticket: Optional[int] = None,
    deal_ticket: Optional[int] = None, filled_volume: float = 0.0,
) -> bool:
    """Atomically persist unresolved exposure before the caller returns."""
    path = execution_latch_path(data_dir, account_login, account_server)
    payload = {
        "status": "UNRESOLVED",
        "symbol": str(symbol),
        "reason": str(reason)[:500],
        "order_ticket": _positive_int(order_ticket),
        "deal_ticket": _positive_int(deal_ticket),
        "filled_volume": float(filled_volume) if math.isfinite(float(filled_volume or 0.0)) else 0.0,
    }
    temp_path = None
    try:
        os.makedirs(data_dir, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".execution-latch-", suffix=".tmp", dir=data_dir)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        return False



def reconcile_pending_order_activation(
    mt5_module: Any,
    order_ticket: int,
    expected_symbol: str,
    expected_magic: int,
    expected_volume: float,
    lookback_hours: int = 24,
) -> ExecutionOutcome:
    """Map a triggered pending order to its live position through deal.order.

    Pending-order tickets are not position tickets. This function joins the
    pending order to all of its opening deals, requires one unique position_id,
    then verifies the exact live position. Missing/delayed history, multiple
    position IDs, mismatched symbol/magic, or insufficient live volume fail
    closed. Partial activation is reported explicitly; callers must not retry
    the residual order automatically.
    """
    from datetime import datetime, timedelta, timezone

    order_id = _positive_int(order_ticket)
    try:
        requested = float(expected_volume)
    except (TypeError, ValueError, OverflowError):
        requested = 0.0
    if not order_id or not math.isfinite(requested) or requested <= 0:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason="invalid pending-order identity or requested volume",
        )

    try:
        deals = mt5_module.history_deals_get(
            datetime.now(timezone.utc) - timedelta(hours=max(1, int(lookback_hours))),
            datetime.now(timezone.utc),
        )
    except Exception as exc:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason=f"pending-order deal history lookup failed ({type(exc).__name__})",
        )
    if deals is None:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason="pending-order deal history unavailable",
        )

    opening_entry = getattr(mt5_module, "DEAL_ENTRY_IN", 0)
    matching = [
        deal for deal in deals
        if _positive_int(getattr(deal, "order", None)) == order_id
        and getattr(deal, "entry", None) == opening_entry
    ]
    if not matching:
        # Distinguish a broker-confirmed no-fill expiry/cancellation from
        # delayed or unavailable history. Only terminal no-fill order states
        # are safe to retire without latching the account.
        try:
            order_history = mt5_module.history_orders_get(ticket=order_id)
        except Exception:
            order_history = None
        if order_history and len(order_history) == 1:
            terminal_no_fill = {
                getattr(mt5_module, "ORDER_STATE_CANCELED", 2),
                getattr(mt5_module, "ORDER_STATE_EXPIRED", 6),
                getattr(mt5_module, "ORDER_STATE_REJECTED", 5),
            }
            if getattr(order_history[0], "state", None) in terminal_no_fill:
                return ExecutionOutcome(
                    ExecutionStatus.REJECTED, order_ticket=order_id,
                    reason="broker history confirms pending order ended without an opening deal",
                )
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason="pending order disappeared but no terminal no-fill state or opening deal is visible",
        )

    if any(
        getattr(deal, "symbol", None) != expected_symbol
        or getattr(deal, "magic", None) != expected_magic
        for deal in matching
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason="pending-order deal symbol or magic mismatch",
        )

    position_ids = {
        _positive_int(getattr(deal, "position_id", None)) for deal in matching
    }
    position_ids.discard(None)
    if len(position_ids) != 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason="pending order maps to zero or multiple position IDs",
        )
    position_id = next(iter(position_ids))

    try:
        fill_volumes = [float(getattr(deal, "volume", 0.0) or 0.0) for deal in matching]
        fill_prices = [float(getattr(deal, "price", 0.0) or 0.0) for deal in matching]
    except (TypeError, ValueError, OverflowError):
        fill_volumes, fill_prices = [], []
    if (
        not fill_volumes or any(not math.isfinite(v) or v <= 0 for v in fill_volumes)
        or any(not math.isfinite(p) or p <= 0 for p in fill_prices)
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            reason="pending-order opening deals contain invalid volume or price",
        )
    filled = sum(fill_volumes)
    average_price = sum(v * p for v, p in zip(fill_volumes, fill_prices)) / filled

    try:
        positions = mt5_module.positions_get(ticket=position_id)
    except Exception as exc:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            filled_volume=filled, fill_price=average_price,
            reason=f"pending-order position lookup failed ({type(exc).__name__})",
        )
    if not positions or len(positions) != 1:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            filled_volume=filled, fill_price=average_price,
            reason="pending-order position is missing or ambiguous",
        )

    position = positions[0]
    try:
        live_volume = float(getattr(position, "volume", 0.0) or 0.0)
    except (TypeError, ValueError, OverflowError):
        live_volume = 0.0
    if (
        _positive_int(getattr(position, "ticket", None)) != position_id
        or getattr(position, "symbol", None) != expected_symbol
        or getattr(position, "magic", None) != expected_magic
        or not math.isfinite(live_volume) or live_volume + 1e-9 < filled
    ):
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED, order_ticket=order_id,
            filled_volume=filled, fill_price=average_price,
            reason="live position does not match pending-order opening deals",
        )

    status = (
        ExecutionStatus.PARTIALLY_FILLED
        if filled + 1e-9 < requested else ExecutionStatus.FILLED
    )
    return ExecutionOutcome(
        status=status, order_ticket=order_id, position_ticket=position_id,
        filled_volume=filled, fill_price=average_price,
        reason="pending order reconciled through opening deal order IDs",
    )


_execution_lock_local = threading.local()

@contextmanager
def account_execution_guard(lock_root, account_login, account_server, timeout_seconds=15.0):
    """Cross-process per-account MT5 execution mutex backed by local SQLite."""
    login, server = str(account_login or "").strip(), str(account_server or "").strip()
    if not login or not server:
        raise RuntimeError("MT5 account identity unavailable; execution lock refused")
    identity = hashlib.sha256(f"{login}|{server}".encode("utf-8")).hexdigest()
    os.makedirs(lock_root, mode=0o700, exist_ok=True)
    try:
        os.chmod(lock_root, 0o700)
    except OSError:
        pass
    db_path = os.path.join(lock_root, f"account_{identity}.sqlite3")
    held = getattr(_execution_lock_local, "held", None)
    if held is None:
        held = {}
        _execution_lock_local.held = held
    existing = held.get(db_path)
    if existing:
        conn, depth = existing
        held[db_path] = (conn, depth + 1)
        try:
            yield
        finally:
            current_conn, current_depth = held[db_path]
            if current_depth <= 1:
                held.pop(db_path, None)
            else:
                held[db_path] = (current_conn, current_depth - 1)
        return
    conn = sqlite3.connect(db_path, timeout=max(0.1, float(timeout_seconds)), isolation_level=None)
    try:
        conn.execute(f"PRAGMA busy_timeout={int(max(0.1, timeout_seconds) * 1000)}")
        conn.execute("BEGIN IMMEDIATE")
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass
        held[db_path] = (conn, 1)
        try:
            yield
        except BaseException:
            conn.rollback()
            raise
        else:
            conn.commit()
    except sqlite3.OperationalError as exc:
        if conn.in_transaction:
            conn.rollback()
        raise TimeoutError("MT5 account execution lock unavailable; refusing order submission") from exc
    finally:
        held.pop(db_path, None)
        conn.close()


def serialized_account_execution(function):
    """Hold the account mutex across entry validation, send and reconciliation."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        namespace = function.__globals__
        config_obj = namespace.get("config")
        base_dir = namespace.get("BASE_DIR")
        if config_obj is None or not base_dir:
            raise RuntimeError("Execution lock configuration unavailable; refusing entry")
        lock_root = os.path.join(str(base_dir), "data", "execution_locks")
        with account_execution_guard(
            lock_root,
            getattr(config_obj, "MT5_LOGIN", None),
            getattr(config_obj, "MT5_SERVER", None),
        ):
            return function(*args, **kwargs)
    return wrapped


@dataclass(frozen=True)
class StrategyExposureSnapshot:
    """Authoritative broker snapshot for one strategy's startup recovery."""
    ok: bool
    positions: tuple = ()
    pending_orders: tuple = ()
    positions_available: bool = False
    reason: str = ""


def read_strategy_exposure_snapshot(mt5_module: Any, expected_magic: int) -> StrategyExposureSnapshot:
    """Read strategy-owned positions and pending orders without guessing.

    A failed positions query yields no recoverable positions. If only the
    pending-order query fails, preserve the successfully read positions so
    callers can still manage them while the account-wide entry latch is set.
    """
    try:
        positions = mt5_module.positions_get()
    except Exception as exc:
        return StrategyExposureSnapshot(False, reason=f"positions_get failed ({type(exc).__name__})")
    if positions is None:
        return StrategyExposureSnapshot(False, reason="positions_get returned None; broker state unavailable")

    try:
        owned_positions = tuple(p for p in positions if getattr(p, "magic", None) == expected_magic)
    except Exception as exc:
        return StrategyExposureSnapshot(False, reason=f"broker positions could not be inspected ({type(exc).__name__})")

    for item in owned_positions:
        ticket = _positive_int(getattr(item, "ticket", None))
        symbol = getattr(item, "symbol", None)
        try:
            volume = float(getattr(item, "volume", 0.0) or 0.0)
        except (TypeError, ValueError, OverflowError):
            volume = 0.0
        if not ticket or not isinstance(symbol, str) or not symbol.strip():
            return StrategyExposureSnapshot(False, positions=owned_positions,
                                            reason="strategy-owned position has invalid ticket or symbol")
        if not math.isfinite(volume) or volume <= 0:
            return StrategyExposureSnapshot(False, positions=owned_positions,
                                            reason=f"strategy-owned position {ticket} has invalid volume")

    seen_positions = set()
    for item in owned_positions:
        ticket = int(item.ticket)
        if ticket in seen_positions:
            return StrategyExposureSnapshot(False, positions=owned_positions,
                                            reason=f"duplicate strategy-owned position ticket {ticket}")
        seen_positions.add(ticket)

    try:
        orders = mt5_module.orders_get()
    except Exception as exc:
        return StrategyExposureSnapshot(False, positions=owned_positions, positions_available=True,
                                        reason=f"orders_get failed ({type(exc).__name__})")
    if orders is None:
        return StrategyExposureSnapshot(False, positions=owned_positions, positions_available=True,
                                        reason="orders_get returned None; pending-order state unavailable")

    try:
        owned_orders = tuple(o for o in orders if getattr(o, "magic", None) == expected_magic)
    except Exception as exc:
        return StrategyExposureSnapshot(False, positions=owned_positions, positions_available=True,
                                        reason=f"broker pending orders could not be inspected ({type(exc).__name__})")

    seen_orders = set()
    for item in owned_orders:
        ticket = _positive_int(getattr(item, "ticket", None))
        symbol = getattr(item, "symbol", None)
        try:
            volume = float(getattr(item, "volume", 0.0) or 0.0)
        except (TypeError, ValueError, OverflowError):
            volume = 0.0
        if not ticket or not isinstance(symbol, str) or not symbol.strip():
            return StrategyExposureSnapshot(False, positions=owned_positions, positions_available=True,
                                            reason="strategy-owned pending order has invalid ticket or symbol")
        if ticket in seen_orders:
            return StrategyExposureSnapshot(False, positions=owned_positions, positions_available=True,
                                            reason=f"duplicate strategy-owned pending order ticket {ticket}")
        seen_orders.add(ticket)
        if not math.isfinite(volume) or volume <= 0:
            return StrategyExposureSnapshot(False, positions=owned_positions, positions_available=True,
                                            reason=f"strategy-owned pending order {ticket} has invalid volume")

    return StrategyExposureSnapshot(
        True, positions=owned_positions, pending_orders=owned_orders, positions_available=True,
        reason="broker positions and pending orders read successfully",
    )


@dataclass(frozen=True)
class ExposureRecoveryComparison:
    """Exact-ticket comparison of broker exposure and persisted strategy records."""
    ok: bool
    broker_only_positions: tuple = ()
    persisted_only_positions: tuple = ()
    mismatched_positions: tuple = ()
    broker_only_orders: tuple = ()
    persisted_only_orders: tuple = ()
    mismatched_orders: tuple = ()
    reason: str = ""


def compare_strategy_exposure(snapshot: StrategyExposureSnapshot,
                              persisted_positions, persisted_pending_orders):
    """Compare broker exposure with persisted records by exact ticket.

    Each persisted item must expose ticket, symbol and volume. This helper
    deliberately does not match by symbol alone. It reports discrepancies;
    callers must latch new entries and preserve broker-confirmed positions
    for management rather than auto-closing or silently adopting mismatches.
    """
    if not snapshot.ok:
        return ExposureRecoveryComparison(False, reason=snapshot.reason)

    def index_records(records, label):
        indexed = {}

        def field(record, name, default=None):
            # Supabase returns JSON objects (dicts), while broker adapters and
            # unit tests commonly expose attribute-based MT5 records.
            if isinstance(record, dict):
                return record.get(name, default)
            return getattr(record, name, default)

        for record in records or ():
            ticket = _positive_int(field(record, "ticket"))
            symbol = field(record, "symbol")
            try:
                volume = float(field(record, "volume", 0.0) or 0.0)
            except (TypeError, ValueError, OverflowError):
                volume = 0.0
            if not ticket or not isinstance(symbol, str) or not symbol.strip():
                raise ValueError(f"{label} record has invalid ticket or symbol")
            if not math.isfinite(volume) or volume <= 0:
                raise ValueError(f"{label} record {ticket} has invalid volume")
            if ticket in indexed:
                raise ValueError(f"duplicate {label} ticket {ticket}")
            indexed[ticket] = (symbol, volume)
        return indexed

    try:
        broker_pos = index_records(snapshot.positions, "broker position")
        saved_pos = index_records(persisted_positions, "persisted position")
        broker_ord = index_records(snapshot.pending_orders, "broker pending order")
        saved_ord = index_records(persisted_pending_orders, "persisted pending order")
    except ValueError as exc:
        return ExposureRecoveryComparison(False, reason=str(exc))

    def compare(broker, saved):
        broker_only = tuple(sorted(set(broker) - set(saved)))
        saved_only = tuple(sorted(set(saved) - set(broker)))
        mismatched = tuple(sorted(
            ticket for ticket in set(broker) & set(saved)
            if broker[ticket][0] != saved[ticket][0]
            or abs(broker[ticket][1] - saved[ticket][1]) > 1e-8
        ))
        return broker_only, saved_only, mismatched

    bp, sp, mp = compare(broker_pos, saved_pos)
    bo, so, mo = compare(broker_ord, saved_ord)
    clean = not any((bp, sp, mp, bo, so, mo))
    return ExposureRecoveryComparison(
        clean, bp, sp, mp, bo, so, mo,
        "broker and persisted exposure match by exact ticket" if clean
        else "exposure mismatch: operator reconciliation required",
    )
