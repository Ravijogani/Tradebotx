"""Fail-closed MT5 market-entry execution classification and reconciliation.

This module deliberately does not guess a position from symbol alone. MT5
orders, deals and positions have distinct identifiers. A broker response that
cannot be joined through its deal's position_id remains UNCERTAIN and must not
be retried as though no fill occurred.
"""
from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Optional


class ExecutionStatus(str, Enum):
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"
    UNRECONCILED = "UNRECONCILED"


@dataclass(frozen=True)
class ExecutionOutcome:
    status: ExecutionStatus
    order_ticket: Optional[int] = None
    deal_ticket: Optional[int] = None
    position_ticket: Optional[int] = None
    filled_volume: float = 0.0
    fill_price: Optional[float] = None
    reason: str = ""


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

    if not deal_ticket:
        return ExecutionOutcome(
            ExecutionStatus.UNRECONCILED,
            order_ticket=order_ticket,
            filled_volume=volume,
            fill_price=price if math.isfinite(price) and price > 0 else None,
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
