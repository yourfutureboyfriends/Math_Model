"""
Single-security functions for the Markets mode (Bloomberg mnemonics in brackets):

  earnings(s)    [ERN/EE]  reported vs estimated EPS history, upcoming date, consensus
                           EPS/revenue by period, estimate revisions and trend
  analysts(s)    [ANR]     rating distribution over time, price targets, rating changes
  holders(s)     [HDS]     ownership split, top institutions and funds, insider trades
  dividends(s)   [DVD]     payments, annual totals, growth, yield, payout, splits
  options(s, e)  [OMON]    chain with Black–Scholes Greeks, IV smile, term structure,
                           put/call ratios, max pain
  comps(s)       [RV]      same-industry peers across the main markets, multiples in USD
  history(s)     [HP]      OHLCV table
  compare(ss)    [COMP]    total-return comparison, stats and correlations
  beta(s, b)     [BETA]    regression beta / alpha / R², rolling beta, scatter
  (DCF lives in api/marketdata/dcf.py)

Sources: Yahoo Finance (prices, estimates, holders, options); SEC EDGAR for US free cash
flow when available. Missing data stays missing.
"""
from __future__ import annotations

import concurrent.futures as cf
import logging
import math
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from api.marketdata.core import (MAIN_EXCHANGES, NotFound, Upstream, _cached, _f, _info, _norm, _yscreen, div_yield, to_usd, usd_to_local, MINOR_UNITS)

logger = logging.getLogger(__name__)


def _expire_soon(key: str) -> None:
    """An empty answer is often a transient Yahoo hiccup: don't keep it — the next request asks again."""
    from api.marketdata.core import _cache, _lock
    with _lock:
        _cache.pop(key, None)


class _GuardedTicker:
    """yf.Ticker that notices Yahoo throttling. The screens read many Ticker attributes, each in its own
    try/except so one missing table doesn't sink the page — but that also swallowed 429s, and the empty
    result was cached for hours. Now a 429 trips the shared cool-down and `check()` raises, so nothing
    empty is cached and the last good data is served instead."""

    def __init__(self, symbol: str):
        import yfinance as yf
        from api.marketdata.core import _yahoo_cooling
        msg = _yahoo_cooling()
        if msg:
            raise Upstream(msg)
        self._t = yf.Ticker(symbol)
        self.throttled = False

    def __getattr__(self, name):
        from api.marketdata.core import _rate_limited, _yahoo_tripped
        try:
            v = getattr(self._t, name)
        except Exception as e:
            if _rate_limited(e):
                if not self.throttled:
                    _yahoo_tripped()
                self.throttled = True
            raise
        if callable(v):
            def call(*a, **k):
                try:
                    return v(*a, **k)
                except Exception as e:
                    if _rate_limited(e):
                        if not self.throttled:
                            _yahoo_tripped()
                        self.throttled = True
                    raise
            return call
        return v

    def check(self) -> None:
        """Raise Upstream when Yahoo is rate-limiting."""
        if self.throttled:
            raise Upstream("Yahoo is rate-limiting this server — try again in a minute.")


def _tk(symbol: str) -> _GuardedTicker:
    return _GuardedTicker(symbol.strip().upper())


def _df_records(df: Optional[pd.DataFrame], index_name: str = "index", limit: Optional[int] = None) -> List[Dict[str, Any]]:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return []
    d = df.copy()
    if limit:
        d = d.head(limit)
    out = []
    for idx, row in d.iterrows():
        rec = {index_name: idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)}
        for k, v in row.items():
            if isinstance(v, (pd.Timestamp, datetime, date)):
                rec[str(k)] = v.strftime("%Y-%m-%d")
            elif isinstance(v, (int, float, np.floating, np.integer)):
                rec[str(k)] = _f(v)
            else:
                rec[str(k)] = None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
        out.append(rec)
    return out


# ── ERN / EE ─────────────────────────────────────────────────────────────────
def earnings(symbol: str) -> Dict[str, Any]:
    """A company's earnings history and estimates."""
    s = symbol.strip().upper()

    def fetch():
        t = _tk(s)
        try:
            dates = t.earnings_dates
        except Exception:
            dates = None
        hist = []
        upcoming = []
        today = pd.Timestamp.today().strftime("%Y-%m-%d")
        if dates is not None and not dates.empty:
            for idx, r in dates.iterrows():
                rec = {"date": idx.strftime("%Y-%m-%d"), "eps_estimate": _f(r.get("EPS Estimate")),
                       "eps_reported": _f(r.get("Reported EPS")), "surprise_pct": _f(r.get("Surprise(%)"))}
                if rec["eps_reported"] is not None:
                    hist.append(rec)
                elif rec["date"] >= today:            # a past date with no reported EPS isn't "upcoming"
                    upcoming.append(rec)
        note = None
        if hist and hist[0]["date"] < (pd.Timestamp.today() - pd.Timedelta(days=550)).strftime("%Y-%m-%d"):
            note = f"Yahoo's reported-EPS history for {s} stops in {hist[0]['date'][:4]}; older quarters are hidden as out of date."
            hist = []
        est = {}
        for key, attr in (("eps", "earnings_estimate"), ("revenue", "revenue_estimate"), ("eps_trend", "eps_trend"),
                          ("eps_revisions", "eps_revisions"), ("growth", "growth_estimates")):
            try:
                est[key] = _df_records(getattr(t, attr), "period")
            except Exception:
                est[key] = []
        hist = sorted(hist, key=lambda h: h["date"], reverse=True)[:16]
        beats = [h for h in hist if h["surprise_pct"] is not None]
        t.check()
        return {"symbol": s, "history": hist, "upcoming": sorted(upcoming, key=lambda x: x["date"])[:2],
                "estimates": est, "beat_rate": round(sum(1 for h in beats if h["surprise_pct"] > 0) / len(beats), 3) if beats else None,
                "avg_surprise_pct": round(float(np.mean([h["surprise_pct"] for h in beats])), 2) if beats else None,
                "surprise_sample": len(beats), "retrieved_at": pd.Timestamp.now(tz="UTC").isoformat(),
                "coverage_note": "Provider consensus snapshots; not a point-in-time historical estimate archive.",
                "currency": _info(s).get("financialCurrency") or _info(s).get("currency"), "note": note,
                "source": "Yahoo Finance (analyst consensus)"}
    out = _cached(f"ern:{s}", 3600, fetch)
    if not out["history"] and not out["estimates"].get("eps"):
        _expire_soon(f"ern:{s}")
        raise NotFound(f"No earnings data for {s} (not a covered company).")
    return out


# ── ANR ──────────────────────────────────────────────────────────────────────
def analysts(symbol: str) -> Dict[str, Any]:
    """Analyst ratings and price targets."""
    s = symbol.strip().upper()

    def fetch():
        t = _tk(s)
        try:
            summ = _df_records(t.recommendations_summary, "row")
        except Exception:
            summ = []
        try:
            targets = {k: _f(v) for k, v in (t.analyst_price_targets or {}).items()}
        except Exception:
            targets = {}
        try:
            ud = t.upgrades_downgrades
            changes = _df_records(ud.sort_index(ascending=False), "date", limit=40) if ud is not None else []
        except Exception:
            changes = []
        t.check()
        return {"symbol": s, "summary": summ, "targets": targets, "changes": changes,
                "recommendation": _info(s).get("recommendationKey"), "analysts": _info(s).get("numberOfAnalystOpinions"),
                # Yahoo's consensus mean on a 1 (strong buy) … 5 (strong sell) scale — a fallback when
                # the rating breakdown endpoint fails (it intermittently returns 401).
                "recommendation_mean": _f(_info(s).get("recommendationMean")),
                "currency": _info(s).get("currency"), "source": "Yahoo Finance"}
    out = _cached(f"anr:{s}", 3600, fetch)
    if not out["summary"] and not out["changes"]:            # partial failure: retry soon, don't keep it for an hour
        from api.marketdata.core import _cache, _lock
        with _lock:
            ts, val = _cache.get(f"anr:{s}", (0, None))
            _cache[f"anr:{s}"] = (ts - 3600 + 120, val)
    if not out["summary"] and not out["targets"] and not out["changes"]:
        raise NotFound(f"No analyst coverage data for {s}.")
    return out


# ── HDS ──────────────────────────────────────────────────────────────────────
def holders(symbol: str) -> Dict[str, Any]:
    """Major institutional and fund holders."""
    s = symbol.strip().upper()

    def fetch():
        t = _tk(s)
        major = {}
        try:
            mh = t.major_holders
            if mh is not None and not mh.empty:
                major = {str(k): _f(v) for k, v in mh["Value"].items()}
        except Exception:
            pass

        def holders_table(attr):
            try:
                return _df_records(getattr(t, attr), "row")
            except Exception:
                return []
        try:
            ins = t.insider_transactions
            insiders = _df_records(ins.head(30), "row") if ins is not None else []
        except Exception:
            insiders = []
        inst, funds = holders_table("institutional_holders"), holders_table("mutualfund_holders")
        t.check()
        info = _info(s)
        ccy = info.get("currency") or ""
        major_ccy = MINOR_UNITS.get(ccy, ccy)
        k = 100.0 if ccy in MINOR_UNITS else 1.0
        for rows in (inst, funds):                      # values in the major unit (pounds, not pence), largest first
            for r in rows:
                if isinstance(r.get("Value"), (int, float)):
                    r["Value"] = r["Value"] / k
            rows.sort(key=lambda r: -(r.get("Value") or 0))
        us_listed = (info.get("country") or "") == "United States" or "." not in s
        note = None if us_listed else (
            "Yahoo's holder lists come from US 13F filings: for a company listed outside the US they show US funds only — "
            "often holding the ADR, whose share count differs from the local line — not the company's share register.")
        return {"symbol": s, "breakdown": major, "institutions": inst, "value_currency": major_ccy,
                "funds": funds, "insiders": insiders, "note": note, "source": "Yahoo Finance (13F / Form 4)"}
    out = _cached(f"hds:{s}", 6 * 3600, fetch)
    if not out["breakdown"] and not out["institutions"]:
        _expire_soon(f"hds:{s}")
        raise NotFound(f"No ownership data for {s}.")
    return out


# ── DVD ──────────────────────────────────────────────────────────────────────
def dividends(symbol: str) -> Dict[str, Any]:
    """Dividend history and yield."""
    s = symbol.strip().upper()

    def fetch():
        t = _tk(s)
        try:
            dv = t.dividends
        except Exception as e:
            raise Upstream(f"Dividend data unavailable: {e}")
        try:
            sp = t.splits
        except Exception:
            sp = pd.Series(dtype=float)
        i = _info(s)
        pays = [{"date": d.strftime("%Y-%m-%d"), "amount": _f(v)} for d, v in dv.items()][::-1] if dv is not None else []
        annual = {}
        if dv is not None and len(dv):
            yearly = dv.groupby(dv.index.year).sum()
            this_year = datetime.now().year
            annual = {int(y): round(float(v), 6) for y, v in yearly.items() if y < this_year}
        ys = sorted(annual)
        growth = {}
        for n in (1, 3, 5, 10):
            if len(ys) > n and annual[ys[-1 - n]] > 0:
                growth[f"{n}y"] = round((annual[ys[-1]] / annual[ys[-1 - n]]) ** (1 / n) - 1, 4)
        # Consecutive increases judged on each year's MEDIAN payment: robust to payment timing
        # (an extra or missing payment) and to one bad or special payment in the record.
        streak = 0
        if dv is not None and len(dv):
            peak = dv.groupby(dv.index.year).median()
            py = [y for y in sorted(peak.index) if y < datetime.now().year]
            for a, b in zip(py[::-1][1:], py[::-1][:-1]):
                if peak[b] > peak[a] * 1.0001:
                    streak += 1
                else:
                    break
        dy = div_yield(i)
        t.check()
        # Trailing 12 months from the payment record, in the same units as the price (pence for London lines, cents
        # for Johannesburg): Yahoo's dividendRate is in the major unit (or the declaring currency) for those lines,
        # so it is only kept when it agrees with the record after unit normalisation.
        px = _f(i.get("regularMarketPrice")) or _f(i.get("currentPrice"))
        cutoff = pd.Timestamp.now(tz=dv.index.tz if dv is not None and len(dv) else None) - pd.Timedelta(days=365)
        ttm = float(dv[dv.index > cutoff].sum()) if dv is not None and len(dv) else 0.0
        fwd = _f(i.get("dividendRate"))
        if fwd and (i.get("currency") or "") in MINOR_UNITS:
            fwd *= 100
        if fwd and ttm and not 0.5 <= fwd / ttm <= 2.0:
            fwd = None                                      # different currency or basis from the payments: not shown
        ttm_yield = ttm / px if ttm and px else None
        return {"symbol": s, "payments": pays[:40], "annual": [{"year": y, "total": annual[y]} for y in ys[-20:]],
                "growth": growth, "consecutive_increases": streak, "currency": i.get("currency"),
                "dividend_yield": ttm_yield if ttm_yield is not None else dy, "ttm_dividends": round(ttm, 6) if ttm else None,
                "yield_basis": "trailing 12 months of payments ÷ price" if ttm_yield is not None else "Yahoo indicated yield",
                "payout_ratio": _f(i.get("payoutRatio")), "ex_dividend_date": i.get("exDividendDate"),
                "forward_rate": fwd,
                "splits": [{"date": d.strftime("%Y-%m-%d"), "ratio": _f(v)} for d, v in sp.items()][::-1] if sp is not None else [],
                "source": "Yahoo Finance"}
    return _cached(f"dvd:{s}", 6 * 3600, fetch)


# ── OMON ─────────────────────────────────────────────────────────────────────
def _norm_cdf(x):
    return 0.5 * (1 + np.vectorize(math.erf)(x / math.sqrt(2)))


TRADING_DAYS = 252


def time_to_expiry(info: Dict[str, Any], expiry: str) -> Dict[str, Any]:
    """Time to expiry in trading sessions, measured from the quote's own timestamp.

    Option prices carry almost no variance over weekends and holidays, so calendar time badly
    overstates the time left for short-dated options (a Friday-close quote on a Monday expiry
    has one session left, not three days) and drags implied vol down. Standard practice for
    short-dated vol is trading time: sessions remaining ÷ 252, plus the unexpired part of
    today's session when the market is open (US hours, 09:30–16:00 exchange time)."""
    tz = info.get("exchangeTimezoneName") or "America/New_York"
    ts = info.get("regularMarketTime")
    now = pd.Timestamp.now(tz=tz)
    qt = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(tz) if isinstance(ts, (int, float)) else now
    exp = pd.Timestamp(expiry).date()
    qd = qt.date()
    # whole sessions after the quote's day, up to and including expiry day
    sessions = float(np.busday_count(np.datetime64(qd) + np.timedelta64(1, "D"), np.datetime64(exp) + np.timedelta64(1, "D")))
    open_, close = qt.normalize() + pd.Timedelta(hours=9.5), qt.normalize() + pd.Timedelta(hours=16)
    if np.is_busday(np.datetime64(qd)) and qd <= exp and qt < close:
        sessions += min(1.0, (close - max(qt, open_)).total_seconds() / (6.5 * 3600))
    sessions = max(sessions, 0.05)                      # expiry-day floor: ~20 minutes of trading
    return {"T": sessions / TRADING_DAYS, "sessions": sessions, "calendar_days": (pd.Timestamp(exp) - pd.Timestamp(qd)).days,
            "days_left": max(0, (pd.Timestamp(exp) - pd.Timestamp(now.date())).days),       # from today, as displayed
            "quote_time": qt.strftime("%Y-%m-%d %H:%M %Z")}


def bs_greeks(S: float, K: np.ndarray, T: float, r: float, q: float, iv: np.ndarray, call: bool,
              days_per_year: float = 365) -> Dict[str, np.ndarray]:
    """Black–Scholes–Merton Greeks with continuous dividend yield q. Theta per day (calendar day,
    or trading day when T is in trading time: days_per_year=252), vega per 1 vol point, rho per 1%."""
    K = np.asarray(K, float)
    iv = np.asarray(iv, float)
    T = max(T, 0.05 / TRADING_DAYS)
    with np.errstate(all="ignore"):
        d1 = (np.log(S / K) + (r - q + 0.5 * iv ** 2) * T) / (iv * math.sqrt(T))
        d2 = d1 - iv * math.sqrt(T)
        pdf = np.exp(-0.5 * d1 ** 2) / math.sqrt(2 * math.pi)
        Nd1, Nd2 = _norm_cdf(d1), _norm_cdf(d2)
        if call:
            delta = math.exp(-q * T) * Nd1
            theta = (-S * math.exp(-q * T) * pdf * iv / (2 * math.sqrt(T)) - r * K * math.exp(-r * T) * Nd2
                     + q * S * math.exp(-q * T) * Nd1) / days_per_year
            rho = K * T * math.exp(-r * T) * Nd2 / 100
        else:
            delta = -math.exp(-q * T) * _norm_cdf(-d1)
            theta = (-S * math.exp(-q * T) * pdf * iv / (2 * math.sqrt(T)) + r * K * math.exp(-r * T) * _norm_cdf(-d2)
                     - q * S * math.exp(-q * T) * _norm_cdf(-d1)) / days_per_year
            rho = -K * T * math.exp(-r * T) * _norm_cdf(-d2) / 100
        gamma = math.exp(-q * T) * pdf / (S * iv * math.sqrt(T))
        vega = S * math.exp(-q * T) * pdf * math.sqrt(T) / 100
    clean = lambda a: np.where(np.isfinite(a) & (iv > 0), a, np.nan)
    return {"delta": clean(delta), "gamma": clean(gamma), "theta": clean(theta), "vega": clean(vega), "rho": clean(rho)}


def bs_price(S, K, T, r, q, iv, call):
    """Black–Scholes price and Greeks of a European option."""
    K = np.asarray(K, float)
    iv = np.asarray(iv, float)
    with np.errstate(all="ignore"):
        d1 = (np.log(S / K) + (r - q + 0.5 * iv ** 2) * T) / (iv * math.sqrt(T))
        d2 = d1 - iv * math.sqrt(T)
        if call:
            return S * math.exp(-q * T) * _norm_cdf(d1) - K * math.exp(-r * T) * _norm_cdf(d2)
        return K * math.exp(-r * T) * _norm_cdf(-d2) - S * math.exp(-q * T) * _norm_cdf(-d1)


def implied_vol(price: np.ndarray, S: float, K: np.ndarray, T: float, r: float, q: float, call: bool) -> np.ndarray:
    """Vectorised bisection on Black–Scholes–Merton (60 steps, 0.1%–500% vol). NaN where the
    price is below intrinsic value or missing."""
    price, K = np.asarray(price, float), np.asarray(K, float)
    lo, hi = np.full(K.shape, 0.001), np.full(K.shape, 5.0)
    intrinsic = np.maximum(0, (S * math.exp(-q * T) - K * math.exp(-r * T)) if call else (K * math.exp(-r * T) - S * math.exp(-q * T)))
    ok = np.isfinite(price) & (price > intrinsic + 1e-6) & (price < (S if call else K))
    for _ in range(60):
        mid = (lo + hi) / 2
        p = bs_price(S, K, T, r, q, mid, call)
        hi = np.where(p > price, mid, hi)
        lo = np.where(p > price, lo, mid)
    iv = (lo + hi) / 2
    return np.where(ok & (iv < 4.99), iv, np.nan)        # pinned at the 500% cap = no solution (stale deep-ITM/OTM print)


def _risk_free() -> float:
    try:
        from api.marketdata.core import quote
        y = quote("^IRX")["price"]
        return y / 100 if y else 0.04
    except Exception:
        return 0.04


# Index options trade under the option root, not the index's quote symbol
OPTION_ROOT = {"^GSPC": "^SPX", "^NDX": "^NDX", "^RUT": "^RUT", "^DJI": "^DJX", "^VIX": "^VIX", "^IXIC": "^NDX"}


def options(symbol: str, expiry: Optional[str] = None) -> Dict[str, Any]:
    """An option chain for one expiry."""
    s = OPTION_ROOT.get(symbol.strip().upper(), symbol.strip().upper())
    t = _tk(s)
    try:
        exps = list(t.options or [])
    except Exception as e:
        raise Upstream(f"Options unavailable: {e}")
    if not exps:
        raise NotFound(f"No listed options for {s} on Yahoo (options are mainly US-listed).")
    if expiry in exps:
        exp = expiry
    else:                       # default to the first expiry at least 5 days out (0-DTE IVs are unusable)
        today = pd.Timestamp.now().normalize()
        exp = next((e for e in exps if (pd.Timestamp(e) - today).days >= 5), exps[-1])

    def fetch():
        i = _info(s)
        from api.marketdata.core import _finnhub_quote
        fh = _finnhub_quote(s) if (i.get("currency") or "USD") == "USD" else None
        # the same underlying price the quote header shows (Finnhub real-time for US names)
        S = (fh or {}).get("c") or _f(i.get("regularMarketPrice")) or _f(i.get("previousClose"))
        if S is None:
            raise NotFound(f"No underlying price for {s}.")
        q = div_yield(i) or 0.0                 # continuous dividend yield for Black-Scholes-Merton
        r = _risk_free()
        try:
            ch = t.option_chain(exp)
        except Exception as e:
            raise Upstream(f"Option chain unavailable: {e}")
        tte = time_to_expiry(i, exp)
        T = tte["T"]
        sides = {}
        for name, df, call in (("calls", ch.calls, True), ("puts", ch.puts, False)):
            if df is None or df.empty:
                sides[name] = []
                continue
            # Our own IV from the bid/ask mid (last trade if no two-sided quote): Yahoo's IV field is
            # stale or a ~1e-5 placeholder outside US hours.
            bid, ask, last = (df[c].astype(float).to_numpy() for c in ("bid", "ask", "lastPrice"))
            mid = np.where((bid > 0) & (ask > 0) & (ask >= bid), (bid + ask) / 2, last)
            ivs = implied_vol(mid, S, df["strike"].to_numpy(), T, r, q, call)
            g = bs_greeks(S, df["strike"].to_numpy(), T, r, q, np.nan_to_num(ivs), call, days_per_year=TRADING_DAYS)
            rows = []
            for j, (_, x) in enumerate(df.iterrows()):
                trade_time = x.get("lastTradeDate")
                rows.append({"contract": x.get("contractSymbol"),
                             "last_trade_time": pd.Timestamp(trade_time).isoformat() if pd.notna(trade_time) else None, "strike": _f(x.get("strike")), "last": _f(x.get("lastPrice")),
                             "bid": _f(x.get("bid")), "ask": _f(x.get("ask")), "change_pct": _f(x.get("percentChange")),
                             "volume": _f(x.get("volume")), "open_interest": _f(x.get("openInterest")),
                             "iv": _f(ivs[j]), "itm": bool(x.get("inTheMoney")),
                             **{k: _f(v[j]) for k, v in g.items()}})
            sides[name] = rows
        all_rows = sides["calls"] + sides["puts"]
        two_sided = sum(1 for r in all_rows if (r["bid"] or 0) > 0 and (r["ask"] or 0) > 0)
        stale = bool(all_rows) and two_sided < 0.3 * len(all_rows)
        oi_c = sum(r["open_interest"] or 0 for r in sides["calls"])
        oi_p = sum(r["open_interest"] or 0 for r in sides["puts"])
        vol_c = sum(r["volume"] or 0 for r in sides["calls"])
        vol_p = sum(r["volume"] or 0 for r in sides["puts"])
        strikes = sorted({r["strike"] for r in sides["calls"] + sides["puts"] if r["strike"] is not None})
        pain = None
        if strikes:
            def payout(k):
                return (sum(max(0.0, k - c["strike"]) * (c["open_interest"] or 0) for c in sides["calls"])
                        + sum(max(0.0, p["strike"] - k) * (p["open_interest"] or 0) for p in sides["puts"]))
            pain = min(strikes, key=payout)
        # IV smile (OTM side at each strike) and ATM IV
        smile = []
        for k in strikes:
            side = "puts" if k < S else "calls"
            row = next((x for x in sides[side] if x["strike"] == k), None)
            if row and row["iv"] and 0.01 < row["iv"] < 5:
                smile.append({"strike": k, "iv": row["iv"], "moneyness": round(k / S, 4)})
        atm = min(smile, key=lambda x: abs(x["strike"] - S)) if smile else None
        return {"symbol": s, "underlying": S, "currency": i.get("currency"), "expiry": exp, "expirations": exps,
                "days": tte["days_left"], "sessions": round(tte["sessions"], 2), "quote_time": tte["quote_time"],
                "time_basis": "trading time: sessions to expiry ÷ 252 (theta per trading day)", "rate": r, "dividend_yield": q, "calls": sides["calls"], "puts": sides["puts"],
                "put_call_oi": round(oi_p / oi_c, 3) if oi_c else None, "put_call_volume": round(vol_p / vol_c, 3) if vol_c else None,
                "max_pain": pain, "atm_iv": atm["iv"] if atm else None, "smile": smile,
                "quotes_stale": stale,
                "warning": ("No live two-sided quotes (US options market closed): implied vols and Greeks use the last "
                            "trades, which may be out of line with the current underlying price.") if stale else None,
                "expected_move": round(S * atm["iv"] * math.sqrt(T), 4) if atm else None,
                "source": "Yahoo Finance options (15-min delayed). IV solved from the bid/ask mid and Greeks via "
                          "Black–Scholes–Merton (European approximation for US-style options)."}
    return _cached(f"opt:{s}:{exp}", 300, fetch)


def iv_term_structure(symbol: str, n: int = 8) -> List[Dict[str, Any]]:
    """At-the-money implied volatility by expiry."""
    s = OPTION_ROOT.get(symbol.strip().upper(), symbol.strip().upper())

    def fetch():
        exps = list(_tk(s).options or [])[:n]

        def one(e):
            try:
                o = options(s, e)
                return {"expiry": e, "days": o["days"], "sessions": o.get("sessions"), "atm_iv": o["atm_iv"]} if o["atm_iv"] else None
            except Exception:
                return None
        with cf.ThreadPoolExecutor(4) as ex:                 # chains fetched in parallel (was one by one)
            return [x for x in ex.map(one, exps) if x]
    return _cached(f"ivts:{s}", 900, fetch)


# ── RV (comps) ───────────────────────────────────────────────────────────────
HOME_REGIONS = {"CN": ["cn", "hk"], "HK": ["hk"], "GB": ["gb"], "US": ["us"], "NL": ["nl", "fr", "it"], "IE": ["us", "gb"]}


def _screen_industry(name: Optional[str]) -> Optional[str]:
    """Company-profile industry → the screener's label ('Software - Application' →
    'Software—Application'); fuzzy match as a fallback."""
    if not name:
        return None
    import difflib
    from yfinance.const import EQUITY_SCREENER_EQ_MAP
    valid = set()
    for v in EQUITY_SCREENER_EQ_MAP["industry"].values():
        valid |= set(v) if isinstance(v, (set, list, tuple)) else {v}
    key = lambda x: x.lower().replace(" - ", "—").replace("-", "—").replace(" ", "")
    by_key = {key(v): v for v in valid}
    if key(name) in by_key:
        return by_key[key(name)]
    m = difflib.get_close_matches(key(name), list(by_key), n=1, cutoff=0.8)
    return by_key[m[0]] if m else None


def _foreign_line(symbol: str) -> bool:
    """Exchange lines that list foreign shares: Borsa Italiana's '1xxx.MI', London's '0xxx.L'."""
    base, _, suf = symbol.partition(".")
    return (suf == "MI" and base[:1] == "1" and not base.isdigit()) or (suf == "L" and len(base) == 4 and base[0] == "0")


def _home_countries() -> Dict[str, str]:
    """Normalised company name → headquarters country, from the global universe."""
    def build():
        try:
            from api import global_universe as gu
            u = gu.load(rebuild_if_stale=False)
            items = u if isinstance(u, list) else (u.get("stocks") or [])
            return {_norm(x.get("name")): str(x.get("country")) for x in items if x.get("name") and x.get("country")}
        except Exception:
            return {}
    return _cached("home_countries", 86400, build)


PEER_AREA = {"us": "Americas", "ca": "Americas", "gb": "Europe", "de": "Europe", "fr": "Europe", "nl": "Europe", "ch": "Europe",
             "se": "Europe", "it": "Europe", "es": "Europe", "jp": "Asia-Pacific", "kr": "Asia-Pacific", "tw": "Asia-Pacific",
             "cn": "Asia-Pacific", "hk": "Asia-Pacific", "in": "Asia-Pacific", "au": "Asia-Pacific"}
AREA_ORDER = ["Americas", "Europe", "Asia-Pacific", "Middle East & Africa", "Other"]
_AMERICAS = {"united states", "canada", "mexico", "brazil", "argentina", "chile", "colombia", "peru", "uruguay", "panama", "bermuda", "cayman islands", "puerto rico"}
_EUROPE = {"united kingdom", "germany", "france", "netherlands", "switzerland", "sweden", "italy", "spain", "ireland", "belgium", "denmark",
           "norway", "finland", "austria", "portugal", "luxembourg", "poland", "greece", "czech republic", "hungary", "jersey", "guernsey",
           "isle of man", "russia", "turkey", "monaco", "iceland"}
_APAC = {"japan", "south korea", "korea", "taiwan", "china", "hong kong", "india", "australia", "singapore", "new zealand", "indonesia",
         "malaysia", "thailand", "philippines", "vietnam", "macau", "pakistan"}
_MEA = {"israel", "south africa", "saudi arabia", "united arab emirates", "qatar", "kuwait", "egypt", "nigeria", "morocco", "kenya"}


def area_of_country(c: Optional[str]) -> Optional[str]:
    """The world area (Americas, Europe, Asia-Pacific, Middle East & Africa) of a country."""
    c = (c or "").lower()
    return ("Americas" if c in _AMERICAS else "Europe" if c in _EUROPE else "Asia-Pacific" if c in _APAC
            else "Middle East & Africa" if c in _MEA else None)


def area_of_symbol(sym: str) -> str:
    """The world area of a ticker's listing."""
    suf = sym.rpartition(".")[2] if "." in sym else ""
    return {"": "Americas", "TO": "Americas", "SA": "Americas", "MX": "Americas", "L": "Europe", "DE": "Europe", "PA": "Europe",
            "AS": "Europe", "SW": "Europe", "ST": "Europe", "MI": "Europe", "MC": "Europe", "T": "Asia-Pacific", "KS": "Asia-Pacific",
            "TW": "Asia-Pacific", "SS": "Asia-Pacific", "SZ": "Asia-Pacific", "HK": "Asia-Pacific", "NS": "Asia-Pacific", "BO": "Asia-Pacific",
            "AX": "Asia-Pacific"}.get(suf, "Other")


# Industries where manufacturers run captive finance arms; above this debt / EBITDA the arm dominates the debt.
CAPTIVE_FINANCE_INDUSTRIES = {"Auto Manufacturers", "Farm & Heavy Construction Machinery", "Recreational Vehicles",
                              "Auto & Truck Dealerships", "Specialty Industrial Machinery"}
CAPTIVE_DEBT_EBITDA = 3.0


def peer_multiples(ii: Dict[str, Any]) -> Dict[str, Any]:
    """Valuation multiples rebuilt from company totals in one currency. Yahoo's ready-made ratios mix
    units when a stock trades in one currency and reports in another (TSMC's ADR P/B of 93, pence vs
    pounds on London lines), so: market cap → the reporting currency, then divide by reported totals.
    Negative or absurd results are 'not meaningful' (None) rather than numbers that wreck a median."""
    ccy, fin = ii.get("currency"), ii.get("financialCurrency") or ii.get("currency")
    mcap = _f(ii.get("marketCap"))
    same = (MINOR_UNITS.get(ccy, ccy) if ccy else None) == fin
    if mcap and not same:
        usd, per = to_usd(mcap, ccy), to_usd(1.0, fin)
        mcap = usd / per if usd and per else None
    ni, rev, ebitda = _f(ii.get("netIncomeToCommon")), _f(ii.get("totalRevenue")), _f(ii.get("ebitda"))
    debt, cash = _f(ii.get("totalDebt")) or 0.0, _f(ii.get("totalCash")) or 0.0
    sh, bvps = _f(ii.get("impliedSharesOutstanding")) or _f(ii.get("sharesOutstanding")), _f(ii.get("bookValue"))

    def ok(v, lo, hi):
        return v if v is not None and lo < v < hi else None
    pe = ok(mcap / ni, 0, 300) if mcap and ni and ni > 0 else None
    ps = ok(mcap / rev, 0, 100) if mcap and rev and rev > 0 else None
    ev = mcap + debt - cash if mcap else None
    ev_ebitda = ok(ev / ebitda, 0, 100) if ev and ebitda and ebitda > 0 else None
    pb = ok(mcap / (bvps * sh), 0.05, 60) if mcap and bvps and sh and bvps > 0 else None
    if same and pb is None:
        pb = ok(_f(ii.get("priceToBook")), 0.05, 60)
    te, fe = _f(ii.get("trailingEps")), _f(ii.get("forwardEps"))
    fpe = ok(pe * te / fe, 0, 300) if pe and te and fe and te > 0 and fe > 0 else (ok(_f(ii.get("forwardPE")), 0, 300) if same else None)
    # A captive finance arm (Toyota Financial Services, Ford Credit, John Deere Financial) puts its loan book's debt into
    # EV but its earnings mostly below EBITDA, so EV/EBITDA overstates the multiple (Toyota: ¥594 a share "implied"
    # against ¥3,102). Without the industrial-only split the multiple is not meaningful.
    captive = ((ii.get("industry") or "") in CAPTIVE_FINANCE_INDUSTRIES and ebitda and ebitda > 0
               and debt / ebitda > CAPTIVE_DEBT_EBITDA)
    if captive:
        ev_ebitda = None
    return {"pe": pe, "forward_pe": fpe, "ev_ebitda": ev_ebitda, "price_to_book": pb, "price_to_sales": ps,
            "multiples_currency": fin, "ev": ev, "mcap_fin": mcap, "captive_finance": bool(captive)}


PEER_REGIONS = ["us", "jp", "gb", "de", "fr", "nl", "ch", "kr", "tw", "cn", "hk", "in", "ca", "au", "se", "it", "es"]


# Peer multiples used to value the subject: outside these ranges a multiple is "not meaningful" (NM) — loss-makers on
# depressed earnings, hyper-growth names — as in banks' comps tables. Within them, the harmonic mean is the estimator
# (Baker & Ruback 1999; Liu, Nissim & Thomas 2002: less biased than the mean or median, it averages the yields, so a
# 150× outlier cannot drag the value up). At least VALUATION_MIN_PEERS peers per scope.
VALUATION_BOUNDS = {"pe": (0, 60), "forward_pe": (0, 60), "ev_ebitda": (0, 40), "price_to_book": (0.1, 20), "price_to_sales": (0, 20)}
VALUATION_MIN_PEERS = 3
PEER_SIZE_BAND = 10.0          # within 10× either way of the subject's market cap
PEER_NEAREST = 6


def comps(symbol: str, max_peers: int = 8) -> Dict[str, Any]:
    """Comparable companies from the same industry with valuation multiples.

    Raises:
        NotFound: no industry classification.
    """
    s = symbol.strip().upper()
    i = _info(s)
    industry = _screen_industry(i.get("industry"))
    if not industry:
        raise NotFound(f"{s} has no industry classification the screener knows — comps need a company.")

    def fetch():
        from yfinance import EquityQuery as Q

        def region(rg):
            fx = usd_to_local(rg)
            # the exchange defines the market (Yahoo's per-stock region tag drops e.g. Allianz from Germany)
            q = Q("and", [Q("is-in", ["exchange", *MAIN_EXCHANGES[rg]]),
                          Q("eq", ["industry", industry]), Q("gt", ["intradaymarketcap", 1e9 * fx])])
            for attempt in range(2):                      # Yahoo rate-limits bursts: retry once
                try:
                    res = _yscreen(q, sortField="intradaymarketcap", sortAsc=False, size=25)
                    return [(rg, x, to_usd(_f(x.get("marketCap")), x.get("currency")) or 0) for x in res.get("quotes") or []
                            if not _foreign_line(x.get("symbol", ""))]
                except Exception:
                    time.sleep(1.0)
            return []
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            found = [r for rows in ex.map(region, PEER_REGIONS) for r in rows]
        home = _home_countries()
        groups: Dict[str, List] = {}
        for rg, x, mcap_usd in found:
            n = _norm(x.get("longName") or x.get("shortName"))
            if n:
                groups.setdefault(n, []).append((rg, x, mcap_usd))
        subject = _norm(i.get("longName") or i.get("shortName"))
        peers = []
        for n, cands in groups.items():
            if n == subject:                                   # the subject's other listings
                continue
            hq = home.get(n)
            pref = [c for c in cands if hq and c[0] in HOME_REGIONS.get(hq, [hq.lower()])]
            rg, x, mcap_usd = max(pref or cands, key=lambda c: c[2])
            peers.append((x["symbol"], max(c[2] for c in cands), PEER_AREA.get(rg, "Other")))
        peers.sort(key=lambda p: -p[1])
        # the largest few in each region, so a US company is compared with US peers as well as global ones
        per_area: Dict[str, int] = {}
        syms = [s]
        for p, _, area in peers:
            if p != s and per_area.get(area, 0) < max_peers:
                per_area[area] = per_area.get(area, 0) + 1
                syms.append(p)

        def row(sym):
            try:
                ii = _info(sym)
            except Exception:
                return None
            ccy = ii.get("currency")
            mcap = _f(ii.get("marketCap"))
            dy = div_yield(ii)
            m = peer_multiples(ii)
            return {"symbol": sym, "name": ii.get("longName") or ii.get("shortName"), "country": ii.get("country"),
                    "region": area_of_country(ii.get("country")) or area_of_symbol(sym),
                    "currency": ccy, "market_cap_usd": to_usd(mcap, ccy), **m,
                    "gross_margin": _f(ii.get("grossMargins")), "operating_margin": _f(ii.get("operatingMargins")),
                    "roe": _f(ii.get("returnOnEquity")), "revenue_growth": _f(ii.get("revenueGrowth")),
                    "dividend_yield": dy, "beta": _f(ii.get("beta")),
                    "subject": sym == s}
        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            rows = [r for r in ex.map(row, syms) if r]
        # Too few same-industry companies of comparable size (Apple has no $1tn+ consumer-electronics peer): add the
        # sector's companies within PEER_SIZE_BAND× the subject's size, as sell-side comps for mega-caps do.
        subj0 = next((r for r in rows if r["subject"]), None)
        s_cap = (subj0 or {}).get("market_cap_usd")
        if s_cap and i.get("sector"):
            near = [r for r in rows if not r["subject"] and r.get("market_cap_usd")
                    and 1 / PEER_SIZE_BAND <= r["market_cap_usd"] / s_cap <= PEER_SIZE_BAND]
            if len(near) < VALUATION_MIN_PEERS:
                try:
                    def sector_region(rg):
                        fx = usd_to_local(rg)                     # the screener filters caps in local currency
                        q = Q("and", [Q("is-in", ["exchange", *MAIN_EXCHANGES[rg]]), Q("eq", ["sector", i["sector"]]),
                                      Q("gt", ["intradaymarketcap", s_cap / PEER_SIZE_BAND * fx])])
                        try:
                            res = _yscreen(q, sortField="intradaymarketcap", sortAsc=False, size=10)
                        except Exception:
                            return []
                        return [x for x in res.get("quotes") or [] if not _foreign_line(x.get("symbol", ""))]
                    with cf.ThreadPoolExecutor(max_workers=4) as ex:
                        by_region = list(ex.map(sector_region, ["us", "jp", "gb", "de", "fr", "nl", "kr", "tw", "hk", "cn"]))
                    # round-robin across regions: the 16 candidates checked below must not all come from the first few
                    found_s = [xs[i] for i in range(max(map(len, by_region), default=0)) for xs in by_region if i < len(xs)]
                    seen = {_norm(r.get("name")) for r in rows} | {subject}
                    extra = []
                    for x in found_s:                              # one line per company (no preferred / second listings)
                        n = _norm(x.get("longName") or x.get("shortName"))
                        if n and n not in seen:
                            seen.add(n)
                            extra.append(x["symbol"])
                    with cf.ThreadPoolExecutor(max_workers=8) as ex:
                        more = [r for r in ex.map(row, extra[:16]) if r and r.get("market_cap_usd")
                                and 1 / PEER_SIZE_BAND <= r["market_cap_usd"] / s_cap <= PEER_SIZE_BAND]
                    more.sort(key=lambda r: abs(np.log(r["market_cap_usd"] / s_cap)))
                    for r in more[:8]:
                        r["peer_basis"] = "same sector, similar size"
                    rows += more[:8]
                except Exception as e:                      # the industry peers still stand
                    logger.warning("[comps] sector size peers for %s: %s", s, e)
        keys = ("pe", "forward_pe", "ev_ebitda", "price_to_book", "price_to_sales", "gross_margin", "operating_margin", "roe",
                "revenue_growth", "dividend_yield")

        def medians(rs):
            out = {}
            for k in keys:
                vals = [r[k] for r in rs if not r["subject"] and r[k] is not None]
                out[k] = float(np.median(vals)) if vals else None
            out["n"] = sum(1 for r in rs if not r["subject"])
            return out

        def harmonic(rs):
            """Harmonic mean of each valuation multiple over the peers inside VALUATION_BOUNDS, with the count used."""
            out = {}
            for k, (lo, hi) in VALUATION_BOUNDS.items():
                vals = [r[k] for r in rs if not r["subject"] and r[k] is not None and lo < r[k] <= hi]
                mixed = any(r.get("peer_basis") for r in rs if not r["subject"])
                # a mixed sector-and-size set (memory makers at a cycle peak next to software) is summarised by the median,
                # which a few very low multiples cannot drag; a homogeneous industry set by the harmonic mean
                out[k] = (None if len(vals) < VALUATION_MIN_PEERS else float(np.median(vals)) if mixed
                          else len(vals) / sum(1 / v for v in vals))
                out[f"{k}_estimator"] = "median" if mixed else "harmonic mean"
                out[f"{k}_n"] = len(vals)
            return out
        med = medians(rows)
        regions = sorted({r["region"] for r in rows}, key=lambda a: AREA_ORDER.index(a) if a in AREA_ORDER else 9)
        region_median = {a: medians([r for r in rows if r["region"] == a]) for a in regions}
        subj = next((r for r in rows if r["subject"]), None)

        def size_matched(rs):
            """Peers of comparable size for valuation: within PEER_SIZE_BAND× the subject's market cap when there are
            enough of them, else the PEER_NEAREST closest in size — a $5tn company is not priced like a $5bn one."""
            peers = [r for r in rs if not r["subject"] and r.get("market_cap_usd")]
            s_cap = (subj or {}).get("market_cap_usd")
            if not s_cap or len(peers) < VALUATION_MIN_PEERS:
                return rs
            band = [r for r in peers if 1 / PEER_SIZE_BAND <= r["market_cap_usd"] / s_cap <= PEER_SIZE_BAND]
            chosen = band if len(band) >= VALUATION_MIN_PEERS else sorted(
                peers, key=lambda r: abs(np.log(r["market_cap_usd"] / s_cap)))[:PEER_NEAREST]
            return [subj] + chosen
        valued = size_matched(rows)
        hm = harmonic(valued)
        region_hm = {a: harmonic([r for r in size_matched([x for x in rows if x["region"] == a or x["subject"]])
                                  if r["region"] == a]) for a in regions}
        # what the subject would be worth at its peers' multiples (price × peer multiple ÷ own multiple)
        implied = {}
        if subj:
            px = _f(i.get("regularMarketPrice")) or _f(i.get("currentPrice"))
            for k in ("pe", "forward_pe", "ev_ebitda", "price_to_book", "price_to_sales"):
                if not px or not subj.get(k):
                    continue
                row = {}
                for scope, mm in [("global", hm), *[(a, region_hm[a]) for a in regions]]:
                    if mm.get(k):
                        if k == "ev_ebitda" and subj.get("ev") and subj["ev"] > 0:
                            # EV multiple: rebuild equity from the implied EV (net debt stays)
                            ev_imp = subj["ev"] * mm[k] / subj[k]
                            nd = subj["ev"] - (subj.get("mcap_fin") or 0)
                            row[scope] = px * (ev_imp - nd) / subj["mcap_fin"] if subj.get("mcap_fin") else None
                        else:
                            row[scope] = px * mm[k] / subj[k]
                implied[k] = row
        return {"symbol": s, "industry": industry, "sector": i.get("sector"), "rows": rows, "peer_median": med,
                "valuation_peers": [r["symbol"] for r in valued if not r["subject"]],
                "peer_harmonic": hm, "region_harmonic": region_hm,
                "regions": regions, "region_median": region_median, "implied_price": implied, "price_currency": i.get("currency"),
                "home_region": subj["region"] if subj else None,
                "multiples_note": "Multiples are rebuilt from reported totals in each company's reporting currency (market cap converted at "
                                  "today's rate); negative or extreme values are shown as n/m and left out of medians. Implied values "
                                  "use the harmonic mean of size-matched peers (within 10× the market cap, else the six nearest in "
                                  "size) with P/E ≤ 60, EV/EBITDA ≤ 40, P/B ≤ 20, P/S ≤ 20 (at least 3). EV/EBITDA is n/m for "
                                  "manufacturers with captive finance arms.",
                "source": "Yahoo Finance — largest same-industry companies on each market's main exchange (≥ $1bn)"}
    return _cached(f"rv2:{s}", 6 * 3600, fetch)


# ── HP / COMP / BETA ─────────────────────────────────────────────────────────
def _closes(symbols: List[str], period: str = "5y", interval: str = "1d") -> pd.DataFrame:
    from api.marketdata.core import yahoo_download
    try:
        df = yahoo_download(symbols, period=period, interval=interval, auto_adjust=True, group_by="ticker", threads=True)
    except Upstream:
        raise
    except Exception as e:
        raise Upstream(f"Price history unavailable: {e}")
    out = {}
    for sym in symbols:
        try:
            c = (df[sym] if isinstance(df.columns, pd.MultiIndex) else df)["Close"].dropna()
            if len(c) > 1:
                out[sym] = c
        except Exception:
            continue
    if not out:
        raise NotFound("No price history for those symbols.")
    return pd.DataFrame(out)


def history(symbol: str, period: str = "1y", interval: str = "1d") -> Dict[str, Any]:
    """Price history of a security."""
    import yfinance as yf
    s = symbol.strip().upper()
    if interval not in ("1d", "1wk", "1mo") or period not in ("1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "max"):
        raise NotFound("period 1mo…max, interval 1d/1wk/1mo")

    def fetch():
        from api.marketdata.core import yahoo_call
        try:
            df = yahoo_call(lambda: yf.Ticker(s).history(period=period, interval=interval, auto_adjust=False))
        except Upstream as e:                         # Yahoo throttled: a backup source's daily bars, labelled
            from api.marketdata import price_fallback
            try:
                fb = price_fallback.history(s, period, str(e))
            except LookupError:
                raise e
            f = fb["frame"]
            if interval != "1d":
                f = f.resample("W-FRI" if interval == "1wk" else "ME").agg({"Open": "first", "High": "max", "Low": "min",
                                                                           "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
            rows = [{"date": d.strftime("%Y-%m-%d"), "open": _f(r["Open"]), "high": _f(r["High"]), "low": _f(r["Low"]),
                     "close": _f(r["Close"]), "volume": _f(r["Volume"])} for d, r in f.iterrows()]
            for k in range(1, len(rows)):
                if rows[k]["close"] and rows[k - 1]["close"]:
                    rows[k]["change_pct"] = rows[k]["close"] / rows[k - 1]["close"] - 1
            return {"symbol": s, "period": period, "interval": interval, "rows": rows[::-1], "currency": "USD",
                    "note": f"Yahoo is unavailable: {fb['label']}." + (" Shorter than the period asked (two years stored)." if fb["short"] else ""),
                    "source": fb["label"], "fallback": {"source": fb["source"], "reason": fb["reason"]}}
        except Exception as e:
            raise Upstream(f"History unavailable: {e}")
        if df is None or df.empty:
            # Yahoo sometimes answers an existing symbol with an empty frame ("possibly delisted") when it is busy:
            # retry once, and if the instrument plainly exists say the provider failed rather than "no history"
            time.sleep(1.5)
            try:
                df = yahoo_call(lambda: yf.Ticker(s).history(period=period, interval=interval, auto_adjust=False))
            except Exception:
                df = None
        if df is None or df.empty:
            try:
                exists = bool(_info(s).get("regularMarketPrice") or _info(s).get("previousClose"))
            except Exception:
                exists = False
            if exists:
                raise Upstream(f"Yahoo returned no price history for {s} just now — it is a live instrument; try again shortly.")
            raise NotFound(f"No price history for {s}.")
        rows = [{"date": d.strftime("%Y-%m-%d"), "open": _f(r["Open"]), "high": _f(r["High"]), "low": _f(r["Low"]),
                 "close": _f(r["Close"]), "volume": _f(r["Volume"])} for d, r in df.iterrows()]
        # Yahoo emits a placeholder bar with no close for a session that hasn't printed yet (or a holiday): drop it, so
        # the latest row is a real close and each change is measured against the previous real close
        rows = [r for r in rows if r["close"] is not None]
        for k in range(1, len(rows)):
            if rows[k]["close"] and rows[k - 1]["close"]:
                rows[k]["change_pct"] = rows[k]["close"] / rows[k - 1]["close"] - 1
        return {"symbol": s, "period": period, "interval": interval, "rows": rows[::-1], "currency": _info(s).get("currency"),
                "note": "Prices as traded (not adjusted for dividends); splits are applied.", "source": "Yahoo Finance"}
    return _cached(f"hp:{s}:{period}:{interval}", 900, fetch)


def compare(symbols: List[str], period: str = "5y") -> Dict[str, Any]:
    """Rebased performance of up to 8 securities."""
    syms = list(dict.fromkeys(x.strip().upper() for x in symbols if x.strip()))[:8]
    if len(syms) < 1:
        raise NotFound("Give at least one symbol.")

    def fetch():
        px = _closes(syms, period)
        px = px.where((px > 0) & np.isfinite(px)).dropna(how="all")
        px = px.dropna(axis=1, how="all")
        observed = px.copy()
        px = px.ffill(limit=3).dropna()
        if len(px) < 20:
            raise NotFound("Not enough overlapping history.")
        from api.marketdata.return_quality import analysis_calendar, observed_returns
        analysis_px, _ = analysis_calendar(observed.loc[px.index[0]:px.index[-1]])
        rets = analysis_px.pct_change(fill_method=None)
        yrs = max((px.index[-1] - px.index[0]).days / 365.25, 1 / 365)
        stats = []
        for c in px.columns:
            eq = px[c] / px[c].iloc[0]
            native = observed[c].dropna().loc[px.index[0]:px.index[-1]]
            dd = native / native.cummax() - 1
            native_returns, annual = observed_returns(native)
            own_returns = native_returns.dropna()
            vol = _f(own_returns.std() * math.sqrt(annual))
            cagr = float(eq.iloc[-1] ** (1 / yrs) - 1)
            stats.append({"symbol": c, "total_return": float(eq.iloc[-1] - 1), "cagr": cagr, "vol": vol,
                          "sharpe": _f(own_returns.mean() * annual / vol) if vol else None, "observations": len(own_returns), "annualization": annual, "risk_free_rate": 0, "max_drawdown": float(dd.min())})
        step = max(1, len(px) // 600)
        curve = [{"date": d.strftime("%Y-%m-%d"), **{c: round(float(px[c].iloc[k] / px[c].iloc[0]), 4) for c in px.columns}}
                 for k, d in enumerate(px.index) if k % step == 0 or k == len(px) - 1]
        corr = rets.corr(min_periods=20)
        paired = rets.notna().astype(int).T.dot(rets.notna().astype(int))
        return {"pair_observations": {a:{b:int(paired.loc[a,b]) for b in px.columns} for a in px.columns}, "symbols": list(px.columns), "missing": [x for x in syms if x not in px.columns], "period": period,
                "start": px.index[0].strftime("%Y-%m-%d"), "curve": curve, "stats": stats,
                "correlation": {a: {b: _f(round(float(corr.loc[a, b]), 3)) for b in px.columns} for a in px.columns},
                "note": "Total return (dividends reinvested, adjusted closes), each rebased to 1 on the first common date; "
                        "returns in each instrument's own currency. Curve fills at most 3 rows; risk/correlation use observed returns. "
                        "Sharpe uses arithmetic mean returns with a zero cash-rate assumption; observed weekend-traded series annualize at 365, others at 252. Native daily risk omits gaps beyond one calendar/business day; correlation uses shared calendar endpoints.",
                "as_of": px.index[-1].strftime("%Y-%m-%d"), "coverage": "At least 20 paired observations required for correlations. No missing-price zero returns.", "source": "Yahoo Finance"}
    return _cached(f"comp:v3:{','.join(syms)}:{period}", 900, fetch)


def home_benchmark(symbol: str) -> str:
    """The main index of the security's home market (Bloomberg's BETA default), S&P 500 otherwise."""
    from api.marketdata.countries import MAIN_INDEX, country_of_symbol
    c = country_of_symbol(symbol)
    return MAIN_INDEX.get(c, ("^GSPC", ""))[0] if c else "^GSPC"


def beta(symbol: str, benchmark: Optional[str] = None, period: str = "2y", freq: str = "W") -> Dict[str, Any]:
    """Beta and correlation against a benchmark (the listing's home index by default)."""
    s = symbol.strip().upper()
    b = (benchmark or home_benchmark(s)).strip().upper()

    def fetch():
        px = _closes([s, b], period).dropna()
        if s not in px or b not in px:
            raise NotFound("Missing history for the security or benchmark.")
        px = px.resample({"D": "B", "W": "W-FRI", "M": "ME"}[freq]).last().dropna() if freq != "D" else px
        r = px.pct_change().dropna()
        if len(r) < 20:
            raise NotFound("Not enough overlapping history.")
        x, y = r[b].to_numpy(), r[s].to_numpy()
        X = np.column_stack([np.ones_like(x), x])
        coef, res, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ coef
        n = len(y)
        se = math.sqrt((resid @ resid) / (n - 2) / ((x - x.mean()) @ (x - x.mean())))
        r2 = 1 - resid.var() / y.var() if y.var() > 0 else None
        ppy = {"D": 252, "W": 52, "M": 12}[freq]
        win = {"D": 126, "W": 26, "M": 12}[freq]
        rb = (r[s].rolling(win).cov(r[b]) / r[b].rolling(win).var()).dropna()
        return {"symbol": s, "benchmark": b, "period": period, "frequency": freq, "observations": n,
                "beta": float(coef[1]), "beta_se": se, "alpha_annual": float(coef[0] * ppy), "r2": r2,
                "correlation": float(np.corrcoef(x, y)[0, 1]), "adjusted_beta": float(0.67 * coef[1] + 0.33),
                "scatter": [{"x": round(float(a), 5), "y": round(float(c), 5)} for a, c in zip(x[-260:], y[-260:])],
                "rolling": [{"date": d.strftime("%Y-%m-%d"), "beta": round(float(v), 3)} for d, v in rb.items()],
                "note": "OLS of the security's returns on the benchmark's. Adjusted beta = 0.67 × raw + 0.33 (Blume, as on Bloomberg).",
                "source": "Yahoo Finance"}
    return _cached(f"beta:{s}:{b}:{period}:{freq}", 3600, fetch)


# ── Fund holdings (HDS for ETFs and funds) ───────────────────────────────────
def fund_holdings(symbol: str) -> Dict[str, Any]:
    """Top holdings, sector weights, asset mix and fund facts for an ETF or mutual fund."""
    s = symbol.strip().upper()

    def fetch():
        import yfinance as yf
        try:
            fd = yf.Ticker(s).funds_data
            th, sw, ac = fd.top_holdings, fd.sector_weightings, fd.asset_classes
            ov, ops = fd.fund_overview or {}, fd.fund_operations
        except Exception as e:
            # a rate limit or outage is not "no data": report it as an upstream failure (the cache can
            # then serve the last good copy)
            if any(w in str(e) for w in ("Too Many Requests", "Rate limited", "429", "timed out", "Connection")):
                raise Upstream(f"Yahoo is rate-limiting fund data for {s} — try again shortly.") from e
            raise NotFound(f"No fund data for {s} (holdings are published for ETFs and mutual funds).") from e
        if th is None or th.empty:
            raise NotFound(f"No holdings published for {s}.")
        holdings = [{"symbol": str(idx), "name": str(r.get("Name") or idx), "weight": _f(r.get("Holding Percent"))}
                    for idx, r in th.iterrows()]
        facts: Dict[str, Any] = {"category": ov.get("categoryName"), "family": ov.get("family"), "legal_type": ov.get("legalType")}
        try:
            col = ops.columns[0]
            facts.update({"expense_ratio": _f(ops.loc["Annual Report Expense Ratio", col]),
                          "turnover": _f(ops.loc["Annual Holdings Turnover", col])})
        except Exception:
            pass
        sectors = sorted(({"sector": k.replace("_", " ").title(), "weight": _f(v)} for k, v in (sw or {}).items() if _f(v)),
                         key=lambda x: -x["weight"])
        assets = {k.replace("Position", ""): _f(v) for k, v in (ac or {}).items() if _f(v)}
        top10 = sum(h["weight"] or 0 for h in holdings)
        return {"symbol": s, "holdings": holdings, "top_weight": top10, "sectors": sectors, "assets": assets, "facts": facts,
                "source": "Yahoo Finance fund data (top 10 holdings as last published by the issuer)"}
    return _cached(f"fund:{s}", 21600, fetch)
