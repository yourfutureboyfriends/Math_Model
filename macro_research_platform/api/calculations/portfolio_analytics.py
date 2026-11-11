"""
Portfolio analytics on the actual book — pure, tested.

* ``holdings_by_day``: the book's holdings each day, rebuilt from today's positions by undoing later trades (a
  position with no trades is held from its entry date). Attribution therefore follows what was actually held.
* ``brinson_day`` / ``carino_link``: Brinson–Fachler allocation / selection / interaction per sector each day,
  linked over the period with Carino's logarithmic coefficients so the effects add up to the active return.
* ``ex_ante_tracking_error``: sqrt(aᵀΣa) of the active weights versus a benchmark, annualised.
* ``corwin_schultz_spread`` / ``abdi_ranaldo_spread``: bid–ask spread from daily highs, lows (and closes).
* ``liquidity_profile``: days to liquidate at a participation rate of average daily volume, and the exogenous
  liquidity cost (half the spread on each position) added to VaR (Bangia et al. 1999 style LVaR).
* ``fifo_lots``: open tax lots from the fills (oldest sold first).
* ``tca_row``: implementation shortfall of a fill versus the decision (arrival) price, the session's typical price
  (VWAP proxy) and the close.
* ``idea_pnl``: mark-to-market of a trade idea from its entry, with stop / target hits from the path.
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


# ── Holdings reconstruction ──────────────────────────────────────────────────
def holdings_by_day(positions: Sequence[Dict], trades: Sequence[Dict], days: Sequence[str]) -> Dict[str, Dict[str, float]]:
    """{day: {symbol: quantity at that day's close}}.

    Quantity on day d = today's quantity − Σ signed quantities of trades dated after d. A symbol with no trades at
    all is held from its position's entry_date (0 before it). A trade's optional "split_factor" (shares today per
    share then) puts fills from before a split into today's share units, matching split-adjusted price history."""
    cur: Dict[str, float] = {}
    entry: Dict[str, str] = {}
    for p in positions:
        s = str(p["symbol"]).upper()
        cur[s] = cur.get(s, 0.0) + float(p.get("quantity") or 0)
        e = str(p.get("entry_date") or "")[:10]
        entry[s] = min(entry.get(s, e), e) if entry.get(s) else e
    signed: List[Tuple[str, str, float]] = []
    traded = set()
    for t in trades:
        s = str(t["symbol"]).upper()
        q = float(t.get("quantity") or 0) * (1 if str(t.get("side", "")).upper() in ("BUY", "COVER", "B") else -1)
        q *= float(t.get("split_factor") or 1.0)       # a fill before a split, in today's share units
        signed.append((str(t.get("ts") or t.get("date"))[:10], s, q))
        traded.add(s)
        cur.setdefault(s, 0.0)
    out: Dict[str, Dict[str, float]] = {}
    for d in days:
        h = {}
        for s, q in cur.items():
            later = sum(dq for td, ts, dq in signed if ts == s and td > d)
            qty = q - later
            if s not in traded and entry.get(s) and d < entry[s]:
                qty = 0.0
            if abs(qty) > 1e-9:
                h[s] = qty
        out[d] = h
    return out


# ── Brinson–Fachler with Carino linking ──────────────────────────────────────
def brinson_day(port_w: Dict[str, float], port_r: Dict[str, float],
                bench_w: Dict[str, float], bench_r: Dict[str, float]) -> Dict[str, Dict[str, float]]:
    """One period. Weights are fractions of the portfolio / benchmark (cash is a sector with return 0).
    Returns {sector: {allocation, selection, interaction}}."""
    rb_total = sum(bench_w.get(s, 0) * bench_r.get(s, 0) for s in bench_w)
    out = {}
    for s in set(port_w) | set(bench_w):
        wp, wb = port_w.get(s, 0.0), bench_w.get(s, 0.0)
        rb = bench_r.get(s, 0.0)
        rp = port_r.get(s, rb)          # a sector the portfolio doesn't hold earns nothing in selection
        out[s] = {"allocation": (wp - wb) * (rb - rb_total),
                  "selection": wb * (rp - rb),
                  "interaction": (wp - wb) * (rp - rb)}
    return out


def _carino_k(r: float, b: float) -> float:
    if abs(r - b) < 1e-12:
        return 1.0 / (1.0 + r)
    return (math.log1p(r) - math.log1p(b)) / (r - b)


def carino_link(daily: Sequence[Dict[str, Dict[str, float]]], port_rets: Sequence[float],
                bench_rets: Sequence[float]) -> Dict[str, Dict[str, float]]:
    """Link daily effects so their sum equals the period's active return (geometric R − B)."""
    R = math.prod(1 + r for r in port_rets) - 1
    B = math.prod(1 + b for b in bench_rets) - 1
    K = _carino_k(R, B)
    out: Dict[str, Dict[str, float]] = {}
    for eff, r, b in zip(daily, port_rets, bench_rets):
        k = _carino_k(r, b) / K
        for s, e in eff.items():
            o = out.setdefault(s, {"allocation": 0.0, "selection": 0.0, "interaction": 0.0})
            for key in o:
                o[key] += e[key] * k
    return out


def backed_out_weights(w_today: Dict[str, float], price_then: Dict[str, float], price_now: Dict[str, float]) -> Dict[str, float]:
    """Benchmark sector weights on an earlier day, backed out from today's by each sector's price change since:
    w_then ∝ w_today ÷ (P_now / P_then). Exact for a cap-weighted index without reconstitution between the dates."""
    raw = {}
    for s, w in w_today.items():
        a, b = price_then.get(s), price_now.get(s)
        raw[s] = w / (b / a) if a and b else w
    tot = sum(raw.values())
    return {s: v / tot for s, v in raw.items()} if tot else dict(w_today)


# ── Tracking error ───────────────────────────────────────────────────────────
def ex_ante_tracking_error(active_w: Sequence[float], cov_daily) -> float:
    """Forecast tracking error: √(aᵀΣa) annualised, for active weights a and a daily covariance Σ."""
    import numpy as np
    a = np.asarray(active_w, dtype=float)
    return float(math.sqrt(max(a @ np.asarray(cov_daily) @ a, 0.0)) * math.sqrt(252))


def ex_post_tracking_error(port_rets: Sequence[float], bench_rets: Sequence[float]) -> Optional[float]:
    """Realised tracking error: annualised standard deviation of portfolio-minus-benchmark daily returns; None for two
    or fewer days.
    """
    import numpy as np
    d = np.asarray(port_rets, dtype=float) - np.asarray(bench_rets, dtype=float)
    return float(d.std(ddof=1) * math.sqrt(252)) if d.size > 2 else None


def information_ratio(cumulative_active: float, te: Optional[float], n_sessions: int) -> Optional[float]:
    """Annualised information ratio from a *cumulative* active return and an already-annualised tracking error.

    A cumulative return over n sessions is annualised by 252/n, not by √(252/n) — the square-root rule applies to a
    volatility, and `te` is already annualised by `ex_post_tracking_error`. Scaling by √(252/n) instead understates
    the ratio by a factor of √(252/n): invisible at n=252, but exactly 2× at n=63. None when there is no tracking
    error or fewer than 20 sessions, so a short window is reported as unknown rather than as a large number.
    """
    if not te or n_sessions < 20:
        return None
    return round(cumulative_active * (252 / n_sessions) / te, 2)


def currency_decomposition(weights: Dict[str, float], local_rets: Dict[str, Optional[float]],
                           fx_rets: Dict[str, Optional[float]]) -> Dict[str, float]:
    """Split one period's base-currency return into local-currency, currency and cross components.

    For each segment (1 + r_base) = (1 + r_local)(1 + r_fx), so the weighted base return decomposes exactly:
        Σ w·r_base  =  Σ w·r_local  +  Σ w·r_fx  +  Σ w·r_local·r_fx
    with no residual — the cross term is what keeps it exact, and dropping it is the usual way currency
    attribution fails to tie out. A segment missing either input is excluded from *all three* components,
    so they never disagree about which holdings they cover.
    """
    loc = cur = cross = 0.0
    for s, w in weights.items():
        rl, rf = local_rets.get(s), fx_rets.get(s)
        if rl is None or rf is None:
            continue
        loc += w * rl
        cur += w * rf
        cross += w * rl * rf
    return {"local": loc, "currency": cur, "cross": cross}


def fx_return_from_pair(base_ret: float, local_ret: float) -> Optional[float]:
    """The currency move implied by a base-currency return and the same segment's local-currency return.

    Exact rather than approximated: (1 + r_base) = (1 + r_local)(1 + r_fx) gives
    r_fx = (1 + r_base) / (1 + r_local) − 1. None when the local return would divide by zero.
    """
    if base_ret is None or local_ret is None or local_ret <= -1.0:
        return None
    return (1.0 + base_ret) / (1.0 + local_ret) - 1.0


# ── Liquidity ────────────────────────────────────────────────────────────────
def corwin_schultz_spread_series(high: Sequence[float], low: Sequence[float],
                                 close: Optional[Sequence[float]] = None) -> List[float]:
    """Per-day Corwin & Schultz (2012) proportional spread estimates, negatives floored at 0.
    Exposed separately from the mean so a stressed (high-percentile) spread can be taken from the
    same estimator rather than from an unrelated multiplier."""
    est = []
    n = min(len(high), len(low))
    for i in range(1, n):
        h1, l1, h2, l2 = high[i - 1], low[i - 1], high[i], low[i]
        if min(h1, l1, h2, l2) <= 0:
            continue
        if close is not None and i - 1 < len(close) and close[i - 1]:
            c = close[i - 1]
            if l2 > c:                                # gap up: shift day t+1 down by the gap
                h2, l2 = h2 - (l2 - c), c
            elif h2 < c:                              # gap down: shift up
                h2, l2 = c, l2 + (c - h2)
        beta = math.log(h1 / l1) ** 2 + math.log(h2 / l2) ** 2
        gamma = math.log(max(h1, h2) / min(l1, l2)) ** 2
        k = 3 - 2 * math.sqrt(2)
        alpha = (math.sqrt(2 * beta) - math.sqrt(beta)) / k - math.sqrt(gamma / k)
        s = 2 * (math.exp(alpha) - 1) / (1 + math.exp(alpha))
        est.append(max(s, 0.0))
    return est


def corwin_schultz_spread(high: Sequence[float], low: Sequence[float],
                          close: Optional[Sequence[float]] = None) -> Optional[float]:
    """Average proportional spread from consecutive-day high/low ranges (Corwin & Schultz 2012), negative two-day
    estimates set to 0. With closes, the paper's overnight adjustment: when day t+1 trades entirely above (below)
    day t's close, its high and low are shifted down (up) by the gap, so an overnight jump is not read as spread."""
    est = corwin_schultz_spread_series(high, low, close)
    return sum(est) / len(est) if est else None


def stressed_spread(high: Sequence[float], low: Sequence[float],
                    close: Optional[Sequence[float]] = None, percentile: float = 95.0) -> Optional[float]:
    """A high percentile of the daily Corwin–Schultz spread distribution — the spread you would actually
    pay when exiting under stress, rather than the calm-window average.

    Bangia, Diebold, Schuermann & Stroughair (1999) motivate liquidity-adjusted VaR by spreads widening
    exactly when a position has to be sold, but they do not prescribe a stressed-spread estimator, and the
    often-quoted `mean + k·σ` form could not be traced to a primary source. Taking a high percentile of the
    same daily estimator is therefore a choice made here, not a cited convention.
    """
    est = corwin_schultz_spread_series(high, low, close)
    if len(est) < 5:
        return None
    ordered = sorted(est)
    idx = min(len(ordered) - 1, max(0, int(math.ceil(percentile / 100 * len(ordered))) - 1))
    return ordered[idx]


# Square-root market-impact law: impact ≈ coefficient · σ_daily · sqrt(shares / ADV).
# The square-root exponent is the Tóth/Bouchaud empirical result, and the form Frazzini, Israel &
# Moskowitz (2018, "Trading Costs") impose — they fit 0.35 with R²≈95% but use 1/2 to avoid overfitting.
# It is NOT Almgren et al. (2005), who found permanent impact linear and temporary impact nearer 3/5.
# The coefficient is market- and window-specific and published estimates span roughly 0.2 to 1.0, so 0.5
# is a deliberately conservative default: calibrate it against your own fills via tca() rather than
# trusting it.
IMPACT_COEFFICIENT = 0.5


def market_impact_bps(qty: float, adv_shares: Optional[float], daily_vol: Optional[float],
                      coefficient: float = IMPACT_COEFFICIENT) -> Optional[float]:
    """Price impact in basis points of trading |qty| shares against adv_shares of daily volume, at
    daily_vol fractional daily volatility. None when volume or volatility is unknown — an unknown
    impact is never reported as zero cost."""
    if not adv_shares or adv_shares <= 0 or not daily_vol or daily_vol <= 0:
        return None
    return round(coefficient * daily_vol * math.sqrt(abs(qty) / adv_shares) * 1e4, 2)


def abdi_ranaldo_spread(close: Sequence[float], high: Sequence[float], low: Sequence[float]) -> Optional[float]:
    """Proportional spread from close, high and low (Abdi & Ranaldo 2017, RFS): s² = 4·E[(c_t − η_t)(c_t − η_{t+1})]
    with c the log close and η the log mid-range; two-day estimates averaged, a negative mean set to 0. Lower bias
    than Corwin–Schultz on daily data."""
    n = min(len(close), len(high), len(low))
    prods = []
    for t in range(n - 1):
        if min(close[t], high[t], low[t], high[t + 1], low[t + 1]) <= 0:
            continue
        c = math.log(close[t])
        eta_t = (math.log(high[t]) + math.log(low[t])) / 2
        eta_n = (math.log(high[t + 1]) + math.log(low[t + 1])) / 2
        prods.append((c - eta_t) * (c - eta_n))
    if len(prods) < 5:
        return None
    m = 4 * sum(prods) / len(prods)
    return math.sqrt(m) if m > 0 else 0.0


def liquidity_profile(qty: float, price: float, adv_shares: Optional[float], spread: Optional[float],
                      participation: float = 0.20, daily_vol: Optional[float] = None,
                      stressed: Optional[float] = None,
                      impact_coefficient: float = IMPACT_COEFFICIENT) -> Dict[str, Optional[float]]:
    """Days to exit at `participation` of average daily volume, and the cost of exiting: half the average
    spread, the square-root-law market impact, and a stressed-spread variant.

    `liquidity_cost` keeps its original meaning (half the *average* spread x market value) so existing
    consumers are unaffected; every other key is additive. An unknown component stays None rather than
    being read as zero cost, and `total_exit_cost_stressed` is only reported when both of its parts are
    known — half-spread on a stressed basis plus the price the trade itself moves.
    """
    mv = abs(qty * price)
    dtl = (abs(qty) / (participation * adv_shares)) if adv_shares else None
    impact_bps = market_impact_bps(qty, adv_shares, daily_vol, impact_coefficient)
    impact_cost = round(impact_bps / 1e4 * mv, 2) if impact_bps is not None else None
    stressed_cost = round(0.5 * stressed * mv, 2) if stressed is not None else None
    total = (round(stressed_cost + impact_cost, 2)
             if stressed_cost is not None and impact_cost is not None else None)
    return {"days_to_liquidate": round(dtl, 4) if dtl is not None else None,
            "pct_of_adv": round(abs(qty) / adv_shares * 100, 3) if adv_shares else None,
            "spread_bps": round(spread * 1e4, 1) if spread is not None else None,
            "liquidity_cost": round(0.5 * spread * mv, 2) if spread is not None else None,
            "impact_bps": impact_bps,
            "impact_cost": impact_cost,
            "stressed_spread_bps": round(stressed * 1e4, 1) if stressed is not None else None,
            "stressed_spread_cost": stressed_cost,
            "total_exit_cost_stressed": total}


# ── Lots ─────────────────────────────────────────────────────────────────────
def fifo_lots(fills: Iterable[Dict]) -> List[Dict]:
    """Open lots after applying fills in time order (each fill: date, side BUY/SELL, quantity, price).
    Sells close the oldest long lots first; buys close the oldest short lots first."""
    lots: List[Dict] = []
    for f in sorted(fills, key=lambda x: str(x.get("date"))):
        q = float(f["quantity"]) * (1 if str(f.get("side", "")).upper() in ("BUY", "COVER", "B") else -1)
        while abs(q) > 1e-9 and lots and (lots[0]["quantity"] > 0) != (q > 0):
            take = min(abs(q), abs(lots[0]["quantity"]))
            lots[0]["quantity"] += take if lots[0]["quantity"] < 0 else -take
            q += -take if q > 0 else take
            if abs(lots[0]["quantity"]) < 1e-9:
                lots.pop(0)
        if abs(q) > 1e-9:
            lots.append({"date": str(f.get("date"))[:10], "quantity": q, "price": float(f["price"]),
                         "source": f.get("source")})
    return lots


# ── TCA ──────────────────────────────────────────────────────────────────────
def tca_row(side_sign: int, shares: float, fill: float, arrival: Optional[float], high: Optional[float],
            low: Optional[float], close: Optional[float]) -> Dict[str, Optional[float]]:
    """Slippage in basis points (positive = cost) versus arrival, the typical price (H+L+C)/3 and the close."""
    def bps(ref):
        return round(side_sign * (fill / ref - 1) * 1e4, 1) if ref else None
    typical = (high + low + close) / 3 if None not in (high, low, close) else None
    shortfall = side_sign * (fill - arrival) * shares if arrival else None
    return {"vs_arrival_bps": bps(arrival), "vs_vwap_proxy_bps": bps(typical), "vs_close_bps": bps(close),
            "shortfall_usd": round(shortfall, 2) if shortfall is not None else None}


# ── Trade-idea P&L ───────────────────────────────────────────────────────────
def idea_pnl(direction: str, entry: float, path: Sequence[Tuple[str, float, float, float]],
             stop: Optional[float] = None, target: Optional[float] = None) -> Dict:
    """path: [(date, high, low, close)] from the idea's creation. Returns the return to the last close (or to the
    stop / target if one was touched first — a stop counts when the path trades through it)."""
    sign = -1 if str(direction).upper() in ("SHORT", "SELL") else 1
    hit, hit_on, exit_px = None, None, None
    for d, hi, lo, cl in path:
        stop_hit = stop is not None and ((sign > 0 and lo <= stop) or (sign < 0 and hi >= stop))
        tgt_hit = target is not None and ((sign > 0 and hi >= target) or (sign < 0 and lo <= target))
        if stop_hit:                                  # same-day stop and target: assume the stop (conservative)
            hit, hit_on, exit_px = "stop", d, stop
            break
        if tgt_hit:
            hit, hit_on, exit_px = "target", d, target
            break
    last = path[-1][3] if path else None
    px = exit_px if exit_px is not None else last
    ret = sign * (px / entry - 1) if px and entry else None
    mfe = max((sign * ((hi if sign > 0 else lo) / entry - 1) for _, hi, lo, _ in path), default=None) if entry else None
    mae = min((sign * ((lo if sign > 0 else hi) / entry - 1) for _, hi, lo, _ in path), default=None) if entry else None
    return {"return": round(ret, 4) if ret is not None else None, "status": hit or "open",
            "closed_on": hit_on, "exit_price": px, "last_close": last,
            "max_favourable": round(mfe, 4) if mfe is not None else None,
            "max_adverse": round(mae, 4) if mae is not None else None}
