"""
LP factsheet: the one-page monthly summary an investor reads. Everything comes from the fund's own records — the
flow-adjusted daily NAV (governance_reports), the month-end position snapshot, the fund's benchmark over the same days —
plus two things people write: the fund profile (objective, strategy, terms, service providers) and the month's
commentary.

  performance    the month, year to date, the last 12 months and since inception (annualised only once there are
                 12 months of record), each beside the benchmark over the same dates; the monthly grid with each
                 year's total and the benchmark's
  risk           annualised volatility, Sharpe against zero (not cash), maximum drawdown, best / worst month, share of
                 positive months, and beta and correlation to the benchmark (daily, from 20 common days)
  exposure       gross, net, long and short as % of NAV at month end, the number of positions, by book and by
                 sector; the largest holdings only when the profile says to show them (default: hidden — an LP
                 document often shouldn't name positions)
  label          the governance results label ("Simulated / paper results — not a fund track record" for a paper fund)
                 is printed on every factsheet and can't be switched off; so are the standing disclosures

Issuing: the commentary is written by a PM or analyst and approved by compliance (the risk role) — never by its
author. Approval issues the factsheet: its figures are frozen as they stood, so an issued factsheet never changes when
data are later restated. Before that it is a draft and says so on the page.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import html
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional

PROFILE_KEYS = ("objective", "strategy", "manager", "team", "inception_note", "structure", "domicile", "management_fee",
                "performance_fee", "hurdle", "liquidity", "lock_up", "minimum", "administrator", "auditor",
                "prime_broker", "contact", "show_holdings", "holdings_count")
DISCLOSURES = [
    "For professional investors only. Not an offer or solicitation to buy or sell any security or interest in a fund.",
    "Past performance is not a reliable indicator of future results. The value of investments can fall as well as rise.",
    "Returns are net of booked trading costs, from the fund's daily NAV record, flow-adjusted and geometrically linked. "
    "Annualised figures appear only after 12 months of record. Sharpe ratio is against zero, not cash.",
    "Benchmark returns are from listed ETF proxies in the fund's base currency, net of their fees; they are shown for "
    "comparison and are not the fund's objective unless stated.",
]
MAX_TEXT = 6000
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
            CREATE TABLE IF NOT EXISTS factsheet_profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS factsheet_commentary (
                month TEXT PRIMARY KEY, text TEXT NOT NULL, author TEXT NOT NULL, updated_at TEXT NOT NULL,
                approved_by TEXT, approved_at TEXT);
            CREATE TABLE IF NOT EXISTS factsheet_issues (
                month TEXT PRIMARY KEY, data TEXT NOT NULL, issued_by TEXT NOT NULL, issued_at TEXT NOT NULL);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


# ── profile and commentary ────────────────────────────────────────────────
def profile() -> Dict[str, Any]:
    with _conn() as c:
        out = {r["key"]: json.loads(r["value"]) for r in c.execute("SELECT * FROM factsheet_profile")}
    out.setdefault("show_holdings", False)
    out.setdefault("holdings_count", 5)
    return out


def set_profile(changes: Dict[str, Any]) -> Dict[str, Any]:
    bad = [k for k in changes if k not in PROFILE_KEYS]
    if bad:
        raise ValueError(f"unknown profile fields: {', '.join(bad)}")
    clean: Dict[str, Any] = {}
    for k, v in changes.items():
        if k == "show_holdings":
            clean[k] = bool(v)
        elif k == "holdings_count":
            n = int(v)
            if not 1 <= n <= 15:
                raise ValueError("holdings_count is 1–15")
            clean[k] = n
        else:
            clean[k] = (str(v) if v is not None else "").strip()[:MAX_TEXT]
    with _conn() as c:
        for k, v in clean.items():
            c.execute("INSERT INTO factsheet_profile (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                      (k, json.dumps(v)))
    return profile()


def _month_ok(month: str) -> str:
    try:
        datetime.strptime(month, "%Y-%m")
    except (TypeError, ValueError):
        raise ValueError("month is YYYY-MM")
    return month


def commentary(month: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM factsheet_commentary WHERE month = ?", (_month_ok(month),)).fetchone()
    return dict(r) if r else None


def issued(month: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM factsheet_issues WHERE month = ?", (_month_ok(month),)).fetchone()
    if not r:
        return None
    return {**json.loads(r["data"]), "status": "issued", "issued_by": r["issued_by"], "issued_at": r["issued_at"]}


def issued_months() -> List[str]:
    with _conn() as c:
        return [r["month"] for r in c.execute("SELECT month FROM factsheet_issues ORDER BY month DESC")]


def write_commentary(month: str, text: str, author: str) -> Dict[str, Any]:
    """Write or revise the month's commentary (until the factsheet is issued). A revision clears any approval."""
    _month_ok(month)
    if issued(month):
        raise PermissionError(f"the {month} factsheet has been issued: it can't change")
    text = (text or "").strip()
    if len(text) < 40:
        raise ValueError("write the month's commentary (at least 40 characters)")
    with _conn() as c:
        c.execute("""INSERT INTO factsheet_commentary (month, text, author, updated_at) VALUES (?,?,?,?)
                     ON CONFLICT(month) DO UPDATE SET text = excluded.text, author = excluded.author,
                     updated_at = excluded.updated_at, approved_by = NULL, approved_at = NULL""",
                  (month, text[:MAX_TEXT], author, _now()))
    return commentary(month)


def approve_and_issue(month: str, approver: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Compliance approves the commentary (four-eyes: not its author) and issues the factsheet with `data` frozen."""
    c0 = commentary(month)
    if not c0:
        raise ValueError(f"no commentary for {month} yet")
    if issued(month):
        raise PermissionError(f"the {month} factsheet is already issued")
    if approver == c0["author"]:
        raise PermissionError("four-eyes: the commentary's author can't approve it")
    if not data.get("month_complete"):
        raise ValueError(f"{month} hasn't ended: a factsheet is issued after the month closes")
    from api import pricing_checks
    pending = pricing_checks.open_on_or_before(data.get("month_end") or _month_end(month).isoformat())
    if pending:                                       # the month-end NAV rests on prices nobody has confirmed yet
        raise ValueError(f"the month-end NAV has {len(pending)} open pricing exception(s) ("
                         + ", ".join(sorted({e['symbol'] for e in pending})) + ") — resolve them first (Risk → Pricing Exceptions)")
    now = _now()
    with _conn() as c:
        c.execute("UPDATE factsheet_commentary SET approved_by = ?, approved_at = ? WHERE month = ?", (approver, now, month))
        frozen = {**data, "commentary": {**c0, "approved_by": approver, "approved_at": now}}
        frozen.pop("status", None)
        c.execute("INSERT INTO factsheet_issues (month, data, issued_by, issued_at) VALUES (?,?,?,?)",
                  (month, json.dumps(frozen, default=str), approver, now))
    return issued(month)


# ── figures (pure) ────────────────────────────────────────────────────────
def _month_end(month: str) -> date:
    y, m = int(month[:4]), int(month[5:7])
    return date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def _compound(rets: List[float]) -> Optional[float]:
    return math.prod(1 + r for r in rets) - 1 if rets else None


def _window(rets: List[Dict[str, Any]], start: str, end: str) -> List[float]:
    return [r["r"] for r in rets if start <= r["date"] <= end]


def fee_terms(prof: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The fee rates written in the profile ("1.5%", "20% over a 6% hurdle"), as fractions; None without a management or
    performance fee. The hurdle comes from the hurdle field, else the second percentage in the performance-fee text."""
    import re as _re

    def pcts(txt):
        return [float(x) / 100 for x in _re.findall(r"(\d+(?:\.\d+)?)\s*%", str(txt or ""))]
    mg, pf = pcts(prof.get("management_fee")), pcts(prof.get("performance_fee"))
    hu = pcts(prof.get("hurdle")) or pf[1:2]
    if not mg and not pf:
        return None
    t = {"management": mg[0] if mg else 0.0, "performance": pf[0] if pf else 0.0, "hurdle": hu[0] if hu else 0.0}
    if not (0 <= t["management"] <= 0.05 and 0 <= t["performance"] <= 0.5 and 0 <= t["hurdle"] <= 0.5):
        return None                                   # a typo like "150%" would invent a result: leave net out
    return t


def net_of_fees(monthly_gross: Dict[str, float], terms: Dict[str, float]) -> Dict[str, Any]:
    """Monthly returns after modelled fees, on one unit invested at inception:
      management   accrued each month at the annual rate / 12 on the opening NAV
      performance  accrued each month on the gain above the high-water mark grown by the hurdle (pro rata through the
                   year), crystallised (paid) at the end of each calendar year; the high-water mark is then the NAV
                   after the fee. An accrual can fall back within the year if the gain is lost (equalisation-free,
                   single-series method)
    Returns {monthly: {YYYY-MM: net return}, management_paid, performance_paid} in fractions of the starting unit."""
    nav = hwm = 1.0                                   # NAV before this year's accrued performance fee is netted
    accrued = 0.0
    year_start_hwm, year = hwm, None
    out: Dict[str, float] = {}
    paid_m = paid_p = 0.0
    prev_net = 1.0
    for k, r in monthly_gross.items():
        y, m = int(k[:4]), int(k[5:7])
        if year is None:
            year, year_start_hwm = y, hwm
        elif y != year:                               # crystallise last year's accrual
            nav -= accrued
            paid_p += accrued
            accrued = 0.0
            hwm = max(hwm, nav)
            year, year_start_hwm = y, hwm
        fee_m = nav * terms["management"] / 12
        nav = nav * (1 + r) - fee_m
        paid_m += fee_m
        hurdle_level = year_start_hwm * (1 + terms["hurdle"] * m / 12)
        accrued = max(0.0, nav - hurdle_level) * terms["performance"]
        net = nav - accrued
        out[k] = net / prev_net - 1
        prev_net = net
    return {"monthly": out, "management_paid": paid_m, "performance_accrued_or_paid": paid_p + accrued, "terms": terms}


def figures(month: str, fund_rets: List[Dict[str, Any]], bench: Dict[str, float], nav_rows: List[Dict[str, Any]],
            snapshot: Dict[str, Any], prof: Dict[str, Any], sector_of: Optional[Callable[[str], str]] = None,
            today: Optional[date] = None) -> Dict[str, Any]:
    """The factsheet's numbers for `month` ("YYYY-MM").

    fund_rets: flow-adjusted daily returns [{date, r}] (oldest first); bench: {date: daily return} in the base currency;
    nav_rows: the NAV record [{date, nav}]; snapshot: the month-end position snapshot {date, rows}.
    """
    today = today or date.today()
    end_d = _month_end(month)
    end, m0 = end_d.isoformat(), f"{month}-01"
    upto = [r for r in fund_rets if r["date"] <= end]
    inception = upto[0]["date"] if upto else None
    brets = [{"date": d, "r": v} for d, v in sorted(bench.items()) if d <= end]

    def pair(start: Optional[str]) -> Dict[str, Optional[float]]:
        if not start:
            return {"fund": None, "benchmark": None, "excess": None}
        f = _compound(_window(upto, start, end))
        b = _compound(_window(brets, start, end))
        return {"fund": f, "benchmark": b, "excess": (f - b) if f is not None and b is not None else None}

    # monthly returns, fund and benchmark
    def monthly(rows):
        out: Dict[str, float] = {}
        for r in rows:
            k = r["date"][:7]
            out[k] = out.get(k, 1.0) * (1 + r["r"])
        return {k: v - 1 for k, v in sorted(out.items())}
    fm, bm_ = monthly(upto), monthly([r for r in brets if inception and r["date"] >= inception])
    n_months = len(fm)
    terms = fee_terms(prof)
    net = net_of_fees(fm, terms) if terms and fm else None
    since = pair(inception)
    if n_months >= 12 and since["fund"] is not None:
        since["fund_annualised"] = (1 + since["fund"]) ** (12 / n_months) - 1
        if since["benchmark"] is not None:
            since["benchmark_annualised"] = (1 + since["benchmark"]) ** (12 / n_months) - 1
    k = end_d.year * 12 + end_d.month - 1 - 11                      # the 12 calendar months ending with this one
    twelve = date(k // 12, k % 12 + 1, 1)
    perf = {"month": pair(m0 if fm.get(month) is not None else None),
            "ytd": pair(max(f"{month[:4]}-01-01", inception) if inception else None),
            "one_year": pair(twelve.isoformat()) if n_months >= 12 else {"fund": None, "benchmark": None, "excess": None},
            "since_inception": since}
    years: Dict[str, Dict[str, Any]] = {}
    for k, v in fm.items():
        y = years.setdefault(k[:4], {"year": k[:4], "months": {}, "fund": 1.0, "benchmark": 1.0, "bench_months": {}})
        y["months"][k[5:7]] = v
        y["fund"] *= 1 + v
        if k in bm_:
            y["bench_months"][k[5:7]] = bm_[k]
            y["benchmark"] *= 1 + bm_[k]
    grid = [{"year": y["year"], "months": y["months"], "total": y["fund"] - 1,
             "benchmark_total": (y["benchmark"] - 1) if y["bench_months"] else None, "partial": len(y["months"]) < 12}
            for y in sorted(years.values(), key=lambda x: x["year"], reverse=True)]
    # risk
    d = [r["r"] for r in upto]
    risk: Dict[str, Any] = {"observations": len(d)}
    idx = peak = 1.0
    mdd = 0.0
    for r in d:
        idx *= 1 + r
        peak = max(peak, idx)
        mdd = min(mdd, idx / peak - 1)
    risk["max_drawdown"] = mdd if d else None
    if len(d) >= 20:
        mu = sum(d) / len(d)
        sd = math.sqrt(sum((x - mu) ** 2 for x in d) / (len(d) - 1))
        risk["volatility"] = sd * math.sqrt(252)
        risk["sharpe"] = mu / sd * math.sqrt(252) if sd > 0 else None
        common = [(r["r"], bench[r["date"]]) for r in upto if r["date"] in bench]
        if len(common) >= 20:
            fx, bx = [a for a, _ in common], [b for _, b in common]
            mf, mb = sum(fx) / len(fx), sum(bx) / len(bx)
            cov = sum((a - mf) * (b - mb) for a, b in common) / (len(common) - 1)
            vb = sum((b - mb) ** 2 for b in bx) / (len(bx) - 1)
            vf = sum((a - mf) ** 2 for a in fx) / (len(fx) - 1)
            risk["beta"] = cov / vb if vb > 0 else None
            risk["correlation"] = cov / math.sqrt(vb * vf) if vb > 0 and vf > 0 else None
            risk["common_days"] = len(common)
    mv = list(fm.values())
    if mv:
        risk.update(best_month=max(mv), worst_month=min(mv), positive_months=sum(v > 0 for v in mv) / len(mv))
    # exposure at month end
    nav_end = next((float(r["nav"]) for r in reversed(nav_rows) if r["date"] <= end and r.get("nav")), None)
    rows = [r for r in snapshot.get("rows") or [] if float(r.get("market_value") or 0)]
    exposure: Dict[str, Any] = {"as_of": snapshot.get("date"), "nav": nav_end, "positions": len(rows)}
    if nav_end and rows:
        longs = sum(float(r["market_value"]) for r in rows if float(r["market_value"]) > 0)
        shorts = sum(float(r["market_value"]) for r in rows if float(r["market_value"]) < 0)
        exposure.update(gross=(longs - shorts) / nav_end, net=(longs + shorts) / nav_end, long=longs / nav_end,
                        short=shorts / nav_end)

        def group(key):
            g: Dict[str, float] = {}
            for r in rows:
                k = key(r) or "Unclassified"
                g[k] = g.get(k, 0.0) + float(r["market_value"]) / nav_end
            return [{"name": k, "net": v} for k, v in sorted(g.items(), key=lambda kv: -abs(kv[1]))]
        exposure["by_book"] = group(lambda r: r.get("book"))
        if sector_of:
            exposure["by_sector"] = group(lambda r: sector_of(str(r["symbol"])))
        if prof.get("show_holdings"):
            top = sorted(rows, key=lambda r: -abs(float(r["market_value"])))[: int(prof.get("holdings_count") or 5)]
            exposure["top_holdings"] = [{"symbol": r["symbol"], "weight": float(r["market_value"]) / nav_end} for r in top]
    # cumulative path (monthly), fund and benchmark
    path, fi, bi = [], 1.0, 1.0
    for k, v in fm.items():
        fi *= 1 + v
        bi = bi * (1 + bm_[k]) if k in bm_ else bi
        path.append({"month": k, "fund": fi - 1, "benchmark": (bi - 1) if bm_ else None})
    if net:                                           # the same windows on the net-of-fee monthly returns
        nm = net["monthly"]
        last12 = list(nm)[-12:]

        def comp(keys):
            return _compound([nm[k] for k in keys]) if keys else None
        net["performance"] = {"month": nm.get(month), "ytd": comp([k for k in nm if k[:4] == month[:4]]),
                              "one_year": comp(last12) if n_months >= 12 else None, "since_inception": comp(list(nm))}
        if n_months >= 12 and net["performance"]["since_inception"] is not None:
            net["performance"]["since_inception_annualised"] = (1 + net["performance"]["since_inception"]) ** (12 / n_months) - 1
        for g in grid:
            g["net_total"] = comp([k for k in nm if k[:4] == g["year"]])
    return {"month": month, "month_end": end, "month_complete": end_d < today, "inception": inception, "months_of_record": n_months,
            "net": net,
            "performance": perf, "grid": grid, "risk": risk, "exposure": exposure, "path": path,
            "enough_record": n_months >= 1}


def build(month: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """The current fund's factsheet for `month` (default: last month): the issued one if it exists, else a draft."""
    today = today or date.today()
    if not month:
        first = today.replace(day=1)
        month = (first - timedelta(days=1)).strftime("%Y-%m")
    _month_ok(month)
    done = issued(month)
    if done:
        return done
    from api import fund_store, governance as gov, governance_reports as gr
    st = gov.settings()
    fs = fund_store.get_settings()
    base = (fs.get("base_currency") or st.get("base_currency") or "USD").upper()
    nav = fund_store.nav_history()
    fund_rets = gr._daily_returns(nav, gr._flows())
    code = (fs.get("benchmark") or "SPY").upper()
    bench: Dict[str, float] = {}
    bench_label, bench_error = None, None
    try:
        from api.calculations import benchmark as bmk
        if code in bmk.BENCHMARKS:
            s = bmk.series(code, base)
            bench = {str(i.date()): float(v) for i, v in s["returns"].items()}
            bench_label = s["label"]
        else:
            bench_error = f"benchmark {code} can't be priced"
    except Exception as e:                                                     # noqa: BLE001 — shown, not estimated
        bench_error = f"benchmark prices unavailable: {str(e)[:120]}"
    end = _month_end(month).isoformat()
    snap = fund_store.position_snapshot(end, base)
    prof = profile()

    def sector_of(sym: str) -> str:
        try:
            from api.marketdata import core
            i = core._info(sym)
            return i.get("sector") or {"ETF": "Funds / ETFs"}.get((i.get("quoteType") or "").upper()) or "Other"
        except Exception:                                                      # noqa: BLE001
            return "Unclassified"
    f = figures(month, fund_rets, bench, nav, snap, prof, sector_of, today)
    com = commentary(month)
    return {**f, "status": "draft", "fund": fs.get("fund_name") or st.get("fund_name") or "The Fund", "currency": base,
            "stage": st.get("stage_label"), "label": gov.results_label(st.get("stage")),
            "benchmark": {"code": code, "label": bench_label, "error": bench_error}, "profile": prof,
            "commentary": com, "disclosures": DISCLOSURES, "generated_at": _now(), "issued_months": issued_months()}


# ── printable page ───────────────────────────────────────────────────────
def _pct(v: Optional[float], d: int = 1, sign: bool = True) -> str:
    if v is None:
        return "—"
    return f"{v * 100:+.{d}f}%" if sign else f"{v * 100:.{d}f}%"


def _svg_path(path: List[Dict[str, Any]], w: int = 520, h: int = 150) -> str:
    if len(path) < 2:
        return "<p class='muted'>The chart needs two months of record.</p>"
    vals = [p["fund"] for p in path] + [p["benchmark"] for p in path if p["benchmark"] is not None] + [0.0]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    x = lambda i: 30 + i * (w - 40) / (len(path) - 1)
    y = lambda v: 10 + (hi - v) * (h - 30) / span
    line = lambda key: " ".join(f"{x(i):.1f},{y(p[key]):.1f}" for i, p in enumerate(path) if p[key] is not None)
    zero = y(0.0)
    out = [f"<svg viewBox='0 0 {w} {h}' width='100%' role='img' aria-label='Cumulative return, fund and benchmark'>",
           f"<line x1='30' x2='{w - 10}' y1='{zero:.1f}' y2='{zero:.1f}' class='zero' stroke-dasharray='3 3'/>",
           f"<text x='2' y='{y(hi) + 4:.1f}' font-size='9' class='axis'>{_pct(hi, 0)}</text>",
           f"<text x='2' y='{y(lo) + 4:.1f}' font-size='9' class='axis'>{_pct(lo, 0)}</text>"]
    if any(p["benchmark"] is not None for p in path):
        out.append(f"<polyline fill='none' class='bench' stroke-width='1.5' points='{line('benchmark')}'/>")
    out.append(f"<polyline fill='none' class='fund' stroke-width='2' points='{line('fund')}'/>")
    out.append(f"<text x='30' y='{h - 4}' font-size='9' class='axis'>{html.escape(path[0]['month'])}</text>")
    out.append(f"<text x='{w - 10}' y='{h - 4}' font-size='9' class='axis' text-anchor='end'>{html.escape(path[-1]['month'])}</text>")
    out.append("</svg>")
    return "".join(out)


def render_html(d: Dict[str, Any]) -> str:
    """A standalone, printable A4 page (print to PDF from the browser)."""
    e = html.escape
    p, r, x, prof = d["performance"], d["risk"], d["exposure"], d.get("profile") or {}
    draft = d.get("status") != "issued"
    bench = (d.get("benchmark") or {}).get("label") or "Benchmark"
    rows = [("Month", "month"), ("Year to date", "ytd"), ("12 months", "one_year"), ("Since inception", "since_inception")]
    net = d.get("net")
    npf = (net or {}).get("performance") or {}

    def ncol(k):
        return f"<td>{_pct(npf.get(k), 2)}</td>" if net else ""

    def diff(k):                                      # against the benchmark: net when fees are modelled, else gross
        f = npf.get(k) if net else p[k]["fund"]
        b = p[k]["benchmark"]
        return _pct(f - b, 2) if f is not None and b is not None else "—"
    perf = "".join(f"<tr><th>{lbl}</th><td>{_pct(p[k]['fund'], 2)}</td>{ncol(k)}<td>{_pct(p[k]['benchmark'], 2)}</td><td>{diff(k)}</td></tr>"
                   for lbl, k in rows)
    si = p["since_inception"]
    if si.get("fund_annualised") is not None:
        perf += (f"<tr><th>Since inception, a year</th><td>{_pct(si['fund_annualised'], 2)}</td>"
                 + (f"<td>{_pct(npf.get('since_inception_annualised'), 2)}</td>" if net else "")
                 + f"<td>{_pct(si.get('benchmark_annualised'), 2)}</td><td></td></tr>")
    fee_note = ""
    if net:
        t = net["terms"]
        fee_note = (f"Net of fees is modelled from the fund's terms (below) — {t['management'] * 100:g}% management a year, accrued monthly; "
                    f"{t['performance'] * 100:g}% performance fee on gains above the high-water mark"
                    + (f" and a {t['hurdle'] * 100:g}% hurdle" if t["hurdle"] else "")
                    + ", crystallised each 31 December. No fee has been charged to this account.")
    months = [f"{i:02d}" for i in range(1, 13)]
    grid = "".join(
        f"<tr><th>{g['year']}</th>" + "".join(f"<td>{_pct(g['months'].get(m), 1) if m in g['months'] else ''}</td>" for m in months)
        + f"<td class='b'>{_pct(g['total'], 1)}</td>" + (f"<td class='b'>{_pct(g.get('net_total'), 1)}</td>" if net else "")
        + f"<td class='muted'>{_pct(g['benchmark_total'], 1)}</td></tr>" for g in d["grid"])
    riskrows = [("Volatility, a year", _pct(r.get("volatility"), 1, False)), ("Sharpe ratio (against zero)", f"{r['sharpe']:.2f}" if r.get("sharpe") is not None else "—"),
                ("Maximum drawdown", _pct(r.get("max_drawdown"), 1)), ("Best month", _pct(r.get("best_month"), 1)),
                ("Worst month", _pct(r.get("worst_month"), 1)), ("Positive months", _pct(r.get("positive_months"), 0, False)),
                (f"Beta to {e(d['benchmark']['code'])}", f"{r['beta']:.2f}" if r.get("beta") is not None else "—"),
                ("Correlation", f"{r['correlation']:.2f}" if r.get("correlation") is not None else "—")]
    risk = "".join(f"<tr><th>{a}</th><td>{b}</td></tr>" for a, b in riskrows)
    expo = ""
    if x.get("gross") is not None:
        expo = "".join(f"<tr><th>{a}</th><td>{_pct(x.get(k), 1, False if k == 'gross' else True)}</td></tr>"
                       for a, k in (("Gross", "gross"), ("Net", "net"), ("Long", "long"), ("Short", "short")))
        expo += f"<tr><th>Positions</th><td>{x['positions']}</td></tr>"
        for title, key in (("By sector", "by_sector"), ("By book", "by_book")):
            if x.get(key):
                expo += f"<tr><th colspan='2' class='sub'>{title}</th></tr>" + "".join(
                    f"<tr><td>{e(str(g['name']))}</td><td>{_pct(g['net'], 1)}</td></tr>" for g in x[key][:8])
        if x.get("top_holdings"):
            expo += "<tr><th colspan='2' class='sub'>Largest holdings</th></tr>" + "".join(
                f"<tr><td>{e(h['symbol'])}</td><td>{_pct(h['weight'], 1)}</td></tr>" for h in x["top_holdings"])
    else:
        expo = "<tr><td colspan='2' class='muted'>No month-end position snapshot.</td></tr>"
    com = d.get("commentary") or {}
    terms = [(a, prof.get(k)) for a, k in (("Structure", "structure"), ("Domicile", "domicile"), ("Management fee", "management_fee"),
                                            ("Performance fee", "performance_fee"), ("Hurdle", "hurdle"), ("Liquidity", "liquidity"),
                                            ("Lock-up", "lock_up"), ("Minimum", "minimum"), ("Administrator", "administrator"),
                                            ("Auditor", "auditor"), ("Prime broker / custodian", "prime_broker")) if prof.get(k)]
    terms_html = "".join(f"<tr><th>{a}</th><td>{e(str(v))}</td></tr>" for a, v in terms) or "<tr><td class='muted'>Terms not entered.</td></tr>"
    status = (f"Issued {e(str(d.get('issued_at', ''))[:10])} · approved by {e(str(com.get('approved_by') or d.get('issued_by') or ''))}"
              if not draft else "DRAFT — not approved, not for distribution")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(d['fund'])} — factsheet {e(d['month'])}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
@page {{ size: A4; margin: 12mm; }}
:root {{ color-scheme: light; --bg: #ffffff; --ink: #1b1f24; --muted: #6a737d; --soft: #57606a; --rule: #d0d7de;
  --accent: #0b5cad; --bench: #9aa4b2; --zero: #bbbbbb; --warn: #b42318; --draft: #b54708; --draft-bg: #fff4e5; }}
:root[data-theme="dark"] {{ color-scheme: dark; --bg: #0f1419; --ink: #e6e9ed; --muted: #9aa4ae; --soft: #aab3bc; --rule: #2d3640;
  --accent: #6cb2ff; --bench: #7d8793; --zero: #4a545e; --warn: #ff8f85; --draft: #f2b46d; --draft-bg: #2b2013; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ color-scheme: dark; --bg: #0f1419; --ink: #e6e9ed;
  --muted: #9aa4ae; --soft: #aab3bc; --rule: #2d3640; --accent: #6cb2ff; --bench: #7d8793; --zero: #4a545e; --warn: #ff8f85;
  --draft: #f2b46d; --draft-bg: #2b2013; }} }}
body {{ font: 10.5px/1.45 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color: var(--ink); background: var(--bg); margin: 0 auto; max-width: 820px; padding: 16px; }}
h1 {{ font-size: 20px; margin: 0; }} h2 {{ font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: var(--accent); border-bottom: 1px solid var(--rule); padding-bottom: 2px; margin: 12px 0 4px; }}
table {{ border-collapse: collapse; width: 100%; }} th, td {{ padding: 2px 4px; text-align: right; }} th {{ text-align: left; font-weight: 600; }}
td.b {{ font-weight: 700; }} .muted {{ color: var(--muted); }} .sub {{ padding-top: 6px; color: var(--muted); }}
.grid td, .grid th {{ font-size: 9.5px; }} .cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0 18px; }}
.label {{ border: 1.5px solid var(--warn); color: var(--warn); padding: 4px 8px; font-weight: 700; margin: 8px 0; }}
.draft {{ background: var(--draft-bg); border: 1px dashed var(--draft); color: var(--draft); padding: 4px 8px; margin-bottom: 6px; font-weight: 700; }}
.head {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 3px solid var(--accent); padding-bottom: 6px; }}
.small {{ font-size: 8.5px; color: var(--soft); }} p {{ margin: 3px 0; }}
svg .fund {{ stroke: var(--accent); }} svg .bench {{ stroke: var(--bench); }} svg .zero {{ stroke: var(--zero); }} svg .axis {{ fill: var(--muted); }}
.k-fund {{ color: var(--accent); }} .k-bench {{ color: var(--bench); }}
@media (max-width: 560px) {{ .cols {{ grid-template-columns: 1fr; }} .grid {{ display: block; overflow-x: auto; }} }}
@media print {{ .noprint {{ display: none; }} body {{ padding: 0; }}
  :root, :root[data-theme="dark"], :root:not([data-theme="light"]) {{ color-scheme: light; --bg: #ffffff; --ink: #1b1f24; --muted: #6a737d; --soft: #57606a;
    --rule: #d0d7de; --accent: #0b5cad; --bench: #9aa4b2; --zero: #bbbbbb; --warn: #b42318; --draft: #b54708; --draft-bg: #fff4e5; }} }}
</style></head><body>
{"<div class='draft'>" + status + "</div>" if draft else ""}
<div class="head"><div><h1>{e(d['fund'])}</h1><div class="muted">Monthly factsheet · {e(d['month'])} · {e(d['currency'])}</div></div>
<div class="muted" style="text-align:right">{e(d.get('stage') or '')}<br>Data to {e(d['month_end'])}{' · inception ' + e(d['inception']) if d.get('inception') else ''}</div></div>
<div class="label">{e(d['label'])}</div>
{"<h2>Objective</h2><p>" + e(prof['objective']) + "</p>" if prof.get('objective') else ""}
{"<h2>Strategy</h2><p>" + e(prof['strategy']) + "</p>" if prof.get('strategy') else ""}
<div class="cols"><div>
<h2>Performance</h2><table><tr><th></th><th>{'Gross' if net else 'Fund'}</th>{'<th>Net of fees</th>' if net else ''}<th>{e(d['benchmark']['code'])}</th><th>Difference{' (net)' if net else ''}</th></tr>{perf}</table>
{f'<p class="small">{e(fee_note)}</p>' if fee_note else ''}
<p class="small">Benchmark: {e(bench)}{' — ' + e(d['benchmark']['error']) if d['benchmark'].get('error') else ''}.{' Fewer than 12 months of record: nothing is annualised.' if d['months_of_record'] < 12 else ''}</p>
<h2>Cumulative return</h2>{_svg_path(d['path'])}<p class="small"><span class="k-fund">■</span> fund · <span class="k-bench">■</span> {e(d['benchmark']['code'])}</p>
</div><div>
<h2>Risk</h2><table>{risk}</table>
<h2>Exposure at month end</h2><table>{expo}</table>
</div></div>
<h2>Monthly returns (fund, gross{'; year net of fees' if net else ''}; last column {e(d['benchmark']['code'])})</h2>
<table class="grid"><tr><th></th>{''.join(f'<th>{datetime(2000, int(m), 1).strftime("%b")}</th>' for m in months)}<th>Year</th>{'<th>Net</th>' if net else ''}<th class="muted">{e(d['benchmark']['code'])}</th></tr>{grid or "<tr><td class='muted' colspan='15'>No record yet.</td></tr>"}</table>
<h2>Commentary</h2>{('<p>' + '</p><p>'.join(e(t) for t in str(com.get('text') or '').split(chr(10)) if t.strip()) + '</p>') if com else "<p class='muted'>No commentary written for this month.</p>"}
<div class="cols"><div><h2>Terms</h2><table>{terms_html}</table></div>
<div><h2>Manager</h2><p>{e(prof.get('manager') or '')}</p><p>{e(prof.get('team') or '')}</p><p class="muted">{e(prof.get('contact') or '')}</p></div></div>
<h2>Important information</h2>{''.join(f'<p class="small">{e(t)}</p>' for t in d['disclosures'])}
<p class="small">{status} · generated {e(str(d.get('generated_at', ''))[:16])} UTC from the fund's own records.</p>
</body></html>"""
