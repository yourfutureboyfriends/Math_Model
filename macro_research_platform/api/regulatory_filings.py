"""
Institutional Macro Fund Regulatory Filings & Post-Trade MAR Surveillance (Phase 3).

Draft data-pack generators for mandatory macro/quant fund filings:
  1. SEC Form PF        — gross/net exposures by asset class, borrowings/margin, monthly returns, VaR, liquidity.
  2. CFTC / NFA CPO-PQR — commodity pool futures/options/swaps notional, margin-to-equity, FCM exposures.
  3. SEC Form 13F       — US Section 13(f) long equity/ETF/option holdings (CUSIP/value/shares).
  4. EMIR / MiFIR       — derivative trade report extract (UTI, LEI, CFI/SecurityType, notional, venue, timestamp).
  5. Post-Trade MAR Surveillance — wash-trade detection, marking-the-close detection, and cross-book
     allocation fairness anomalies.

All outputs are clearly marked `draft_for_compliance_review: True` and never auto-submitted.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compile_form_pf(
    period: str,
    fund_name: str,
    nav: float,
    positions: Sequence[Dict[str, Any]],
    margin_summary: Optional[Dict[str, Any]] = None,
    var_95_1d: Optional[float] = None,
    base_currency: str = "USD",
) -> Dict[str, Any]:
    """Compile a draft SEC Form PF Section 1b/2 data pack."""
    by_class: Dict[str, Dict[str, float]] = {}
    gross = 0.0
    net = 0.0
    for p in positions:
        ac = str(p.get("asset_class") or "equity").lower()
        mv = float(p.get("market_value") or 0.0)
        b = by_class.setdefault(ac, {"long": 0.0, "short": 0.0, "gross": 0.0, "net": 0.0})
        if mv >= 0:
            b["long"] += mv
        else:
            b["short"] += abs(mv)
        b["gross"] += abs(mv)
        b["net"] += mv
        gross += abs(mv)
        net += mv

    return {
        "filing": "SEC_FORM_PF",
        "draft_for_compliance_review": True,
        "period": period,
        "fund_name": fund_name,
        "base_currency": base_currency,
        "nav": round(float(nav), 2),
        "gross_asset_value": round(gross, 2),
        "net_exposure": round(net, 2),
        "gross_leverage": round(gross / nav, 4) if nav > 0 else None,
        "exposures_by_asset_class": {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in sorted(by_class.items())},
        "margin_and_borrowings": margin_summary or {},
        "risk_metrics": {"var_95_1d": var_95_1d, "var_95_1d_pct_nav": round(var_95_1d / nav, 6) if (var_95_1d and nav > 0) else None},
        "compiled_at": _now(),
    }


def compile_cpo_pqr(
    period: str,
    pool_name: str,
    nav: float,
    positions: Sequence[Dict[str, Any]],
    margin_summary: Optional[Dict[str, Any]] = None,
    fcm_balances: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Compile a draft CFTC/NFA Form CPO-PQR Schedule A/B/C pack for futures/swaps/commodity pools."""
    derivs = [p for p in positions if str(p.get("asset_class") or "").lower() in ("future", "option", "swap", "fx_forward", "ndf")]
    by_type: Dict[str, float] = {}
    for p in derivs:
        ac = str(p.get("asset_class") or "future").lower()
        mv = abs(float(p.get("market_value") or 0.0))
        by_type[ac] = by_type.get(ac, 0.0) + mv
    return {
        "filing": "CFTC_NFA_CPO_PQR",
        "draft_for_compliance_review": True,
        "period": period,
        "pool_name": pool_name,
        "nav": round(float(nav), 2),
        "derivative_positions_count": len(derivs),
        "derivative_gross_notional_by_type": {k: round(v, 2) for k, v in sorted(by_type.items())},
        "total_derivative_notional": round(sum(by_type.values()), 2),
        "margin_to_equity": (margin_summary or {}).get("margin_to_equity"),
        "initial_margin": (margin_summary or {}).get("initial_margin"),
        "variation_margin": (margin_summary or {}).get("variation_margin"),
        "fcm_counterparty_balances": {k: round(float(v), 2) for k, v in (fcm_balances or {}).items()},
        "compiled_at": _now(),
    }


def compile_form_13f(period: str, manager_name: str, positions: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compile a draft SEC Form 13F Information Table (long US listed equities/ETFs & listed equity options)."""
    rows: List[Dict[str, Any]] = []
    for p in positions:
        ac = str(p.get("asset_class") or "").lower()
        qty = float(p.get("quantity") or 0.0)
        country = str(p.get("country") or (p.get("instrument_meta") or {}).get("country") or "US").upper()
        if qty <= 0 or country != "US" or ac not in ("equity", "etf", "option"):
            continue
        mv = abs(float(p.get("market_value") or 0.0))
        meta = p.get("instrument_meta") or {}
        rows.append({
            "symbol": str(p.get("symbol") or "").upper(),
            "cusip": meta.get("cusip") or "UNMAPPED",
            "title_of_class": "PUT" if (ac == "option" and str(meta.get("right")).upper() == "P") else (
                "CALL" if ac == "option" else "COM"),
            "value_thousands_usd": round(mv / 1000.0, 2),
            "shares_or_principal": int(round(qty)),
            "investment_discretion": "SOLE",
        })
    return {
        "filing": "SEC_FORM_13F",
        "draft_for_compliance_review": True,
        "period": period,
        "manager_name": manager_name,
        "entry_count": len(rows),
        "total_value_thousands_usd": round(sum(r["value_thousands_usd"] for r in rows), 2),
        "information_table": rows,
        "compiled_at": _now(),
    }


def compile_emir_mifir_trades(fund_lei: str, executions: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compile EMIR / MiFIR transaction reporting records for executed trades."""
    records: List[Dict[str, Any]] = []
    for e in executions:
        records.append({
            "uti": e.get("uti") or f"UTI-{e.get('order_id')}-{e.get('exec_id')}",
            "reporting_counterparty_lei": fund_lei,
            "symbol": str(e.get("symbol") or "").upper(),
            "asset_class": str(e.get("asset_class") or "equity").lower(),
            "side": str(e.get("side") or "").upper(),
            "quantity": float(e.get("quantity") or 0.0),
            "price": float(e.get("price") or 0.0),
            "notional": round(abs(float(e.get("quantity") or 0.0) * float(e.get("price") or 0.0) * float(e.get("multiplier") or 1.0)), 2),
            "currency": str(e.get("currency") or "USD").upper(),
            "venue": e.get("venue") or "XOFF",
            "execution_timestamp": e.get("executed_at") or e.get("timestamp"),
        })
    return {
        "filing": "EMIR_MIFIR_TRADE_REPORT",
        "draft_for_compliance_review": True,
        "reporting_lei": fund_lei,
        "record_count": len(records),
        "records": records,
        "compiled_at": _now(),
    }


# ── Post-Trade Market Abuse Regulation (MAR / SEC) Surveillance ──────────────
def run_mar_surveillance(
    fills: Sequence[Dict[str, Any]],
    wash_window_seconds: int = 300,
    close_window_minutes: int = 5,
    close_share_threshold: float = 0.50,
    allocation_price_diff_bps: float = 25.0,
) -> Dict[str, Any]:
    """Automated post-trade MAR/SEC surveillance across fills:
      1. Wash-trade detection: opposing BUY & SELL fills in the same symbol within `wash_window_seconds`
         at similar prices (<= 15 bps).
      2. Marking-the-close detection: disproportionate volume executed in the final `close_window_minutes`
         of the session (default 15:55-16:00 ET / `minutes_to_close <= 5`).
      3. Cross-book allocation anomaly: fills on the same symbol & day across different books showing
         execution price dispersion exceeding `allocation_price_diff_bps`.
    """
    alerts: List[Dict[str, Any]] = []

    def _ts(f: Dict[str, Any]) -> Optional[float]:
        raw = f.get("executed_at") or f.get("timestamp")
        if not raw:
            return None
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
        except Exception:
            return None

    # 1. Wash-trade check
    by_sym: Dict[str, List[Dict[str, Any]]] = {}
    for f in fills:
        by_sym.setdefault(str(f.get("symbol") or "").upper(), []).append(f)

    for sym, rows in by_sym.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                a, b = rows[i], rows[j]
                if str(a.get("side") or "").upper() == str(b.get("side") or "").upper():
                    continue
                ta, tb = _ts(a), _ts(b)
                if ta is None or tb is None or abs(ta - tb) > wash_window_seconds:
                    continue
                pa, pb = float(a.get("price") or 0.0), float(b.get("price") or 0.0)
                if pa > 0 and pb > 0 and abs(pa - pb) / pa * 1e4 <= 15.0:
                    alerts.append({
                        "rule": "wash_trade", "severity": "HIGH", "symbol": sym,
                        "detail": f"Opposing {a.get('side')}/{b.get('side')} within {int(abs(ta - tb))}s at {pa} vs {pb}",
                    })

    # 2. Marking-the-close check
    for sym, rows in by_sym.items():
        tot_qty = sum(abs(float(r.get("quantity") or 0.0)) for r in rows)
        near_close = sum(abs(float(r.get("quantity") or 0.0)) for r in rows
                         if r.get("minutes_to_close") is not None and float(r["minutes_to_close"]) <= close_window_minutes)
        if tot_qty > 0 and len(rows) >= 2 and (near_close / tot_qty) >= close_share_threshold:
            alerts.append({
                "rule": "marking_the_close", "severity": "MEDIUM", "symbol": sym,
                "detail": f"{near_close / tot_qty:.0%} of session volume executed within {close_window_minutes}m of close",
            })

    # 3. Cross-book allocation dispersion check
    for sym, rows in by_sym.items():
        by_book: Dict[str, List[float]] = {}
        for r in rows:
            bk = str(r.get("book") or "Macro")
            px = float(r.get("price") or 0.0)
            if px > 0:
                by_book.setdefault(bk, []).append(px)
        if len(by_book) >= 2:
            avgs = {bk: sum(vs) / len(vs) for bk, vs in by_book.items()}
            lo, hi = min(avgs.values()), max(avgs.values())
            diff_bps = (hi - lo) / lo * 1e4 if lo > 0 else 0.0
            if diff_bps > allocation_price_diff_bps:
                alerts.append({
                    "rule": "cross_book_allocation_dispersion", "severity": "MEDIUM", "symbol": sym,
                    "detail": f"Cross-book fill price dispersion {diff_bps:.1f} bps across {sorted(avgs.keys())}",
                })

    return {"checked_fills": len(fills), "alert_count": len(alerts), "alerts": alerts, "checked_at": _now()}
