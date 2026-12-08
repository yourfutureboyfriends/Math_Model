"""Market-implied equity premium for each country, calibrated to the US.

Why. The DCF's premium is Damodaran's: the S&P 500's implied premium (less the US default spread) for a mature market,
plus each country's sovereign-based country risk premium. US stocks then value close to their prices on average, but
markets outside the US trade on lower multiples — investors there demand a higher premium than the sovereign spread
alone implies — so nearly every non-US company looked cheap (40 large companies across 26 markets, 2026-11-29: median
+31%, 68% "undervalued"). A DCF should not call a whole market cheap just because its investors want a higher return.

How. Each market's expected nominal return is approximated by its earnings yield (1 / trailing P/E of the country's
MSCI index fund) plus long-run inflation plus long-run real earnings growth — when returns on new investment roughly
equal the cost of capital, the earnings yield is the expected real return (Damodaran, "Equity Risk Premiums"). Its
implied premium is that return less the local risk-free rate. Real growth is the US's own, backed out so that the
same formula gives exactly Damodaran's implied premium for the S&P 500, capped at the market's long-run real growth.
The premium used is never below today's (mature + sovereign country premium) and at most MAX_EXCESS above it: trailing
earnings are noisy (a memory-chip boom doubles Korea's), so the market can only add a bounded premium.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# Country (Yahoo's company country) → (iShares MSCI country fund, local currency).
COUNTRY_FUND: Dict[str, tuple] = {
    "Japan": ("EWJ", "JPY"), "United Kingdom": ("EWU", "GBP"), "Germany": ("EWG", "EUR"), "France": ("EWQ", "EUR"),
    "Netherlands": ("EWN", "EUR"), "Switzerland": ("EWL", "CHF"), "Italy": ("EWI", "EUR"), "Spain": ("EWP", "EUR"),
    "Sweden": ("EWD", "SEK"), "Denmark": ("EDEN", "DKK"), "Norway": ("ENOR", "NOK"), "Finland": ("EFNL", "EUR"),
    "Belgium": ("EWK", "EUR"), "Ireland": ("EIRL", "EUR"), "Austria": ("EWO", "EUR"), "China": ("MCHI", "CNY"),
    "Hong Kong": ("EWH", "HKD"), "Taiwan": ("EWT", "TWD"), "South Korea": ("EWY", "KRW"), "India": ("INDA", "INR"),
    "Australia": ("EWA", "AUD"), "Canada": ("EWC", "CAD"), "Brazil": ("EWZ", "BRL"), "Mexico": ("EWW", "MXN"),
    "South Africa": ("EZA", "ZAR"), "Singapore": ("EWS", "SGD"), "Indonesia": ("EIDO", "IDR"), "Saudi Arabia": ("KSA", "SAR"),
    "Malaysia": ("EWM", "MYR"), "Thailand": ("THD", "THB"), "Philippines": ("EPHE", "PHP"), "Chile": ("ECH", "CLP"),
    "Israel": ("EIS", "ILS"), "Poland": ("EPOL", "PLN"), "Turkey": ("TUR", "TRY"), "New Zealand": ("ENZL", "NZD"),
}
US_FUND = "IVV"
# Long-run inflation for currencies dcf.LT_INFLATION leaves out (central-bank targets; Japan below its 2% target).
MAJOR_INFLATION = {"EUR": 0.02, "GBP": 0.02, "JPY": 0.015, "CHF": 0.01, "CAD": 0.02, "AUD": 0.025, "HKD": 0.023}
MAX_EXCESS = 0.04          # the most the market can add over the sovereign-based premium
PE_RANGE = (4.0, 60.0)     # a trailing P/E outside this is a data error or an earnings collapse, not a valuation


def long_run_inflation(ccy: str) -> Optional[float]:
    from api.marketdata import dcf
    c = (ccy or "").upper()
    if c in MAJOR_INFLATION:
        return MAJOR_INFLATION[c]
    if c in dcf.PEGGED_USD:
        return dcf.LT_INFLATION["USD"]
    return dcf.LT_INFLATION.get(c)


def _trailing_pe(fund: str) -> Optional[float]:
    import os
    if os.environ.get("MACRO_TEST_OFFLINE"):          # offline tests: the sovereign-based premium stands
        return None
    from api.marketdata.core import _cached

    def fetch():
        import yfinance as yf
        return yf.Ticker(fund).info.get("trailingPE")
    try:
        pe = _cached(f"mktprem:pe:{fund}", 86400, fetch)
        pe = float(pe) if pe is not None else None
    except Exception:
        return None
    return pe if pe is not None and PE_RANGE[0] <= pe <= PE_RANGE[1] else None


def implied_premium(earnings_yield: float, inflation: float, real_growth: float, risk_free: float) -> float:
    return earnings_yield + inflation + real_growth - risk_free


def us_real_growth(us_implied_total: float, us_pe: float, us_rf: float) -> float:
    """The real growth that makes the formula reproduce Damodaran's implied premium for the S&P 500."""
    from api.marketdata import dcf
    return us_implied_total - (1 / us_pe + dcf.LT_INFLATION["USD"] - us_rf)


def calibrate(sovereign_total: float, market_total: Optional[float]) -> float:
    """The premium used: the market's implied one, within [sovereign-based, sovereign-based + MAX_EXCESS]."""
    if market_total is None:
        return sovereign_total
    return min(sovereign_total + MAX_EXCESS, max(sovereign_total, market_total))


def for_country(country: Optional[str], us_implied_total: Optional[float]) -> Optional[Dict[str, Any]]:
    """The market-implied total premium for a company's home country, with its workings; None when the country has
    no index fund, the inputs are unavailable, or it is the US (the anchor)."""
    from api.marketdata import dcf
    if not country or country not in COUNTRY_FUND or us_implied_total is None:
        return None
    fund, ccy = COUNTRY_FUND[country]
    pe, us_pe = _trailing_pe(fund), _trailing_pe(US_FUND)
    infl = long_run_inflation(ccy)
    if pe is None or us_pe is None or infl is None:
        return None
    rf, us_rf = dcf.risk_free(ccy), dcf.risk_free("USD")
    if rf.get("rate") is None or us_rf.get("rate") is None:
        return None
    g_us = us_real_growth(us_implied_total, us_pe, us_rf["rate"])
    cap = dcf.lr_nominal_growth(ccy)
    g = min(g_us, max(0.0, cap - infl)) if cap is not None else g_us
    total = implied_premium(1 / pe, infl, g, rf["rate"])
    return {"total": round(total, 4), "fund": fund, "currency": ccy, "trailing_pe": round(pe, 2), "earnings_yield": round(1 / pe, 4),
            "inflation": infl, "real_growth": round(g, 4), "risk_free": rf["rate"], "us_trailing_pe": round(us_pe, 2),
            "source": f"{country}: earnings yield {1 / pe:.2%} ({fund} trailing P/E {pe:.1f}) + inflation {infl:.1%} + real growth "
                      f"{g:.2%} − {ccy} risk-free {rf['rate']:.2%} = {total:.2%} (US calibrated to Damodaran's implied premium)"}
