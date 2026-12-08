"""
Custom basket index (BSKT): a user-defined basket of listed instruments run as an index from free daily prices.

Definition: members (symbol, weight), a weighting rule, a rebalance rule, a benchmark and a currency mode.

  weighting   equal          every member the same weight (signs kept: a negative weight is a short)
              custom         the weights as entered; they need not sum to 1 — the rest is cash (earning nothing)
              inverse_vol    weight ∝ 1 / (63-day volatility), measured at each rebalance from data before it
  rebalance   none           bought at the start and left to drift
              monthly        back to target weights on the first trading day of each month (quarterly likewise)
  currency    usd            every member's return converted to dollars with Yahoo's daily FX ("XXX=X" = units per USD)
              local          each member's own-currency return (an FX-hedged view, ignoring the cost of hedging)

Mechanics (the same for long-only, long/short and part-cash baskets): the index level L starts at 100. Holdings h_i
(in index points) and cash c = L − Σh_i; each day h_i ← h_i·(1 + r_i) and L = c + Σh_i; at a rebalance h_i = w_i·L.
Prices are Yahoo's dividend- and split-adjusted closes, so the index is a total-return index (dividends reinvested,
before withholding tax). Members on different holiday calendars are aligned by carrying the last close forward up to
five days; the index starts on the first day every member has a price.

Contribution of a member over a window is Σ_t h_i(t−1)·r_i(t) / L(start): the members' contributions plus cash add up
to the index return exactly. Risk contribution uses today's (drifted) weights and a one-year daily covariance.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from api.marketdata.core import NotFound, _cached

MAX_MEMBERS = 50
PERIODS = {"1y": 1, "2y": 2, "3y": 3, "5y": 5, "10y": 10}
WEIGHTINGS = ("equal", "custom", "inverse_vol", "market_cap")
HUNDREDTHS = ("L", "JO", "TA")                  # Yahoo quotes these in pence, cents and agorot
REBALANCES = ("none", "monthly", "quarterly")
VOL_WINDOW = 63

# Yahoo suffix → listing currency. Prices on .L are pence and .JO cents, but only returns are used, so units cancel.
SUFFIX_CCY = {
    "HK": "HKD", "L": "GBP", "IL": "USD", "T": "JPY", "DE": "EUR", "F": "EUR", "PA": "EUR", "AS": "EUR", "MI": "EUR",
    "MC": "EUR", "BR": "EUR", "LS": "EUR", "VI": "EUR", "HE": "EUR", "IR": "EUR", "SW": "CHF", "TO": "CAD", "V": "CAD",
    "NE": "CAD", "AX": "AUD", "NZ": "NZD", "SS": "CNY", "SZ": "CNY", "KS": "KRW", "KQ": "KRW", "TW": "TWD", "TWO": "TWD",
    "SI": "SGD", "ST": "SEK", "OL": "NOK", "CO": "DKK", "NS": "INR", "BO": "INR", "SA": "BRL", "MX": "MXN", "JO": "ZAR",
    "TA": "ILS", "WA": "PLN", "BK": "THB", "JK": "IDR", "KL": "MYR",
}
INDEX_CCY = {"^N225": "JPY", "^HSI": "HKD", "^FTSE": "GBP", "^GDAXI": "EUR", "^STOXX50E": "EUR", "^FCHI": "EUR",
             "^KS11": "KRW", "^TWII": "TWD", "^AXJO": "AUD", "^GSPTSE": "CAD", "000001.SS": "CNY", "^NSEI": "INR"}


def currency_of(symbol: str) -> Tuple[str, bool]:
    """(listing currency, assumed?) from the Yahoo symbol. Unknown index or suffix → USD, flagged as assumed."""
    s = symbol.upper()
    if s in INDEX_CCY:
        return INDEX_CCY[s], False
    if s.endswith("=X") or s.endswith("=F") or s.endswith("-USD"):
        return "USD", False
    if s.startswith("^"):
        return "USD", True
    if "." in s:
        suf = s.rsplit(".", 1)[1]
        if suf in SUFFIX_CCY:
            return SUFFIX_CCY[suf], False
        return ("USD", False) if suf in ("A", "B") else ("USD", True)          # BRK.B-style US share classes
    return "USD", False


# ── the definition ─────────────────────────────────────────────────────────
def clean_definition(d: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and normalise a basket definition (raises ValueError with a readable reason)."""
    members, seen = [], set()
    for m in d.get("members") or []:
        sym = str(m.get("symbol") or "").strip().upper()
        if not sym:
            continue
        if not all(c.isalnum() or c in ".-^=_" for c in sym) or len(sym) > 20:
            raise ValueError(f"'{sym}' is not a ticker.")
        if sym in seen:
            raise ValueError(f"{sym} is in the basket twice.")
        seen.add(sym)
        w = m.get("weight")
        if w is not None:
            w = float(w)
            if not math.isfinite(w) or abs(w) > 10:
                raise ValueError(f"{sym}: a weight must be between −10 and 10 (1 = 100%).")
        members.append({"symbol": sym, "weight": w})
    if not members:
        raise ValueError("Add at least one member.")
    if len(members) > MAX_MEMBERS:
        raise ValueError(f"A basket holds at most {MAX_MEMBERS} members.")
    weighting = d.get("weighting") or "equal"
    rebalance = d.get("rebalance") or "quarterly"
    currency = d.get("currency") or "usd"
    if weighting not in WEIGHTINGS:
        raise ValueError(f"Weighting is one of {', '.join(WEIGHTINGS)}.")
    if rebalance not in REBALANCES:
        raise ValueError(f"Rebalance is one of {', '.join(REBALANCES)}.")
    if currency not in ("usd", "local"):
        raise ValueError("Currency is usd or local.")
    if weighting == "custom":
        if any(m["weight"] is None for m in members):
            raise ValueError("Custom weighting needs a weight on every member.")
        if all(m["weight"] == 0 for m in members):
            raise ValueError("At least one weight must be non-zero.")
    bench = str(d.get("benchmark") or "SPY").strip().upper()[:20]
    cost = float(d.get("cost_bps") or 0)
    wht = float(d.get("withholding") or 0)
    if not 0 <= cost <= 200:
        raise ValueError("Trading cost is 0–200 bp of the amount traded.")
    if not 0 <= wht <= 0.5:
        raise ValueError("Dividend withholding is 0–50%.")
    out = {"members": members, "weighting": weighting, "rebalance": rebalance, "currency": currency, "benchmark": bench}
    if cost:
        out["cost_bps"] = cost                           # only when set, so definitions saved before stay identical
    if wht:
        out["withholding"] = wht
    return out


def target_weights(defn: Dict[str, Any], vols: Optional[Dict[str, float]] = None,
                   caps: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    """Target weights for each member. Equal, inverse-vol and market-cap keep each member's sign (a negative entered
    weight is a short) and scale so the absolute weights sum to 1; custom is used as entered."""
    ms = defn["members"]
    sign = {m["symbol"]: (-1.0 if (m["weight"] or 0) < 0 else 1.0) for m in ms}
    if defn["weighting"] == "custom":
        return {m["symbol"]: float(m["weight"]) for m in ms}
    if defn["weighting"] == "market_cap" and caps:
        raw = {s: (caps[s] if caps.get(s) and caps[s] > 0 else None) for s in sign}
        known = [v for v in raw.values() if v is not None]
        fill = sum(known) / len(known) if known else 1.0
        raw = {s: (v if v is not None else fill) for s, v in raw.items()}
    elif defn["weighting"] == "inverse_vol" and vols:
        raw = {s: (1 / vols[s] if vols.get(s) and vols[s] > 0 else None) for s in sign}
        known = [v for v in raw.values() if v is not None]
        fill = sum(known) / len(known) if known else 1.0                 # no history yet: the average
        raw = {s: (v if v is not None else fill) for s, v in raw.items()}
    else:
        raw = {s: 1.0 for s in sign}
    tot = sum(raw.values())
    return {s: sign[s] * raw[s] / tot for s in sign}


# ── the index ──────────────────────────────────────────────────────────────
def _rebalance_days(dates, rule: str) -> set:
    if rule == "none":
        return set()
    out, prev = set(), None
    for d in dates:
        key = (d.year, d.month) if rule == "monthly" else (d.year, (d.month - 1) // 3)
        if prev is not None and key != prev:
            out.add(d)
        prev = key
    return out


def run_index(defn: Dict[str, Any], returns, base: float = 100.0, start_at: int = 0, caps=None) -> Dict[str, Any]:
    """Run the basket over a DataFrame of daily member returns (index = dates). The index starts on row `start_at`
    (its return is not applied); earlier rows only feed the inverse-vol estimate. `caps` (same index, market values in
    dollars) drives market-cap weights. A trading cost (defn cost_bps) is charged on each rebalance's turnover — the
    sum of |target − current| weights — not on the first purchase. Returns levels, the weights at each rebalance,
    per-member P&L in index points and the costs paid."""
    import pandas as pd
    syms = [m["symbol"] for m in defn["members"]]
    vol = returns[syms].rolling(VOL_WINDOW, min_periods=20).std() * math.sqrt(252) if defn["weighting"] == "inverse_vol" else None
    r = returns[syms].iloc[start_at:]
    dates = list(r.index)
    reb = _rebalance_days(dates, defn["rebalance"])

    def targets(i: int) -> Dict[str, float]:
        if caps is not None:                                        # the latest close known at the rebalance
            row = caps.iloc[start_at + max(i - 1, 0)]
            return target_weights(defn, caps={s: float(row[s]) for s in syms if pd.notna(row[s])})
        if vol is None or start_at + i - 1 < 0:
            return target_weights(defn, None if vol is None else {})
        row = vol.iloc[start_at + i - 1]                            # data before the rebalance day only
        return target_weights(defn, {s: float(row[s]) for s in syms if pd.notna(row[s])})

    w0 = targets(0)
    c_rate = float(defn.get("cost_bps") or 0) / 1e4
    cost_points, turnover = 0.0, []
    L = base
    h = {s: w0[s] * L for s in syms}
    cash = L - sum(h.values())
    levels, pnl, rebal_log = [L], {s: [0.0] for s in syms}, [{"date": dates[0].strftime("%Y-%m-%d"), "weights": w0}]
    for i in range(1, len(dates)):
        rr = r.iloc[i]
        for s in syms:
            x = float(rr[s]) if pd.notna(rr[s]) else 0.0
            pnl[s].append(h[s] * x)
            h[s] *= 1 + x
        L = cash + sum(h.values())
        if L <= 0:
            raise ValueError(f"The basket lost all its value on {dates[i]:%Y-%m-%d} — check the weights.")
        levels.append(L)
        if dates[i] in reb:
            w = targets(i)
            t = sum(abs(w[s] - h[s] / L) for s in syms)
            turnover.append(t)
            if c_rate:
                paid = t * c_rate * L
                L -= paid
                cost_points += paid
                levels[-1] = L                                      # the day's close is after the trade
            h = {s: w[s] * L for s in syms}
            cash = L - sum(h.values())
            rebal_log.append({"date": dates[i].strftime("%Y-%m-%d"), "weights": w})
    cur = {s: h[s] / L for s in syms}
    return {"dates": dates, "levels": levels, "pnl": pnl, "current_weights": cur, "cash_weight": cash / L,
            "rebalances": rebal_log, "cost_points": cost_points, "turnover": turnover}


def _stats(levels: List[float], bench: Optional[List[Optional[float]]]) -> Dict[str, Any]:
    n = len(levels)
    rets = [levels[i] / levels[i - 1] - 1 for i in range(1, n)]
    yrs = max((n - 1) / 252, 1e-9)
    total = levels[-1] / levels[0] - 1
    mean = sum(rets) / len(rets) if rets else 0.0
    sd = math.sqrt(sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)) if len(rets) > 1 else 0.0
    peak, mdd = levels[0], 0.0
    for v in levels:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    out = {"total_return": total, "annual_return": (1 + total) ** (1 / yrs) - 1 if yrs >= 0.5 else None,
           "annual_vol": sd * math.sqrt(252), "max_drawdown": mdd,
           "return_to_vol": ((1 + total) ** (1 / yrs) - 1) / (sd * math.sqrt(252)) if sd > 0 and yrs >= 0.5 else None,
           "beta": None, "correlation": None, "tracking_error": None, "benchmark_return": None, "excess_return": None}
    if bench and all(b is not None for b in bench):
        br = [bench[i] / bench[i - 1] - 1 for i in range(1, n)]
        bm = sum(br) / len(br)
        cov = sum((a - mean) * (b - bm) for a, b in zip(rets, br)) / (len(br) - 1)
        bv = sum((b - bm) ** 2 for b in br) / (len(br) - 1)
        diff = [a - b for a, b in zip(rets, br)]
        dm = sum(diff) / len(diff)
        out["beta"] = cov / bv if bv > 0 else None
        out["correlation"] = cov / math.sqrt(bv) / sd if bv > 0 and sd > 0 else None
        out["tracking_error"] = math.sqrt(sum((x - dm) ** 2 for x in diff) / (len(diff) - 1)) * math.sqrt(252)
        out["benchmark_return"] = bench[-1] / bench[0] - 1
        out["excess_return"] = total - out["benchmark_return"]
    return out


def analyse(defn: Dict[str, Any], prices, fx=None, bench_prices=None, base: float = 100.0, raw=None,
            shares: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Everything the BSKT screen shows, from adjusted closes (DataFrame, a column per member), FX (DataFrame of
    'XXX=X' closes, units per USD, may be None in local mode), the benchmark's closes (Series or None), the closes as
    traded (`raw`, for dividend withholding and market values) and share counts over time (for market-cap weights)."""
    import pandas as pd
    syms = [m["symbol"] for m in defn["members"]]
    missing = [s for s in syms if s not in prices.columns or prices[s].dropna().empty]
    if missing:
        raise NotFound(f"No price history for {', '.join(missing)}.")
    px = prices[syms].sort_index().ffill(limit=5)
    first = {s: px[s].first_valid_index() for s in syms}
    start = max(first.values())
    earliest = min(first.values())                      # a day or two apart is only a holiday calendar
    late = sorted(s for s in syms if first[s] == start) if (start - earliest).days > 10 else []
    px = px.loc[start:].dropna(how="all")
    rets = px.pct_change()
    ccy = {s: currency_of(s) for s in syms}
    notes = []
    wht = float(defn.get("withholding") or 0)
    rawp = raw[[s for s in syms if s in raw.columns]].sort_index().ffill(limit=5).reindex(px.index) if raw is not None else None
    if wht:
        if rawp is None:
            notes.append("Dividend withholding was not applied: prices as traded were unavailable.")
        else:
            for s in rawp.columns:
                div = (rets[s] - rawp[s].pct_change()).clip(lower=0)          # the dividend part of the day's return
                div = div.where(div < 0.2, 0)                                  # bigger than 20% is a data error, not a dividend
                rets[s] = rets[s] - wht * div
            notes.append(f"{wht:.0%} of every dividend withheld (from the gap between adjusted and as-traded prices).")
    fx_used = {}
    usd = {s: None for s in syms}                                   # dollars per unit of each member's currency
    if fx is not None:
        fxf = fx.sort_index().reindex(px.index.union(fx.index)).ffill(limit=5).reindex(px.index)
        for s in syms:
            c = ccy[s][0]
            if c != "USD":
                col = f"{c}=X"
                if col not in fxf.columns or fxf[col].dropna().empty:
                    if defn["currency"] == "usd" or defn["weighting"] == "market_cap":
                        raise NotFound(f"No {c} exchange rate to convert {s} to dollars — try local currency.")
                    continue
                usd[s] = 1 / fxf[col]
                if defn["currency"] == "usd":
                    rets[s] = (1 + rets[s]) * (usd[s] / usd[s].shift(1)) - 1
                    fx_used[c] = col
    caps = None
    if defn["weighting"] == "market_cap":
        no = [s for s in syms if not shares or s not in shares or shares[s] is None or len(shares[s]) == 0]
        if no:
            raise NotFound(f"Market-cap weighting needs share counts; none for {', '.join(no)} "
                           "(funds, futures, currencies and indices have none).")
        traded = rawp if rawp is not None else px
        cols = {}
        for s in syms:
            sh = shares[s].sort_index()
            sh.index = pd.to_datetime(sh.index).tz_localize(None).normalize() if getattr(sh.index, "tz", None) else pd.to_datetime(sh.index).normalize()
            sh = sh[~sh.index.duplicated(keep="last")].reindex(px.index.union(sh.index)).ffill().bfill().reindex(px.index)
            unit = 0.01 if s.rsplit(".", 1)[-1] in HUNDREDTHS and "." in s else 1.0
            cols[s] = traded[s] * sh * unit * (usd[s] if usd[s] is not None else 1.0)
        caps = pd.DataFrame(cols)
        notes.append("Market-cap weights use Yahoo's share counts (carried forward between filings) times the price as "
                     "traded, in dollars, at each rebalance.")
    warm = VOL_WINDOW if defn["weighting"] == "inverse_vol" and len(rets) > VOL_WINDOW + 60 else 0
    run = run_index(defn, rets, base, warm, caps)
    rets = rets.iloc[warm:]
    dates, levels = run["dates"], run["levels"]
    bench = None
    if bench_prices is not None and not bench_prices.dropna().empty:
        b = bench_prices.sort_index().reindex(pd.Index(dates).union(bench_prices.index)).ffill(limit=5).reindex(dates)
        if b.notna().all():
            bench = [float(x) for x in b]
    stats = _stats(levels, bench)

    # windows: 1M / 3M / YTD / 1Y / whole period
    def ret_since(d0) -> Optional[float]:
        idx = [i for i, d in enumerate(dates) if d <= d0]
        return levels[-1] / levels[idx[-1]] - 1 if idx else None
    last = dates[-1]
    win = {"1d": levels[-1] / levels[-2] - 1 if len(levels) > 1 else None, "1m": ret_since(last - pd.DateOffset(months=1)), "3m": ret_since(last - pd.DateOffset(months=3)),
           "ytd": ret_since(pd.Timestamp(last.year - 1, 12, 31)), "1y": ret_since(last - pd.DateOffset(years=1)),
           "period": stats["total_return"]}

    # members: contribution over the whole period and the last 3 months, today's weight, risk contribution
    i3 = max([i for i, d in enumerate(dates) if d <= last - pd.DateOffset(months=3)] or [0])
    cur = run["current_weights"]
    tail = rets[syms].iloc[-252:].dropna(how="any")
    risk = {s: None for s in syms}
    corr = None
    if len(tail) >= 40:
        cov = tail.cov() * 252
        w = pd.Series(cur)
        port_var = float(w @ cov @ w)
        if port_var > 0:
            mc = cov @ w
            risk = {s: float(w[s] * mc[s] / port_var) for s in syms}
        if len(syms) <= 20:
            cm = tail.corr()
            corr = {"symbols": syms, "matrix": [[round(float(cm.loc[a, b]), 3) for b in syms] for a in syms]}
    target_now = run["rebalances"][-1]["weights"]                  # set at the latest rebalance
    members = []
    for s in syms:
        ps = run["pnl"][s]
        m_ret = float((1 + rets[s].iloc[1:].fillna(0)).prod() - 1)
        members.append({
            "symbol": s, "currency": ccy[s][0], "currency_assumed": ccy[s][1], "target_weight": target_now[s],
            "current_weight": cur[s], "return": m_ret,
            "contribution": sum(ps) / levels[0], "contribution_3m": sum(ps[i3 + 1:]) / levels[i3],
            "risk_contribution": risk[s], "last_price": float(px[s].dropna().iloc[-1]),
            "since": first[s].strftime("%Y-%m-%d")})
    cash_contrib = stats["total_return"] - sum(m["contribution"] for m in members)

    series = [{"date": d.strftime("%Y-%m-%d"), "level": round(v, 4),
               "benchmark": round(bench[i] / bench[0] * base, 4) if bench else None} for i, (d, v) in enumerate(zip(dates, levels))]
    if late:
        notes.append(f"The index starts {start:%Y-%m-%d}, the first day {', '.join(late)} {'has' if len(late) == 1 else 'have'} a price.")
    jumps = [f"{s} ({rets[s].abs().idxmax():%Y-%m-%d}, {float(rets[s].loc[rets[s].abs().idxmax()]):+.0%})"
             for s in syms if rets[s].abs().max() > 0.4]
    if jumps:
        notes.append(f"One-day moves over 40% — check for a data error (a unit or split change): {', '.join(jumps)}.")
    assumed = [s for s in syms if ccy[s][1]]
    if assumed and defn["currency"] == "usd":
        notes.append(f"Currency not recognised for {', '.join(assumed)}; treated as dollars.")
    if abs(run["cash_weight"]) > 1e-6 and defn["weighting"] == "custom":
        notes.append(f"Weights sum to {sum(m['weight'] for m in defn['members']):.0%}; the rest is cash earning nothing.")
    if defn["weighting"] == "inverse_vol":
        notes.append(f"Inverse-vol weights use the {VOL_WINDOW} trading days before each rebalance"
                     + ("; the index starts after that first window." if warm else "; too little history, so it starts equal-weighted."))
    far = [s for s in syms if ccy[s][0] not in ("USD", "CAD", "MXN", "BRL")]
    if bench is not None and far and currency_of(defn.get("benchmark") or "")[0] in ("USD", "CAD"):
        notes.append(f"{', '.join(far)} close{'s' if len(far) == 1 else ''} hours before US markets, so daily beta and "
                     "correlation against an American benchmark understate how closely they move together.")
    if bench is None and defn.get("benchmark"):
        notes.append(f"No benchmark history for {defn['benchmark']} over this period.")
    yrs = max((len(dates) - 1) / 252, 1 / 252)
    costs = {"bps": float(defn.get("cost_bps") or 0), "points": run["cost_points"], "drag": run["cost_points"] / levels[0],
             "turnover_per_year": sum(run["turnover"]) / yrs, "rebalances": len(run["turnover"])}
    return {"definition": defn, "start": dates[0].strftime("%Y-%m-%d"), "as_of": last.strftime("%Y-%m-%d"),
            "level": levels[-1], "stats": stats, "windows": win, "members": members, "cash": {"weight": run["cash_weight"],
            "contribution": cash_contrib}, "rebalances": [{"date": x["date"]} for x in run["rebalances"]],
            "series": series, "correlation": corr, "fx": sorted(fx_used.values()), "notes": notes, "costs": costs,
            "method": "Total-return index from Yahoo adjusted closes (dividends reinvested"
                      + (f", {wht:.0%} withheld" if wht else ", before withholding tax") + "), base 100; "
                      + (f"{costs['bps']:g} bp charged on each rebalance's turnover." if costs["bps"] else "no trading costs.") + (" Dollar returns use Yahoo daily FX." if defn["currency"] == "usd" else
                                                      " Local-currency returns (FX-hedged view, hedging cost ignored).")}


# ── fetching ───────────────────────────────────────────────────────────────
def _closes_both(symbols: List[str], period: str):
    """(adjusted closes, closes as traded) for the symbols, one download."""
    import pandas as pd
    from api.marketdata.core import Upstream, yahoo_download
    try:
        df = yahoo_download(symbols, period=period, interval="1d", auto_adjust=False, group_by="ticker", threads=True)
    except Upstream:                                  # Yahoo throttled: US closes from the Massive store (as traded)
        from api.marketdata import price_fallback
        px = price_fallback.closes(symbols, period)
        if px.empty:
            raise
        px.index = pd.to_datetime(px.index).normalize()
        px.attrs["fallback"] = "massive"
        return px, px.copy()
    adj, raw = {}, {}
    for s in symbols:
        try:
            sub = df[s] if isinstance(df.columns, pd.MultiIndex) else df
            a = sub["Adj Close"].dropna() if "Adj Close" in sub.columns else sub["Close"].dropna()
            if not a.empty:
                adj[s], raw[s] = a, sub["Close"].dropna()
        except Exception:                                                          # noqa: BLE001
            continue
    out = []
    for d in (adj, raw):
        f = pd.DataFrame(d)
        if not f.empty:
            f.index = pd.to_datetime(f.index).tz_localize(None).normalize()
        out.append(f)
    return out[0], out[1]


def _closes(symbols: List[str], period: str):
    return _closes_both(symbols, period)[0]


def _shares(symbol: str):
    """Shares outstanding over time (Yahoo, from filings); a constant from the quote when there is no history."""
    import pandas as pd
    import yfinance as yf
    from api.marketdata.core import yahoo_call

    def get():
        t = yf.Ticker(symbol)
        try:
            sh = yahoo_call(lambda: t.get_shares_full(start="2010-01-01"))
        except Exception:                                                          # noqa: BLE001
            sh = None
        if sh is not None and len(sh):
            sh = sh[sh > 0]
            return {str(k.date() if hasattr(k, "date") else k): float(v) for k, v in sh.items()}
        try:
            n = yahoo_call(lambda: t.fast_info.get("shares"))
        except Exception:                                                          # noqa: BLE001
            n = None
        return {"2000-01-01": float(n)} if n else {}
    d = _cached(f"shares:{symbol}", 86400, get)
    return pd.Series(list(d.values()), index=pd.to_datetime(list(d)), dtype=float) if d else None


def compute(defn: Dict[str, Any], period: str = "3y") -> Dict[str, Any]:
    """Fetch prices for a (clean) definition and analyse it. Cached for 30 minutes per definition and period."""
    if period not in PERIODS:
        raise NotFound(f"Period is one of {', '.join(PERIODS)}.")
    key = hashlib.sha1(json.dumps([defn, period], sort_keys=True).encode()).hexdigest()[:16]

    def run():
        syms = [m["symbol"] for m in defn["members"]]
        bench = defn.get("benchmark") or None
        mcap = defn["weighting"] == "market_cap"
        ccys = sorted({currency_of(s)[0] for s in syms} - {"USD"}) if defn["currency"] == "usd" or mcap else []
        fx_syms = [f"{c}=X" for c in ccys]
        allp, rawp = _closes_both(list(dict.fromkeys(syms + ([bench] if bench else []) + fx_syms)), period)
        fx = allp[[c for c in fx_syms if c in allp.columns]] if fx_syms else None
        bp = allp[bench] if bench and bench in allp.columns else None
        shares = None
        if mcap:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=4) as ex:
                shares = dict(zip(syms, ex.map(_shares, syms)))
        out = analyse(defn, allp, fx, bp, raw=rawp, shares=shares)
        out["period"] = period
        out["source"] = "Yahoo Finance"
        out["computed"] = date.today().isoformat()
        return out
    return _cached(f"bskt:v3:{key}", 1800, run)


def latest_metrics(defn: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """What a basket alert watches, in %: today's change, the 1-month return and the drawdown from the 1-year high.
    None of these depend on where the index was based."""
    r = compute(defn, "1y")
    lv = [p["level"] for p in r["series"]]
    return {"day": (r["windows"].get("1d") or 0) * 100 if r["windows"].get("1d") is not None else None,
            "1m": r["windows"]["1m"] * 100 if r["windows"].get("1m") is not None else None,
            "dd": (lv[-1] / max(lv) - 1) * 100 if lv else None}
