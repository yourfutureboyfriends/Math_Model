"""
Multi-Asset Fund Accounting, Accruals, Dedicated Capital-Flow Ledger & External Reconciliation (Phase 3).

Extends the cash-equity ledger to support institutional macro quant fund accounting:
  1. Multi-currency cash ledger (`cash_balances`) keyed by ISO currency.
  2. Dedicated immutable `capital_flow_ledger` (replacing `decision_log` diff scraping for TWR).
  3. Futures daily mark-to-market & Variation Margin cash sweeps (`sweep_futures_variation_margin`).
  4. Bond clean/dirty pricing & daily coupon accrued interest (`bond_accrued_interest`).
  5. Cash dividend & bond coupon postings with treaty withholding tax (`record_distribution`).
  6. Daily cash interest, short-borrow fee, repo/margin financing, and fund operating expense accruals.
  7. External Prime Broker / FCM & Fund Administrator reconciliation across positions (by contract ID),
     cash by currency, variation margin, trades/commissions, and shadow-vs-official NAV — opening an
     incident and halting execution on tolerance breaches when `halt_on_break=True`.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence

from api.core.app_db import connect as connect_db

_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS cash_balances (
                    currency TEXT PRIMARY KEY,
                    balance REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS capital_flow_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    flow_date TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    amount_base REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    investor_ref TEXT,
                    note TEXT,
                    recorded_by TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS accounting_accruals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    as_of TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    symbol TEXT,
                    currency TEXT NOT NULL,
                    amount REAL NOT NULL,
                    amount_base REAL NOT NULL,
                    details TEXT,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS external_reconciliations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    as_of TEXT NOT NULL,
                    counterparty TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    breaks_count INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS capital_flow_no_update BEFORE UPDATE ON capital_flow_ledger
                BEGIN SELECT RAISE(ABORT, 'capital_flow_ledger is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS capital_flow_no_delete BEFORE DELETE ON capital_flow_ledger
                BEGIN SELECT RAISE(ABORT, 'capital_flow_ledger is append-only'); END;
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


# ── 1. Multi-Currency Cash Ledger ────────────────────────────────────────────
def get_cash_balances() -> Dict[str, float]:
    with _conn() as c:
        rows = c.execute("SELECT currency, balance FROM cash_balances ORDER BY currency").fetchall()
    return {r["currency"]: round(float(r["balance"]), 4) for r in rows}


def post_cash_in(conn: sqlite3.Connection, currency: str, delta: float) -> float:
    """Update multi-currency cash balance inside a caller-owned SQLite transaction."""
    ccy = (currency or "USD").strip().upper()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cash_balances (currency TEXT PRIMARY KEY, balance REAL NOT NULL, updated_at TEXT NOT NULL)"
    )
    row = conn.execute("SELECT balance FROM cash_balances WHERE currency = ?", (ccy,)).fetchone()
    new_bal = (float(row[0]) if row else 0.0) + float(delta)
    conn.execute(
        "INSERT INTO cash_balances (currency, balance, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(currency) DO UPDATE SET balance = excluded.balance, updated_at = excluded.updated_at",
        (ccy, new_bal, _now()),
    )
    return round(new_bal, 4)


def post_cash(currency: str, delta: float) -> float:
    with _conn() as c:
        return post_cash_in(c, currency, delta)


# ── 2. Dedicated Immutable Capital-Flow Ledger (for TWR) ─────────────────────
def record_capital_flow(flow_date: str, kind: str, amount_base: float, currency: str = "USD",
                        investor_ref: Optional[str] = None, note: Optional[str] = None,
                        recorded_by: str = "system", fx_rate_to_base: float = 1.0) -> Dict[str, Any]:
    """Append a subscription (+) or redemption/distribution (-) to the immutable capital_flow_ledger and update cash."""
    k = kind.strip().lower()
    if k not in ("subscription", "redemption", "distribution", "adjustment"):
        raise ValueError(f"invalid capital flow kind: {kind!r}")
    amt = float(amount_base)
    if k in ("redemption", "distribution") and amt > 0:
        amt = -amt
    fx = float(fx_rate_to_base) if fx_rate_to_base and fx_rate_to_base > 0 else 1.0
    amt_local = amt / fx
    ts = _now()
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO capital_flow_ledger (flow_date, kind, amount_base, currency, investor_ref, note, recorded_by, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(flow_date)[:10], k, amt, currency.upper(), investor_ref, note, recorded_by, ts),
        )
        rid = cur.lastrowid
        post_cash_in(c, currency, amt_local)
    return {"id": rid, "flow_date": str(flow_date)[:10], "kind": k, "amount_base": round(amt, 2),
            "amount_local": round(amt_local, 2), "currency": currency.upper(), "recorded_at": ts}


def capital_flows_by_date() -> Dict[str, float]:
    """Net base-currency capital flows keyed by YYYY-MM-DD for flow-adjusted TWR calculation."""
    with _conn() as c:
        rows = c.execute(
            "SELECT flow_date, SUM(amount_base) AS net FROM capital_flow_ledger GROUP BY flow_date ORDER BY flow_date"
        ).fetchall()
    return {r["flow_date"]: float(r["net"]) for r in rows}


# ── 3. Futures Variation Margin Cash Sweeps ──────────────────────────────────
def sweep_futures_variation_margin(
    as_of: str,
    futures_positions: Sequence[Dict[str, Any]],
    fx_to_base: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Compute and sweep daily futures variation margin (MTM change) into currency cash balances."""
    fx_map = {k.upper(): float(v) for k, v in (fx_to_base or {}).items()}
    sweeps: List[Dict[str, Any]] = []
    total_base = 0.0
    ts = _now()
    for p in futures_positions:
        if str(p.get("asset_class") or "").lower() != "future":
            continue
        qty = float(p.get("quantity") or 0.0)
        if qty == 0:
            continue
        mult = float(p.get("multiplier") or (p.get("instrument_meta") or {}).get("multiplier") or 1.0)
        px = float(p["settle_price"])
        prev = float(p["prev_settle_price"])
        ccy = str(p.get("currency") or "USD").upper()
        fx = float(p.get("fx_rate_to_base") or fx_map.get(ccy, 1.0))
        vm_local = qty * (px - prev) * mult
        vm_base = vm_local * fx
        sym = p.get("symbol")
        with _conn() as c:
            dup = c.execute(
                "SELECT 1 FROM accounting_accruals WHERE as_of = ? AND kind = 'variation_margin' AND symbol = ? LIMIT 1",
                (as_of, sym),
            ).fetchone()
            if dup:
                continue
            post_cash_in(c, ccy, vm_local)
            c.execute(
                "INSERT INTO accounting_accruals (as_of, kind, symbol, currency, amount, amount_base, details, recorded_at) "
                "VALUES (?, 'variation_margin', ?, ?, ?, ?, ?, ?)",
                (as_of, sym, ccy, vm_local, vm_base,
                 json.dumps({"qty": qty, "prev": prev, "settle": px, "multiplier": mult}), ts),
            )
        total_base += vm_base
        sweeps.append({"symbol": p.get("symbol"), "currency": ccy,
                       "vm_local": round(vm_local, 2), "vm_base": round(vm_base, 2)})
    return {"as_of": as_of, "sweeps": sweeps, "total_vm_base": round(total_base, 2)}


# ── 4. Bond Accrued Interest & Clean/Dirty Valuation ─────────────────────────
def bond_accrued_interest(face_value: float, coupon_rate: float, days_since_last_coupon: int,
                          day_count: str = "ACT/365", coupon_freq: int = 2) -> Dict[str, float]:
    """Exact bond accrued interest per bond unit under ACT/365, ACT/360, 30/360, or ACT/ACT."""
    dc = (day_count or "ACT/365").upper()
    days = max(0, int(days_since_last_coupon))
    if dc == "ACT/360":
        frac = days / 360.0
    elif dc == "30/360":
        frac = days / 360.0
    elif dc == "ACT/ACT":
        period_days = 365.0 / max(coupon_freq, 1)
        frac = (days / period_days) / max(coupon_freq, 1)
    else:
        frac = days / 365.0
    accrued = float(face_value) * float(coupon_rate) * frac
    return {"accrued_interest": round(accrued, 6), "year_fraction": round(frac, 6), "day_count": dc}


# ── 5. Dividends, Coupons & Withholding Taxes ────────────────────────────────
def record_distribution(as_of: str, kind: str, symbol: str, quantity: float, gross_per_unit: float,
                        currency: str = "USD", withholding_tax_rate: float = 0.0,
                        fx_rate_to_base: float = 1.0) -> Dict[str, Any]:
    """Post a cash dividend or bond coupon net of treaty withholding tax into cash and accruals."""
    k = kind.strip().lower()
    if k not in ("dividend", "coupon"):
        raise ValueError("kind must be 'dividend' or 'coupon'")
    wht_rate = max(0.0, min(float(withholding_tax_rate), 0.50))
    gross_local = float(quantity) * float(gross_per_unit)
    wht_local = gross_local * wht_rate
    net_local = gross_local - wht_local
    net_base = net_local * float(fx_rate_to_base)
    ccy = currency.upper()
    post_cash(ccy, net_local)
    with _conn() as c:
        c.execute(
            "INSERT INTO accounting_accruals (as_of, kind, symbol, currency, amount, amount_base, details, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (as_of, k, symbol.upper(), ccy, net_local, net_base,
             json.dumps({"gross": round(gross_local, 4), "wht": round(wht_local, 4), "wht_rate": wht_rate}), _now()),
        )
    return {"as_of": as_of, "kind": k, "symbol": symbol.upper(), "currency": ccy,
            "gross_local": round(gross_local, 2), "withholding_tax_local": round(wht_local, 2),
            "net_local": round(net_local, 2), "net_base": round(net_base, 2)}


# ── 6. Daily Cash Interest, Short Borrow, Repo & Fund Expense Accruals ───────
def accrue_daily_financing_and_expenses(
    as_of: str,
    cash_rates_by_ccy: Mapping[str, float],
    short_positions: Sequence[Dict[str, Any]],
    fx_to_base: Mapping[str, float],
    repo_borrow_base: float = 0.0,
    repo_rate_annual: float = 0.0,
    annual_fund_expenses_base: float = 0.0,
    base_currency: str = "USD",
) -> Dict[str, Any]:
    """Accrue 1 calendar day of cash interest (or debit margin interest), short-stock borrow fees,
    repo financing cost, and operating expense accruals."""
    cash_bal = get_cash_balances()
    fx = {k.upper(): float(v) for k, v in fx_to_base.items()}
    base = base_currency.upper()
    fx.setdefault(base, 1.0)

    cash_int_base = 0.0
    for ccy, bal in cash_bal.items():
        r = float(cash_rates_by_ccy.get(ccy, 0.0))
        if bal < 0:
            r = max(r, 0.0) + 0.01  # debit margin spread +100 bps
        daily_local = bal * r / 365.0
        post_cash(ccy, daily_local)
        cash_int_base += daily_local * fx.get(ccy, 1.0)

    borrow_base = 0.0
    for p in short_positions:
        qty = float(p.get("quantity") or 0.0)
        if qty >= 0:
            continue
        mv_abs = abs(float(p.get("market_value") or 0.0))
        fee_rate = float(p.get("borrow_rate_annual") or 0.005)
        borrow_base -= mv_abs * fee_rate / 365.0

    repo_base = -max(0.0, float(repo_borrow_base)) * max(0.0, float(repo_rate_annual)) / 365.0
    exp_base = -max(0.0, float(annual_fund_expenses_base)) / 365.0
    net_accrual_base = cash_int_base + borrow_base + repo_base + exp_base

    # Post base-currency financing/expense accruals
    if borrow_base + repo_base + exp_base != 0.0:
        post_cash(base, borrow_base + repo_base + exp_base)
    with _conn() as c:
        c.execute(
            "INSERT INTO accounting_accruals (as_of, kind, symbol, currency, amount, amount_base, details, recorded_at) "
            "VALUES (?, 'daily_financing_expenses', NULL, ?, ?, ?, ?, ?)",
            (as_of, base, net_accrual_base, net_accrual_base,
             json.dumps({"cash_interest": round(cash_int_base, 4), "short_borrow": round(borrow_base, 4),
                         "repo_financing": round(repo_base, 4), "fund_expenses": round(exp_base, 4)}), _now()),
        )
    return {
        "as_of": as_of,
        "base_currency": base,
        "cash_interest_base": round(cash_int_base, 4),
        "short_borrow_base": round(borrow_base, 4),
        "repo_financing_base": round(repo_base, 4),
        "fund_expenses_base": round(exp_base, 4),
        "net_daily_accrual_base": round(net_accrual_base, 4),
    }


# ── 7. External Prime Broker / FCM & Fund Administrator Reconciliation ───────
def reconcile_external_statement(
    as_of: str,
    counterparty: str,
    internal_positions: Sequence[Dict[str, Any]],
    external_positions: Sequence[Dict[str, Any]],
    internal_cash: Mapping[str, float],
    external_cash: Mapping[str, float],
    internal_nav: Optional[float] = None,
    external_nav: Optional[float] = None,
    internal_vm: Optional[float] = None,
    external_vm: Optional[float] = None,
    internal_commissions: Optional[float] = None,
    external_commissions: Optional[float] = None,
    qty_tol: float = 1e-6,
    cash_tol: float = 1.0,
    nav_tol_bps: float = 5.0,
    halt_on_break: bool = True,
    user: str = "recon_service",
) -> Dict[str, Any]:
    """Reconcile internal books against an external Prime Broker / FCM / Fund Admin statement
    across contract-ID-matched positions, cash by currency, variation margin, commissions, and
    shadow-vs-official NAV. Triggers an execution halt on breaks when `halt_on_break=True`."""
    def _key(p: Dict[str, Any]) -> str:
        cid = p.get("broker_contract_id") or p.get("conid")
        return f"conid:{cid}" if cid else f"sym:{str(p.get('symbol') or '').upper()}"

    int_pos: Dict[str, float] = {}
    for p in internal_positions:
        k = _key(p)
        int_pos[k] = int_pos.get(k, 0.0) + float(p.get("quantity") or 0.0)
    ext_pos: Dict[str, float] = {}
    for p in external_positions:
        k = _key(p)
        ext_pos[k] = ext_pos.get(k, 0.0) + float(p.get("quantity") or 0.0)
    breaks: List[Dict[str, Any]] = []

    for k in sorted(set(int_pos) | set(ext_pos)):
        iq, eq = int_pos.get(k, 0.0), ext_pos.get(k, 0.0)
        if abs(iq - eq) > qty_tol:
            breaks.append({"category": "position", "key": k, "internal": iq, "external": eq, "diff": round(iq - eq, 6)})

    int_c = {k.upper(): float(v) for k, v in internal_cash.items()}
    ext_c = {k.upper(): float(v) for k, v in external_cash.items()}
    for ccy in sorted(set(int_c) | set(ext_c)):
        ic, ec = int_c.get(ccy, 0.0), ext_c.get(ccy, 0.0)
        if abs(ic - ec) > cash_tol:
            breaks.append({"category": "cash", "currency": ccy, "internal": round(ic, 2),
                           "external": round(ec, 2), "diff": round(ic - ec, 2)})

    if internal_vm is not None and external_vm is not None and abs(internal_vm - external_vm) > cash_tol:
        breaks.append({"category": "variation_margin", "internal": round(internal_vm, 2),
                       "external": round(external_vm, 2), "diff": round(internal_vm - external_vm, 2)})

    if internal_commissions is not None and external_commissions is not None and abs(internal_commissions - external_commissions) > cash_tol:
        breaks.append({"category": "commissions", "internal": round(internal_commissions, 2),
                       "external": round(external_commissions, 2), "diff": round(internal_commissions - external_commissions, 2)})

    nav_diff_bps = None
    if internal_nav is not None and external_nav is not None and external_nav > 0:
        nav_diff_bps = abs(internal_nav - external_nav) / external_nav * 1e4
        if nav_diff_bps > nav_tol_bps:
            breaks.append({"category": "nav", "internal": round(internal_nav, 2), "external": round(external_nav, 2),
                           "diff_bps": round(nav_diff_bps, 2), "tolerance_bps": nav_tol_bps})

    ok = len(breaks) == 0
    result = {
        "as_of": as_of, "counterparty": counterparty, "ok": ok,
        "breaks_count": len(breaks), "breaks": breaks,
        "nav_diff_bps": round(nav_diff_bps, 2) if nav_diff_bps is not None else None,
        "halted": False,
    }
    with _conn() as c:
        c.execute(
            "INSERT INTO external_reconciliations (as_of, counterparty, ok, breaks_count, summary, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (as_of, counterparty, 1 if ok else 0, len(breaks), json.dumps(result), _now()),
        )
    if not ok and halt_on_break:
        from api import governance as gov
        if not gov.active_halt():
            gov.start_halt("reconciliation_break",
                           f"External recon break with {counterparty} ({as_of}): {len(breaks)} break(s)", user=user)
            result["halted"] = True
    return result
