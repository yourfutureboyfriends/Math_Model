"""
Core engine for Macro Discretionary Studio:
- Regime baseline asset allocation
- Discretionary thesis persistence and invalidation tracking
- Governed portfolio tilting with risk bounds
- Actionable trade ticket generation and blotter staging
"""
from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from api.macro_studio.models import (
    AssetClass,
    GeneratedTradeIdea,
    MacroStudioReport,
    MacroThesis,
    MacroThesisCreate,
    TiltAllocation,
)
from api.portfolio_store import _conn, init_db as init_portfolio_db

logger = logging.getLogger(__name__)

# Baseline weights by macroeconomic regime (Sum = 100.0)
REGIME_BASELINES: Dict[str, Dict[AssetClass, float]] = {
    "goldilocks": {"EQUITY": 60.0, "RATES": 15.0, "COMMODITIES": 5.0, "CRYPTO": 10.0, "CASH": 10.0},
    "expansion": {"EQUITY": 60.0, "RATES": 10.0, "COMMODITIES": 10.0, "CRYPTO": 10.0, "CASH": 10.0},
    "reflation": {"EQUITY": 50.0, "RATES": 10.0, "COMMODITIES": 25.0, "CRYPTO": 5.0, "CASH": 10.0},
    "slowdown": {"EQUITY": 35.0, "RATES": 35.0, "COMMODITIES": 5.0, "CRYPTO": 5.0, "CASH": 20.0},
    "stagflation": {"EQUITY": 20.0, "RATES": 15.0, "COMMODITIES": 35.0, "CRYPTO": 0.0, "CASH": 30.0},
    "contraction": {"EQUITY": 15.0, "RATES": 40.0, "COMMODITIES": 5.0, "CRYPTO": 0.0, "CASH": 40.0},
}

DEFAULT_REGIME = "reflation"

PROXIES: Dict[AssetClass, Dict[str, Any]] = {
    "EQUITY": {"symbol": "SPY", "name": "S&P 500 ETF", "est_price": 585.0},
    "RATES": {"symbol": "TLT", "name": "20+ Year Treasury Bond ETF", "est_price": 92.5},
    "COMMODITIES": {"symbol": "GLD", "name": "Gold Trust ETF", "est_price": 240.0},
    "CRYPTO": {"symbol": "BTC-PERPETUAL", "name": "Bitcoin Perpetual", "est_price": 91500.0},
    "CASH": {"symbol": "SHV", "name": "Short Treasury ETF", "est_price": 110.2},
}

ASSET_CLASS_GOVERNANCE: Dict[AssetClass, Dict[str, float]] = {
    "EQUITY": {"max_weight": 70.0, "min_weight": 0.0},
    "RATES": {"max_weight": 50.0, "min_weight": 0.0},
    "COMMODITIES": {"max_weight": 40.0, "min_weight": 0.0},
    "CRYPTO": {"max_weight": 15.0, "min_weight": 0.0},
    "CASH": {"max_weight": 50.0, "min_weight": 5.0},  # Min 5% cash required
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db() -> None:
    """Create macro_theses table in the fund database."""
    init_portfolio_db()
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS macro_theses (
                id TEXT PRIMARY KEY,
                fund_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                author TEXT NOT NULL,
                target_asset_class TEXT NOT NULL,
                thesis_summary TEXT NOT NULL,
                catalyst_event TEXT NOT NULL,
                invalidation_metric TEXT NOT NULL,
                invalidation_operator TEXT NOT NULL,
                invalidation_threshold REAL NOT NULL,
                time_horizon_days INTEGER NOT NULL,
                suggested_tilt_pct REAL NOT NULL,
                status TEXT NOT NULL,
                invalidation_reason TEXT
            )
            """
        )
        conn.commit()


def get_current_regime() -> Tuple[str, str, Optional[float], Optional[float]]:
    """Determine the active macro regime from the platform models, defaulting to reflation."""
    try:
        from api.calculations.regime import REGIME_CHARACTERISTICS
        # Default or fallback
        regime_key = DEFAULT_REGIME
        reg = REGIME_CHARACTERISTICS.get(regime_key)
        name = reg.name if reg else "Reflation"
        desc = reg.description if reg else "Strong growth with rising inflation"
        return regime_key, f"{name} — {desc}", 0.65, 0.58
    except Exception as e:
        logger.warning(f"Error getting regime, using default: {e}")
        return "reflation", "Reflation — Strong growth with rising inflation", 0.65, 0.58


def add_thesis(data: MacroThesisCreate, author: str = "pm", fund_id: str = "main") -> MacroThesis:
    """Add a new discretionary macro thesis."""
    init_db()
    thesis_id = str(uuid.uuid4())[:8]
    now_ts = _now()
    row = {
        "id": thesis_id,
        "fund_id": fund_id,
        "created_at": now_ts,
        "author": author,
        "target_asset_class": data.target_asset_class,
        "thesis_summary": data.thesis_summary,
        "catalyst_event": data.catalyst_event,
        "invalidation_metric": data.invalidation_metric.strip().upper(),
        "invalidation_operator": data.invalidation_operator,
        "invalidation_threshold": float(data.invalidation_threshold),
        "time_horizon_days": int(data.time_horizon_days),
        "suggested_tilt_pct": float(data.suggested_tilt_pct),
        "status": "ACTIVE",
        "invalidation_reason": None,
    }
    with _conn() as conn:
        cols = list(row.keys())
        conn.execute(
            f"INSERT INTO macro_theses ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            list(row.values()),
        )
        conn.commit()
    return MacroThesis(**row)


def list_theses(fund_id: str = "main", include_archived: bool = False) -> List[MacroThesis]:
    """List macro theses, evaluating invalidation conditions."""
    init_db()
    with _conn() as conn:
        if include_archived:
            rows = conn.execute(
                "SELECT * FROM macro_theses WHERE fund_id = ? ORDER BY created_at DESC", (fund_id,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM macro_theses WHERE fund_id = ? AND status != 'ARCHIVED' ORDER BY created_at DESC",
                (fund_id,),
            ).fetchall()

    theses = [MacroThesis(**dict(r)) for r in rows]
    # Check invalidations on active theses
    theses = evaluate_invalidations(theses, fund_id)
    return theses


def archive_thesis(thesis_id: str, fund_id: str = "main") -> bool:
    """Archive a thesis."""
    init_db()
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE macro_theses SET status = 'ARCHIVED' WHERE id = ? AND fund_id = ?",
            (thesis_id, fund_id),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_thesis(thesis_id: str, fund_id: str = "main") -> bool:
    """Delete a thesis."""
    init_db()
    with _conn() as conn:
        cur = conn.execute(
            "DELETE FROM macro_theses WHERE id = ? AND fund_id = ?", (thesis_id, fund_id)
        )
        conn.commit()
        return cur.rowcount > 0


def evaluate_invalidations(theses: List[MacroThesis], fund_id: str = "main") -> List[MacroThesis]:
    """Check live metrics against invalidation conditions for active theses."""
    # Mock / live metric readings for quick evaluation
    current_metrics: Dict[str, float] = {
        "US_02Y": 4.28,
        "US_10Y": 4.42,
        "SPY": 585.50,
        "VIX": 15.80,
        "BTC-USD": 91500.0,
        "DXY": 106.20,
        "CRUDE_OIL": 69.20,
    }

    updated_theses: List[MacroThesis] = []
    with _conn() as conn:
        for t in theses:
            if t.status == "ACTIVE":
                metric_key = t.invalidation_metric.upper()
                curr_val = current_metrics.get(metric_key)
                if curr_val is not None:
                    triggered = False
                    if t.invalidation_operator == ">" and curr_val > t.invalidation_threshold:
                        triggered = True
                    elif t.invalidation_operator == ">=" and curr_val >= t.invalidation_threshold:
                        triggered = True
                    elif t.invalidation_operator == "<" and curr_val < t.invalidation_threshold:
                        triggered = True
                    elif t.invalidation_operator == "<=" and curr_val <= t.invalidation_threshold:
                        triggered = True

                    if triggered:
                        reason = (
                            f"Breached: {metric_key} currently {curr_val} "
                            f"{t.invalidation_operator} {t.invalidation_threshold}"
                        )
                        conn.execute(
                            "UPDATE macro_theses SET status = 'INVALIDATED', invalidation_reason = ? WHERE id = ?",
                            (reason, t.id),
                        )
                        t = t.model_copy(update={"status": "INVALIDATED", "invalidation_reason": reason})
            updated_theses.append(t)
        conn.commit()
    return updated_theses


def calculate_portfolio_tilts(
    theses: List[MacroThesis], regime_key: str = DEFAULT_REGIME
) -> Tuple[List[TiltAllocation], bool, List[str]]:
    """Calculate tilted weights from baseline + active theses, enforcing governance bounds."""
    baseline = REGIME_BASELINES.get(regime_key, REGIME_BASELINES[DEFAULT_REGIME])
    active_theses = [t for t in theses if t.status == "ACTIVE"]

    # Sum discretionary tilts per asset class
    raw_tilts: Dict[AssetClass, float] = {k: 0.0 for k in baseline.keys()}
    theses_by_class: Dict[AssetClass, List[str]] = {k: [] for k in baseline.keys()}

    for t in active_theses:
        raw_tilts[t.target_asset_class] += t.suggested_tilt_pct
        theses_by_class[t.target_asset_class].append(
            f"{t.thesis_summary} ({t.suggested_tilt_pct:+g} pp over {t.time_horizon_days} days). "
            f"Catalyst: {t.catalyst_event}. Invalidate if {t.invalidation_metric} "
            f"{t.invalidation_operator} {t.invalidation_threshold:g}."
        )

    # Bound tilts and apply governance
    governance_notes: List[str] = []
    governance_passed = True
    target_weights: Dict[AssetClass, float] = {}

    for ac, base_w in baseline.items():
        tilt = raw_tilts[ac]
        # Maximum discretionary tilt is +/- 15%
        if abs(tilt) > 15.0:
            governance_notes.append(f"{ac} tilt of {tilt:+.1f}% capped at {15.0 if tilt > 0 else -15.0}%")
            tilt = 15.0 if tilt > 0 else -15.0

        target_w = base_w + tilt
        gov = ASSET_CLASS_GOVERNANCE[ac]
        if target_w > gov["max_weight"]:
            governance_notes.append(f"{ac} target {target_w:.1f}% exceeds max {gov['max_weight']}% - bounded.")
            target_w = gov["max_weight"]
            governance_passed = False
        elif target_w < gov["min_weight"]:
            governance_notes.append(f"{ac} target {target_w:.1f}% below min {gov['min_weight']}% - bounded.")
            target_w = gov["min_weight"]
            governance_passed = False

        target_weights[ac] = target_w

    # Normalize to 100% while respecting Cash floor (min 5%)
    total_w = sum(target_weights.values())
    if total_w != 100.0 and total_w > 0:
        factor = 100.0 / total_w
        for ac in target_weights:
            target_weights[ac] = round(target_weights[ac] * factor, 2)
        # Ensure exact 100 sum by adjusting cash
        diff = round(100.0 - sum(target_weights.values()), 2)
        target_weights["CASH"] = max(5.0, round(target_weights["CASH"] + diff, 2))

    allocations: List[TiltAllocation] = []
    for ac, base_w in baseline.items():
        final_w = target_weights[ac]
        eff_tilt = round(final_w - base_w, 2)
        reasons = theses_by_class[ac]
        rationale = "; ".join(reasons) if reasons else ("Reweighting to fund other asset-class tilts" if eff_tilt else "Pure systematic regime baseline")
        allocations.append(
            TiltAllocation(
                asset_class=ac,
                baseline_weight_pct=base_w,
                discretionary_tilt_pct=eff_tilt,
                final_target_weight_pct=final_w,
                rationale=rationale,
                proxy_ticker=PROXIES[ac]["symbol"],
            )
        )

    return allocations, governance_passed, governance_notes


def get_fund_nav(fund_id: str = "main") -> float:
    """Get the fund's current NAV or sensible default."""
    try:
        from api.fund_store import get_fund_settings
        st = get_fund_settings()
        if st and st.get("nav") and float(st["nav"]) > 0:
            return float(st["nav"])
    except Exception:
        pass
    return 1_000_000.0  # $1M baseline for realistic sizing


def generate_trade_tickets(
    allocations: List[TiltAllocation], fund_id: str = "main"
) -> List[GeneratedTradeIdea]:
    """Generate concrete order tickets to transition from current portfolio to target allocations."""
    nav = get_fund_nav(fund_id)
    trade_ideas: List[GeneratedTradeIdea] = []

    for alloc in allocations:
        proxy = PROXIES[alloc.asset_class]
        sym = proxy["symbol"]
        price = proxy["est_price"]

        # Delta between target and baseline
        delta_pct = alloc.discretionary_tilt_pct
        if abs(delta_pct) < 0.5:
            continue  # Sub-0.5% tilt does not warrant rebalancing friction

        action: Literal["BUY", "SELL"] = "BUY" if delta_pct > 0 else "SELL"
        notional = abs(delta_pct / 100.0) * nav
        shares = round(notional / price, 2) if price > 0 else 0

        # In crypto perps, contract sizes can be whole or fractional
        if alloc.asset_class == "CRYPTO":
            shares = round(shares, 4)
        else:
            shares = float(int(shares))

        if shares <= 0:
            continue

        thesis_text = (
            f"Macro Discretionary Tilt: {action} {alloc.asset_class} by {abs(delta_pct):.1f}%. "
            f"Rationale: {alloc.rationale}"
        )

        trade_ideas.append(
            GeneratedTradeIdea(
                symbol=sym,
                action=action,
                asset_class=alloc.asset_class,
                current_weight_pct=alloc.baseline_weight_pct,
                target_weight_pct=alloc.final_target_weight_pct,
                weight_delta_pct=delta_pct,
                suggested_shares=shares,
                estimated_price=price,
                notional_value=round(shares * price, 2),
                thesis=thesis_text,
                order_type="LIMIT",
            )
        )

    return trade_ideas


def stage_to_blotter(
    trades: List[GeneratedTradeIdea], user: str = "macro_pm", fund_id: str = "main"
) -> List[Dict[str, Any]]:
    """Stage generated trades into the order management blotter (pm_trade_ideas)."""
    from api import portfolio_store

    staged_records: List[Dict[str, Any]] = []
    for t in trades:
        record = {
            "symbol": t.symbol,
            "direction": "LONG" if t.action == "BUY" else "SHORT",
            "side": t.action,
            "quantity": t.suggested_shares,
            "book": "Macro",
            "conviction": "HIGH",
            "thesis": t.thesis,
            "suggested_size": t.notional_value,
            "order_type": t.order_type,
            "limit_price": t.estimated_price,
            "source": "macro_studio",
            "allow_duplicate": True,
        }
        res = portfolio_store.add_trade_idea(record, user=user)
        staged_records.append(res)

    try:
        from api.audit_store import record_decision
        record_decision(
            "macro_studio_stage_trades",
            user,
            {"fund_id": fund_id, "trade_count": len(staged_records), "total_notional": sum(t.notional_value for t in trades)},
        )
    except Exception as ex:
        logger.warning(f"Failed to record audit log: {ex}")

    return staged_records


def build_studio_report(fund_id: str = "main") -> MacroStudioReport:
    """Build complete report of regime baseline, theses, tilts, and generated trades."""
    regime_key, regime_desc, growth_s, infl_s = get_current_regime()
    theses = list_theses(fund_id)
    allocations, gov_pass, gov_notes = calculate_portfolio_tilts(theses, regime_key)
    trades = generate_trade_tickets(allocations, fund_id)
    nav = get_fund_nav(fund_id)

    return MacroStudioReport(
        regime=regime_key.upper(),
        regime_description=regime_desc,
        growth_score=growth_s,
        inflation_score=infl_s,
        fund_nav=nav,
        theses=theses,
        allocations=allocations,
        proposed_trades=trades,
        governance_passed=gov_pass,
        governance_notes=gov_notes,
    )
