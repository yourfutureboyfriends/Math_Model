"""
Order states of the order management system (api/oms) and the rules between them.

The application keeps its own normalised state next to the broker's raw status (never instead of it). States:

  draft               terms recorded, not yet checked
  validated           pre-submission checks passed; not yet claimed for submission
  submitting          claimed by exactly one request (atomic claim); the broker call is in flight
  submission_unknown  the broker call failed after it may have been sent (timeout, reset): the outcome is uncertain
                      and is settled by looking the order up by its client order id — never by re-submitting
  acknowledged        the broker (or the local simulator) holds the order; nothing filled yet
  partially_filled    some quantity filled; the remainder is still working
  cancel_pending      cancellation requested; NOT yet confirmed (fills can still arrive)
  filled              the requested quantity filled (terminal)
  cancelled           confirmed cancelled; may carry a partial fill (terminal)
  rejected            refused by the broker or the adapter before acceptance (terminal)
  expired             time in force ran out (terminal); may carry a partial fill

Transitions are monotone: a terminal order never re-opens, and an older broker report can't move an order back
(out-of-order delivery). Quantities come from executions, not from status labels.
"""
from __future__ import annotations

from typing import Dict, FrozenSet, Optional

DRAFT, VALIDATED, SUBMITTING, UNKNOWN = "draft", "validated", "submitting", "submission_unknown"
ACK, PARTIAL, CANCEL_PENDING = "acknowledged", "partially_filled", "cancel_pending"
FILLED, CANCELLED, REJECTED, EXPIRED = "filled", "cancelled", "rejected", "expired"

STATES = (DRAFT, VALIDATED, SUBMITTING, UNKNOWN, ACK, PARTIAL, CANCEL_PENDING, FILLED, CANCELLED, REJECTED, EXPIRED)
TERMINAL: FrozenSet[str] = frozenset({FILLED, CANCELLED, REJECTED, EXPIRED})
WORKING: FrozenSet[str] = frozenset({ACK, PARTIAL, CANCEL_PENDING})
UNSETTLED: FrozenSet[str] = frozenset({SUBMITTING, UNKNOWN})        # outcome not yet known: blocks a new attempt

# progress rank: a report can only move an order forward (equal rank = same stage, allowed for data updates)
_RANK: Dict[str, int] = {DRAFT: 0, VALIDATED: 1, SUBMITTING: 2, UNKNOWN: 3, ACK: 4, PARTIAL: 5, CANCEL_PENDING: 6,
                         FILLED: 9, CANCELLED: 9, REJECTED: 9, EXPIRED: 9}

ALLOWED = {
    DRAFT: {VALIDATED, REJECTED},
    VALIDATED: {SUBMITTING, REJECTED},
    SUBMITTING: {ACK, PARTIAL, FILLED, REJECTED, UNKNOWN, CANCELLED, EXPIRED, CANCEL_PENDING},
    UNKNOWN: {ACK, PARTIAL, FILLED, REJECTED, CANCELLED, EXPIRED, CANCEL_PENDING},
    ACK: {PARTIAL, FILLED, CANCEL_PENDING, CANCELLED, EXPIRED, REJECTED},
    PARTIAL: {PARTIAL, FILLED, CANCEL_PENDING, CANCELLED, EXPIRED},
    CANCEL_PENDING: {PARTIAL, FILLED, CANCELLED, EXPIRED, ACK},
}


def can_move(frm: str, to: str) -> bool:
    """Whether `frm` → `to` is allowed (same state is a no-op, always allowed)."""
    if frm == to:
        return True
    if frm in TERMINAL:
        return False
    return to in ALLOWED.get(frm, set())


def resolve(current: str, reported: str, filled: float, quantity: float) -> str:
    """The state to keep when a broker / simulator report says `reported`.

    - terminal stays terminal;
    - quantity decides between acknowledged / partially filled / filled (status labels can lag executions);
    - while a cancel is pending, a working report doesn't clear it (the request is still outstanding);
    - a report that would move the order backwards (out-of-order delivery) is ignored."""
    if current in TERMINAL:
        return current
    eps = 1e-9
    if reported in (ACK, PARTIAL, FILLED):
        if filled >= quantity - eps:
            reported = FILLED
        elif filled > eps:
            reported = PARTIAL
        else:
            reported = ACK                                    # a "filled" label without executions is not a fill yet
    if current == CANCEL_PENDING and reported in (ACK, PARTIAL):
        return CANCEL_PENDING
    if _RANK.get(reported, 0) < _RANK.get(current, 0) and reported not in TERMINAL:
        return current
    return reported if can_move(current, reported) else current


# ── raw broker status → normalised state ─────────────────────────────────────
# Alpaca Trading API order statuses (https://docs.alpaca.markets/docs/orders-at-alpaca#order-lifecycle)
ALPACA = {"new": ACK, "accepted": ACK, "pending_new": ACK, "accepted_for_bidding": ACK, "calculated": ACK,
          "held": ACK, "done_for_day": ACK, "stopped": ACK, "suspended": ACK, "pending_replace": ACK,
          "replaced": CANCELLED, "partially_filled": PARTIAL, "filled": FILLED, "pending_cancel": CANCEL_PENDING,
          "canceled": CANCELLED, "expired": EXPIRED, "rejected": REJECTED}


def from_alpaca(status: Optional[str]) -> str:
    """Alpaca's raw order status → the normalised state (unknown labels are treated as still working)."""
    return ALPACA.get((status or "").lower(), ACK)
