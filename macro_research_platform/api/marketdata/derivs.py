"""
Rates and FX options on free data.

  fx_option(...)   OVML — Garman–Kohlhagen value and Greeks of a European FX option. Spot and both currencies' short
                   rates come from the FX forwards screen (FRD); volatility is realised volatility from the pair's
                   history by default, the currency ETF's implied volatility where its options are liquid enough to
                   trust, or the user's own.
  swaption(...)    SWPT — Bachelier (normal-volatility) value and Greeks of a European payer or receiver swaption. The
                   forward swap rate and annuity are bootstrapped from the day's par swap curve (DTCC public tape);
                   volatility for USD defaults to the MOVE index (implied Treasury yield vol, bp), with TLT and IEF
                   option-implied vol converted to yield vol as cross-checks, or the user's own.

What free data cannot give: a traded FX volatility surface or swaption volatility cube. The volatility used is always
named in the result, and the prices are model values for the stated volatility — not dealer quotes.
"""
from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from api.marketdata.core import NotFound, Upstream, _cached

logger = logging.getLogger(__name__)
SQRT2PI = math.sqrt(2 * math.pi)
FX_ETF = {"EUR": "FXE", "JPY": "FXY", "GBP": "FXB", "AUD": "FXA", "CAD": "FXC", "CHF": "FXF"}


def _N(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _n(x: float) -> float:
    return math.exp(-0.5 * x * x) / SQRT2PI


# ── formulas ─────────────────────────────────────────────────────────────────

def garman_kohlhagen(S: float, K: float, T: float, rd: float, rf: float, vol: float, call: bool) -> Dict[str, float]:
    """Value (quote currency per 1 unit of base) and Greeks. rd = quote (domestic) rate, rf = base (foreign) rate,
    continuously compounded; vol and rates as decimals; T in years."""
    if min(S, K, T, vol) <= 0:
        raise NotFound("Spot, strike, time and volatility must be positive.")
    sq = vol * math.sqrt(T)
    d1 = (math.log(S / K) + (rd - rf + 0.5 * vol * vol) * T) / sq
    d2 = d1 - sq
    dfd, dff = math.exp(-rd * T), math.exp(-rf * T)
    w = 1 if call else -1
    price = w * (S * dff * _N(w * d1) - K * dfd * _N(w * d2))
    delta = w * dff * _N(w * d1)
    gamma = dff * _n(d1) / (S * sq)
    vega = S * dff * _n(d1) * math.sqrt(T) / 100                                  # per 1 vol point
    theta = (-S * dff * _n(d1) * vol / (2 * math.sqrt(T)) + w * (rf * S * dff * _N(w * d1) - rd * K * dfd * _N(w * d2))) / 365
    return {"price": price, "delta": delta, "delta_fwd": w * _N(w * d1), "premium_adj_delta": delta - price / S,
            "gamma": gamma, "vega": vega, "theta": theta, "prob_itm": _N(w * d2), "forward": S * dff / dfd, "d1": d1, "d2": d2}


def strike_for_delta(F: float, T: float, vol: float, delta: float, call: bool) -> float:
    """Strike with the given forward delta (unadjusted), e.g. 0.25 for the 25-delta call."""
    w = 1 if call else -1
    from statistics import NormalDist
    d1 = w * NormalDist().inv_cdf(delta)
    return F * math.exp(-d1 * vol * math.sqrt(T) + 0.5 * vol * vol * T)


def bachelier(F: float, K: float, T: float, vol_n: float, annuity: float, payer: bool) -> Dict[str, float]:
    """Normal-model swaption value per 1 of notional. F, K and vol_n are decimals (vol_n = bp vol / 10000)."""
    if T <= 0 or vol_n <= 0 or annuity <= 0:
        raise NotFound("Expiry, volatility and annuity must be positive.")
    s = vol_n * math.sqrt(T)
    d = (F - K) / s
    w = 1 if payer else -1
    price = annuity * (w * (F - K) * _N(w * d) + s * _n(d))
    return {"price": price, "delta": w * annuity * _N(w * d), "gamma": annuity * _n(d) / s,
            "vega_per_bp": annuity * math.sqrt(T) * _n(d) / 10000, "theta_per_day": -annuity * vol_n * _n(d) / (2 * math.sqrt(T)) / 365,
            "prob_itm": _N(w * d), "d": d}


def bootstrap(par: Dict[float, float]) -> Callable[[float], float]:
    """Discount factors from annual-pay par swap rates {years: rate (decimal)}: integer years bootstrapped (par
    rates linearly interpolated between quoted tenors, flat beyond the ends), log-linear in between."""
    if not par:
        raise NotFound("No swap rates to build a curve from.")
    pts = sorted(par.items())
    top = int(round(pts[-1][0]))

    def par_at(t: float) -> float:
        if t <= pts[0][0]:
            return pts[0][1]
        for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
            if t0 <= t <= t1:
                return r0 + (r1 - r0) * (t - t0) / (t1 - t0)
        return pts[-1][1]
    dfs = [1.0]
    for n in range(1, top + 1):
        s = par_at(n)
        dfs.append((1 - s * sum(dfs[1:n])) / (1 + s))

    def df(t: float) -> float:
        if t <= 0:
            return 1.0
        if t >= top:
            r = -math.log(dfs[top]) / top
            return math.exp(-r * t)
        i = int(math.floor(t))
        a = t - i
        return math.exp((1 - a) * math.log(dfs[i]) + a * math.log(dfs[i + 1]))
    df.max_years = top                                                            # type: ignore[attr-defined]
    return df


EXTRAPOLATE_YEARS = 10


def forward_swap(df: Callable[[float], float], expiry: float, tenor: int) -> Tuple[float, float]:
    """(forward par swap rate, annuity) for an annual-pay swap starting at `expiry` for `tenor` years. Up to
    EXTRAPOLATE_YEARS past the curve's last point the zero rate is held flat (see `extrapolated`)."""
    if expiry + tenor > getattr(df, "max_years", 30) + EXTRAPOLATE_YEARS + 1e-9:
        raise NotFound(f"The curve only reaches {getattr(df, 'max_years', 30)} years.")
    annuity = sum(df(expiry + i) for i in range(1, tenor + 1))
    return (df(expiry) - df(expiry + tenor)) / annuity, annuity


# ── FX option (OVML) ─────────────────────────────────────────────────────────

def _realised(symbol: str) -> Dict[str, Any]:
    from api.marketdata.toolkit import _history
    h = _history(symbol, "2y")
    lr = [math.log(b / a) for a, b in zip(h["Close"].iloc[:-1], h["Close"].iloc[1:]) if a > 0 and b > 0]

    def sd(xs):
        m = sum(xs) / len(xs)
        return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1) * 252)
    out = {k: sd(lr[-n:]) for k, n in (("1m", 21), ("3m", 63), ("1y", 252)) if len(lr) >= n}
    return {**out, "as_of": str(h.index[-1].date()), "symbol": symbol}


def _etf_vol(ccy: str, days: int, realised_3m: Optional[float], surface: Callable[[str], Dict] = None) -> Dict[str, Any]:
    """The currency ETF's at-the-money implied vol nearest the option's expiry, used only when it looks sane."""
    sym = FX_ETF.get(ccy)
    if not sym:
        return {"usable": False, "reason": "no listed currency ETF for this pair"}
    try:
        if surface is None:
            from api.marketdata.workbench import vol_surface as surface
        term = [t for t in surface(sym, max_expiries=8)["term"] if t.get("atm") and t["dte"] >= 7]
    except Exception as e:                                                       # noqa: BLE001
        return {"symbol": sym, "usable": False, "reason": f"option chain unavailable: {str(e)[:100]}"}
    if not term:
        return {"symbol": sym, "usable": False, "reason": "no at-the-money quote on any expiry"}
    best = min(term, key=lambda t: abs(t["dte"] - days))
    out = {"symbol": sym, "expiry": best["expiry"], "dte": best["dte"], "atm": best["atm"]}
    if realised_3m and not (0.5 * realised_3m <= best["atm"] <= 2 * realised_3m):
        return {**out, "usable": False,
                "reason": f"{best['atm']:.1%} is outside 0.5–2× the pair's 3-month realised vol ({realised_3m:.1%}): the ETF's options are too thin to trust"}
    return {**out, "usable": True, "reason": "ETF options on the same currency; the ETF also carries a small fee drag"}


def fx_option(base: str, quote: str, days: int = 90, strike: Optional[float] = None, call: bool = True,
              notional: float = 1_000_000, vol: Optional[float] = None, vol_source: str = "auto") -> Dict[str, Any]:
    from api.marketdata.analytics import fx_forwards
    b, q = base.strip().upper(), quote.strip().upper()
    if not 1 <= days <= 3650:
        raise NotFound("Expiry must be between 1 day and 10 years.")
    fw = fx_forwards(b, q)
    S, pip = fw["spot"], fw["pip"]
    T = days / 365
    # money-market simple rates (act/360) → continuous, so the GK forward matches the FRD screen's
    rd = math.log(1 + fw["rates"][q]["rate"] * days / 360) / T
    rf = math.log(1 + fw["rates"][b]["rate"] * days / 360) / T
    sym = f"{b}{q}=X" if b != "USD" else f"{q}=X"
    try:
        rv = _cached(f"ovml:rv:{sym}", 1800, lambda: _realised(sym))
    except Exception as e:                                                       # noqa: BLE001
        rv = {"error": str(e)[:120]}
    other = q if b == "USD" else b if q == "USD" else None
    etf = _cached(f"ovml:etf:{other}:{days}", 1800, lambda: _etf_vol(other, days, rv.get("3m"))) if other else \
        {"usable": False, "reason": "cross pair: no USD leg with a listed ETF"}
    sources = {"realised_1m": rv.get("1m"), "realised_3m": rv.get("3m"), "realised_1y": rv.get("1y")}
    if vol is not None:
        used, label = vol, "your input"
    elif vol_source == "etf" and etf.get("usable"):
        used, label = etf["atm"], f"{etf['symbol']} options, {etf['expiry']} at the money"
    else:
        key = "realised_1m" if days <= 45 else "realised_3m" if days <= 200 else "realised_1y"
        used = sources.get(key) or sources.get("realised_3m")
        label = key.replace("_", " ") + " vol of the pair"
        if used is None:
            raise Upstream("No volatility available for this pair — enter one.")
    F = S * math.exp((rd - rf) * T)
    K = strike or F
    g = garman_kohlhagen(S, K, T, rd, rf, used, call)
    prem_quote = g["price"] * notional
    strikes = {f"{d}d {'call' if c else 'put'}": strike_for_delta(F, T, used, d / 100, c) for d, c in ((25, True), (10, True), (25, False), (10, False))}
    return {"pair": f"{b}/{q}", "spot": S, "forward": F, "strike": K, "days": days, "expiry": (date.today() + timedelta(days=days)).isoformat(),
            "type": "call" if call else "put", "notional": notional, "notional_ccy": b, "premium_ccy": q,
            "rates": {b: fw["rates"][b], q: fw["rates"][q]}, "vol": used, "vol_label": label,
            "premium": {"pips": g["price"] / pip, "per_unit": g["price"], "quote_ccy": prem_quote, "pct_of_notional": g["price"] / S,
                        "base_ccy": prem_quote / S},
            "greeks": {"delta_spot": g["delta"], "delta_forward": g["delta_fwd"], "delta_premium_adjusted": g["premium_adj_delta"],
                       "delta_notional": g["delta"] * notional, "gamma_per_1pct": g["gamma"] * S * 0.01 * notional,
                       "vega_per_vol_point": g["vega"] * notional, "theta_per_day": g["theta"] * notional, "prob_itm": g["prob_itm"]},
            "breakeven_at_expiry": K + g["price"] if call else K - g["price"],
            "delta_strikes": strikes, "vol_sources": {**sources, "etf": etf, "realised_as_of": rv.get("as_of")},
            "method": "Garman–Kohlhagen (Black–Scholes with the base currency's rate as the dividend yield). Rates: the FX "
                      "forwards screen's short rates, converted from act/360 simple to continuous; the forward therefore "
                      "matches FRD and ignores the cross-currency basis. Delta strikes use forward delta, not premium-adjusted.",
            "caveats": "A model value for the stated volatility, not a dealer quote. No free source gives a traded FX "
                       "volatility surface: realised vol is history, and currency-ETF options are often too thin to use.",
            "source": "Yahoo Finance (spot, history, ETF options); FRED / OECD / ECB (rates)"}


# ── swaption (SWPT) ──────────────────────────────────────────────────────────

def extrapolated(df: Callable[[float], float], expiry: float, tenor: int) -> bool:
    return expiry + tenor > getattr(df, "max_years", 30) + 1e-9


def _par_curve(ccy: str) -> Tuple[str, Dict[float, float]]:
    from api.marketdata.bbgfree import swap_curves
    sc = swap_curves(5)
    c = next((x for x in sc["curves"] if x["code"] == ccy), None)
    if not c:
        raise NotFound(f"No {ccy} swap curve on today's tape (have: {', '.join(x['code'] for x in sc['curves'])}).")
    return sc["date"], {float(p["tenor"]): p["rate"] / 100 for p in c["points"]}


def _etf_bp_vol(sym: str, years: float, us_points: List[Dict[str, Any]], surface=None) -> Dict[str, Any]:
    """Treasury ETF option-implied vol → approximate yield vol (bp): price vol ÷ modified duration of a par bond at
    the ETF's typical maturity."""
    from api.marketdata.fixed_income import bond_measures
    try:
        if surface is None:
            from api.marketdata.workbench import vol_surface as surface
        iv = surface(sym, max_expiries=6)["iv30"]
        pts = sorted((p["tenor"], p["yield"] / 100) for p in us_points)
        y = next((y1 + (y2 - y1) * (years - t1) / (t2 - t1) for (t1, y1), (t2, y2) in zip(pts, pts[1:]) if t1 <= years <= t2), pts[-1][1])
        today = date.today()
        mod = bond_measures(y, today.replace(year=today.year + int(years)) + timedelta(days=int((years % 1) * 365)), today, 2, ytm=y)["modified"]
        return {"symbol": sym, "iv30": iv, "duration": round(mod, 2), "bp": iv / mod * 10000 if iv else None,
                "basis": f"{sym} 30-day implied price vol ÷ modified duration of a {years:g}-year par Treasury"}
    except Exception as e:                                                       # noqa: BLE001
        return {"symbol": sym, "bp": None, "error": str(e)[:120]}


def rates_vol_sources() -> Dict[str, Any]:
    def build():
        from api.marketdata.core import quote
        out: Dict[str, Any] = {}
        try:
            m = quote("^MOVE")
            out["move"] = {"bp": m.get("price"), "as_of": m.get("time") or m.get("date"),
                           "basis": "ICE BofA MOVE: 1-month implied Treasury yield vol (2/5/10/30y blend), bp a year"}
        except Exception as e:                                                   # noqa: BLE001
            out["move"] = {"bp": None, "error": str(e)[:120]}
        try:
            from api.marketdata.curves import curves
            us = curves()["curves"]["US"]["points"]
        except Exception:                                                        # noqa: BLE001
            us = []
        out["ief"] = _etf_bp_vol("IEF", 8.5, us) if us else {"bp": None, "error": "no Treasury curve"}
        out["tlt"] = _etf_bp_vol("TLT", 25, us) if us else {"bp": None, "error": "no Treasury curve"}
        return out
    return _cached("swpt:vols", 1800, build)


GRID_EXPIRIES = [(1 / 12, "1m"), (0.25, "3m"), (0.5, "6m"), (1.0, "1y"), (2.0, "2y"), (5.0, "5y")]
GRID_TENORS = [2, 5, 10, 30]


def swaption(ccy: str = "USD", expiry: float = 1.0, tenor: int = 10, strike: Optional[float] = None, payer: bool = True,
             notional: float = 10_000_000, vol_bp: Optional[float] = None) -> Dict[str, Any]:
    ccy = ccy.strip().upper()
    if not (1 / 52 <= expiry <= 10) or not (1 <= tenor <= 30):
        raise NotFound("Expiry 1 week–10 years; tenor 1–30 years.")
    day, par = _cached(f"swpt:par:{ccy}", 1800, lambda: _par_curve(ccy))
    df = bootstrap(par)
    F, A = forward_swap(df, expiry, tenor)
    vols = rates_vol_sources() if ccy == "USD" else {}
    if vol_bp is not None:
        used, label = vol_bp, "your input"
    elif (vols.get("move") or {}).get("bp"):
        used, label = vols["move"]["bp"], "MOVE index (Treasury implied vol) — a proxy for swaption vol"
    else:
        raise NotFound("No default volatility for this currency — enter a normal vol in bp.")
    K = F if strike is None else strike
    g = bachelier(F, K, expiry, used / 10000, A, payer)
    grid = []
    for te, lab in GRID_EXPIRIES:
        row = {"expiry": lab}
        for ts in GRID_TENORS:
            try:
                f, a = forward_swap(df, te, ts)
                row[f"{ts}y"] = {"forward": f, "straddle_bp": 2 * a * used / 10000 * math.sqrt(te) / SQRT2PI * 10000,
                                 "extrapolated": extrapolated(df, te, ts)}
            except NotFound:
                row[f"{ts}y"] = None
        grid.append(row)
    return {"ccy": ccy, "curve_date": day, "expiry_years": expiry, "tenor_years": tenor, "type": "payer" if payer else "receiver",
            "notional": notional, "forward": F, "annuity": A, "strike": K, "moneyness_bp": (K - F) * 10000,
            "extrapolated": extrapolated(df, expiry, tenor), "curve_years": getattr(df, "max_years", None),
            "vol_bp": used, "vol_label": label, "vol_sources": vols,
            "premium": {"bp_upfront": g["price"] * 10000, "amount": g["price"] * notional, "bp_running": g["price"] / A * 10000},
            "greeks": {"delta": g["delta"] * notional, "dv01": g["delta"] * notional / 10000, "gamma_per_bp": g["gamma"] * notional / 1e8,
                       "vega_per_bp": g["vega_per_bp"] * notional, "theta_per_day": g["theta_per_day"] * notional, "prob_itm": g["prob_itm"]},
            "daily_breakeven_bp": used / math.sqrt(252),
            "par_curve": [{"years": t, "rate": r} for t, r in sorted(par.items())],
            "grid": grid, "grid_note": f"At-the-money straddle premium, bp of notional upfront, all at {used:.0f} bp vol: a flat-vol "
                                       "illustration — a real swaption cube has its own vol per cell.",
            "method": "Bachelier (normal) model. Discount factors bootstrapped from annual-pay par swap rates (linear in "
                      "par rate between quoted tenors, log-linear discount factors in between, 1-year accruals); forward "
                      "swap rate = (P(expiry) − P(expiry + tenor)) ÷ annuity. Single-curve: the swap curve both projects "
                      "and discounts.",
            "caveats": "A model value for the stated volatility, not a dealer quote. No free source gives the swaption "
                       "volatility cube; MOVE measures Treasury, not swap, volatility, one month ahead. Annual fixed "
                       "accruals of exactly 1.0 ignore day counts (about 1% on the annuity).",
            "source": "DTCC public swap tape (par rates); Yahoo Finance (MOVE, TLT/IEF options); U.S. Treasury curve"}
