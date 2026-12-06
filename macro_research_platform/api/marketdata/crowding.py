"""
Crowding (CRWD): how one-sided the positioning in a stock is, for the largest stocks in 49 markets.

Two scores, 0–100, each the average of percentile ranks within the stock's own market (its region when the market has
fewer than MIN_GROUP stocks), so a Tokyo stock is compared with Tokyo stocks:

  crowded long    analysts nearly all on buy · strong 12-month return · price stretched above its 200-day average ·
                  high institutional ownership · little short interest (where published)
  crowded short   high short interest · many days to cover (US) · costly to borrow (IBKR) · weak 12-month return

Short interest comes from each market's own source: FINRA (US, every stock, % of shares outstanding), FCA (UK, the
aggregate net short when it reaches 0.2% — below that counts as 0), SFC (Hong Kong, designated securities, weekly),
JPX (Japan, holders of 0.5%+ disclosed in the last 20 trading days — a lower bound) and ASIC (Australia, every stock,
four business days behind). Elsewhere there is no free short data, so no short score: the page says so.

Inputs are the platform's daily consensus snapshot (ratings, ownership, 52-week change, 200-day average) — no extra
requests per stock. A crowding score describes positioning risk (sharp reversals when everyone leaves at once); it is
not a forecast of direction, and the combination is untested here.
"""
from __future__ import annotations

import io
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MIN_GROUP = 20                   # rank within the region when a market has fewer stocks than this
MIN_RATINGS = 3
NEED_LONG, NEED_SHORT = 3, 2
CROWDED, CONTESTED = 80.0, 65.0
ASIC_URL = "https://download.asic.gov.au/short-selling/RR{:%Y%m%d}-001-SSDailyAggShortPos.csv"
SHORT_SOURCES = {
    "US": "FINRA consolidated short interest (bi-monthly), % of shares outstanding",
    "UK": "FCA aggregated net short positions (published at 0.2%+; below counts as 0)",
    "HK": "SFC aggregated reportable short positions (weekly), % of shares outstanding",
    "JP": "JPX short positions of 0.5%+ disclosed in the last 20 trading days (a lower bound)",
    "AU": "ASIC daily aggregated short positions (four business days behind)",
}
LONG_PARTS = {"analysts": "Analysts on buy", "momentum": "12-month return", "stretch": "Above 200-day average",
              "ownership": "Institutional ownership", "low_short": "Little short interest"}
SHORT_PARTS = {"short_interest": "Short interest", "days_to_cover": "Days to cover", "borrow": "Borrow cost",
               "weak_trend": "Weak 12-month return"}
SOURCE = ("Platform consensus snapshots (Yahoo ratings, ownership and price statistics); FINRA, FCA, SFC, JPX and ASIC "
          "short positions; Interactive Brokers stock-loan files")


def short_market(symbol: str, country: Optional[str]) -> Optional[str]:
    """Which short-data source covers a listing: by its exchange suffix (a US listing has none)."""
    suf = symbol.rpartition(".")[2] if "." in symbol else ""
    # no suffix = a US listing, whatever the company's home country (PayPay, Manchester United): FINRA covers it
    return {"": "US", "L": "UK", "HK": "HK", "T": "JP", "AX": "AU"}.get(suf)


# ── Short positions per market (each returns {key: fraction of shares} and an as-of date) ────────────────────────────
def _us() -> Tuple[Dict[str, Dict[str, Any]], Optional[str]]:
    from api.marketdata import short_screen as ss
    si = ss.short_interest()
    return si["rows"], si.get("settlement")


def _uk() -> Tuple[Dict[str, float], Optional[str]]:
    from api.marketdata import shorts_intl as si
    import pandas as pd
    cur = si._uk_files()["current"]
    out = {str(r["key"]): float(r["pct"]) / 100 for _, r in cur.iterrows()}
    d = pd.to_datetime(cur["date"], dayfirst=True).max()
    return out, d.strftime("%Y-%m-%d") if d == d else None


def _hk() -> Tuple[Dict[int, float], Optional[str]]:
    from api.marketdata import shorts_intl as si
    from datetime import datetime
    files = si._hk_files(weeks=1)
    if not files:
        return {}, None
    df = files[0].copy()
    df.columns = ["date", "code", "name", "shares", "value_hkd"]
    out = {}
    for _, r in df.iterrows():
        try:
            out[int(r["code"])] = float(r["shares"])               # shares short; divided by shares outstanding later
        except (TypeError, ValueError):
            continue
    try:
        asof = datetime.strptime(str(df["date"].iloc[0]), "%d/%m/%Y").strftime("%Y-%m-%d")
    except Exception:                                            # noqa: BLE001
        asof = None
    return out, asof


def _jp() -> Tuple[Dict[str, float], Optional[str]]:
    from api.marketdata import shorts_intl as si
    import pandas as pd
    files = si._jp_files()
    if not files:
        return {}, None
    allr = pd.concat(files, ignore_index=True)
    allr = allr.assign(date=pd.to_datetime(allr["date"], errors="coerce"), code=allr["code"].astype(str).str.strip())
    latest = allr.sort_values("date").groupby(["code", "holder"]).tail(1)
    latest = latest[pd.to_numeric(latest["ratio"], errors="coerce") >= si.JPX_THRESHOLD]
    out = latest.groupby("code")["ratio"].sum().astype(float).to_dict()
    return out, allr["date"].max().strftime("%Y-%m-%d")


def parse_asic(text: str) -> Dict[str, float]:
    """{ASX code: fraction of shares short} from ASIC's daily aggregated short-position CSV."""
    import csv
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        code = (row.get("Product Code") or "").strip().upper()
        pct = row.get("% of Total Product in Issue Reported as Short Positions")
        try:
            out[code] = float(pct) / 100
        except (TypeError, ValueError):
            continue
    return out


def _au(today: Optional[date] = None) -> Tuple[Dict[str, float], Optional[str]]:
    import requests
    d = today or date.today()
    for k in range(1, 15):                                       # published about four business days late
        x = d - timedelta(days=k)
        if x.weekday() >= 5:
            continue
        r = requests.get(ASIC_URL.format(x), headers={"User-Agent": "Mozilla/5.0 (research platform; short-position data)"}, timeout=40)
        if r.status_code == 200 and "csv" in (r.headers.get("content-type") or ""):
            return parse_asic(r.content.decode("utf-8-sig", "replace")), x.isoformat()
    return {}, None


def short_tables() -> Dict[str, Any]:
    """Each market's short positions (fetched in parallel; a market that fails is reported, the rest still score)."""
    from api.marketdata.core import _cached

    def fetch():
        fns: Dict[str, Callable] = {"US": _us, "UK": _uk, "HK": _hk, "JP": _jp, "AU": _au}
        out: Dict[str, Any] = {}
        with ThreadPoolExecutor(len(fns)) as ex:
            futs = {k: ex.submit(f) for k, f in fns.items()}
            for k, f in futs.items():
                try:
                    data, asof = f.result(timeout=180)
                    out[k] = {"data": data, "as_of": asof, "ok": bool(data)}
                except Exception as e:                           # noqa: BLE001
                    logger.warning("[crowding] %s short data: %s", k, e)
                    out[k] = {"data": {}, "as_of": None, "ok": False, "error": f"{type(e).__name__}: {e}"}
        return out
    return _cached("crowding:shorts", 6 * 3600, fetch)


def short_pct(symbol: str, name: Optional[str], market: Optional[str], shares_out: Optional[float],
              tables: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    """(fraction of shares short, days to cover) for one listing, None when its market has no data today."""
    if not market or not (tables.get(market) or {}).get("ok"):
        return None, None
    data = tables[market]["data"]
    if market == "US":
        r = data.get(symbol) or data.get(symbol.replace("-", ""))
        if not r:
            return None, None
        return (r["shares_short"] / shares_out if shares_out else None), r.get("days_to_cover")
    if market == "UK":
        from api.marketdata.core import _norm
        return data.get(_norm(name or ""), 0.0), None
    if market == "HK":
        try:
            sh = data.get(int(symbol.split(".")[0]))
        except ValueError:
            return None, None
        return ((sh / shares_out) if sh and shares_out else 0.0), None
    if market == "JP":
        return float(data.get(symbol.split(".")[0], 0.0)), None
    if market == "AU":
        v = data.get(symbol.split(".")[0])
        return (v if v is not None else None), None
    return None, None


def borrow_fees(symbols: List[str]) -> Dict[str, Optional[float]]:
    """IBKR's borrow fee for each listing its stock-loan files cover (None where they don't)."""
    from api.marketdata import bbgextra
    files: Dict[str, Dict[str, Any]] = {}
    out: Dict[str, Optional[float]] = {}
    for s in symbols:
        f, key = bbgextra._borrow_key(s)
        if not f:
            out[s] = None
            continue
        if f not in files:
            try:
                files[f] = bbgextra.borrow_table(f)["rows"]
            except Exception as e:                               # noqa: BLE001 — that market just has no borrow part
                logger.info("[crowding] borrow file %s: %s", f, e)
                files[f] = {}
        r = files[f].get(key) or files[f].get(key.replace(" ", "."))
        out[s] = r.get("fee") if r else None
    return out


# ── Scoring ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def pct_ranks(values: Dict[str, Optional[float]], groups: Dict[str, str]) -> Dict[str, Optional[float]]:
    """Percentile rank (0–100, ties averaged) of each value within its group; None stays None."""
    by: Dict[str, List[Tuple[str, float]]] = {}
    for k, v in values.items():
        if v is not None and math.isfinite(v):
            by.setdefault(groups[k], []).append((k, v))
    out: Dict[str, Optional[float]] = {k: None for k in values}
    for items in by.values():
        if len(items) < 2:
            continue
        items.sort(key=lambda kv: kv[1])
        n, i = len(items), 0
        while i < n:
            j = i
            while j + 1 < n and items[j + 1][1] == items[i][1]:
                j += 1
            rank = (i + j) / 2 / (n - 1) * 100
            for t in range(i, j + 1):
                out[items[t][0]] = round(rank, 1)
            i = j + 1
    return out


def _mean(vals: List[Optional[float]], need: int) -> Optional[float]:
    v = [x for x in vals if x is not None]
    return round(sum(v) / len(v), 1) if len(v) >= need else None


def label(long: Optional[float], short: Optional[float]) -> Optional[str]:
    if long is not None and short is not None and long >= CONTESTED and short >= CONTESTED:
        return "Contested"
    if long is not None and long >= CROWDED:
        return "Crowded long"
    if short is not None and short >= CROWDED:
        return "Crowded short"
    return None


def score(stocks: List[Dict[str, Any]], tables: Dict[str, Any], fees: Dict[str, Optional[float]]) -> List[Dict[str, Any]]:
    """Every stock's raw inputs, part ranks and the two scores. `stocks` carries the snapshot fields."""
    groups_country = {s["symbol"]: s.get("country") or "?" for s in stocks}
    sizes: Dict[str, int] = {}
    for g in groups_country.values():
        sizes[g] = sizes.get(g, 0) + 1
    region_of = {s["symbol"]: s.get("region") or "?" for s in stocks}
    groups = {k: (g if sizes[g] >= MIN_GROUP else f"region:{region_of[k]}") for k, g in groups_country.items()}
    raw: Dict[str, Dict[str, Optional[float]]] = {}
    for s in stocks:
        sym = s["symbol"]
        total = sum(s.get(k) or 0 for k in ("strong_buy", "buy", "hold", "sell", "strong_sell"))
        mk = short_market(sym, s.get("country"))
        sp, dtc = short_pct(sym, s.get("name"), mk, s.get("shares_outstanding"), tables)
        raw[sym] = {"buy_share": ((s.get("strong_buy") or 0) + (s.get("buy") or 0)) / total if total >= MIN_RATINGS else None,
                    "change_52w": s.get("change_52w"),
                    "stretch": (s["price"] / s["avg_200d"] - 1) if s.get("price") and s.get("avg_200d") else None,
                    "held_institutions": s.get("held_institutions"), "short_pct": sp, "days_to_cover": dtc,
                    "borrow_fee": fees.get(sym), "ratings": total or None, "short_market": mk}
    col = lambda k: {sym: r[k] for sym, r in raw.items()}
    r_buy, r_mom, r_str = pct_ranks(col("buy_share"), groups), pct_ranks(col("change_52w"), groups), pct_ranks(col("stretch"), groups)
    r_own, r_si = pct_ranks(col("held_institutions"), groups), pct_ranks(col("short_pct"), groups)
    r_dtc, r_fee = pct_ranks(col("days_to_cover"), groups), pct_ranks(col("borrow_fee"), groups)
    out = []
    for s in stocks:
        sym = s["symbol"]
        lp = {"analysts": r_buy[sym], "momentum": r_mom[sym], "stretch": r_str[sym], "ownership": r_own[sym],
              "low_short": (100 - r_si[sym]) if r_si[sym] is not None else None}
        sp_ = {"short_interest": r_si[sym], "days_to_cover": r_dtc[sym], "borrow": r_fee[sym],
               "weak_trend": (100 - r_mom[sym]) if r_mom[sym] is not None else None}
        long = _mean(list(lp.values()), NEED_LONG) if lp["analysts"] is not None else None   # needs analyst ratings
        short = _mean(list(sp_.values()), NEED_SHORT) if sp_["short_interest"] is not None else None
        out.append({"symbol": sym, "name": s.get("name"), "country": s.get("country"), "region": s.get("region"),
                    "sector": s.get("sector"), "currency": s.get("currency"), "market_cap": s.get("market_cap"),
                    "rank_group": groups[sym], "long": long, "short": short, "label": label(long, short),
                    "long_parts": lp, "short_parts": sp_, "inputs": raw[sym]})
    return out


def snapshot_inputs(db=None) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """(date, stocks) — the latest consensus snapshot joined with the stock list: ratings, ownership and price stats."""
    from api.marketdata import consensus_snapshots as cs
    c = cs._conn(db)
    try:
        day = c.execute("SELECT MAX(date) FROM stats").fetchone()[0]
        if not day:
            return None, []
        rows = [dict(r) for r in c.execute(
            "SELECT s.symbol, s.name, s.country, s.region, s.sector, st.currency, st.price, st.market_cap, st.shares_outstanding, "
            "st.held_institutions, st.change_52w, st.avg_200d, t.strong_buy, t.buy, t.hold, t.sell, t.strong_sell "
            "FROM stocks s JOIN stats st ON st.symbol = s.symbol AND st.date = ? "
            "LEFT JOIN targets t ON t.symbol = s.symbol AND t.date = (SELECT MAX(date) FROM targets WHERE symbol = s.symbol)",
            (day,))]
        return day, rows
    finally:
        c.close()


def build() -> Dict[str, Any]:
    from api.marketdata.core import _cached

    def fetch():
        day, stocks = snapshot_inputs()
        if not stocks:
            raise LookupError("No consensus snapshot with ownership and price statistics yet (CONS records it nightly).")
        tables = short_tables()
        fees = borrow_fees([s["symbol"] for s in stocks])
        rows = score(stocks, tables, fees)
        markets: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            m = markets.setdefault(r["country"] or "?", {"country": r["country"], "region": r["region"], "stocks": 0,
                                                       "long_scored": 0, "short_scored": 0, "crowded_long": 0, "crowded_short": 0})
            m["stocks"] += 1
            m["long_scored"] += r["long"] is not None
            m["short_scored"] += r["short"] is not None
            m["crowded_long"] += r["label"] == "Crowded long"
            m["crowded_short"] += r["label"] == "Crowded short"
        return {"date": day, "rows": rows, "markets": sorted(markets.values(), key=lambda m: -m["stocks"]),
                "short_sources": {k: {"source": SHORT_SOURCES[k], "as_of": v.get("as_of"), "ok": v.get("ok"),
                                      "error": v.get("error"), "stocks": len(v.get("data") or {})} for k, v in tables.items()},
                "long_parts": LONG_PARTS, "short_parts": SHORT_PARTS, "source": SOURCE,
                "method": (f"Each part is a percentile rank within the stock's market (its region if the market has fewer than "
                           f"{MIN_GROUP} stocks); the long score averages at least {NEED_LONG} long parts and needs analyst ratings, "
                           f"the short score at least {NEED_SHORT} short parts and needs short-interest data. {CROWDED:.0f}+ is crowded; both sides "
                           f"{CONTESTED:.0f}+ is contested."),
                "evidence": ("Crowded positions tend to unwind together: stocks heavily held by the same investors have shown "
                             "larger drawdowns when they sell at once, and heavily shorted stocks are prone to squeezes even as "
                             "they underperform on average (e.g. Asquith, Pathak & Ritter 2005; Brown, Howard & Lundblad 2022). "
                             "The score measures that risk; it is not a forecast of direction and has not been tested here.")}
    from api.marketdata import consensus_snapshots as cs
    stamp = int(cs.DB.stat().st_mtime) if cs.DB.exists() else 0      # a new snapshot rebuilds the scores
    return _cached(f"crowding:build:{stamp}", 6 * 3600, fetch)


def screen(side: str = "long", region: Optional[str] = None, country: Optional[str] = None,
           limit: int = 50) -> Dict[str, Any]:
    if side not in ("long", "short", "contested"):
        raise ValueError("side must be long, short or contested")
    b = build()
    rows = [r for r in b["rows"] if (not region or r["region"] == region) and (not country or r["country"] == country)]
    if side == "contested":
        rows = [r for r in rows if r["label"] == "Contested"]
        rows.sort(key=lambda r: -((r["long"] or 0) + (r["short"] or 0)))
    else:
        rows = [r for r in rows if r[side] is not None]
        rows.sort(key=lambda r: -r[side])
    return {**{k: b[k] for k in ("date", "markets", "short_sources", "long_parts", "short_parts", "source", "method", "evidence")},
            "side": side, "matched": len(rows), "rows": rows[:limit]}


def one(symbol: str) -> Dict[str, Any]:
    sym = symbol.strip().upper()
    b = build()
    r = next((x for x in b["rows"] if x["symbol"] == sym), None)
    if r is None:
        raise LookupError(f"{sym} isn't in the crowding universe (the largest stocks in each covered market).")
    return {**r, "date": b["date"], "long_parts_labels": b["long_parts"], "short_parts_labels": b["short_parts"],
            "short_source": (b["short_sources"].get(r["inputs"]["short_market"] or "") or {}).get("source"),
            "evidence": b["evidence"], "source": b["source"]}
