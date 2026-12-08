"""
Best-execution review: each quarter, the fund's executions are reviewed for quality and the review is signed off —
the record supervisors expect (MiFID II art. 27 / FCA COBS 11.2A monitoring; SEC: a periodic, documented review).

  data        every order executed in the quarter (first fill in the quarter), from the order-management record
              (trade_lifecycle.lifecycle → execution_review): slippage against the arrival price (the quote at
              submission) and the decision price, broker or modelled fees, filled versus requested, delay to the
              first fill. Bps of notional, positive = cost.
  grouping    by broker connection (the OMS adapter) and order type: orders, mean and median slippage, mean fees,
              fill rate, mean delay — to compare where and how orders are worked.
  outliers    an order whose slippage against arrival is worse than OUTLIER_SLIPPAGE_BPS, or whose fees exceed
              OUTLIER_FEE_BPS, needs a written explanation before the review can be signed.
  prepare     the PM (or compliance) prepares a finished quarter: the figures are captured (re-preparing refreshes
              them while the review is a draft).
  sign        compliance signs with its conclusion — never the person who prepared it; the review is then frozen.
  paper       when the quarter's fills are simulated the review says so: it tests the process, not a broker.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import re
import sqlite3
import statistics
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

OUTLIER_SLIPPAGE_BPS = 50.0
OUTLIER_FEE_BPS = 30.0
PERIOD_RE = r"^\d{4}-Q[1-4]$"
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
                CREATE TABLE IF NOT EXISTS bestex_reviews (
                    period TEXT PRIMARY KEY, data TEXT NOT NULL, explanations TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'draft', prepared_by TEXT NOT NULL, prepared_at TEXT NOT NULL,
                    conclusion TEXT, signed_by TEXT, signed_at TEXT);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def period_bounds(period: str) -> tuple:
    if not re.match(PERIOD_RE, period or ""):
        raise ValueError("period must be YYYY-Qn (e.g. 2026-Q4)")
    y, q = int(period[:4]), int(period[-1])
    start = date(y, 3 * q - 2, 1)
    end = date(y + (q == 4), 1 if q == 4 else 3 * q + 1, 1)
    return start, end


def period_of(d: date) -> str:
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


def _mean(xs: List[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 2) if xs else None


def _median(xs: List[float]) -> Optional[float]:
    return round(statistics.median(xs), 2) if xs else None


def order_rows(lifecycle_rows: List[Dict[str, Any]], period: str) -> List[Dict[str, Any]]:
    """The quarter's executed orders, one row each, from trade_lifecycle.lifecycle()['orders']."""
    start, end = period_bounds(period)
    out = []
    for r in lifecycle_rows:
        rv, fill = r.get("execution_review") or {}, r.get("fill") or {}
        if not fill or not fill.get("ts"):
            continue
        d = date.fromisoformat(str(fill["ts"])[:10])
        if not start <= d < end:
            continue
        fees = rv.get("fees_broker_bps") if rv.get("fees_broker_bps") is not None else rv.get("fees_modelled_bps")
        req, filled = rv.get("requested_qty") or r.get("quantity"), rv.get("filled_qty") or fill.get("quantity")
        out.append({"order_id": r["order_id"], "date": d.isoformat(), "symbol": r["symbol"], "side": r["side"],
                    "venue": rv.get("adapter") or (fill.get("source") or "unknown"),
                    "mode": rv.get("execution_mode") or fill.get("source"), "order_type": rv.get("order_type") or "market",
                    "slippage_arrival_bps": rv.get("slippage_vs_arrival_bps"),
                    "slippage_decision_bps": rv.get("slippage_vs_decision_bps"),
                    "fees_bps": fees, "fee_source": "broker" if rv.get("fees_broker_bps") is not None else "modelled" if fees is not None else None,
                    "fill_rate": (float(filled) / float(req)) if req and filled is not None else None,
                    "delay_seconds": rv.get("delay_seconds"),
                    "simulated": str(fill.get("source") or rv.get("execution_mode") or "").startswith(("simulated", "paper", "local")),
                    "arrival_note": rv.get("note")})
    return out


def is_outlier(o: Dict[str, Any]) -> List[str]:
    why = []
    s = o.get("slippage_arrival_bps")
    if s is not None and s > OUTLIER_SLIPPAGE_BPS:
        why.append(f"slippage {s:.0f} bps against arrival (limit {OUTLIER_SLIPPAGE_BPS:.0f})")
    f = o.get("fees_bps")
    if f is not None and f > OUTLIER_FEE_BPS:
        why.append(f"fees {f:.0f} bps (limit {OUTLIER_FEE_BPS:.0f})")
    return why


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for o in rows:
        groups.setdefault((o["venue"], o["order_type"]), []).append(o)

    def stats(xs: List[Dict[str, Any]]) -> Dict[str, Any]:
        val = lambda k: [x[k] for x in xs if x.get(k) is not None]
        return {"orders": len(xs), "mean_slippage_arrival_bps": _mean(val("slippage_arrival_bps")),
                "median_slippage_arrival_bps": _median(val("slippage_arrival_bps")),
                "mean_slippage_decision_bps": _mean(val("slippage_decision_bps")),
                "mean_fees_bps": _mean(val("fees_bps")), "fill_rate": _mean(val("fill_rate")),
                "mean_delay_seconds": _mean(val("delay_seconds"))}
    outliers = [{**o, "reasons": is_outlier(o)} for o in rows if is_outlier(o)]
    return {"orders": len(rows), "overall": stats(rows),
            "by_venue": [{"venue": v, "order_type": t, **stats(xs)} for (v, t), xs in sorted(groups.items())],
            "outliers": outliers, "simulated_share": round(sum(o["simulated"] for o in rows) / len(rows), 3) if rows else None}


def _load_rows() -> List[Dict[str, Any]]:
    from api import trade_lifecycle
    return trade_lifecycle.lifecycle(limit=10000)["orders"]


def _get(period: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM bestex_reviews WHERE period = ?", (period,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["data"], d["explanations"] = json.loads(d["data"]), json.loads(d["explanations"])
    d["unexplained"] = [o["order_id"] for o in d["data"]["outliers"] if not d["explanations"].get(str(o["order_id"]))]
    return d


def get(period: str) -> Dict[str, Any]:
    period_bounds(period)
    r = _get(period)
    if not r:
        raise ValueError(f"no review prepared for {period}")
    return r


def prepare(period: str, by: str, today: Optional[date] = None, rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Capture (or refresh, while a draft) the quarter's figures. Only a finished quarter."""
    start, end = period_bounds(period)
    if (today or date.today()) < end:
        raise ValueError(f"{period} hasn't ended yet: review it after {end.isoformat()}")
    old = _get(period)
    if old and old["status"] == "signed":
        raise ValueError(f"{period} is already signed off")
    data = summarise(order_rows(rows if rows is not None else _load_rows(), period))
    data["thresholds"] = {"slippage_bps": OUTLIER_SLIPPAGE_BPS, "fees_bps": OUTLIER_FEE_BPS}
    keep = {k: v for k, v in (old or {}).get("explanations", {}).items()
            if any(str(o["order_id"]) == k for o in data["outliers"])}
    with _conn() as c:
        c.execute("INSERT INTO bestex_reviews (period, data, explanations, prepared_by, prepared_at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(period) DO UPDATE SET data = excluded.data, explanations = excluded.explanations, "
                  "prepared_by = excluded.prepared_by, prepared_at = excluded.prepared_at",
                  (period, json.dumps(data), json.dumps(keep), by, _now()))
    return get(period)


def explain(period: str, order_id: int, text: str, by: str) -> Dict[str, Any]:
    r = get(period)
    if r["status"] == "signed":
        raise ValueError(f"{period} is already signed off")
    if not any(o["order_id"] == order_id for o in r["data"]["outliers"]):
        raise ValueError(f"order #{order_id} isn't an outlier in {period}")
    if not (text or "").strip():
        raise ValueError("write the explanation")
    ex = dict(r["explanations"])
    ex[str(order_id)] = {"text": text.strip(), "by": by, "at": _now()}
    with _conn() as c:
        c.execute("UPDATE bestex_reviews SET explanations = ? WHERE period = ?", (json.dumps(ex), period))
    return get(period)


def sign(period: str, by: str, conclusion: str) -> Dict[str, Any]:
    r = get(period)
    if r["status"] == "signed":
        raise ValueError(f"{period} is already signed off")
    if by == r["prepared_by"]:
        raise PermissionError("the person who prepared the review can't sign it off")
    if r["unexplained"]:
        raise ValueError("explain every outlier first: order " + ", ".join(f"#{i}" for i in r["unexplained"]))
    if not (conclusion or "").strip():
        raise ValueError("write the conclusion (is execution consistently in the fund's best interest? anything to change?)")
    with _conn() as c:
        c.execute("UPDATE bestex_reviews SET status = 'signed', conclusion = ?, signed_by = ?, signed_at = ? WHERE period = ?",
                  (conclusion.strip(), by, _now(), period))
    return get(period)


def overview(today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    with _conn() as c:
        periods = [r["period"] for r in c.execute("SELECT period FROM bestex_reviews ORDER BY period DESC")]
    reviews = [_get(p) for p in periods]
    quarter_start = date(today.year, ((today.month - 1) // 3) * 3 + 1, 1)
    last_closed = period_of(quarter_start - timedelta(days=1))           # the latest finished quarter
    signed = {r["period"] for r in reviews if r and r["status"] == "signed"}
    return {"reviews": reviews, "due": None if last_closed in signed else last_closed,
            "thresholds": {"slippage_bps": OUTLIER_SLIPPAGE_BPS, "fees_bps": OUTLIER_FEE_BPS}}
