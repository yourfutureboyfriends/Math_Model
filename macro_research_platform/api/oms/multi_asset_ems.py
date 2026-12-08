"""
Multi-Asset EMS / Execution Abstractions, Parameterized Algos, Short-Sale Locates,
Multi-Book Block Allocation & Intraday TCA (Phase 3).

Strict safety invariant: LIVE_ENABLED remains False in `api/oms/modes.py`. All multi-asset adapters
(FIX 4.4 / IBKR TWS-Gateway) refuse live routing and operate in paper/fixture/read-only validation
mode until explicitly enabled via code change + written live-execution sign-off.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple, runtime_checkable

VALID_ALGOS = ("TWAP", "VWAP", "POV", "IS")
VALID_URGENCIES = ("passive", "neutral", "aggressive")


@dataclass(frozen=True)
class AlgoSpec:
    """Validated parameterized execution algorithm specification."""
    algorithm: str
    start_time: Optional[str] = None          # ISO timestamp or HH:MM UTC
    end_time: Optional[str] = None
    max_participation: Optional[float] = None # e.g. 0.10 for 10% POV
    urgency: str = "neutral"
    limit_price: Optional[float] = None

    def validate(self) -> List[str]:
        errs: List[str] = []
        if self.algorithm.upper() not in VALID_ALGOS:
            errs.append(f"algorithm must be one of {VALID_ALGOS}")
        if self.urgency.lower() not in VALID_URGENCIES:
            errs.append(f"urgency must be one of {VALID_URGENCIES}")
        if self.max_participation is not None and not (0.0 < float(self.max_participation) <= 0.50):
            errs.append("max_participation must be in (0, 0.50]")
        if self.limit_price is not None and float(self.limit_price) <= 0:
            errs.append("limit_price must be positive")
        if self.algorithm.upper() == "POV" and self.max_participation is None:
            errs.append("POV algorithm requires max_participation")
        return errs

    def to_fix_tags(self) -> Dict[str, Any]:
        """Serialize to vendor-neutral FIX-style execution instruction dictionary."""
        errs = self.validate()
        if errs:
            raise ValueError("; ".join(errs))
        out: Dict[str, Any] = {"TargetStrategy": self.algorithm.upper(), "Urgency": self.urgency.lower()}
        if self.start_time:
            out["EffectiveTime"] = self.start_time
        if self.end_time:
            out["ExpireTime"] = self.end_time
        if self.max_participation is not None:
            out["ParticipationRate"] = float(self.max_participation)
        if self.limit_price is not None:
            out["Price"] = float(self.limit_price)
        return out


# ── Short-Sale Locate Verification Hook (Fail-Closed) ────────────────────────
@runtime_checkable
class ShortLocateProvider(Protocol):
    name: str
    def locate(self, symbol: str, quantity: float, account: str) -> Dict[str, Any]: ...


_LOCATE_PROVIDER: Optional[ShortLocateProvider] = None


def register_locate_provider(provider: Optional[ShortLocateProvider]) -> None:
    global _LOCATE_PROVIDER
    _LOCATE_PROVIDER = provider


def verify_short_locate(symbol: str, side: str, quantity: float, current_qty: float,
                        asset_class: str = "equity", account: str = "default") -> Dict[str, Any]:
    """Fail-closed Reg SHO / prime-broker short-sale locate verification.
    Required whenever a SELL order in cash equity/ETF creates or increases a short position."""
    ac = (asset_class or "equity").lower()
    is_short_increasing = str(side).upper() == "SELL" and (float(current_qty) - float(quantity)) < -1e-9
    if not is_short_increasing or ac not in ("equity", "etf"):
        return {"required": False, "approved": True, "locate_id": None}

    short_needed = abs(min(0.0, float(current_qty) - float(quantity)) - min(0.0, float(current_qty)))
    if _LOCATE_PROVIDER is None:
        return {
            "required": True,
            "approved": False,
            "short_quantity": round(short_needed, 6),
            "reason": f"Short-sale locate required for {short_needed:g} {symbol}, but no PB locate provider is configured.",
        }
    res = _LOCATE_PROVIDER.locate(symbol.upper(), short_needed, account)
    approved = bool(res.get("approved") and res.get("locate_id") and float(res.get("located_qty") or 0) >= short_needed - 1e-9)
    return {
        "required": True,
        "approved": approved,
        "provider": getattr(_LOCATE_PROVIDER, "name", type(_LOCATE_PROVIDER).__name__),
        "short_quantity": round(short_needed, 6),
        "locate_id": res.get("locate_id"),
        "borrow_rate_bps": res.get("borrow_rate_bps"),
        "reason": None if approved else (res.get("reason") or "locate refused or insufficient quantity"),
    }


# ── Multi-Asset Execution Adapter Scaffolding (FIX 4.4 / IBKR) ───────────────
@dataclass
class MultiAssetExecutionAdapter:
    """Broker-agnostic multi-asset adapter base (FIX 4.4 / IBKR TWS-Gateway).
    Hard-enforces `api.oms.modes.LIVE_ENABLED` so live orders are always refused while disabled."""
    name: str
    protocol: str  # "FIX_4.4" | "IBKR_TWS"
    supported_asset_classes: Tuple[str, ...] = ("equity", "etf", "future", "fx_spot", "fx_forward", "bond", "option")
    paper_only: bool = True
    session_config: Dict[str, Any] = field(default_factory=dict)

    def build_new_order_single(
        self,
        client_order_id: str,
        contract: Dict[str, Any],
        side: str,
        quantity: float,
        order_type: str = "LIMIT",
        limit_price: Optional[float] = None,
        tif: str = "DAY",
        algo: Optional[AlgoSpec] = None,
        mode: str = "broker_paper",
    ) -> Dict[str, Any]:
        from api.oms import modes
        if mode == "live" or (not self.paper_only and not modes.LIVE_ENABLED):
            raise RuntimeError("Live execution is disabled (api.oms.modes.LIVE_ENABLED is False)")
        ac = str(contract.get("asset_class") or "").lower()
        if ac not in self.supported_asset_classes:
            raise ValueError(f"{self.name} does not support asset_class {ac!r}")
        if ac in ("future", "option") and not contract.get("expiry"):
            raise ValueError(f"{ac} order requires contract expiry")
        msg: Dict[str, Any] = {
            "protocol": self.protocol,
            "adapter": self.name,
            "mode": mode,
            "ClOrdID": client_order_id,
            "Symbol": contract["symbol"],
            "SecurityType": {
                "equity": "CS", "etf": "CS", "future": "FUT", "option": "OPT",
                "fx_spot": "FOR", "fx_forward": "FXFWD", "bond": "CORP",
            }.get(ac, "CS"),
            "Side": "1" if str(side).upper() == "BUY" else "2",
            "OrderQty": float(quantity),
            "OrdType": {"MARKET": "1", "LIMIT": "2", "STOP": "3", "STOP_LIMIT": "4"}.get(order_type.upper(), "2"),
            "TimeInForce": {"DAY": "0", "GTC": "1", "IOC": "3", "FOK": "4"}.get(tif.upper(), "0"),
            "Currency": contract.get("currency") or "USD",
            "Multiplier": float(contract.get("multiplier") or 1.0),
        }
        if limit_price is not None:
            msg["Price"] = float(limit_price)
        if contract.get("expiry"):
            msg["MaturityMonthYear"] = str(contract["expiry"])[:7].replace("-", "")
        if contract.get("strike") is not None:
            msg["StrikePrice"] = float(contract["strike"])
        if contract.get("right"):
            msg["PutOrCall"] = 1 if str(contract["right"]).upper().startswith("C") else 0
        if algo is not None:
            msg["AlgoParams"] = algo.to_fix_tags()
        return msg


# ── Multi-Book / Block Order Allocation ──────────────────────────────────────
def allocate_block_fill(
    filled_qty: float,
    avg_fill_price: float,
    book_targets: Mapping[str, float],
    lot_size: float = 1.0,
    method: str = "pro_rata",
) -> Dict[str, Any]:
    """Allocate a block execution across multiple books/sleeves conserving exact filled quantity
    and average fill price (pro-rata with largest-remainder lot assignment)."""
    qty = float(filled_qty)
    lot = max(float(lot_size), 1e-8)
    targets = {b: max(0.0, float(q)) for b, q in book_targets.items() if float(q) > 0}
    tot_tgt = sum(targets.values())
    if qty <= 0 or tot_tgt <= 0:
        return {"allocated_total": 0.0, "avg_fill_price": avg_fill_price, "allocations": {}}

    fill_lots = int(round(qty / lot))
    if method == "priority":
        rem = fill_lots
        alloc_lots: Dict[str, int] = {}
        for b, tq in targets.items():
            want = int(round(tq / lot))
            give = min(rem, want)
            alloc_lots[b] = give
            rem -= give
    else:
        exact = {b: fill_lots * (tq / tot_tgt) for b, tq in targets.items()}
        alloc_lots = {b: int(math.floor(v)) for b, v in exact.items()}
        rem = fill_lots - sum(alloc_lots.values())
        for b, _ in sorted(exact.items(), key=lambda kv: -(kv[1] - alloc_lots[kv[0]])):
            if rem <= 0:
                break
            alloc_lots[b] += 1
            rem -= 1

    allocs = {
        b: {
            "quantity": round(lots * lot, 8),
            "avg_price": float(avg_fill_price),
            "notional": round(lots * lot * float(avg_fill_price), 2),
        }
        for b, lots in alloc_lots.items()
    }
    return {
        "method": method,
        "allocated_total": round(sum(v["quantity"] for v in allocs.values()), 8),
        "avg_fill_price": float(avg_fill_price),
        "allocations": allocs,
    }


# ── Enhanced Intraday TCA (Arrival, Interval VWAP/TWAP & Markouts) ───────────
def intraday_tca(
    side: str,
    fill_price: float,
    quantity: float,
    arrival_price: float,
    interval_vwap: Optional[float] = None,
    interval_twap: Optional[float] = None,
    markout_prices: Optional[Mapping[str, float]] = None,
    explicit_fees: float = 0.0,
) -> Dict[str, Any]:
    """Compute signed execution slippage (bps, positive = cost / worse than benchmark) against
    arrival price, interval VWAP/TWAP, plus post-trade markouts (+5m, +30m, +1d)."""
    sgn = 1.0 if str(side).upper() == "BUY" else -1.0
    notional = abs(float(quantity) * float(arrival_price))
    if arrival_price <= 0 or notional <= 0:
        raise ValueError("arrival_price and quantity must be positive")

    def _slip_bps(bench: Optional[float]) -> Optional[float]:
        if bench is None or bench <= 0:
            return None
        return round(sgn * (float(fill_price) - float(bench)) / float(bench) * 1e4, 2)

    fee_bps = round(float(explicit_fees) / notional * 1e4, 2)
    arr_bps = _slip_bps(arrival_price)
    markouts: Dict[str, float] = {}
    for horizon, mpx in (markout_prices or {}).items():
        if mpx and float(mpx) > 0:
            # Positive markout = price moved in our favor after the fill (good timing / adverse-selection check)
            markouts[horizon] = round(sgn * (float(mpx) - float(fill_price)) / float(fill_price) * 1e4, 2)

    return {
        "side": str(side).upper(),
        "notional": round(notional, 2),
        "arrival_slippage_bps": arr_bps,
        "vwap_slippage_bps": _slip_bps(interval_vwap),
        "twap_slippage_bps": _slip_bps(interval_twap),
        "explicit_fee_bps": fee_bps,
        "implementation_shortfall_bps": round((arr_bps or 0.0) + fee_bps, 2),
        "post_trade_markouts_bps": markouts,
    }
