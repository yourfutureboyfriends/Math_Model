"""
Daily consensus snapshots (CONS): every weekday, the analyst consensus for the platform's global universe — the
largest stocks in 49 markets (api/global_universe.py) — recorded and kept, so estimate revisions can be measured and
tested later. Yahoo only serves today's consensus and a few fixed look-backs; without our own record, history is lost.

Per stock, one Yahoo quoteSummary request (earningsTrend, financialData, recommendationTrend):
  estimates   for the current and next quarter (0q, +1q) and fiscal year (0y, +1y): EPS mean / low / high and analyst
              count, revenue mean and count, year-ago EPS, the EPS mean 7 / 30 / 60 / 90 days ago, and analysts
              revising up / down over 7 and 30 days
  targets     mean / median / high / low price target, recommendation mean (1 strong buy … 5 strong sell), analyst
              count, and this month's buy / hold / sell counts
Stored in SQLite (data/processed/consensus/consensus.sqlite), one row per stock per period per day. A day that fails is
missing for good, so the run retries what failed and reports coverage per country.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import logging
import math
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "consensus"
DB = STORE / "consensus.sqlite"
URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{}"
MODULES = ("earningsTrend,financialData,recommendationTrend,summaryDetail,defaultKeyStatistics,summaryProfile,"
           "calendarEvents,earningsHistory")                                                          # one request
# Yahoo's sector names → the GICS names the global universe uses
SECTOR_GICS = {"Technology": "Information Technology", "Financial Services": "Financials", "Healthcare": "Health Care",
               "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
               "Basic Materials": "Materials", "Communication Services": "Communication Services", "Industrials": "Industrials",
               "Energy": "Energy", "Utilities": "Utilities", "Real Estate": "Real Estate"}
PERIODS = ("0q", "+1q", "0y", "+1y")
MIN_INTERVAL = 0.3               # ≤ ~3 requests/s to Yahoo for the whole run
WORKERS = 3
MAX_CHANGE = 1.0                 # a revision beyond ±100% in the window is set aside as probably not a revision
MAX_WEEKLY_GAP = 0.25            # today's estimate vs 7 days ago beyond this: Yahoo's trend is on another share basis
FLAT_BAND = 0.0025               # revisions within ±0.25% count as unchanged in breadth
MAX_CONSECUTIVE_FAILS = 60       # Yahoo throttling this address: stop, keep what was saved, retry later
SOURCE = "Yahoo Finance analyst consensus (earningsTrend, financialData, recommendationTrend); platform global universe"

_lock = threading.Lock()
_pace_lock = threading.Lock()
_last = [0.0]
_status: Dict[str, Any] = {"state": "idle"}

ESTIMATE_COLS = ("eps_avg", "eps_low", "eps_high", "eps_n", "eps_year_ago", "rev_avg", "rev_n", "eps_7d", "eps_30d",
                 "eps_60d", "eps_90d", "up_7d", "up_30d", "down_7d", "down_30d")
STAT_COLS = ("price", "market_cap", "shares_outstanding", "float_shares", "held_institutions", "held_insiders",
             "change_52w", "avg_50d", "avg_200d", "high_52w", "low_52w", "beta", "shares_short", "short_pct_float", "short_ratio")
# Reported fundamentals as Yahoo summarises them (financialData, defaultKeyStatistics, summaryDetail): trailing twelve
# months, in the company's reporting currency (`fin_currency`), which can differ from the quote currency
FUND_COLS = ("total_revenue", "revenue_growth", "earnings_growth", "gross_margin", "operating_margin", "profit_margin",
             "ebitda_margin", "roa", "roe", "debt_to_equity", "current_ratio", "free_cashflow", "operating_cashflow", "ebitda",
             "total_cash", "total_debt", "trailing_pe", "forward_pe", "price_to_book", "ev_to_ebitda", "ev_to_revenue",
             "enterprise_value", "dividend_yield", "payout_ratio", "trailing_eps", "forward_eps")
# Earnings calendar and the last reported quarter (calendarEvents, earningsHistory)
EARN_COLS = ("next_date", "last_quarter", "eps_actual", "eps_estimate", "surprise", "beats_4", "quarters")
TARGET_COLS = ("price", "target_mean", "target_median", "target_high", "target_low", "rec_mean", "n_opinions",
               "strong_buy", "buy", "hold", "sell", "strong_sell")


# ── Storage ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _conn(path: Optional[Path] = None) -> sqlite3.Connection:
    p = path or DB
    p.parent.mkdir(parents=True, exist_ok=True)
    c = connect_db(str(p), timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(f"""
        CREATE TABLE IF NOT EXISTS estimates (date TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL,
            end_date TEXT, currency TEXT, {", ".join(f"{k} REAL" for k in ESTIMATE_COLS)},
            PRIMARY KEY (symbol, period, date));
        CREATE TABLE IF NOT EXISTS targets (date TEXT NOT NULL, symbol TEXT NOT NULL, currency TEXT,
            {", ".join(f"{k} REAL" for k in TARGET_COLS)}, PRIMARY KEY (symbol, date));
        CREATE TABLE IF NOT EXISTS runs (date TEXT PRIMARY KEY, started TEXT, finished TEXT, universe INTEGER,
            fetched INTEGER, with_estimates INTEGER, failed INTEGER, by_country TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS stocks (symbol TEXT PRIMARY KEY, name TEXT, country TEXT, region TEXT,
            market_class TEXT, sector TEXT, currency TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS stats (date TEXT NOT NULL, symbol TEXT NOT NULL, currency TEXT,
            {", ".join(f"{k} REAL" for k in STAT_COLS)}, PRIMARY KEY (symbol, date));
        CREATE TABLE IF NOT EXISTS fundamentals (date TEXT NOT NULL, symbol TEXT NOT NULL, fin_currency TEXT,
            {", ".join(f"{k} REAL" for k in FUND_COLS)}, PRIMARY KEY (symbol, date));
        CREATE TABLE IF NOT EXISTS earnings (date TEXT NOT NULL, symbol TEXT NOT NULL, next_date TEXT, last_quarter TEXT,
            eps_actual REAL, eps_estimate REAL, surprise REAL, beats_4 REAL, quarters REAL, PRIMARY KEY (symbol, date));
        CREATE TABLE IF NOT EXISTS fetched (date TEXT NOT NULL, symbol TEXT NOT NULL, modules TEXT, PRIMARY KEY (symbol, date));
        CREATE TABLE IF NOT EXISTS covered_none (date TEXT NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY (symbol, date));
        CREATE INDEX IF NOT EXISTS estimates_date ON estimates (date, period);
    """)
    if "industry" not in {r[1] for r in c.execute("PRAGMA table_info(stocks)")}:
        c.execute("ALTER TABLE stocks ADD COLUMN industry TEXT")
    return c


# ── Parsing ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _raw(v: Any) -> Optional[float]:
    if isinstance(v, dict):
        v = v.get("raw")
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _day(ts: Any) -> Optional[str]:
    v = _raw(ts)
    if v is None:
        return None
    return datetime.fromtimestamp(v, timezone.utc).date().isoformat()


def parse_earnings(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Next report date (UTC day) and the last reported quarter: actual vs estimated EPS and the surprise."""
    ce = (result.get("calendarEvents") or {}).get("earnings") or {}
    dates = sorted(d for d in (_day(x) for x in (ce.get("earningsDate") or [])) if d)
    hist = [h for h in ((result.get("earningsHistory") or {}).get("history") or []) if _raw(h.get("epsActual")) is not None]
    last = hist[-1] if hist else {}
    beats = [1 if (_raw(h.get("epsActual")) or 0) > (_raw(h.get("epsEstimate")) or 0) else 0 for h in hist
             if _raw(h.get("epsEstimate")) is not None]
    row = {"next_date": dates[0] if dates else None, "last_quarter": _day(last.get("quarter")),
           "eps_actual": _raw(last.get("epsActual")), "eps_estimate": _raw(last.get("epsEstimate")),
           "surprise": _raw(last.get("surprisePercent")), "beats_4": float(sum(beats)) if beats else None,
           "quarters": float(len(beats)) if beats else None}
    return row if row["next_date"] or row["last_quarter"] else None


def parse_profile(result: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """(GICS-named) sector and industry from Yahoo's summaryProfile."""
    sp = result.get("summaryProfile") or {}
    sec = sp.get("sector")
    if not sec and not sp.get("industry"):
        return None
    return {"sector": SECTOR_GICS.get(sec, sec) if sec else None, "industry": sp.get("industry")}


def parse_stats(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Ownership, size and price statistics (summaryDetail, defaultKeyStatistics) — global; short fields are US-only."""
    sd, ks = result.get("summaryDetail") or {}, result.get("defaultKeyStatistics") or {}
    row = {"currency": sd.get("currency"), "price": _raw(sd.get("previousClose")), "market_cap": _raw(sd.get("marketCap")),
           "shares_outstanding": _raw(ks.get("sharesOutstanding")), "float_shares": _raw(ks.get("floatShares")),
           "held_institutions": _raw(ks.get("heldPercentInstitutions")), "held_insiders": _raw(ks.get("heldPercentInsiders")),
           "change_52w": _raw(ks.get("52WeekChange")), "avg_50d": _raw(sd.get("fiftyDayAverage")),
           "avg_200d": _raw(sd.get("twoHundredDayAverage")), "high_52w": _raw(sd.get("fiftyTwoWeekHigh")),
           "low_52w": _raw(sd.get("fiftyTwoWeekLow")), "beta": _raw(sd.get("beta")), "shares_short": _raw(ks.get("sharesShort")),
           "short_pct_float": _raw(ks.get("shortPercentOfFloat")), "short_ratio": _raw(ks.get("shortRatio"))}
    return row if any(row[k] is not None for k in STAT_COLS) else None


def parse_fundamentals(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Trailing fundamentals and valuation multiples. Debt to equity arrives as a percentage and is stored as a ratio."""
    fd, ks, sd = result.get("financialData") or {}, result.get("defaultKeyStatistics") or {}, result.get("summaryDetail") or {}
    de = _raw(fd.get("debtToEquity"))
    row = {"fin_currency": fd.get("financialCurrency"),
           "total_revenue": _raw(fd.get("totalRevenue")), "revenue_growth": _raw(fd.get("revenueGrowth")),
           "earnings_growth": _raw(fd.get("earningsGrowth")), "gross_margin": _raw(fd.get("grossMargins")),
           "operating_margin": _raw(fd.get("operatingMargins")), "profit_margin": _raw(fd.get("profitMargins")),
           "ebitda_margin": _raw(fd.get("ebitdaMargins")), "roa": _raw(fd.get("returnOnAssets")), "roe": _raw(fd.get("returnOnEquity")),
           "debt_to_equity": de / 100 if de is not None else None, "current_ratio": _raw(fd.get("currentRatio")),
           "free_cashflow": _raw(fd.get("freeCashflow")), "operating_cashflow": _raw(fd.get("operatingCashflow")),
           "ebitda": _raw(fd.get("ebitda")), "total_cash": _raw(fd.get("totalCash")), "total_debt": _raw(fd.get("totalDebt")),
           "trailing_pe": _raw(sd.get("trailingPE")), "forward_pe": _raw(sd.get("forwardPE") or ks.get("forwardPE")),
           "price_to_book": _raw(ks.get("priceToBook")), "ev_to_ebitda": _raw(ks.get("enterpriseToEbitda")),
           "ev_to_revenue": _raw(ks.get("enterpriseToRevenue")), "enterprise_value": _raw(ks.get("enterpriseValue")),
           "dividend_yield": _raw(sd.get("dividendYield")), "payout_ratio": _raw(sd.get("payoutRatio")),
           "trailing_eps": _raw(ks.get("trailingEps")), "forward_eps": _raw(ks.get("forwardEps"))}
    return row if any(row[k] is not None for k in FUND_COLS) else None


def parse(result: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """(estimate rows per period, target row) from one quoteSummary result. Empty / None where Yahoo has nothing."""
    rows = []
    for t in ((result.get("earningsTrend") or {}).get("trend") or []):
        if t.get("period") not in PERIODS:
            continue
        ee, re_ = t.get("earningsEstimate") or {}, t.get("revenueEstimate") or {}
        tr, rv = t.get("epsTrend") or {}, t.get("epsRevisions") or {}
        row = {"period": t["period"], "end_date": t.get("endDate"), "currency": ee.get("earningsCurrency"),
               "eps_avg": _raw(ee.get("avg")), "eps_low": _raw(ee.get("low")), "eps_high": _raw(ee.get("high")),
               "eps_n": _raw(ee.get("numberOfAnalysts")), "eps_year_ago": _raw(ee.get("yearAgoEps")),
               "rev_avg": _raw(re_.get("avg")), "rev_n": _raw(re_.get("numberOfAnalysts")),
               "eps_7d": _raw(tr.get("7daysAgo")), "eps_30d": _raw(tr.get("30daysAgo")),
               "eps_60d": _raw(tr.get("60daysAgo")), "eps_90d": _raw(tr.get("90daysAgo")),
               "up_7d": _raw(rv.get("upLast7days")), "up_30d": _raw(rv.get("upLast30days")),
               "down_7d": _raw(rv["downLast7Days"] if "downLast7Days" in rv else rv.get("downLast7days")), "down_30d": _raw(rv.get("downLast30days"))}
        # Yahoo sends 0 from 0 analysts for stocks nobody covers: that is no estimate, not an estimate of zero
        for avg, n in (("eps_avg", "eps_n"), ("rev_avg", "rev_n")):
            if not row[n] and not row[avg]:
                row[avg] = row[n] = None
        if any(row[k] is not None for k in ("eps_avg", "rev_avg")):
            rows.append(row)
    fd = result.get("financialData") or {}
    rec = next((r for r in ((result.get("recommendationTrend") or {}).get("trend") or []) if r.get("period") == "0m"), {})
    target = {"currency": fd.get("financialCurrency"), "price": _raw(fd.get("currentPrice")),
              "target_mean": _raw(fd.get("targetMeanPrice")), "target_median": _raw(fd.get("targetMedianPrice")),
              "target_high": _raw(fd.get("targetHighPrice")), "target_low": _raw(fd.get("targetLowPrice")),
              "rec_mean": _raw(fd.get("recommendationMean")), "n_opinions": _raw(fd.get("numberOfAnalystOpinions")),
              **{k: _raw(rec.get(j)) for k, j in (("strong_buy", "strongBuy"), ("buy", "buy"), ("hold", "hold"),
                                                   ("sell", "sell"), ("strong_sell", "strongSell"))}}
    has_target = any(target[k] is not None for k in ("target_mean", "rec_mean", "n_opinions", "buy", "hold"))
    return rows, (target if has_target else None)


# ── Fetching ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _pace() -> None:
    with _pace_lock:
        wait = MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


_yf_data = None


def fetch(symbol: str) -> Optional[Dict[str, Any]]:
    """One stock's quoteSummary result (None when Yahoo has no such quote)."""
    global _yf_data
    if _yf_data is None:
        import yfinance as yf
        _yf_data = yf.Ticker("AAPL")._data                       # shared session with Yahoo's cookie and crumb
    _pace()
    r = _yf_data.get_raw_json(URL.format(symbol), params={"modules": MODULES, "formatted": "false"})
    res = (r.get("quoteSummary") or {}).get("result") or []
    return res[0] if res else None


def universe() -> List[Dict[str, Any]]:
    from api import global_universe
    u = global_universe.load(rebuild_if_stale=False)
    return [s for s in u.get("stocks", []) if s.get("symbol")]


def snapshot_day(today: Optional[date] = None) -> date:
    """The date a run records: the UTC day it is taken (the schedule runs on weekdays; a manual weekend run is dated
    the weekend day, because that is when the consensus was read)."""
    return today or datetime.now(timezone.utc).date()


def run(today: Optional[date] = None, stocks: Optional[List[Dict[str, Any]]] = None, db: Optional[Path] = None,
        fetcher=None) -> Dict[str, Any]:
    """Take today's snapshot of every stock in the universe (stocks already recorded today are skipped, so a rerun
    fills gaps). Returns the run summary."""
    day = snapshot_day(today).isoformat()
    stocks = stocks if stocks is not None else universe()
    fetcher = fetcher or fetch
    c = _conn(db)
    # done today with the same set of modules (a new module tops the day up once)
    done = {r[0] for r in c.execute("SELECT symbol FROM fetched WHERE date = ? AND modules = ?", (day, MODULES))}
    todo = [s for s in stocks if s["symbol"] not in done]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    c.executemany("INSERT INTO stocks (symbol, name, country, region, market_class, sector, currency, updated) "
                  "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET name = excluded.name, country = excluded.country, "
                  "region = excluded.region, market_class = excluded.market_class, "
                  "sector = COALESCE(excluded.sector, stocks.sector), currency = excluded.currency, updated = excluded.updated",
                  [(s["symbol"], s.get("name"), s.get("country"), s.get("region"), s.get("market_class"), s.get("sector"),
                    s.get("currency"), now) for s in stocks])
    c.commit()
    with _lock:
        _status.update(state="running", day=day, todo=len(todo), done=0, failed=0, started=time.time(), error=None)
    fails = {"n": 0, "streak": 0}
    stop = threading.Event()
    results: List[Tuple[Dict[str, Any], Optional[List], Optional[Dict]]] = []

    def one(s):
        if stop.is_set():
            return s, None, None, "stopped"
        for attempt in range(2):
            try:
                res = fetcher(s["symbol"])
                with _lock:
                    fails["streak"] = 0
                if res is None:
                    return s, [], (None, None, None, None, None), None
                est, tgt = parse(res)
                return s, est, (tgt, parse_stats(res), parse_fundamentals(res), parse_profile(res), parse_earnings(res)), None
            except Exception as e:                               # noqa: BLE001 — one stock never stops the run
                err = f"{type(e).__name__}: {e}"
                time.sleep(2 * (attempt + 1))
        with _lock:
            fails["n"] += 1
            fails["streak"] += 1
            if fails["streak"] >= MAX_CONSECUTIVE_FAILS:
                stop.set()
        return s, None, None, err

    with ThreadPoolExecutor(WORKERS) as ex:
        for s, est, tgt, err in ex.map(one, todo):
            if err is None:
                results.append((s, est, tgt))
            with _lock:
                _status["done"] += 1
                _status["failed"] = fails["n"]
            if len(results) >= 200:                               # write as we go: a crash loses little
                _write(c, day, results)
                results = []
    _write(c, day, results)
    summary = coverage_for(c, day, stocks)
    note = "Stopped early: Yahoo refused many requests in a row; the rest are retried at the next run." if stop.is_set() else None
    import json as _json
    c.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
              (day, now, datetime.now(timezone.utc).isoformat(timespec="seconds"), len(stocks), summary["fetched"],
               summary["with_estimates"], fails["n"], _json.dumps(summary["by_country"]), note))
    c.commit()
    c.close()
    with _lock:
        _status.update(state="error" if stop.is_set() else "ready", finished=time.time(), error=note)
    return {"date": day, **summary, "failed": fails["n"], "note": note}


def _write(c: sqlite3.Connection, day: str, results) -> None:
    if not results:
        return
    est_rows, tgt_rows, stat_rows, fund_rows, none_rows = [], [], [], [], []
    profiles, earn_rows, fetched_rows = [], [], []
    for s, est, parts in results:
        tgt, st, fu, pr, er = parts if isinstance(parts, tuple) else (parts, None, None, None, None)
        fetched_rows.append((day, s["symbol"], MODULES))
        if er:
            earn_rows.append((day, s["symbol"], *[er[k] for k in EARN_COLS]))
        if pr:
            profiles.append((pr["sector"], pr["industry"], s["symbol"]))
        if st:
            stat_rows.append((day, s["symbol"], st["currency"], *[st[k] for k in STAT_COLS]))
        if fu:
            fund_rows.append((day, s["symbol"], fu["fin_currency"], *[fu[k] for k in FUND_COLS]))
        if not est and not tgt and not st and not fu:
            none_rows.append((day, s["symbol"]))                 # read, but Yahoo has nothing for it: don't re-ask today
        for r in est or []:
            est_rows.append((day, s["symbol"], r["period"], r["end_date"], r["currency"], *[r[k] for k in ESTIMATE_COLS]))
        if tgt:
            tgt_rows.append((day, s["symbol"], tgt["currency"], *[tgt[k] for k in TARGET_COLS]))
    c.executemany(f"INSERT OR REPLACE INTO estimates VALUES ({','.join('?' * (5 + len(ESTIMATE_COLS)))})", est_rows)
    c.executemany(f"INSERT OR REPLACE INTO targets VALUES ({','.join('?' * (3 + len(TARGET_COLS)))})", tgt_rows)
    c.executemany(f"INSERT OR REPLACE INTO stats VALUES ({','.join('?' * (3 + len(STAT_COLS)))})", stat_rows)
    c.executemany(f"INSERT OR REPLACE INTO fundamentals VALUES ({','.join('?' * (3 + len(FUND_COLS)))})", fund_rows)
    c.executemany("INSERT OR REPLACE INTO covered_none VALUES (?,?)", none_rows)
    c.executemany(f"INSERT OR REPLACE INTO earnings VALUES ({','.join('?' * (2 + len(EARN_COLS)))})", earn_rows)
    c.executemany("INSERT OR REPLACE INTO fetched VALUES (?,?,?)", fetched_rows)
    c.executemany("UPDATE stocks SET sector = COALESCE(?, sector), industry = COALESCE(?, industry) WHERE symbol = ?", profiles)
    c.commit()


def coverage_for(c: sqlite3.Connection, day: str, stocks: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    stocks = list(stocks)
    est = {r[0] for r in c.execute("SELECT DISTINCT symbol FROM estimates WHERE date = ? AND eps_avg IS NOT NULL", (day,))}
    tgt = {r[0] for r in c.execute("SELECT DISTINCT symbol FROM targets WHERE date = ?", (day,))}
    by: Dict[str, Dict[str, int]] = {}
    for s in stocks:
        b = by.setdefault(s.get("country") or "?", {"universe": 0, "with_estimates": 0, "with_targets": 0})
        b["universe"] += 1
        b["with_estimates"] += s["symbol"] in est
        b["with_targets"] += s["symbol"] in tgt
    none = {r[0] for r in c.execute("SELECT symbol FROM covered_none WHERE date = ?", (day,))}
    anyest = {r[0] for r in c.execute("SELECT DISTINCT symbol FROM estimates WHERE date = ?", (day,))}
    return {"fetched": len(anyest | tgt | none), "with_estimates": len(est), "with_targets": len(tgt), "by_country": by}


# ── Background run ────────────────────────────────────────────────────────────────────────────────────────────────────
def fill_profiles(db: Optional[Path] = None, fetcher=None) -> int:
    """Fetch sector and industry for stocks that have none (summaryProfile only). Returns how many were filled."""
    c = _conn(db)
    todo = [r[0] for r in c.execute("SELECT symbol FROM stocks WHERE sector IS NULL OR sector = ''")]
    if fetcher is None:
        def fetcher(sym):
            global _yf_data
            if _yf_data is None:
                fetch("AAPL")
            _pace()
            r = _yf_data.get_raw_json(URL.format(sym), params={"modules": "summaryProfile", "formatted": "false"})
            res = (r.get("quoteSummary") or {}).get("result") or []
            return res[0] if res else None
    filled = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for sym, res in zip(todo, ex.map(lambda s: _safe(fetcher, s), todo)):
            pr = parse_profile(res) if res else None
            if pr and pr["sector"]:
                c.execute("UPDATE stocks SET sector = ?, industry = ? WHERE symbol = ?", (pr["sector"], pr["industry"], sym))
                filled += 1
    c.commit()
    c.close()
    return filled


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:                                       # noqa: BLE001
        logger.debug("[consensus] profile %s: %s", a, e)
        return None


def start_run() -> bool:
    with _lock:
        if _status.get("state") == "running":
            return False
        _status["state"] = "running"

    def go():
        try:
            s = run()
            logger.info("[consensus] %s: %d stocks with estimates, %d failed", s["date"], s["with_estimates"], s["failed"])
        except Exception as e:                                   # noqa: BLE001
            logger.warning("[consensus] snapshot failed: %s", e)
            with _lock:
                _status.update(state="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    threading.Thread(target=go, name="consensus-snapshot", daemon=True).start()
    return True


def status() -> Dict[str, Any]:
    with _lock:
        return dict(_status)


def recorded_today(today: Optional[date] = None) -> bool:
    if not DB.exists():
        return False
    c = _conn()
    try:
        r = c.execute("SELECT with_estimates FROM runs WHERE date = ?", (snapshot_day(today).isoformat(),)).fetchone()
        return bool(r and r[0])
    finally:
        c.close()


# ── Reading ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def overview(db: Optional[Path] = None) -> Dict[str, Any]:
    """Days recorded, the latest run, and coverage per country with region and market class."""
    import json as _json
    if not (db or DB).exists():
        return {"available": False, "status": status(), "source": SOURCE,
                "reason": "No snapshot has been taken yet — the first runs tonight (23:00 UTC) or from “Take snapshot now”."}
    c = _conn(db)
    try:
        runs = [dict(r) for r in c.execute("SELECT * FROM runs ORDER BY date DESC")]
        meta = {r["symbol"]: dict(r) for r in c.execute("SELECT * FROM stocks")}
        latest = runs[0] if runs else None
        countries = []
        if latest:
            by = _json.loads(latest["by_country"] or "{}")
            info: Dict[str, Dict[str, Any]] = {}
            for m in meta.values():
                info.setdefault(m["country"], {"region": m["region"], "market_class": m["market_class"]})
            day = latest["date"]
            avg_n = {r[0]: r[1] for r in c.execute(
                "SELECT s.country, AVG(e.eps_n) FROM estimates e JOIN stocks s USING (symbol) "
                "WHERE e.date = ? AND e.period = '0y' GROUP BY s.country", (day,))}
            for code, b in by.items():
                countries.append({"country": code, **(info.get(code) or {}), **b,
                                  "share": round(b["with_estimates"] / b["universe"], 3) if b["universe"] else None,
                                  "avg_analysts": round(avg_n[code], 1) if avg_n.get(code) else None})
            countries.sort(key=lambda x: (x.get("region") or "", -x["universe"]))
        return {"available": bool(runs), "days_recorded": len(runs), "first_day": runs[-1]["date"] if runs else None,
                "latest": {k: latest[k] for k in ("date", "finished", "universe", "fetched", "with_estimates", "failed", "note")} if latest else None,
                "countries": countries, "status": status(), "source": SOURCE,
                "method": ("One request per stock each weekday after the US close; EPS and revenue estimates for the "
                           "current and next quarter and fiscal year, the EPS trend, revisions, price targets and ratings.")}
    finally:
        c.close()


def revisions(period: str = "0y", basis: str = "yahoo_30d", region: Optional[str] = None, country: Optional[str] = None,
              min_analysts: int = 3, limit: int = 40, db: Optional[Path] = None) -> Dict[str, Any]:
    """The largest estimate revisions in the latest snapshot. basis 'yahoo_30d' uses Yahoo's own 30-days-ago figure (from
    day one); 'own_30d' / 'own_90d' compare with our recorded snapshot nearest that many days earlier (once we have it)."""
    if period not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}")
    if basis not in ("yahoo_30d", "own_30d", "own_90d"):
        raise ValueError("basis must be yahoo_30d, own_30d or own_90d")
    c = _conn(db)
    try:
        latest = c.execute("SELECT MAX(date) FROM estimates").fetchone()[0]
        if not latest:
            raise LookupError("No snapshot has been taken yet.")
        where, args = ["e.date = ?", "e.period = ?", "COALESCE(e.eps_n, 0) >= ?"], [latest, period, min_analysts]
        if region:
            where.append("s.region = ?"); args.append(region)
        if country:
            where.append("s.country = ?"); args.append(country)
        rows = [dict(r) for r in c.execute(
            f"SELECT e.*, s.name, s.country, s.region, s.sector FROM estimates e JOIN stocks s USING (symbol) WHERE {' AND '.join(where)}",
            args)]
        compare_date = None
        if basis.startswith("own"):
            days = 30 if basis == "own_30d" else 90
            want = (date.fromisoformat(latest) - timedelta(days=days)).isoformat()
            compare_date = c.execute("SELECT MAX(date) FROM estimates WHERE date <= ?", (want,)).fetchone()[0]
            if not compare_date:
                first = c.execute("SELECT MIN(date) FROM estimates").fetchone()[0]
                raise LookupError(f"Our own history starts {first}; a {days}-day comparison needs a snapshot from "
                                  f"{want} or earlier. Use Yahoo's 30-day figure until then.")
            old = {(r["symbol"]): r["eps_avg"] for r in c.execute(
                "SELECT symbol, eps_avg, end_date FROM estimates WHERE date = ? AND period = ?", (compare_date, period))}
            # the fiscal period rolls over at year end: only compare like with like
            old_end = {r["symbol"]: r["end_date"] for r in c.execute(
                "SELECT symbol, end_date FROM estimates WHERE date = ? AND period = ?", (compare_date, period))}
            for r in rows:
                r["eps_before"] = old.get(r["symbol"]) if old_end.get(r["symbol"]) == r["end_date"] else None
        else:
            for r in rows:
                r["eps_before"] = r["eps_30d"]
        out, inconsistent, large = [], [], []
        for r in rows:
            a, b = r["eps_avg"], r["eps_before"]
            if a is None or b is None or abs(b) < 1e-9:
                continue
            # Yahoo sometimes keeps its trend figures on an old share basis after a split or bonus issue (Reliance's
            # 7- to 90-day figures are half today's estimate): a 25%+ gap to last week's figure is that, not a revision
            if basis == "yahoo_30d" and r["eps_7d"] and abs(a) > 1e-9 and abs(r["eps_7d"] / a - 1) > MAX_WEEKLY_GAP:
                inconsistent.append(r["symbol"])
                continue
            chg = (a - b) / abs(b)
            if abs(b) < 0.05 * max(abs(a), 1e-9):                 # a near-zero base makes the % meaningless
                continue
            if abs(chg) > MAX_CHANGE:                             # a tiny base, a merger or a share-basis change
                large.append(r["symbol"])
                continue
            out.append({"symbol": r["symbol"], "name": r["name"], "country": r["country"], "region": r["region"],
                        "sector": r["sector"], "currency": r["currency"], "end_date": r["end_date"], "eps_now": a,
                        "eps_before": b, "change": round(chg, 4), "analysts": r["eps_n"],
                        "up_30d": r["up_30d"], "down_30d": r["down_30d"],
                        # a big move with no analyst revising that way usually means the set of analysts changed
                        "unconfirmed": bool(abs(chg) >= 0.2 and not (r["up_30d"] if chg > 0 else r["down_30d"]))})
        out.sort(key=lambda x: -x["change"])
        breadth: Dict[str, Dict[str, Any]] = {}
        for x in out:
            b = breadth.setdefault(x["country"], {"country": x["country"], "region": x["region"], "up": 0, "down": 0, "n": 0})
            b["n"] += 1
            if x["change"] > FLAT_BAND:
                b["up"] += 1
            elif x["change"] < -FLAT_BAND:
                b["down"] += 1
        for b in breadth.values():
            b["breadth"] = round((b["up"] - b["down"]) / b["n"], 3) if b["n"] else None
        return {"date": latest, "period": period, "basis": basis, "compare_date": compare_date, "count": len(out),
                "excluded_inconsistent": sorted(inconsistent), "excluded_large": sorted(large),
                "up": out[:limit], "down": list(reversed(out))[:limit],
                "breadth": sorted(breadth.values(), key=lambda b: -(b["breadth"] or 0)),
                "source": SOURCE,
                "note": ("Change in the consensus EPS estimate for the period. Yahoo's 30-day figure is its own record; "
                         "ours comes from the platform's daily snapshots. Estimates from a near-zero base are left out.")}
    finally:
        c.close()


def history(symbol: str, db: Optional[Path] = None) -> Dict[str, Any]:
    """Every recorded day for one stock: EPS and revenue estimates per period, targets and ratings."""
    sym = symbol.strip().upper()
    if not (db or DB).exists():
        raise LookupError("No snapshot has been taken yet.")
    c = _conn(db)
    try:
        meta = c.execute("SELECT * FROM stocks WHERE symbol = ?", (sym,)).fetchone()
        if meta is None:
            raise LookupError(f"{sym} isn't in the snapshot universe (the largest stocks in each covered market).")
        est: Dict[str, List[Dict[str, Any]]] = {p: [] for p in PERIODS}
        for r in c.execute("SELECT * FROM estimates WHERE symbol = ? ORDER BY date", (sym,)):
            est[r["period"]].append({k: r[k] for k in ("date", "end_date", "currency", *ESTIMATE_COLS)})
        tg = [dict(r) for r in c.execute("SELECT * FROM targets WHERE symbol = ? ORDER BY date", (sym,))]
        return {"symbol": sym, **{k: meta[k] for k in ("name", "country", "region", "sector", "currency")},
                "estimates": est, "targets": tg, "days": len(tg) or max((len(v) for v in est.values()), default=0),
                "source": SOURCE}
    finally:
        c.close()
