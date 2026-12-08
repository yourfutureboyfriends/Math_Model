"""
Liquidity stress test: could the fund meet plausible redemptions by selling its assets in time — normally and when
markets dry up? The test supervisors expect of a fund that offers regular dealing (AIFMD art. 16 and Level 2 art. 48;
ESMA Guidelines on liquidity stress testing in UCITS and AIFs, 2020: test both sides of the balance sheet, in normal
and stressed conditions, at least annually and document it).

  assets      each position sells at PARTICIPATION of its average daily volume (api/liquidity.py), linearly over the
              days it needs; cash is available at once; FX pairs and indices (no exchange volume) sell in a day; a
              position with no volume data is counted as unsellable (conservative, and flagged). The share of NAV
              raised within 1 day, 1 week, 1 month and 1 quarter — normally and with volume cut by STRESS_VOLUME.
  redemptions the largest investor leaving, the three largest leaving (their share of the investor register, applied
              to NAV), and flat 10% and 25% of NAV. With no investors in the register, only the flat ones.
  coverage    what the fund raises within the dealing horizon (HORIZON_DAYS: monthly dealing, no notice) divided by
              the redemption: OK ≥ 1.5 in the stressed market, WARN ≥ 1, FAIL below.
  record      compliance records a run with its note: the documented test.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

HORIZONS = {"1 day": 1, "1 week": 5, "1 month": 21, "1 quarter": 63}
HORIZON_DAYS = 21                # monthly dealing, no notice period: a month of trading days to raise the cash
PARTICIPATION = 0.20
STRESS_VOLUME = 0.5              # volume halves in a stressed market
OK_COVERAGE, WARN_COVERAGE = 1.5, 1.0
FLAT = (0.10, 0.25)
_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sold_within(mv: float, days_needed: Optional[float], horizon: int) -> float:
    """Value raised within `horizon` days selling linearly over `days_needed` (None: unsellable)."""
    if days_needed is None:
        return 0.0
    if days_needed <= 0:
        return mv
    return mv * min(1.0, horizon / days_needed)


def asset_profile(positions: List[Dict[str, Any]], cash: float, nav: float, adv: Dict[str, Optional[float]],
                  volume_factor: float = 1.0, participation: float = PARTICIPATION) -> Dict[str, Any]:
    """Value (and % NAV) raised within each horizon. positions: [{symbol, quantity, market_value}] (base currency)."""
    from api import liquidity
    rows, unknown, shorts = [], [], []
    for p in positions:
        sym, mv, qty = str(p["symbol"]).upper(), float(p.get("market_value") or 0.0), float(p.get("quantity") or 0.0)
        if mv < 0 or qty < 0:
            shorts.append(sym)                       # a short raises no cash when closed: not a liquidity source
            continue
        if liquidity.no_exchange_volume(sym):
            days = 1.0
        elif adv.get(sym):
            days = qty / (participation * adv[sym] * volume_factor)
        else:
            days, _ = None, unknown.append(sym)
        rows.append({"symbol": sym, "market_value": mv, "days_to_sell": round(days, 2) if days is not None else None})
    cash = max(0.0, float(cash or 0.0))
    buckets = {}
    for label, h in HORIZONS.items():
        v = cash + sum(_sold_within(r["market_value"], r["days_to_sell"], h) for r in rows)
        buckets[label] = {"days": h, "value": round(v, 2), "pct_nav": round(v / nav, 4) if nav else None}
    return {"buckets": buckets, "positions": sorted(rows, key=lambda r: -(r["days_to_sell"] or 1e9)),
            "unknown_volume": unknown, "shorts": shorts, "cash": round(cash, 2)}


def scenarios(balances: List[Dict[str, Any]], nav: float) -> List[Dict[str, Any]]:
    """Redemption amounts in the base currency. balances: [{name, balance}] from the investor register."""
    out = []
    held = sorted((b for b in balances if (b.get("balance") or 0) > 0), key=lambda b: -b["balance"])
    total = sum(b["balance"] for b in held)
    if total > 0:
        top = held[0]
        out.append({"name": f"Largest investor redeems ({top['name']})", "share": top["balance"] / total})
        if len(held) >= 3:
            out.append({"name": "Three largest investors redeem", "share": sum(b["balance"] for b in held[:3]) / total})
    out += [{"name": f"{f:.0%} of NAV redeemed", "share": f} for f in FLAT]
    for s in out:
        s["amount"] = round(s["share"] * nav, 2)
        s["share"] = round(s["share"], 4)
    return out


def _status(coverage: Optional[float]) -> str:
    if coverage is None:
        return "N/A"
    return "OK" if coverage >= OK_COVERAGE else "WARN" if coverage >= WARN_COVERAGE else "FAIL"


def run(positions: List[Dict[str, Any]], cash: float, nav: float, adv: Dict[str, Optional[float]],
        balances: List[Dict[str, Any]], paper: bool = True) -> Dict[str, Any]:
    normal = asset_profile(positions, cash, nav, adv)
    stressed = asset_profile(positions, cash, nav, adv, volume_factor=STRESS_VOLUME)
    label = next(k for k, v in HORIZONS.items() if v == HORIZON_DAYS)
    avail_n, avail_s = normal["buckets"][label]["value"], stressed["buckets"][label]["value"]
    sc = []
    for s in scenarios(balances, nav):
        cov_n = round(avail_n / s["amount"], 2) if s["amount"] else None
        cov_s = round(avail_s / s["amount"], 2) if s["amount"] else None
        sc.append({**s, "available_normal": avail_n, "available_stressed": avail_s, "coverage_normal": cov_n,
                   "coverage_stressed": cov_s, "status": _status(cov_s)})
    order = {"FAIL": 0, "WARN": 1, "OK": 2, "N/A": 3}
    worst = min((s["status"] for s in sc), key=order.get, default="N/A")
    return {"nav": round(nav, 2), "horizon_days": HORIZON_DAYS, "participation": PARTICIPATION, "stress_volume": STRESS_VOLUME,
            "normal": normal, "stressed": stressed, "scenarios": sc, "overall": worst, "investors": len([b for b in balances if (b.get("balance") or 0) > 0]),
            "paper": paper, "thresholds": {"ok": OK_COVERAGE, "warn": WARN_COVERAGE}, "as_of": _now()}


# ── the documented runs ─────────────────────────────────────────────────────
@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("CREATE TABLE IF NOT EXISTS liquidity_stress_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT NOT NULL, "
                      "recorded_by TEXT NOT NULL, overall TEXT NOT NULL, note TEXT NOT NULL, data TEXT NOT NULL)")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def record(result: Dict[str, Any], by: str, note: str) -> Dict[str, Any]:
    if not (note or "").strip():
        raise ValueError("write the conclusion (can the fund meet these redemptions? anything to act on?)")
    with _conn() as c:
        rid = c.execute("INSERT INTO liquidity_stress_runs (run_at, recorded_by, overall, note, data) VALUES (?,?,?,?,?)",
                        (_now(), by, result["overall"], note.strip(), json.dumps(result))).lastrowid
    return {"id": rid, "overall": result["overall"], "recorded_by": by}


def history(limit: int = 20) -> List[Dict[str, Any]]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT id, run_at, recorded_by, overall, note FROM liquidity_stress_runs "
                                           "ORDER BY id DESC LIMIT ?", (limit,))]
