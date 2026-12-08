"""
Cross-asset analytics functions: seasonality (SEAS), correlation matrix (CORR), relative
rotation graph (RRG) and FX forwards from covered interest parity (FRD). Free data only:
Yahoo prices, FRED short-term rates.
"""
from __future__ import annotations
from api.market_dates import weekly_last

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from api.marketdata.core import NotFound, Upstream, _cached
from api.marketdata.security import _closes
from api.marketdata.return_quality import analysis_calendar

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ── SEAS: seasonality ────────────────────────────────────────────────────────
def seasonality(symbol: str, years: int = 15) -> Dict[str, Any]:
    """Monthly returns by calendar month: average, median, hit rate, best/worst, and this year."""
    s = symbol.strip().upper()
    years = max(3, min(int(years), 40))

    def fetch():
        px = _closes([s], "max", "1d")[s].dropna()
        m = px.resample("ME").last()
        r = m.pct_change(fill_method=None).dropna()
        cur_year = r.index[-1].year
        r = r[r.index.year >= cur_year - years]
        if len(r) < 24:
            raise NotFound(f"Not enough history for seasonality on {s}.")
        table: Dict[int, Dict[int, float]] = {}
        for ts, v in r.items():
            table.setdefault(ts.year, {})[ts.month] = float(v)
        hist = r[r.index.year < cur_year]            # statistics exclude the current, partial year
        stats = []
        for mth in range(1, 13):
            v = hist[hist.index.month == mth]
            if len(v) == 0:
                stats.append({"month": MONTHS[mth - 1], "n": 0})
                continue
            stats.append({"month": MONTHS[mth - 1], "n": int(len(v)), "mean": float(v.mean()), "median": float(v.median()),
                          "hit_rate": float((v > 0).mean()), "best": float(v.max()), "worst": float(v.min()),
                          "std": float(v.std()) if len(v) > 1 else None,
                          # t-stat of the mean: is the seasonal effect distinguishable from noise?
                          "t_stat": float(v.mean() / (v.std() / math.sqrt(len(v)))) if len(v) > 2 and v.std() > 0 else None,
                          "this_year": table.get(cur_year, {}).get(mth)})
        yearly = [{"year": y, "months": [table[y].get(k) for k in range(1, 13)],
                   "total": float(np.prod([1 + x for x in table[y].values()]) - 1)} for y in sorted(table, reverse=True)]
        return {"symbol": s, "years": years, "from": str(r.index[0].date()), "stats": stats, "yearly": yearly,
                "note": "Monthly total returns (dividends included where Yahoo adjusts). Statistics use completed years only; "
                        "|t| above ~2 suggests a seasonal effect stronger than chance — most are not.",
                "source": "Yahoo Finance"}
    return _cached(f"seas:{s}:{years}", 6 * 3600, fetch)


# ── CORR: correlation matrix ─────────────────────────────────────────────────
def correlation(symbols: List[str], period: str = "1y", freq: str = "daily") -> Dict[str, Any]:
    """Return correlation matrix of 2–30 symbols over a period, daily or weekly returns.

    Raises:
        NotFound: fewer than two symbols or an unsupported period / frequency.
    """
    syms = list(dict.fromkeys(x.strip().upper() for x in symbols if x.strip()))[:30]
    if len(syms) < 2:
        raise NotFound("Give at least two symbols.")
    if period not in ("3mo", "6mo", "1y", "2y", "5y", "10y") or freq not in ("daily", "weekly"):
        raise NotFound("period 3mo…10y; freq daily or weekly")

    def fetch():
        px = _closes(syms, period)
        px, annual = analysis_calendar(px)
        if freq == "weekly":
            px = weekly_last(px)
        # log returns on each instrument's own trading days, aligned (different holidays per market)
        rets = np.log(px).diff().dropna(how="all")
        rets = rets.dropna(axis=1, thresh=20)
        if rets.shape[1] < 2:
            raise NotFound("Not enough overlapping history.")
        if freq == "daily":
            # Asian/European closes happen before New York's: 2-day returns reduce the
            # non-synchronous-trading bias that understates cross-region correlations
            rets = rets.rolling(2).sum().iloc[1::2]
        c = rets.corr(min_periods=20)
        if not c.notna().any().any():
            raise NotFound("At least 20 paired return observations are required.")
        counts = rets.notna().astype(int).T.dot(rets.notna().astype(int))
        order = _cluster_order(c)
        c = c.loc[order, order]
        vol = (rets.std() * math.sqrt(52 if freq == "weekly" else annual / 2)).reindex(order)
        return {"symbols": order, "matrix": [[None if pd.isna(v) else round(float(v), 3) for v in row] for row in c.values],
                "volatility": [None if pd.isna(v) else float(v) for v in vol], "observations": int(len(rets)),
                "period": period, "freq": freq, "calendar_basis": "calendar days" if annual==365 else "weekdays", "annualization": 52 if freq=="weekly" else annual, "as_of": str(px.index[-1].date()),
                "pair_observations": counts.loc[order,order].values.tolist(), "missing": [s for s in syms if s not in order],
                "coverage": "Pairwise complete returns; at least 20 paired observations per cell. No forward-filled prices.",
                "note": "Correlation of log returns" + (" over 2-day windows (reduces the time-zone bias between markets)" if freq == "daily" else "")
                        + f". Analysis calendar: {'calendar days' if annual==365 else 'weekdays'}; mixed weekday/24-hour assets use weekday endpoints, including weekend moves between Friday and Monday. Local-currency returns; pair counts differ. Missing prices are not zero returns. Ordered so that related instruments sit together.", "source": "Yahoo Finance"}
    return _cached(f"corr:v3:{','.join(syms)}:{period}:{freq}", 1800, fetch)


def _cluster_order(c: pd.DataFrame) -> List[str]:
    """Greedy nearest-neighbour ordering on correlation distance (no scipy needed)."""
    names = list(c.columns)
    if len(names) <= 2:
        return names
    d = 1 - c.fillna(0).values
    start = int(np.argmax(c.fillna(0).values.sum(axis=0)))
    order, left = [start], set(range(len(names))) - {start}
    while left:
        last = order[-1]
        nxt = min(left, key=lambda j: d[last, j])
        order.append(nxt)
        left.remove(nxt)
    return [names[i] for i in order]


# ── RRG: relative rotation graph ─────────────────────────────────────────────
RRG_UNIVERSES = {
    "us_sectors": ("SPY", [("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health care"), ("XLE", "Energy"),
                           ("XLI", "Industrials"), ("XLY", "Consumer discr."), ("XLP", "Consumer staples"), ("XLU", "Utilities"),
                           ("XLB", "Materials"), ("XLRE", "Real estate"), ("XLC", "Communication")]),
    "countries": ("ACWI", [("SPY", "US"), ("EWJ", "Japan"), ("EWU", "UK"), ("EWG", "Germany"), ("EWQ", "France"), ("MCHI", "China"),
                           ("EWH", "Hong Kong"), ("INDA", "India"), ("EWT", "Taiwan"), ("EWY", "Korea"), ("EWZ", "Brazil"),
                           ("EWC", "Canada"), ("EWA", "Australia"), ("EWW", "Mexico")]),
    "factors": ("SPY", [("MTUM", "Momentum"), ("QUAL", "Quality"), ("VLUE", "Value"), ("USMV", "Min volatility"), ("SIZE", "Size"),
                        ("IWM", "Small caps"), ("RSP", "Equal weight"), ("SPHB", "High beta"), ("SCHD", "Dividend")]),
    "assets": ("ACWI", [("TLT", "Long Treasuries"), ("IEF", "7-10y Treasuries"), ("LQD", "IG credit"), ("HYG", "High yield"),
                        ("GLD", "Gold"), ("DBC", "Commodities"), ("VNQ", "US REITs"), ("EEM", "EM equities"), ("BTC-USD", "Bitcoin"),
                        ("UUP", "US dollar")]),
}


def rrg(universe: str = "us_sectors", tail: int = 8, benchmark: Optional[str] = None) -> Dict[str, Any]:
    """JdK-style relative rotation: RS-Ratio (trend of relative strength vs the benchmark) and
    RS-Momentum (its rate of change), both normalised around 100, on weekly data. Quadrants:
    leading (>100, >100), weakening (>100, <100), lagging (<100, <100), improving (<100, >100)."""
    if universe not in RRG_UNIVERSES:
        raise NotFound(f"Unknown universe — one of {', '.join(RRG_UNIVERSES)}.")
    bench, members = RRG_UNIVERSES[universe]
    bench = (benchmark or bench).upper()
    tail = max(2, min(int(tail), 26))

    def fetch():
        syms = [m[0] for m in members]
        px = weekly_last(_closes(syms + [bench], "3y")).dropna(how="all")
        if bench not in px:
            raise NotFound(f"No prices for the benchmark {bench}.")
        out = []
        n = 10                                     # 10-week normalisation window
        for sym, label in members:
            if sym not in px:
                continue
            rs = (px[sym] / px[bench]).dropna()
            if len(rs) < 3 * n:
                continue
            # RS-Ratio: relative strength vs its 10-week average, z-scored over a year and smoothed.
            # RS-Momentum: how far the RS-Ratio is from its own 10-week average (a smoothed rate of
            # change) — smoothing both axes gives the readable clockwise loops of a real RRG.
            trend = rs / rs.ewm(span=n).mean()
            ratio = (100 + (trend - trend.rolling(52).mean()) / trend.rolling(52).std()).ewm(span=3).mean()
            gap = ratio - ratio.ewm(span=n).mean()
            mom = (100 + gap / gap.rolling(52).std()).ewm(span=3).mean()
            df = pd.DataFrame({"x": ratio, "y": mom}).dropna().iloc[-tail:]
            if df.empty or df.index[-1] != px.index[-1]:
                continue
            x, y = float(df["x"].iloc[-1]), float(df["y"].iloc[-1])
            quad = "Leading" if x >= 100 and y >= 100 else "Weakening" if x >= 100 else "Lagging" if y < 100 else "Improving"
            recent_px = px[sym].tail(5)
            ret_4w = float(recent_px.iloc[-1] / recent_px.iloc[0] - 1) if len(recent_px)==5 and recent_px.notna().all() and recent_px.iloc[0]>0 else None
            relative_window = (px[sym] / px[bench]).tail(5)
            rel_4w = float(relative_window.iloc[-1] / relative_window.iloc[0] - 1) if len(relative_window)==5 and relative_window.notna().all() and relative_window.iloc[0]>0 else None
            out.append({"symbol": sym, "label": label, "quadrant": quad, "rs_ratio": x, "rs_momentum": y,
                        "trail": [{"date": str(i.date()), "x": float(a), "y": float(b)} for i, a, b in zip(df.index, df["x"], df["y"])],
                        "return_4w": ret_4w, "relative_4w": rel_4w})
        if not out:
            raise NotFound("Not enough history to build the rotation graph.")
        return {"universe": universe, "benchmark": bench, "tail_weeks": tail, "points": out, "as_of": str(px.index[-1].date()),
                "universes": list(RRG_UNIVERSES),
                "method": "Weekly closes. RS = price ÷ benchmark; RS-Ratio = 100 + one-year z-score of RS vs its 10-week average "
                          "(smoothed); RS-Momentum = 100 + z-score of the RS-Ratio's distance from its own 10-week average "
                          "(an open approximation of the JdK RRG).",
                "source": "Yahoo Finance"}
    return _cached(f"rrg:v2:{universe}:{bench}:{tail}", 3600, fetch)


# ── FRD: FX forwards from covered interest parity ────────────────────────────
# 3-month interbank rates (OECD via FRED); the dollar uses the 3-month Treasury bill
SHORT_RATE = {"USD": "DTB3", "EUR": "IR3TIB01DEM156N", "GBP": "IR3TIB01GBM156N", "JPY": "IR3TIB01JPM156N", "CHF": "IR3TIB01CHM156N",
              "CAD": "IR3TIB01CAM156N", "AUD": "IR3TIB01AUM156N", "NZD": "IR3TIB01NZM156N", "SEK": "IR3TIB01SEM156N",
              "NOK": "IR3TIB01NOM156N", "DKK": "IR3TIB01DKM156N", "KRW": "IR3TIB01KRM156N", "MXN": "IR3TIB01MXM156N",
              "ZAR": "IR3TIB01ZAM156N", "INR": "IR3TIB01INM156N", "PLN": "IR3TIB01PLM156N", "CZK": "IR3TIB01CZM156N",
              "HUF": "IR3TIB01HUM156N", "ILS": "IR3TIB01ILM156N", "CNY": "IR3TIB01CNM156N", "BRL": "IR3TIB01BRM156N"}
TENORS = [("1W", 7), ("1M", 30), ("2M", 61), ("3M", 91), ("6M", 182), ("9M", 273), ("1Y", 365)]


def _daily_short_rate(ccy: str) -> Optional[Dict[str, Any]]:
    """SONIA (BoE), TONA (BoJ), Selic (BCB) and India's repo rate — fresher than OECD's 3-month series."""
    import csv
    import io
    from datetime import date, datetime, timedelta
    import requests
    ua = {"User-Agent": "Mozilla/5.0 (MacroTerminal research)"}

    def gbp():
        start = (date.today() - timedelta(days=20)).strftime("%d/%b/%Y")
        t = requests.get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp", headers=ua, timeout=20,
                         params={"csv.x": "yes", "Datefrom": start, "Dateto": "now", "SeriesCodes": "IUDSOIA", "CSVF": "TN",
                                 "UsingCodes": "Y", "VPD": "Y", "VFD": "N"}).text
        rows = [r for r in csv.reader(io.StringIO(t)) if len(r) >= 2 and r[1].replace(".", "", 1).isdigit()]
        d, v = rows[-1]
        return {"rate": float(v) / 100, "date": datetime.strptime(d, "%d %b %Y").date().isoformat(), "series": "SONIA (Bank of England, overnight)"}

    def jpy():
        start = (date.today() - timedelta(days=40)).strftime("%Y%m")
        j = requests.get("https://www.stat-search.boj.or.jp/api/v1/getDataCode", headers=ua, timeout=20,
                         params={"format": "json", "lang": "en", "db": "FM01", "code": "STRDCLUCON", "startDate": start}).json()
        v = j["RESULTSET"][0]["VALUES"]
        pairs = [(d, x) for d, x in zip(v["SURVEY_DATES"], v["VALUES"]) if x is not None]
        d, x = pairs[-1]
        return {"rate": float(x) / 100, "date": f"{str(d)[:4]}-{str(d)[4:6]}-{str(d)[6:]}", "series": "TONA (Bank of Japan, overnight call)"}

    def brl():
        j = requests.get("https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados/ultimos/1", params={"formato": "json"}, headers=ua, timeout=20).json()
        return {"rate": float(j[-1]["valor"]) / 100, "date": date.today().isoformat(), "series": "Selic target (Banco Central do Brasil)"}

    def inr():
        from api.providers.fred_provider import FREDProvider
        obs = [o for o in (FREDProvider().fetch_series("IRSTCI01INM156N").data or []) if o.value is not None]
        return {"rate": obs[-1].value / 100, "date": str(obs[-1].date)[:10], "series": "India call money rate (OECD via FRED, monthly)"} if obs else None

    fn = {"GBP": gbp, "JPY": jpy, "BRL": brl, "INR": inr}.get(ccy)
    if not fn:
        return None
    try:
        return _cached(f"srate:daily:{ccy}", 6 * 3600, fn)
    except Exception:
        return None


def _short_rate(ccy: str) -> Dict[str, Any]:
    if ccy == "EUR":                     # the ECB's daily 3-month point beats OECD's monthly interbank average
        try:
            from api.marketdata.curves import curves
            c = curves()["curves"].get("EA")
            p3 = next((p for p in (c or {}).get("points", []) if abs(p["tenor"] - 0.25) < 1e-6), None)
            if p3:
                return {"rate": p3["yield"] / 100, "date": c["date"], "series": "ECB euro-area AAA curve, 3 months (daily)"}
        except Exception:
            pass
    daily = _daily_short_rate(ccy)                # official daily rates where free (OECD's monthly series lag)
    if daily:
        return daily
    sid = SHORT_RATE.get(ccy)
    if not sid:
        raise NotFound(f"No short-term rate for {ccy}.")

    def fetch():
        from api.providers.fred_provider import FREDProvider
        obs = [o for o in (FREDProvider().fetch_series(sid).data or []) if o.value is not None]
        if not obs:
            raise Upstream(f"FRED {sid} unavailable")
        return {"rate": obs[-1].value / 100, "date": str(obs[-1].date)[:10], "series": sid}
    try:
        return _cached(f"srate:{ccy}", 86400, fetch)
    except Upstream:
        if ccy != "USD":
            raise
        return _usd_bill_fallback()


def _usd_bill_fallback() -> Dict[str, Any]:
    """When FRED's 3-month bill series is unavailable: the 3-month Treasury bill priced from TreasuryDirect's
    end-of-day prices (the YAS / BRV source), as a bond-equivalent yield — a few bp above FRED's discount-basis rate."""
    from api.marketdata.fixed_income import treasuries
    bills = [s for s in treasuries()["securities"] if s["type"] == "Bill" and s.get("ytm") is not None]
    if not bills:
        raise Upstream("No US 3-month bill rate: FRED and TreasuryDirect are both unavailable.")
    b = min(bills, key=lambda s: abs(s["years"] - 0.25))
    return {"rate": b["ytm"], "date": treasuries()["price_date"], "fallback": True,
            "series": f"3-month T-bill {b['maturity']} (TreasuryDirect FedInvest, bond-equivalent; FRED DTB3 unavailable)"}


def fx_forwards(base: str, quote: str) -> Dict[str, Any]:
    """Theoretical outright forwards F = S × (1 + r_quote·t) / (1 + r_base·t) (money-market
    convention, act/360). Real forwards differ by the cross-currency basis (a few bp to tens
    of bp a year)."""
    b, q = base.strip().upper(), quote.strip().upper()
    if b == q:
        raise NotFound("Pick two different currencies.")

    def fetch():
        from api.marketdata.core import quote as get_quote
        sym = f"{b}{q}=X" if b != "USD" else f"{q}=X"
        spot = get_quote(sym).get("price")
        if not spot:
            raise NotFound(f"No spot rate for {b}/{q}.")
        rb, rq = _short_rate(b), _short_rate(q)
        pip = 0.01 if q == "JPY" or (spot > 20) else 0.0001
        rows = []
        for name, days in TENORS:
            t = days / 360
            fwd = spot * (1 + rq["rate"] * t) / (1 + rb["rate"] * t)
            rows.append({"tenor": name, "days": days, "forward": fwd, "points": (fwd - spot) / pip,
                         "annualised_premium": (fwd / spot - 1) * 360 / days})
        from datetime import date
        stale = [c for c, r in ((b, rb), (q, rq)) if (date.today() - date.fromisoformat(r["date"])).days > 90]
        return {"pair": f"{b}/{q}", "spot": spot, "rates": {b: rb, q: rq}, "pip": pip, "tenors": rows,
                "stale_rates": stale,
                "method": "Covered interest parity with short-term rates — USD 3-month T-bill, EUR 3-month (ECB curve), GBP SONIA, JPY TONA, "
                          "BRL Selic, INR call money; OECD 3-month interbank rates elsewhere — act/360. "
                          "Theoretical: traded forwards also price the cross-currency basis.",
                "source": "Yahoo Finance (spot), FRED / OECD (rates)"}
    return _cached(f"frd:{b}{q}", 600, fetch)
