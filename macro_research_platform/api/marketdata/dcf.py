"""
Discounted cash flow valuation — free cash flow to the firm (FCFF) at the weighted average
cost of capital, following Damodaran and Koller/Goedhart/Wessels (McKinsey, "Valuation").

  Revenue      grows at g₁ in year 1 (analysts' current-year consensus) and g₂ in years 2–3
               (next-year consensus), then fades toward g∞ with the configured half-life (linear when disabled)
  Margin       operating (EBIT) margin moves linearly from today's to a target by year N
  NOPAT        EBIT × (1 − tax). GAAP EBIT already expenses stock-based compensation, so
               SBC is treated as the real cost it is (Damodaran) — never added back
  Reinvestment ΔRevenue ÷ sales-to-capital (capital needed to grow; Damodaran) — anchored in the first years on
               the company's actual net capital spending (capex − depreciation, scaled with revenue) and blended
               to the sales-to-capital rule by year 5. A pure ratio rule missed 2026's AI build-outs (Oracle: capex
               $76bn on $72bn of revenue, the ratio implied ~$24bn) and overstated light-asset growth
  FCFF         NOPAT − reinvestment, discounted at WACC with the mid-year convention
  Terminal     value-driver formula: NOPAT_{N+1} × (1 − g∞ / RONIC) ÷ (WACC − g∞)
               (McKinsey) — growth must be paid for with reinvestment. Default two-stage (Damodaran): half of
               today's excess return persists for non-cyclicals; the optional three-stage RONIC fades to WACC.
               Cyclical / commodity businesses earn their cost of capital on terminal new investment
  WACC         cost of equity = risk-free + β × mature-market ERP + country premium + governance premium, with market-value financing weights:
               · ERP = the current market-implied mature-market ERP (Damodaran, monthly) + the home country's
                 risk premium; a normalized 5% is a selectable conservative lens
               · β bottom-up: the industry's unlevered beta (corrected for cash) relevered
                 at the firm's market D/E — far less noisy than a single regression beta; from $10bn of
                 market value averaged with the firm's own Blume-adjusted beta
  Tax          today's effective rate, moving to a long-run rate of the effective rate bounded by the 15%
               global minimum and the marginal rate
               · risk-free = 10-year government yield in the cash-flow currency, less the
                 sovereign default spread where the government itself is not default-free
               after-tax cost of debt; market-value equity, book debt
  Growth ∞     = the lower of the cash-flow currency risk-free rate and the configured long-run
               nominal-growth ceiling; unsupported currencies require explicit review
  Equity       enterprise value − debt (incl. leases if chosen) + cash & short-term
               investments + stakes in other companies − minority interest; per diluted
               share. A captive finance arm (car/equipment loans) is carved out: its debt is
               matched by its loan book, so only the industrial business's debt is subtracted
  Reverse DCF  the initial growth rate g₀ that makes the model value equal today's price

Market-price proximity is not an accuracy target: independent operating assumptions and a normalized
required-return lens are kept separate from current market-implied discount-rate comparisons.

Checks that come back with the result: terminal growth above the risk-free rate (Damodaran:
no firm can outgrow the economy forever), WACC ≤ terminal growth, terminal value share of
enterprise value, negative NOPAT, currency mismatch between financials and share price.
"""
from __future__ import annotations

import math
import threading
from typing import Any, Dict, List, Optional

from api.marketdata.core import NotFound, _f, _info, to_usd

ERP_FALLBACK = 0.042           # used only if Damodaran's monthly implied ERP can't be fetched
ERP_DEFAULT = None             # None → the mature-market ERP chosen by ERP_BASIS + the country risk premium
# Default (2026-11-28, the user's choice): the market-implied ERP (Damodaran's monthly estimate, his own practice).
# A fixed 5% put the 50-stock review sample's median at −37% against price — the whole market priced at ~3.8% looks
# overvalued by construction. The normalized 5% stays selectable as a conservative lens ("standard").
ERP_STANDARD = 0.050
ERP_BASIS = "implied"
# Terminal growth. "gdp": the lower of the risk-free rate and the currency's long-run nominal GDP growth (inflation
# target + potential real growth) — inflation is the floor and nominal GDP the ceiling for a perpetual growth rate
# (Delaware Chancery practice); "rf": Damodaran's stable growth = the risk-free rate.
TERMINAL_RULE = "gdp"    # currency-specific sustainable nominal-growth ceiling; do not extrapolate elevated yields forever
# Long-run nominal growth by currency: the central bank's inflation target + a conservative potential real growth
# (OECD / IMF long-run estimates, rounded). Used only as a ceiling under the risk-free rate.
LR_NOMINAL_GROWTH = {"USD": 0.040, "EUR": 0.032, "GBP": 0.035, "JPY": 0.025, "CHF": 0.022, "CAD": 0.037, "AUD": 0.045,
                     "NZD": 0.042, "SEK": 0.035, "NOK": 0.035, "DKK": 0.032, "KRW": 0.038, "CNY": 0.055, "HKD": 0.040,
                     "TWD": 0.035, "SGD": 0.040, "ILS":0.04, "PLN":0.045, "INR": 0.09, "BRL": 0.065, "MXN": 0.055, "ZAR": 0.065}
# A cyclical company at a margin peak returns to its through-cycle margin over this many years (normalising
# cyclical earnings — McKinsey, Damodaran), not over the whole forecast.
CYCLICAL_FADE_YEARS = 3
# Years over which reinvestment moves from the firm's actual net capex (year 1) to the sales-to-capital rule.
WORKING_CAPITAL_FORECAST = False  # mixed development/holdout evidence: keep the ratio an explicit research assumption
REINVEST_ANCHOR_YEARS = 5
# Floor on the cost of equity: where the local risk-free rate is held near zero (Swiss franc,
# at times yen and euro) rf + β·ERP can fall to 2–3%, a return no equity investor accepts, and
# the valuation balloons. 5% nominal is a conservative practitioner floor; the screen says when it binds.
KE_FLOOR = 0.05
HIGH_GROWTH_YEARS = 3          # years of analyst-driven growth before the fade (calibrated: see tests)

# ── Three-stage structure (Morningstar's published equity-research method) ────────────────────────────────────
# Stage I: an explicit forecast (revenue, margins, tax, reinvestment). Stage II: the fade — the return on new
# invested capital (RONIC) moves from today's ROIC to the cost of capital over a period set by the durability of
# the firm's excess returns (its "moat"). Stage III: perpetuity with RONIC = WACC, so growth after the fade neither
# creates nor destroys value. "two_stage" keeps the Damodaran model (explicit years, then g∞ with a RONIC).
VALUATION_METHOD = "two_stage"   # default since 2026-11-28 (Damodaran: half today's excess return persists); three_stage selectable
EXPLICIT_YEARS = 10           # explicit research horizon; not fitted to current market prices
# Fade length by moat. Morningstar: "one year (no moat) to 10–15 years or more (wide moat)"; a wide moat means excess
# returns are more likely than not to last 20 years, narrow 10.
MOAT_FADE_YEARS = {"wide": 20, "narrow": 10, "none": 1}
MOAT_WIDE_WITH_GOODWILL = 0.05    # a wide moat's median spread over the cost of capital with goodwill counted (§89)   # Morningstar's moat horizons: ≥ 20 / ≥ 10 years
GROWTH_FADE = "explicit"
# After the consensus years, revenue growth decays toward the long-run rate with this half-life (years). High growth
# rarely persists: Chan, Karceski & Lakonishok (2003) find little persistence beyond chance; Mauboussin's base rates
# (2016) show few firms sustain > 20% growth for 5 years. None = the linear fade to year N (Damodaran).
GROWTH_HALF_LIFE: Optional[float] = 2.0
# Since 2026-11-29 the half-life decay applies to the two-stage model too. With the linear fade, Oracle's consensus
# 34%/40% compounded to 9× today's revenue by year 10 (+292% vs price); high growth rarely lasts (above).
GROWTH_DECAY_TWO_STAGE = True
REVENUE_MULTIPLE_WARN = 4.0   # a ten-year forecast that multiplies revenue this much gets a warning
RONIC_FADE_SHAPE = 1.0
RONIC_FADE_CAP = 0.60          # an ROIC above 60% (tiny capital base) is not a return on the next dollar invested
# Cost of equity. "capm": risk-free + β × ERP (implied or standard). "building_block" (Morningstar): a mean-reverting
# real market return (6.5–7.0%) + long-run inflation (2.0–2.5%) — 9% for an average US company — plus a systematic
# risk step by beta bucket and the country risk premium; deliberately insensitive to today's bond yield and β noise.
KE_METHOD = "capm"
BB_REAL_RETURN = 0.0675
BB_INFLATION_USD = 0.0225
# (beta up to, premium): Morningstar's implied betas 0.67 / 1.00 / 1.44 / 2.00 → −1.5 / 0 / +2.0 / +4.5 points.
BB_SYSTEMATIC = ((0.85, -0.015), (1.20, 0.0), (1.70, 0.020), (float("inf"), 0.045))
# Margin of safety by uncertainty (Morningstar: the 5-star price is fair value × (1 − d); the 1-star price is midway
# between the symmetric (1 + d) and log-normal (1 / (1 − d)) premium, rounded to 5 points).
UNCERTAINTY_DISCOUNT = {"low": 0.20, "medium": 0.30, "high": 0.40, "very high": 0.50, "extreme": 0.75}
CYCLICAL = {"Semiconductor", "Semiconductor Equip", "Metals & Mining", "Steel", "Oil/Gas (Integrated)", "Oil/Gas (Production and Exploration)",
            "Oilfield Svcs/Equip.", "Coal & Related Energy", "Chemical (Basic)", "Chemical (Diversified)", "Auto & Truck", "Auto Parts",
            "Shipbuilding & Marine", "Paper/Forest Products", "Precious Metals", "Homebuilding", "Air Transport", "Trucking", "Machinery",
            "Computers/Peripherals", "Building Materials", "Farming/Agriculture"}
# currency → the sovereign whose bond sets its risk-free rate (for the default-spread adjustment)
CCY_SOVEREIGN = {"JPY": "Japan", "GBP": "United Kingdom", "EUR": "Germany", "CAD": "Canada", "AUD": "Australia", "CHF": "Switzerland",
                 "KRW": "Korea", "MXN": "Mexico", "ZAR": "South Africa", "INR": "India", "SEK": "Sweden", "NOK": "Norway",
                 "DKK": "Denmark", "NZD": "New Zealand", "BRL": "Brazil", "ILS":"Israel", "PLN":"Poland", "HKD":"Hong Kong", "SGD":"Singapore", "USD":"United States"}
# 10-year government bond yield by currency — the risk-free rate must be in the currency of
# the cash flows (Damodaran). OECD long-term yields via FRED (monthly).
RF_SERIES = {"JPY": "IRLTLT01JPM156N", "EUR": "IRLTLT01DEM156N", "GBP": "IRLTLT01GBM156N", "CAD": "IRLTLT01CAM156N",
             "AUD": "IRLTLT01AUM156N", "CHF": "IRLTLT01CHM156N", "KRW": "IRLTLT01KRM156N", "MXN": "IRLTLT01MXM156N",
             "ZAR": "IRLTLT01ZAM156N", "INR": "INDIRLTLT01STM", "SEK": "IRLTLT01SEM156N", "NOK": "IRLTLT01NOM156N",
             "DKK": "IRLTLT01DKM156N", "NZD": "IRLTLT01NZM156N", "BRL": "IRLTLT01BRM156N", "ILS":"IRLTLT01ILM156N", "PLN":"IRLTLT01PLM156N"}
# 'financials' that don't lend or underwrite — exchanges, data vendors, brokers' platforms — have ordinary operating cash flows
NON_LENDER_FINANCIALS = ("financial data", "stock exchange")
FINANCIAL_INDUSTRIES = ("bank", "insurance", "capital markets", "credit services", "asset management", "mortgage")


_RF_CACHE_LOCK = threading.Lock()


def _rf_persist(ccy: str, fetch, cache_path=None) -> Optional[tuple]:
    """Persist the last good government yield without losing concurrent currency updates."""
    import json
    import os
    from pathlib import Path
    import tempfile
    path = Path(cache_path) if cache_path is not None else Path(__file__).resolve().parents[2] / "data" / "processed" / "risk_free_cache.json"
    def read():
        try:
            return json.loads(path.read_text()) if path.exists() else {}
        except (OSError, ValueError):
            return {}
    try:
        v = fetch()
    except Exception:
        v = None
    if v:
        temporary = None
        try:
            # Fetch outside the lock; reread before merging so parallel currencies survive.
            with _RF_CACHE_LOCK:
                saved = read(); saved[ccy] = [v[0], str(v[1])]
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
                    temporary = f.name; json.dump(saved, f)
                os.replace(temporary, path)
        except OSError:
            pass
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        return v
    with _RF_CACHE_LOCK:
        saved = read()
    if ccy in saved:
        return (saved[ccy][0], f"{saved[ccy][1]}, last saved — FRED unreachable")
    raise RuntimeError("no yield")



def risk_free(currency: Optional[str]) -> Dict[str, Any]:
    """10-year government yield for the cash-flow currency (decimal) with its source."""
    from api.marketdata.core import _cached
    ccy = (currency or "USD").upper()
    if ccy == "HKD":
        reference=risk_free("USD")
        return {"rate":reference['rate'],"source":"USD default-free proxy for HKD's currency peg; not an observed HKD government yield", "currency_matched":True,"basis":"currency-peg proxy","proxy":True}
    if ccy == "USD":
        try:
            from api.marketdata.core import quote
            observed=(quote("^TNX")["price"] or 0)/100
            if not math.isfinite(observed) or observed<=0:raise ValueError('US Treasury yield unavailable')
            from api.providers import damodaran
            spread=damodaran.country_risk('United States').get('default_spread') or 0.
            return {"rate":round(observed-spread,4),"source":f"US 10-year Treasury (^TNX) less {spread:.2%} sovereign default spread","currency_matched":True,"basis":"observed government yield less sovereign spread"}
        except Exception:
            return {"rate":.04,"source":"Research fallback 4%; live USD risk-free reference unavailable","currency_matched":True,"basis":"fallback assumption","proxy":True}
    # the issuer's daily 10-year (the Bund for the euro) — OECD's FRED series are monthly averages
    daily = {"EUR": "DE", "GBP": "GB", "JPY": "JP", "CAD": "CA", "AUD": "AU"}.get(ccy)
    if daily:
        try:
            from api.marketdata.curves import curves
            c = curves()["curves"].get(daily)
            p10 = next((p for p in (c or {}).get("points", []) if abs(p["tenor"] - 10) < 1e-6), None)
            if p10:
                rate, note = p10["yield"] / 100, ""
                try:
                    from api.providers import damodaran
                    ds = damodaran.country_risk(CCY_SOVEREIGN.get(ccy)).get("default_spread") or 0.0
                    if ds > 0:
                        rate, note = rate - ds, f" less {ds:.2%} sovereign default spread"
                except Exception:
                    pass
                return {"rate": round(rate, 4), "source": f"{ccy} 10-year government bond ({c['source']}, {c['date']}){note}", "currency_matched": True}
        except Exception:
            pass
    sid = RF_SERIES.get(ccy)
    if sid:
        def fetch():
            from api.providers.fred_provider import FREDProvider
            res = FREDProvider().fetch_series(sid)
            obs = [o for o in (res.data or []) if o.value is not None]
            return (obs[-1].value / 100, obs[-1].date) if obs else None
        try:
            v = _cached(f"rf:{ccy}", 86400, lambda: _rf_persist(ccy, fetch))
            if v:
                rate, note = v[0], ""
                try:
                    from api.providers import damodaran
                    ds = damodaran.country_risk(CCY_SOVEREIGN.get(ccy)).get("default_spread") or 0.0
                    if ds > 0:
                        rate, note = v[0] - ds, f" less {ds:.2%} sovereign default spread"
                except Exception:
                    pass
                return {"rate": round(rate, 4), "source": f"{ccy} 10-year government bond (FRED {sid}, {v[1]}){note}", "currency_matched": True}
        except Exception:
            pass
    us = risk_free("USD")
    if ccy in PEGGED_USD:
        return {"rate": us["rate"], "source": f"US 10-year Treasury ({ccy} is pegged to the dollar)", "currency_matched": True}
    if ccy in LT_INFLATION:
        # Damodaran's inflation-differential method: rf_local = (1 + rf_US) × (1 + π_local) / (1 + π_US) − 1
        rate = (1 + us["rate"]) * (1 + LT_INFLATION[ccy]) / (1 + LT_INFLATION["USD"]) - 1
        return {"rate": round(rate, 4), "source": f"US 10-year Treasury adjusted for expected inflation ({ccy} {LT_INFLATION[ccy]:.1%} vs USD "
                                                  f"{LT_INFLATION['USD']:.1%}; Damodaran's inflation-differential method)", "currency_matched": True,"basis":"inflation-differential estimate","proxy":True}
    return {"rate": us["rate"], "source": f"US 10-year Treasury — no {ccy} government yield available", "currency_matched": False}


PEGGED_USD = {"SAR", "AED", "QAR", "BHD", "OMR", "KWD", "PAB"}
# Long-run expected inflation by currency (central-bank targets / IMF medium-term projections), for
# currencies without a usable government-bond feed.
LT_INFLATION = {"USD": 0.023, "CNY": 0.015, "TWD": 0.015, "SGD": 0.02, "THB": 0.015, "MYR": 0.02, "IDR": 0.03, "PHP": 0.03,
                "VND": 0.035, "ILS": 0.025, "PLN": 0.03, "CZK": 0.025, "HUF": 0.035, "CLP": 0.03, "COP": 0.035, "PEN": 0.025,
                "BRL": 0.035, "MXN": 0.035, "ZAR": 0.045, "INR": 0.04, "KRW": 0.02, "TRY": 0.20, "EGP": 0.12, "NGN": 0.15,
                "ARS": 0.30, "SEK": 0.02, "NOK": 0.02, "DKK": 0.02, "NZD": 0.02, "ISK": 0.025, "RON": 0.03}
CAPTIVE_DEBT_SHARE = 0.9        # share of a captive finance loan book funded by debt (~10:1 leverage)
MARGINAL_TAX_US = 0.21
# Long-run tax (since 2026-11-28): today's effective rate, no lower than the 15% global minimum (OECD Pillar Two) and no
# higher than the marginal rate. Moving every firm to the full marginal rate (25.6% in the US with state taxes) cut
# long-run profits by ~7% for companies that have paid ~20% for years.
TAX_FLOOR_TERMINAL = 0.15
BETA_BLEND_MIN_CAP_USD = 10e9    # at or above this market value, the bottom-up beta is averaged with the firm's own
# Effective rates above this are one-offs (write-downs, disallowed losses) — except where they persist (below).
TAX_EFFECTIVE_CAP = 0.50
MARGINAL_TAX_OTHER = 0.25


def inputs(symbol: str) -> Dict[str, Any]:
    """Model inputs from SEC filings (US filers) or Yahoo (everyone else), with sources."""
    s = symbol.strip().upper()
    i = _info(s)
    kind = (i.get("quoteType") or "").upper()
    if kind in {"ETF", "MUTUALFUND", "INDEX", "CURRENCY", "FUTURE", "CRYPTOCURRENCY"}:
        raise NotFound(f"{s} is classified as {kind}; company valuation requires an operating issuer.")
    out: Dict[str, Any] = {"symbol": s, "name": i.get("longName") or i.get("shortName"),
                           "currency": i.get("financialCurrency") or i.get("currency"), "price_currency": i.get("currency"),
                           "price": _f(i.get("regularMarketPrice")) or _f(i.get("currentPrice")), "country": i.get("country"),
                           "provider_currency": i.get("financialCurrency") or i.get("currency")}
    out["price_source"] = "Yahoo Finance regularMarketPrice" if _f(i.get("regularMarketPrice")) else "Yahoo Finance currentPrice" if out["price"] is not None else None
    out["sector"] = i.get("sector")
    quote_time = i.get("regularMarketTime")
    if type(quote_time) in (int, float) and 0 < quote_time < 4102444800 and _f(i.get("regularMarketPrice")):
        from datetime import datetime, timezone
        out["price_date"] = datetime.fromtimestamp(quote_time, timezone.utc).isoformat()
    src = None
    annual = None
    try:
        from api.providers import sec_edgar
        if sec_edgar.resolve(s):
            st = sec_edgar.statements(s)
            t, b = st["ttm"], st.get("balance") or {}
            if edgar_stale(t.get("as_of")):
                # Foreign filers that moved to IFRS stop tagging US-GAAP facts, and the newest ones left can be years
                # old (Petrobras's latest are from 2011): use the provider's current statements instead.
                out["edgar_stale_as_of"] = t.get("as_of")
                raise LookupError("stale EDGAR statements")
            out.update({"revenue": t.get("revenue"), "ebit": t.get("operating_income"), "pretax_income": t.get("pretax_income"),
                        "income_tax": t.get("income_tax"), "interest_expense": t.get("interest_expense"), "sbc": t.get("sbc"),
                        "dna": t.get("dna"), "capex": t.get("capex"), "operating_cash_flow": t.get("operating_cash_flow"),
                        "cash": (b.get("cash") or 0) + (b.get("short_term_investments") or 0) if b.get("cash") is not None else None,
                        # Finance leases are debt under GAAP; operating leases are a separate toggle.
                        "debt": ((b.get("long_term_debt") or 0) + (b.get("short_term_debt") or 0) + (b.get("finance_lease") or 0))
                                if (b.get("long_term_debt") is not None or b.get("short_term_debt") is not None) else None,
                        "leases": b.get("operating_lease"), "minority_interest": b.get("minority_interest"), "equity_book": b.get("equity"),
                        "as_of": t.get("as_of")})
            src = "SEC EDGAR (TTM and latest balance sheet, as filed)"
            out["currency"] = "USD"            # the EDGAR parser reads USD-denominated facts only
    except Exception:
        pass
    if src is None or out.get("revenue") is None or out.get("ebit") is None:
        # Trailing-twelve-month revenue and operating income summed from the last four quarters. Yahoo's
        # 'operatingMargins' is the latest QUARTER's margin while 'totalRevenue' is TTM — multiplying them put
        # Samsung at a 52% margin (one memory-boom quarter; TTM 37%) and ExxonMobil at 15.9% (TTM 10.7%).
        ttm = _ttm_from_quarters(s)
        annual = _annual_from_statements(s) if ttm is None else None
        rev = ttm["revenue"] if ttm else _f(i.get("totalRevenue"))
        om = _f(i.get("operatingMargins"))
        ebit_y = ttm["ebit"] if ttm else (rev * om if rev and om is not None else None)
        if not ttm and ebit_y is not None:
            out["margin_basis_note"] = "Quarterly statements unavailable: operating margin from Yahoo's latest-quarter figure."
        out.update({"revenue": rev, "ebit": ebit_y, "pretax_income": None, "income_tax": None,
                    "interest_expense": None, "sbc": None, "dna": (ttm or {}).get("dna"), "capex": (ttm or {}).get("capex"),
                    "operating_cash_flow": _f(i.get("operatingCashflow")), "cash": _f(i.get("totalCash")), "debt": _f(i.get("totalDebt")),
                    "leases": None, "minority_interest": None, "equity_book": None, "as_of": (ttm or {}).get("as_of")})
        src = "Yahoo Finance (TTM from the last four quarterly statements)" if ttm else "Yahoo Finance (TTM)"
        out["currency"] = i.get("financialCurrency") or i.get("currency")     # Yahoo reports in the filing currency
        _rebase_summary_currency(out, (ttm or annual or {}).get("currency"))
    out["source"] = src
    # Shares: diluted where available
    implied_shares = _f(i.get("impliedSharesOutstanding"))
    out["shares"] = implied_shares or _f(i.get("sharesOutstanding"))
    out["shares_source"] = "Yahoo Finance impliedSharesOutstanding" if implied_shares else "Yahoo Finance sharesOutstanding" if out["shares"] else None
    out["market_cap"] = _f(i.get("marketCap"))
    raw_beta = _f(i.get("beta"))
    out["beta_raw"] = raw_beta
    # Blume-adjusted regression beta (0.67 × raw + 0.33) — shown for reference; the model
    # uses the bottom-up beta below when the industry is known.
    out["beta_regression"] = round(0.67 * raw_beta + 0.33, 3) if raw_beta is not None else None
    out["beta_regression_source"] = "Yahoo (5 years monthly against the S&P 500)" if raw_beta is not None else None
    if not _us_company(out.get("country")):
        own = home_regression_beta(s)
        out["beta_regression"] = own["adjusted"] if own else None
        out["beta_regression_source"] = own["source"] if own else (
            "none: Yahoo measures every stock against the S&P 500, which biases a non-US company's beta towards zero, "
            "and no home-market regression was available" if raw_beta is not None else None)
    out["beta"] = out["beta_regression"]
    out["beta_source"] = "regression beta, Blume-adjusted (" + (out["beta_regression_source"] or "unavailable") + ")"
    rfi = risk_free(out["currency"])
    out["risk_free"], out["risk_free_source"], out["risk_free_matched"] = rfi["rate"], rfi["source"], rfi["currency_matched"]
    out["risk_free_basis"]=rfi.get("basis","local yield reference" if not rfi.get("proxy") else "proxy assumption")
    rf = out["risk_free"] if out["risk_free"] is not None else 0.04
    # Debt cross-check: filers tag debt inconsistently — if the filing-based figure is missing
    # or far below Yahoo's total debt, use Yahoo's (and say so).
    y_debt = _f(i.get("totalDebt"))
    if y_debt and out.get("provider_currency") and out["provider_currency"] != out.get("currency"):
        # Yahoo's total debt is in its 'financialCurrency'; the filings may be in another (Petrobras's 20-F in dollars,
        # Yahoo in reais), and comparing the two unconverted put PBR's debt at 3.3 times its market value.
        fx = _fx_factor(out["provider_currency"], out.get("currency"))
        y_debt = y_debt * fx if fx else None
    if y_debt and (out.get("debt") is None or out["debt"] < 0.25 * y_debt):     # clearly a missing tag
        out["debt"], out["debt_source"] = y_debt, "Yahoo total debt (filing tags incomplete)"
    else:
        out["debt_source"] = src
    ind = (i.get("industry") or "").lower()
    out["industry"] = i.get("industry")
    out["is_financial"] = (any(k in ind for k in FINANCIAL_INDUSTRIES) or (i.get("sector") or "") == "Financial Services") \
        and not any(k in ind for k in NON_LENDER_FINANCIALS)
    # Effective tax rate (bounded), marginal rate for the long run
    pt, tx = out.get("pretax_income"), out.get("income_tax")
    eff = tx / pt if pt and tx is not None and pt > 0 else None
    out["tax_effective"] = round(min(TAX_EFFECTIVE_CAP, max(0.0, eff)), 4) if eff is not None else None
    us = (out.get("country") or "").lower() in ("united states", "usa", "us")
    out["tax_marginal"] = MARGINAL_TAX_US if us else MARGINAL_TAX_OTHER
    from api.providers import damodaran
    reference=damodaran.country_tax(out.get('country'))
    out['tax_reference']=reference
    if reference['available']:
        out['tax_marginal']=reference['rate'];out['tax_marginal_source']=reference['source']
    else:out['tax_marginal_source']='Fallback research assumption: country marginal tax reference unavailable' 
    # Pre-tax cost of debt. KD_METHOD "synthetic_rating" (Damodaran): today's marginal borrowing rate — the risk-free
    # rate plus the default spread of the rating the firm's interest coverage implies. "historical": interest paid ÷
    # debt, which is the coupon on old bonds (Verizon 4.6%, AT&T 4.7% — the risk-free floor) rather than what
    # borrowing costs now. Both bounded to [rf, rf + 6%]; rf + 1.5% without interest data.
    debt, intr = out.get("debt"), out.get("interest_expense")
    kd = intr / debt if debt and intr and debt > 0 else None
    out["cost_of_debt"] = round(min(rf + 0.06, max(rf, kd)), 4) if kd is not None else round(rf + 0.015, 4)
    out["cost_of_debt_source"] = "interest expense ÷ debt" if kd is not None else "risk-free + 1.5% (no interest data)"
    # (the synthetic rating is applied in _synthetic_cost_of_debt, once the margin rules have normalised a one-off year)
    # Sales-to-capital: revenue ÷ invested capital (book equity + debt − cash), bounded
    rev, eq = out.get("revenue"), out.get("equity_book")
    ic = (eq or 0) + (debt or 0) - (out.get("cash") or 0) if eq is not None else None
    stc = rev / ic if rev and ic and ic > 0 else None
    out["sales_to_capital"] = round(min(5.0, max(0.5, stc)), 2) if stc else None
    out["invested_capital"] = ic
    # Starting growth: analysts' consensus revenue growth for next fiscal year (then this year),
    # else Yahoo's latest year-on-year — bounded to −10%…30%.
    g = _f(i.get("revenueGrowth"))
    out["growth"] = round(min(0.30, max(-0.10, g)), 4) if g is not None else None
    out["growth_source"] = "latest year-on-year revenue growth" if g is not None else None
    out["margin"] = round(out["ebit"] / rev, 4) if out.get("ebit") is not None and rev else None
    cx, da = out.get("capex"), out.get("dna")
    out["net_capex_to_revenue"] = round((abs(cx) - abs(da)) / rev, 4) if cx is not None and da is not None and rev else None
    out["roic"] = round(out["ebit"] * (1 - (out["tax_effective"] if out["tax_effective"] is not None else out["tax_marginal"])) / ic, 4) if out.get("ebit") and ic and ic > 0 else None
    _market_inputs(s, i, out)
    if annual:
        out = restate_statement_inputs(out, annual)
    elif src and src.startswith("Yahoo"):
        _validate_statement_currency(out, ttm or {})
    from api.marketdata.core import MINOR_UNITS
    dividend_ccy = MINOR_UNITS.get(out.get("price_currency"), (out.get("price_currency") or out.get("currency") or "USD").upper())
    if dividend_ccy != out.get("currency"):
        dividend_rf = risk_free(dividend_ccy)
        out.update(dividend_currency=dividend_ccy, dividend_risk_free=dividend_rf["rate"],
                   dividend_risk_free_source=dividend_rf["source"], dividend_risk_free_matched=dividend_rf["currency_matched"])
    from api.marketdata import dcf_fundamentals
    out = dcf_fundamentals.apply_issuer_adjustments(out)
    try:
        out = dcf_fundamentals.apply(out, dcf_fundamentals.collect(s))
    except Exception:
        out["cashflow_evidence"] = {"status": "unavailable", "reason": "Dated cash-flow components could not be fetched."}
    return out


def _ttm_from_quarters(symbol: str) -> Optional[Dict[str, Any]]:
    """TTM revenue and operating income from the last four quarterly income statements (Yahoo), or None when four
    consecutive quarters with both lines aren't available."""
    try:
        import yfinance as yf
        q = yf.Ticker(symbol).quarterly_income_stmt
        if q is None or q.empty or "Total Revenue" not in q.index or "Operating Income" not in q.index:
            return None
        cols = list(q.columns[:4])
        if len(cols) < 4 or any(not 60 <= (cols[n] - cols[n + 1]).days <= 120 for n in range(3)):
            return None
        rev = [_f(q.loc["Total Revenue", c]) for c in cols]
        op = [_f(q.loc["Operating Income", c]) for c in cols]
        if any(v is None or v != v for v in rev + op) or sum(rev) <= 0:
            return None
        out = {"revenue": float(sum(rev)), "ebit": float(sum(op)), "as_of": str(cols[0])[:10]}
        try:                                    # capex and D&A, TTM, from the quarterly cash-flow statements
            cf = yf.Ticker(symbol).quarterly_cashflow
            if cf is not None and not cf.empty:
                cc = [c for c in cols if c in cf.columns]
                def tot(row):
                    if row not in cf.index or len(cc) < 4:
                        return None
                    v = [_f(cf.loc[row, c]) for c in cc]
                    return None if any(x is None or x != x for x in v) else float(sum(v))
                cap = tot("Capital Expenditure")
                out["capex"] = abs(cap) if cap is not None else None
                out["dna"] = tot("Depreciation And Amortization")
                if out["dna"] is None:
                    out["dna"] = tot("Depreciation Amortization Depletion")
        except Exception:
            pass
        out["currency"] = _statement_currency(symbol, out["as_of"], "quarterly")
        return out
    except Exception:
        return None



def _statement_currency(symbol: str, as_of: str, period: str) -> Optional[str]:
    """yfinance drops currencyCode while reshaping financial statements; retain that metadata.

    A conflicting quote-summary currency cannot be repaired by converting only EBIT: the
    balance sheet may use another basis too. Expose the conflict for reconciliation instead.
    """
    from api.marketdata.core import _cached, yahoo_call
    def fetch():
        import time
        from urllib.parse import quote
        import yfinance as yf
        key = f"{period}TotalRevenue"
        url = f"https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{quote(symbol, safe='')}"
        data = yahoo_call(lambda: yf.Ticker(symbol)._data.get_raw_json(url, params={
            "symbol": symbol, "type": key, "period1": 1451606400, "period2": int(time.time())}))
        rows = [v for r in data.get("timeseries", {}).get("result", []) for v in r.get(key, [])]
        if period == "quarterly":
            # A reporting-currency transition can occur within the four-quarter sum.
            rows = sorted([r for r in rows if r.get("asOfDate", "") <= as_of],
                          key=lambda r: r.get("asOfDate", ""), reverse=True)[:4]
            if len(rows) != 4 or rows[0].get("asOfDate") != as_of or any(not r.get("currencyCode") for r in rows):
                return None
            currencies = {r["currencyCode"] for r in rows}
            return next(iter(currencies)) if len(currencies) == 1 else "mixed:" + "/".join(sorted(currencies))
        return next((r.get("currencyCode") for r in rows if r.get("asOfDate") == as_of), None)
    try:
        return _cached(f"dcf:statement_ccy:{symbol}:{period}:{as_of}", 86400, fetch)
    except Exception:
        return None


DEEP_PEAK_RATIO = 2.0     # today's margin at least this multiple of its recent median: a commodity-cycle peak


def deep_cyclical_peak(out: Dict[str, Any]) -> bool:
    """A cyclical company whose margin is at least DEEP_PEAK_RATIO × the median of its last three fiscal years (Samsung's
    memory boom: 46% against 10.9%) — not a business that has earned high margins for years (NVIDIA: 65% against 60%)."""
    hist = [m for m in (out.get("margin_history") or [])[:3] if m is not None]
    if not out.get("cyclical") or not hist or out.get("margin") is None:
        return False
    med = sorted(hist)[len(hist) // 2]
    return med > 0 and out["margin"] >= DEEP_PEAK_RATIO * med


def same_basis(year_ago: Optional[float], reported: Optional[float], tol: float = 0.03) -> bool:
    """Whether the analysts' year-ago revenue is the reported revenue (within `tol`): then a large expected change is a
    real one, not a currency or consolidation mismatch."""
    return bool(year_ago and reported and reported > 0 and abs(year_ago / reported - 1) <= tol)


def estimate_fx(out: Dict[str, Any], ratio: float) -> Optional[tuple]:
    """Analyst estimates are often quoted in the trading or summary currency while the statements are in another
    (Infosys: rupee estimates, dollar accounts; Petrobras: reais against dollars). When this year's estimate over last
    year's revenue is implausible, try those currencies: the first that brings it into range gives (factor, currency)
    to convert the estimates into the statement currency. None when no currency explains the gap."""
    from api.marketdata.core import MINOR_UNITS
    ccy = out.get("currency")
    pc = out.get("price_currency")
    for c in dict.fromkeys(x for x in (out.get("summary_currency"), out.get("provider_currency"), MINOR_UNITS.get(pc, pc))
                           if x and x != ccy):
        f = _fx_factor(c, ccy)
        if f and 0.55 < ratio * f < 1.8:
            return f, c
    return None


def _fx_factor(from_ccy: Optional[str], to_ccy: Optional[str]) -> Optional[float]:
    """Units of `to_ccy` per unit of `from_ccy` at today's rate (None when either rate is unavailable)."""
    from api.marketdata.core import to_usd
    if not from_ccy or not to_ccy:
        return None
    a, b = to_usd(1.0, from_ccy), to_usd(1.0, to_ccy)
    return a / b if a and b else None


SUMMARY_AMOUNTS = ("cash", "debt", "operating_cash_flow")


def _rebase_summary_currency(out: Dict[str, Any], statement_ccy: Optional[str]) -> None:
    """Yahoo's summary amounts (total cash, total debt, operating cash flow) are in its 'financialCurrency', but some
    companies file their statements in another one: Petrobras and Vale report in US dollars while Yahoo's summary is
    in reais. When the statements agree on one currency, convert the summary amounts into it at today's rate and use
    the statements' currency for the whole model (revenue, profit, balance sheet, risk-free rate). A mixed or
    unknown statement currency is left for _validate_statement_currency to reject."""
    fin = out.get("currency")
    if not statement_ccy or not fin or statement_ccy.startswith("mixed") or statement_ccy == fin:
        return
    factor = _fx_factor(fin, statement_ccy)
    if not factor:
        return
    for k in SUMMARY_AMOUNTS:
        if out.get(k) is not None:
            out[k] = out[k] * factor
    out.update(currency=statement_ccy, summary_fx=factor, summary_currency=fin,
               currency_note=f"The statements are in {statement_ccy} while Yahoo's summary figures are in {fin}: cash, debt "
                             f"and operating cash flow were converted at today's rate ({factor:.4g} {statement_ccy} per {fin}).")


def _validate_statement_currency(out: Dict[str, Any], statement: Dict[str, Any]) -> None:
    currency = statement.get("currency")
    out["statement_currency"] = currency
    out["statement_currency_verified"] = bool(currency and currency == out.get("currency"))
    if currency and currency != out.get("currency"):
        raise NotFound(f"Statement currency {currency} disagrees with the provider's financial currency {out.get('currency')} "
                       "— reconcile income and balance-sheet currencies before valuation.")


def _annual_from_statements(symbol: str) -> Optional[Dict[str, Any]]:
    """Use a coherent fiscal-year base when four consecutive quarters are unavailable.

    Never multiply trailing revenue by a single-quarter operating margin. Annual capex
    and depreciation must match the income statement date; absent lines stay missing.
    """
    try:
        import yfinance as yf
        tk = yf.Ticker(symbol)
        inc = tk.income_stmt
        if inc is None or inc.empty or not all(k in inc.index for k in ("Total Revenue", "Operating Income")):
            return None
        observations = []
        for c in sorted(inc.columns, reverse=True):
            rev, op = _f(inc.loc["Total Revenue", c]), _f(inc.loc["Operating Income", c])
            if rev is None or rev <= 0 or op is None:
                continue
            out = {"revenue": rev, "ebit": op, "as_of": str(c)[:10], "period": "annual", "capex": None, "dna": None}
            for row in ("Net Income Common Stockholders", "Net Income"):
                if row in inc.index and _f(inc.loc[row, c]) is not None:
                    out["net_income"] = _f(inc.loc[row, c])
                    break
            try:
                cf = tk.cashflow
            except Exception:
                cf = None
            if cf is not None and not cf.empty and c in cf.columns:
                for key, rows in (("capex", ("Capital Expenditure",)),
                                  ("dna", ("Depreciation And Amortization", "Depreciation Amortization Depletion"))):
                    for row in rows:
                        if row in cf.index:
                            v = _f(cf.loc[row, c])
                            if v is not None:
                                out[key] = abs(v) if key == "capex" else v
                                break
            out["currency"] = _statement_currency(symbol, out["as_of"], "annual")
            return out
    except Exception:
        pass
    return None


def restate_statement_inputs(inp: Dict[str, Any], statement: Dict[str, Any]) -> Dict[str, Any]:
    """Rebase the operating forecast to one reported period; retain price and market assumptions.

    Used by inputs() and snapshot audits, so corrections can be compared at identical prices.
    This is a fiscal-year fallback, not an invented trailing-twelve-month statement.
    """
    out = dict(inp)
    _validate_statement_currency(out, statement)
    rev, op = statement["revenue"], statement["ebit"]
    out.update(revenue=rev, ebit=op, margin=round(op / rev, 4), as_of=statement["as_of"],
               capex=statement.get("capex"), dna=statement.get("dna"))
    out.pop("margin_basis_note", None)
    if statement.get("period") == "annual":
        out["source"] = "Yahoo Finance (latest fiscal year; four consecutive quarters unavailable)"
        out["statement_basis_note"] = "Annual revenue, operating profit and matching cash-flow period; not a TTM estimate."
        if statement.get("net_income") is not None:
            out["net_income"] = statement["net_income"]
    cx, da = out.get("capex"), out.get("dna")
    out["net_capex_to_revenue"] = round((abs(cx) - abs(da)) / rev, 4) if cx is not None and da is not None else None
    ic = out.get("invested_capital")
    benchmark = out.get("industry_benchmark") or {}
    firm = min(5.0, max(0.5, rev / ic)) if ic and ic > 0 else None
    out["sales_to_capital_firm"] = round(firm, 2) if firm is not None else None
    stc_ind = benchmark.get("sales_to_capital")
    if stc_ind:
        out["sales_to_capital"] = round(min(8.0, max(0.5, (firm + stc_ind) / 2 if firm is not None else stc_ind)), 2)
        out["sales_to_capital_source"] = "period-aligned firm capital ratio blended with the existing industry benchmark"
    elif firm is not None:
        out["sales_to_capital"] = round(firm, 2)
    tax = out.get("tax_effective")
    if tax is None:
        tax = out["tax_marginal"]
    if ic and ic > 0:
        out["roic"] = round(op * (1 - tax) / ic, 4)
    for key in ("margin_normalized", "margin_note", "margin_fade_years"):
        out.pop(key, None)
    margins = out.get("margin_history") or []
    ms = sorted(margins[:3])
    hist = {"margins": margins, "median_margin": ms[len(ms)//2] if ms else None, "roics": out.get("roic_history") or []}
    _margin_assumptions(out, hist)
    return out


HOLDING_STAKE_SHARE = 0.5     # stakes in other companies at least this share of market value → a holding company


def model_suitability(inp: Dict[str, Any], model: str) -> Dict[str, Any]:
    """Data/accounting limitations are independent of whether value agrees with price."""
    reasons = []
    industry = (inp.get("industry") or "").lower()
    if "asset management" in industry:
        reasons.append("Asset manager / investment company: verify recurring fee earnings; investment holding companies need NAV or sum-of-parts, not extrapolated investment gains.")
    currency = str(inp.get("currency") or "").upper()
    if currency and currency not in LR_NOMINAL_GROWTH and currency not in PEGGED_USD:
        derived = lr_nominal_growth(currency)
        reasons.append(f"No configured long-run nominal-growth ceiling for {currency}"
                       + (f" (derived: long-run inflation + {LR_REAL_GROWTH_FALLBACK:.0%} real = {derived:.1%})" if derived is not None else "")
                       + "; review stable inflation and perpetual growth rather than extrapolating the current local yield.")
    resource = (inp.get("industry_benchmark") or {}).get("industry")
    if model == "fcff" and resource in {"Oil/Gas (Integrated)", "Oil/Gas (Production and Exploration)", "Metals & Mining", "Coal & Related Energy", "Precious Metals"}:
        reasons.append("Commodity producer: verify reserve life, maintenance capex, commodity-price assumptions and operating-country exposures.")
    mcap = inp.get("market_cap_fin_ccy") or inp.get("market_cap")
    if model == "fcff" and mcap and mcap > 0 and not inp.get("is_financial"):
        stakes, ebit, debt = inp.get("investments") or 0.0, inp.get("ebit"), inp.get("debt") or 0.0
        if stakes >= HOLDING_STAKE_SHARE * mcap:
            reasons.append(f"Investment holding company: stakes in other companies are {stakes / mcap:.0%} of the market value — "
                           "value it as the sum of its parts (net asset value), not from its own operating profit.")
        elif ebit is not None and ebit <= 0 and debt > mcap:
            reasons.append("Operating losses and debt above the market value: the share price rests on assets the operating "
                           "profit doesn't capture (an investment portfolio, a turnaround) — use net asset value or sum-of-parts.")
    if industry.startswith("real estate") and model == "fcff":
        reasons.append("Property company: reconcile fair-value gains and development cash flows; compare NAV/FFO before using an operating-profit DCF.")
    if model == "fcff" and inp.get("margin_basis_note"):
        reasons.append(inp["margin_basis_note"])
    if inp.get("statement_currency_verified") is False:
        reasons.append("The provider did not supply verifiable statement-currency metadata.")
    if inp.get("cash") is None or inp.get("debt") is None:
        reasons.append("Cash or debt is missing; the equity bridge is incomplete.")
    if not inp.get("risk_free_matched", True):
        reasons.append("The risk-free rate does not match the cash-flow currency.")
    if model == "fcff" and inp.get("ebit") is not None and inp["ebit"] < 0:
        reasons.append("Loss-making business: the recovery, financing needs and dilution require explicit review.")
    if model == "fcff" and inp.get("net_capex_to_revenue") is None:
        reasons.append("No matched capex/depreciation data: reinvestment relies on sales-to-capital estimates.")
    return {"status": "review_required" if reasons else "standard_model", "reasons": reasons,
            "note": "These are model/data checks, not a certification of fair value or expected returns.",
            "statement_date": inp.get("as_of"), "statement_basis": inp.get("statement_basis_note") or inp.get("source")}

def _balance_extras(symbol: str) -> Dict[str, Optional[float]]:
    """Non-operating stakes and captive-finance receivables from the latest balance sheet."""
    out: Dict[str, Optional[float]] = {"investments": None, "nc_receivables": None, "receivables": None, "book_equity": None,
                                       "cash_financial": None,
                                       "minority_interest": None}
    try:
        import yfinance as yf
        bs = yf.Ticker(symbol).balance_sheet
        if bs is None or bs.empty:
            return out
        def get(k):                      # latest reported value (the newest column can be blank)
            if k not in bs.index:
                return None
            for c in bs.columns[:2]:
                v = _f(bs.loc[k, c])
                if v is not None and v == v:
                    return v
            return None
        out["investments"] = get("Investments And Advances") or get("Long Term Equity Investment")
        out["nc_receivables"] = get("Non Current Accounts Receivable")
        out["receivables"] = get("Receivables") or get("Accounts Receivable")
        out["book_equity"] = get("Common Stock Equity") or get("Stockholders Equity")
        out["minority_interest"] = get("Minority Interest")
        out["cash_financial"] = get("Cash Financial")              # cash held by the financial-services segment
    except Exception:
        pass
    return out


def _market_inputs(symbol: str, info: Dict[str, Any], out: Dict[str, Any]) -> None:
    """Damodaran market data: implied ERP, country risk, industry beta / margin / sales-to-capital,
    analyst growth path, captive finance and non-operating stakes."""
    from api.providers import damodaran
    erp = damodaran.implied_erp()
    out["erp_implied"] = erp.get("erp") if erp.get("erp") is not None else ERP_FALLBACK
    out["erp_implied_source"] = erp.get("source")
    out["erp_implied_as_of"] = erp.get("as_of")
    out["erp_implied_fallback"] = erp.get("erp") is None
    # The implied ERP is measured on the S&P 500, so it already prices US country risk. Since the US lost its AAA
    # ratings, Damodaran's mature-market ERP is that implied ERP less the US default spread; each firm then adds its
    # own country's premium back. Adding the US premium on top of the implied ERP counted it twice for US firms.
    us_crp = max(0.0, damodaran.country_risk("United States").get("crp") or 0.0)
    out["us_country_premium"] = us_crp
    out["erp_implied_mature"] = round(max(0.0, out["erp_implied"] - us_crp), 4)
    if ERP_BASIS == "implied":
        out["erp_mature"] = out["erp_implied_mature"]
        out["erp_source"] = ((erp.get("source") or f"fallback {ERP_FALLBACK:.1%} (Damodaran's monthly file unavailable)")
                             + (f", less the US country premium {us_crp:.2%} (mature-market basis)" if us_crp else ""))
    else:
        out["erp_mature"] = ERP_STANDARD
        out["erp_source"] = f"Normalized mature-market ERP assumption {ERP_STANDARD:.1%}; not calibrated to the current share price"
    out["erp_basis"] = ERP_BASIS

    home = damodaran.country_risk(out.get("country"))
    crp = max(0.0, home.get("crp") or 0.0)
    out["country_risk_premium"], out["country_rating"] = round(crp, 4), home.get("rating")
    out['country_risk_available']=bool(home.get('rating'));out['country_risk_source']=home.get('source','Damodaran country-risk reference')
    out["country_risk_sovereign"] = round(crp, 4)
    if COUNTRY_PREMIUM_BASIS == "market_calibrated" and not _us_company(out.get("country")):
        crp = _market_calibrated_crp(out, crp)
    out.setdefault('governance_risk_premium',0.)
    out["erp"] = round(out["erp_mature"] + crp, 4)

    # Captive finance: long-dated receivables funded by debt (car / equipment loans)
    rev = out.get("revenue") or 0
    ex = _balance_extras(symbol)
    fin = 0.0
    ncr, cur = ex.get("nc_receivables") or 0.0, ex.get("receivables") or 0.0
    # Trade credit rarely exceeds ~3 months of sales; receivables above half a year's revenue are
    # a loan book (Toyota, Ford, Deere, Caterpillar finance arms).
    fin_cash = 0.0
    # (customers' trade credit is almost never long-dated, so non-current receivables above ~10% of
    # sales are a loan book on their own — Honda's ¥6.8T sat under the 50% total test)
    if rev and ((ncr + cur) > 0.5 * rev or ncr > 0.1 * rev) and not out.get("is_financial"):
        # The finance arm's assets: its loans (receivables beyond ~1 month of trade credit — a
        # manufacturer's own customers pay in weeks) and its own cash. They are funded ~90% by the
        # arm's debt (captive finance runs about 10:1: Toyota Financial Services, Ford Credit, John
        # Deere Financial); the equity-funded ~10% already earns its keep inside operating income,
        # so offsetting it too would count it twice. Industrial debt = total − that funding, and the
        # arm's cash leaves the cash line with it.
        loans = ncr + max(0.0, cur - rev * 30 / 365)
        fin_cash = min(ex.get("cash_financial") or 0.0, out.get("cash") or 0.0)
        fin = min(out.get("debt") or 0.0, (loans + fin_cash) * CAPTIVE_DEBT_SHARE)
    out["captive_finance_receivables"] = fin or None
    out["debt_total"] = out.get("debt")
    if fin:
        out["debt"] = (out.get("debt") or 0.0) - fin
        if fin_cash:
            out["cash"] = (out.get("cash") or 0.0) - fin_cash
        unit, div = ("T", 1e12) if fin >= 1e12 else ("B", 1e9)
        out["debt_source"] = (f"{out.get('debt_source')}; less {fin / div:,.2f}{unit} of debt funding the captive finance arm "
                              f"(90% of its loans" + (f" and its {fin_cash / div:,.2f}{unit} of cash, removed from cash" if fin_cash else "") + ")")
    out["investments"] = ex.get("investments")
    if out.get("equity_book") is None:
        out["equity_book"] = ex.get("book_equity")
    if out.get("minority_interest") is None:          # Yahoo-sourced (non-US) firms: read it off the balance sheet
        out["minority_interest"] = ex.get("minority_interest")
    # Invested capital on the operating (industrial) balance sheet — after the captive-finance
    # carve-out and with book equity now known for non-US firms — drives sales-to-capital and ROIC.
    eq = out.get("equity_book")
    if eq is not None:
        ic = eq + (out.get("debt") or 0.0) - (out.get("cash") or 0.0)
        out["invested_capital"] = ic
        if rev and ic > 0:
            out["sales_to_capital"] = round(min(5.0, max(0.5, rev / ic)), 2)
            if out.get("ebit"):
                out["roic"] = round(out["ebit"] * (1 - (out.get("tax_effective") or out["tax_marginal"])) / ic, 4)
    out["net_income"] = _f(info.get("netIncomeToCommon"))
    pr = _f(info.get("payoutRatio"))
    out["payout_ratio"] = min(1.0, max(0.0, pr)) if pr is not None else None

    # Industry benchmarks
    ind = damodaran.industry(out.get("industry"), out.get("country"))
    out["industry_benchmark"] = ind
    mcap = out.get("market_cap")
    if mcap and out.get("price_currency") and out.get("currency") and out["price_currency"] != out["currency"]:
        usd, per = to_usd(mcap, out["price_currency"]), to_usd(1.0, out["currency"])
        mcap = usd / per if usd and per else None
    out["market_cap_fin_ccy"] = mcap
    bu = ind.get("unlevered_beta")
    if out.get("is_financial") and ind.get("levered_beta"):
        # Banks/insurers: debt is raw material, so an equity beta is used as is — the higher of the industry average
        # and the firm's own Blume-adjusted regression beta. Damodaran's regional bank averages are very low (Europe
        # 0.39), which put BNP Paribas's cost of equity at 5% against the 8–12% banks and the EBA report.
        lev, own = ind["levered_beta"], out.get("beta_regression")
        if own is not None and own > lev:
            out["beta"] = round(own, 3)
            out["beta_source"] = (f"the firm's Blume-adjusted regression beta {own:.2f} (above the {ind['industry']} average "
                                  f"{lev:.2f}, {ind['region']}, Damodaran; {out.get('beta_regression_source') or 'Yahoo'})")
        else:
            out["beta"] = round(lev, 3)
            out["beta_source"] = f"{ind['industry']} average equity beta ({ind['region']}, Damodaran)"
    elif bu and mcap:
        de = (out.get("debt") or 0.0) / mcap
        bottom_up = round(bu * (1 + (1 - out["tax_marginal"]) * de), 3)
        out["beta_bottom_up"] = bottom_up
        out["beta"] = bottom_up
        out["beta_source"] = f"bottom-up: {ind['industry']} unlevered β {bu:.2f} ({ind['region']}, cash-corrected), relevered at D/E {de:.2f}"
        own = out.get("beta_regression")
        size_usd = to_usd(out["market_cap"], out.get("price_currency") or out.get("currency") or "USD") if out.get("market_cap") else None
        blended = blend_beta(bottom_up, own, size_usd)
        if blended != bottom_up:
            out["beta"] = blended
            out["beta_source"] = (f"blend: bottom-up {bottom_up:.2f} ({ind['industry']} unlevered β {bu:.2f}, {ind['region']}, relevered at "
                                  f"D/E {de:.2f}) averaged with the firm's Blume-adjusted regression beta {own:.2f} (large cap; "
                                  f"{out.get('beta_regression_source') or 'Yahoo'})")
    out["sales_to_capital_firm"] = out.get("sales_to_capital")
    stc_ind = ind.get("sales_to_capital")
    if stc_ind:
        firm = out["sales_to_capital_firm"]
        if firm:
            # shrink the firm's ratio halfway toward its industry (one year of book capital is noisy)
            out["sales_to_capital"] = round(min(8.0, max(0.5, (firm + stc_ind) / 2)), 2)
            out["sales_to_capital_source"] = f"average of the firm ({firm:.2f}) and {ind['industry']} ({stc_ind:.2f})"
        else:
            out["sales_to_capital"] = round(min(8.0, max(0.5, stc_ind)), 2)
            out["sales_to_capital_source"] = f"{ind['industry']} average ({stc_ind:.2f}) — no book capital for the firm"
    if not out.get("sales_to_capital"):
        out["sales_to_capital"], out["sales_to_capital_source"] = 1.5, "default 1.5 (no firm or industry data)"

    # Growth path: year 1 = current fiscal year consensus, years 2–3 = next fiscal year consensus
    # Growth is recomputed from the estimate levels: Yahoo's own "growth" column uses a wrong
    # year-ago base for many non-US listings (e.g. +195% for Toyota).
    g1 = g2 = None
    n0 = n1 = None                                   # analysts behind Yahoo's two consensus figures (their vote weights)
    hist = _history(symbol)
    # Effective tax when the TTM figures lack it (Yahoo-sourced and some SEC filings): the median of the last three
    # fiscal years. A rate persistently ≥ 5 points above the statutory one (petroleum taxes, high-tax jurisdictions)
    # is kept in the long run too, instead of converging to the statutory rate.
    trs = sorted(hist.get("tax_rates") or [])
    if trs:
        t_med = trs[len(trs) // 2] if len(trs) % 2 else 0.5 * (trs[len(trs) // 2 - 1] + trs[len(trs) // 2])
        if out.get("tax_effective") is None:
            out["tax_effective"], out["tax_source"] = round(t_med, 4), f"median effective rate of the last {len(trs)} fiscal years"
            if out.get("ebit") and (out.get("invested_capital") or 0) > 0:
                out["roic"] = round(out["ebit"] * (1 - out["tax_effective"]) / out["invested_capital"], 4)
        if len(trs) >= 2 and trs[0] >= out["tax_marginal"] + 0.05:
            out["tax_marginal"] = round(t_med, 4)
            out["tax_marginal_source"]="Persistently higher reported group effective tax rate; overrides country reference"
            out["tax_note"] = (f"Effective tax has been at least {trs[0]:.0%} in each of the last {len(trs)} years — kept in the long run "
                               "rather than converging to the statutory rate")
    try:
        import yfinance as yf
        re_ = yf.Ticker(symbol).revenue_estimate
        if re_ is not None and not re_.empty:
            e0 = _f(re_.loc["0y", "avg"]) if "0y" in re_.index else None
            e1 = _f(re_.loc["+1y", "avg"]) if "+1y" in re_.index else None
            if "numberOfAnalysts" in re_.columns:
                n0 = _f(re_.loc["0y", "numberOfAnalysts"]) if "0y" in re_.index else None
                n1 = _f(re_.loc["+1y", "numberOfAnalysts"]) if "+1y" in re_.index else None
            last_fy = hist["revenues"][0] if hist["revenues"] else None
            if e0 and last_fy and last_fy > 0 and not 0.55 < e0 / last_fy < 1.8:
                fx = estimate_fx(out, e0 / last_fy)
                if fx is not None:
                    e0, e1 = e0 * fx[0], (e1 * fx[0] if e1 else e1)
                    out["estimate_currency_note"] = (f"Analyst revenue estimates are in {fx[1]}, the statements in {out.get('currency')}: "
                                                     f"the estimates were converted at today's rate.")
            if e0 and last_fy and last_fy > 0 and 0.55 < e0 / last_fy < 1.8:
                g1 = e0 / last_fy - 1
            elif e0 and last_fy and last_fy > 0 and same_basis(_f(re_.loc["0y", "yearAgoRevenue"]) if "yearAgoRevenue" in re_.columns
                                                                and "0y" in re_.index else None, last_fy):
                # A real step change, not a different currency or basis: the analysts' own year-ago figure is the
                # reported revenue (Samsung 2026: memory boom, consensus ₩723T against ₩334T — 33 analysts).
                ttm = out.get("revenue")
                # Year 1 grows from the trailing four quarters the model starts from, which already hold most of the
                # step: Samsung's TTM ₩594T against the year's ₩723T is +22%, not the +117% over last year's ₩334T.
                g1 = (e0 / ttm - 1) if ttm and ttm > last_fy else e0 / last_fy - 1
                out["growth_step_change"] = e0 / last_fy - 1
                out["growth_note"] = (f"Analysts expect revenue of {e0 / last_fy - 1:+.0%} this year; their year-ago figure matches the "
                                      f"reported revenue, so the estimate is used — year 1 {g1:+.0%} from the last four quarters.")
            if e1 and e0 and (not last_fy or g1 is not None) and e0 > 0 and 0.6 < e1 / e0 < 1.7:
                g2 = e1 / e0 - 1
            # an estimate that implies revenue jumps or halves is almost always a different currency or
            # basis from the statements (Petrobras: USD estimates vs BRL accounts) — it is ignored
            if (e0 and last_fy and g1 is None) or (e1 and e0 and g2 is None):
                out["growth_note"] = "Analyst revenue estimates look inconsistent with reported revenue (different currency or basis) — not used."
    except Exception:
        pass
    fmp_path = None
    if VOTE_GROWTH and not out.get("growth_step_change"):
        g1, g2, fmp_path = _vote_growth(symbol, out, hist, g1, g2, n0, n1)
    _margin_assumptions(out, hist)
    if VOTE_MARGIN:
        _vote_margin(out, hist, fmp_path)
    if KD_METHOD == "synthetic_rating":
        _synthetic_cost_of_debt(out)
    if out.get("growth_step_change") and not deep_cyclical_peak(out):
        # A large expected change outside a cyclical peak is usually a corporate event (a spin-off, a merger) that
        # the current balance sheet and share count don't reflect yet: the estimates are not used (as before).
        g1, g2 = None, None
        step = out.pop("growth_step_change")
        out["growth_note"] = (f"Analysts expect revenue to change {step:+.0%} this year — a step change (a boom, a spin-off or a "
                              "merger). Outside a cyclical peak the model doesn't extrapolate it: it uses the company's latest growth "
                              "instead; set growth by hand if you expect the change to last.")
    clip = lambda g: round(min(0.40, max(-0.15, g)), 4)
    if g1 is not None or g2 is not None:
        out["growth_y1"] = clip(g1 if g1 is not None else g2)
        out["growth"] = clip(g2 if g2 is not None else g1)
        out["growth_source"] = "analyst consensus revenue growth: this fiscal year (year 1), next fiscal year (years 2–3), then a fade to terminal growth"
        if out.get("growth_votes"):
            out["growth_source"] += " — " + _votes_summary(out["growth_votes"])
        cagr = hist.get("revenue_cagr")
        if out.get("growth_step_change") and deep_cyclical_peak(out):
            # A cyclical company at a margin peak with a boom in its revenue (memory chips): the boom is applied once,
            # in year 1; revenue then holds that level and grows with the economy — the model already fades the peak
            # margin back to its median, and extending the boom's growth (or the boom years' trend) on a peak base
            # would compound the cycle as if it were a trend.
            out["growth"] = clip(default_terminal_growth(out))
            out["growth_source"] = ("analyst consensus for year 1 (a cyclical boom); then long-run growth "
                                    f"{out['growth']:+.1%} a year (the margin returns to its median)")
        elif g1 is not None and g2 is not None and g2 < 0 < g1 and cagr is not None and cagr > 0:
            # Next year's consensus falls while this year's rises and the firm has grown: almost always a one-off step
            # (a business sold or deconsolidated, a contract ending) rather than a new trend. Fading −3% slowly toward
            # g∞ (KO: its African bottler sold) depressed every later year, so the fall is applied once, in year 2,
            # and growth resumes at the lower of this year's consensus and the reported trend.
            out["growth_step_y2"] = clip(g2)
            out["growth"] = clip(min(g1, cagr))
            out["growth_source"] = (f"analyst consensus revenue growth: this fiscal year (year 1); next fiscal year's {g2:+.1%} applied "
                                    f"once in year 2 as a one-off step (this year grows, and revenue grew {cagr:.1%} a year over "
                                    f"{hist.get('revenue_span')}); then {out['growth']:+.1%} in year 3, fading to terminal growth")
    else:
        if out.get("growth") is None:
            trend = hist.get("revenue_cagr")
            if trend is not None:
                out["growth"] = clip(trend)
                out["growth_source"] = "Reported fiscal revenue CAGR over " + hist["revenue_span"] + " (bounded to −15%…40%)"
            else:
                out["growth"] = default_terminal_growth(out)
                out["growth_source"] = "No company growth evidence; using the reporting-currency stable-growth assumption"
        out["growth_y1"] = out["growth"]



KD_METHOD = "synthetic_rating"      # cost of debt: "synthetic_rating" (Damodaran) or "historical" (interest ÷ debt) — §85

# Voting on inputs (api/marketdata/votes.py): independent estimates of the same number each vote; the DCF uses the
# weighted mean of those kept. Measured on US large caps before adoption — docs/UPGRADE_ROUND_2026-11-23.md §76.
VOTE_GROWTH = True
VOTE_MARGIN = True


def _vote_growth(symbol, out, hist, g1, g2, n0, n1):
    """Revenue growth for year 1 and years 2–3: the analyst panels vote (Yahoo/LSEG, FMP; one panel, one vote). The
    company's own revenue trend is shown beside them as a reference, not counted: as a voter it pulled growth toward
    the past wherever only one panel covered the stock (Texas Instruments 17.7% → 14.4%, UPS 3.4% → 2.1%) and moved
    the median value-to-price from −4.8% to −7.9% without narrowing the gaps (§76)."""
    from api.marketdata import votes as V
    last_fy = hist["revenues"][0] if hist.get("revenues") else None
    fp = V.fmp_revenue_path(symbol, hist.get("last_fy_end"), last_fy, (hist.get("margins") or [None])[0])
    y1 = V.tally([V.vote("Yahoo (LSEG) consensus", g1, analysts=n0),
                  V.vote("FMP consensus", (fp or {}).get("year1"), analysts=(fp or {}).get("analysts1"))])
    y2_votes = [V.vote("Yahoo (LSEG) consensus", g2, analysts=n1),
                V.vote("FMP consensus", (fp or {}).get("year2"), analysts=(fp or {}).get("analysts2"))]
    y2 = V.tally(y2_votes)
    if y1 or y2:
        out["growth_votes"] = {"year1": y1, "years2_3": y2}
        if hist.get("revenue_cagr") is not None:
            out["growth_votes_reference"] = {"company_revenue_trend": round(hist["revenue_cagr"], 4),
                                             "span": hist.get("revenue_span"), "counted": False}
    return (y1["consensus"] if y1 else g1), (y2["consensus"] if y2 else g2), fp


def _vote_margin(out, hist, fmp_path):
    """Target operating margin, when the rules hold today's margin (not loss-making, not a cyclical peak — those keep
    their own rules): today's margin (weight 2), analysts' implied EBIT margin two years out (√analysts) and the
    firm's 3-year median (weight 1) vote."""
    from api.marketdata import votes as V
    if out.get("target_margin_source") != "today's margin held" or out.get("target_margin_default") is None:
        return
    m2 = (fmp_path or {}).get("margin2")
    if m2 is None:
        return
    t = V.tally([V.vote("today's margin", out["target_margin_default"], weight=2.0),
                 V.vote("FMP consensus EBIT margin", m2, analysts=(fmp_path or {}).get("analysts2"),
                        note=(f"fiscal year to {(fmp_path or {}).get('fiscal_year2')}; analysts' expected change applied to the "
                              f"reported margin (FMP's EBIT basis differs by {(fmp_path or {}).get('margin_basis_gap', 0):+.1%})")),
                 V.vote("3-year median margin", hist.get("median_margin"), weight=1.0)])
    if t and t["counted"] >= 2:
        out["margin_votes"] = t
        out["target_margin_default"] = round(t["consensus"], 4)
        out["target_margin_source"] = "voted target margin — " + _votes_summary({"margin": t})


def _synthetic_cost_of_debt(out) -> None:
    """Cost of debt = risk-free + the default spread of the rating the firm's interest coverage implies (Damodaran's
    synthetic rating). Coverage uses normalised operating profit when the margin rules replaced a one-off year (Air
    Products: a 0.2% trailing margin after an impairment would have rated it B)."""
    from api.providers import damodaran
    intr, rf = out.get("interest_expense"), out.get("risk_free")
    if not intr or intr <= 0 or rf is None or out.get("ebit") is None:
        return
    ebit = out["ebit"]
    if out.get("margin_normalized") and out.get("revenue"):
        ebit = out["revenue"] * out["margin_normalized"]
    mcap_usd = to_usd(out["market_cap"], out.get("price_currency") or out.get("currency") or "USD") if out.get("market_cap") else None
    sr = damodaran.synthetic_rating(ebit / intr, mcap_usd)
    if not sr:
        return
    out["synthetic_rating"] = sr
    out["cost_of_debt"] = round(min(rf + 0.06, rf + sr["spread"]), 4)
    out["cost_of_debt_source"] = (f"risk-free + {sr['spread']:.2%} default spread for a synthetic {sr['rating']} rating (interest "
                                  f"coverage {sr['coverage']:.1f}×{' on normalised operating profit' if out.get('margin_normalized') else ''}, "
                                  f"{sr['table']}-firm table; {sr['source']})")


def _votes_summary(groups) -> str:
    parts = []
    for name, t in groups.items():
        if not t:
            continue
        vs = ", ".join(f"{v['source']} {v['value']:+.1%}" + ("" if v["kept"] else " (set aside)") for v in t["votes"])
        parts.append(f"{name.replace('_', ' ')}: {t['consensus']:+.1%} from {vs}; agreement {t['agreement']}")
    return "; ".join(parts)


def _margin_assumptions(out: Dict[str, Any], hist: Dict[str, Any]) -> None:
    """Existing normalisation/cyclical rules, shared by live and period-aligned inputs."""
    # Normalised margin (Damodaran): a one-off loss year shouldn't be projected forever.
    m_now = out.get("margin")
    med = hist["median_margin"]
    out["margin_history"] = hist["margins"]
    out["roic_history"] = hist.get("roics") or []
    out["roic_history_with_goodwill"] = hist.get("roics_with_goodwill") or []
    if m_now is not None and med is not None and med > 0 and m_now < 0.5 * med:
        out["margin_normalized"] = round(med, 4)
        out["margin_note"] = (f"TTM operating margin {m_now:.1%} is far below the {len(hist['margins'])}-year median {med:.1%} "
                              "(one-off charges?) — the median is used as today's margin")
    ind_m = (out.get("industry_benchmark") or {}).get("margin")
    ind_name = (out.get("industry_benchmark") or {}).get("industry")
    base = out.get("margin_normalized") or m_now
    out["target_margin_default"], out["target_margin_source"] = base, "today's margin held"
    if base is not None and base <= 0.01 and ind_m and ind_m > 0:
        out["target_margin_default"] = round(ind_m, 4)
        out["target_margin_source"] = f"loss-making today: margin converges to the {ind_name} industry margin {ind_m:.1%} (Damodaran)"
    elif base is not None and med is not None and med > 0 and ind_name in CYCLICAL and base > 1.5 * med:
        out["target_margin_default"] = round(med, 4)
        out["target_margin_source"] = (f"cyclical industry at a peak: margin returns from {base:.1%} to its "
                                       f"{len(hist['margins'][:3])}-year median {med:.1%} over {CYCLICAL_FADE_YEARS} years")
        out["margin_fade_years"] = CYCLICAL_FADE_YEARS
    allm = sorted(hist["margins"])
    long_med = (allm[len(allm) // 2] if len(allm) % 2 else (allm[len(allm) // 2 - 1] + allm[len(allm) // 2]) / 2) if len(allm) >= 3 else None
    # Cyclical = a cyclical industry AND a margin that actually swings (range ≥ 40% of its median over the years
    # reported): Damodaran files Apple under Computers/Peripherals, but a 30–33% margin is a franchise, not a cycle.
    swings = (long_med is not None and long_med > 0 and (allm[-1] - allm[0]) / long_med >= 0.4)
    out["cyclical"] = bool(ind_name in CYCLICAL and (swings or long_med is None))
    if (out["cyclical"] and ind_m and ind_m > 0 and long_med is not None and base is not None and base > 0
            and out["target_margin_source"] == "today's margin held"):
        # A cyclical's margin today is a point on the cycle, not its long run: the target is the through-cycle
        # margin — the average of the firm's own median over the years reported and its industry's (McKinsey,
        # Damodaran: normalise cyclical earnings).
        tgt = round((long_med + ind_m) / 2, 4)
        out["target_margin_default"] = tgt
        out["target_margin_source"] = (f"cyclical industry: margin moves from {base:.1%} to the through-cycle {tgt:.1%} — the average of "
                                       f"its {len(allm)}-year median {long_med:.1%} and the {ind_name} margin {ind_m:.1%}")
        if base > 1.25 * tgt:
            out["margin_fade_years"] = CYCLICAL_FADE_YEARS
    elif (out["cyclical"] and ind_m and ind_m > 0 and out["target_margin_default"] is not None
            and out["target_margin_default"] > 1.5 * ind_m):
        # a few good years of a commodity cycle are not a through-cycle margin: meet the industry halfway
        tgt = round((out["target_margin_default"] + ind_m) / 2, 4)
        out["target_margin_source"] = (f"cyclical industry: margin fades from {out['target_margin_default']:.1%} halfway to the "
                                       f"{ind_name} through-cycle margin {ind_m:.1%} (→ {tgt:.1%})")
        out["target_margin_default"] = tgt

def _history(symbol: str) -> Dict[str, Any]:
    """Last fiscal years' revenue and operating margin (newest first) from Yahoo."""
    out: Dict[str, Any] = {"revenues": [], "margins": [], "median_margin": None, "roics": [], "tax_rates": []}
    try:
        import yfinance as yf
        tk = yf.Ticker(symbol)
        inc = tk.income_stmt
        if inc is None or inc.empty or "Total Revenue" not in inc.index:
            return out
        observations = []
        for c in inc.columns:
            rev = _f(inc.loc["Total Revenue", c])
            op = _f(inc.loc["Operating Income", c]) if "Operating Income" in inc.index else None
            if rev and rev == rev and rev > 0:
                observations.append((c, rev))
                out["revenues"].append(rev)
                if op is not None and op == op:
                    out["margins"].append(round(op / rev, 4))
        if observations:
            out["last_fy_end"] = observations[0][0].strftime("%Y-%m-%d")
        if len(observations) >= 2:
            end, latest = observations[0]
            start, earliest = observations[-1]
            elapsed = (end - start).days / 365.25
            if elapsed >= 0.9:
                out["revenue_cagr"] = (latest / earliest) ** (1 / elapsed) - 1
                out["revenue_span"] = f"{start:%Y-%m-%d} to {end:%Y-%m-%d}"
        ms = sorted(out["margins"][:3])
        out["median_margin"] = ms[len(ms) // 2] if ms else None
        bs_ = tk.balance_sheet
        out["roics"] = _roic_history(inc, bs_)
        out["roics_with_goodwill"] = _roic_history(inc, bs_, include_goodwill=True)
        for c in list(inc.columns)[:3]:                       # effective tax: provision ÷ pre-tax income, by year
            pt = _f(inc.loc["Pretax Income", c]) if "Pretax Income" in inc.index else None
            tp = _f(inc.loc["Tax Provision", c]) if "Tax Provision" in inc.index else None
            if pt and tp is not None and pt == pt and tp == tp and pt > 0:
                out["tax_rates"].append(round(min(TAX_EFFECTIVE_CAP, max(0.0, tp / pt)), 4))
    except Exception:
        pass
    return out


def _roic_history(inc, bs, include_goodwill: bool = False) -> List[float]:
    """After-tax return on invested capital excluding goodwill and acquired intangibles, per fiscal year (newest first):
    operating income × (1 − tax rate) ÷ (Yahoo's invested capital − cash and short-term investments − goodwill and other
    intangibles). Excluding goodwill measures the underlying business, not the premium paid for acquisitions (McKinsey,
    Valuation; Morningstar's moat work) — Linde, Salesforce or Disney look like no-moat firms with it included.
    Years without a matching balance sheet are skipped."""
    out: List[float] = []
    if bs is None or getattr(bs, "empty", True):
        return out
    for c in inc.columns:
        op = _f(inc.loc["Operating Income", c]) if "Operating Income" in inc.index else None
        tr = _f(inc.loc["Tax Rate For Calcs", c]) if "Tax Rate For Calcs" in inc.index else None
        cols = [x for x in bs.columns if abs((x - c).days) < 40]
        if op is None or op != op or not cols or "Invested Capital" not in bs.index:
            continue
        ic = _f(bs.loc["Invested Capital", cols[0]])
        cash_row = "Cash Cash Equivalents And Short Term Investments"
        cash = _f(bs.loc[cash_row, cols[0]]) if cash_row in bs.index else 0.0
        ic = (ic or 0) - (cash if cash == cash and cash else 0)
        gw_row = next((r for r in ("Goodwill And Other Intangible Assets", "Goodwill") if r in bs.index), None)
        gw = _f(bs.loc[gw_row, cols[0]]) if gw_row else None
        if not include_goodwill and gw and gw == gw and ic - gw > 0.1 * ic:   # keep a meaningful operating capital base
            ic -= gw
        if ic > 0:
            t = tr if tr is not None and tr == tr and 0 <= tr < 0.5 else 0.21
            out.append(round(op * (1 - t) / ic, 4))
    return out


def implied_mature_erp(inp: Dict[str, Any]) -> Optional[float]:
    """The market-implied mature-market ERP: the S&P 500's implied ERP less the US country premium (see
    _market_inputs), so that adding a firm's country premium gives US firms exactly the implied ERP."""
    if inp.get("erp_implied_mature") is not None:
        return inp["erp_implied_mature"]
    if inp.get("erp_implied") is None:
        return None
    return max(0.0, inp["erp_implied"] - (inp.get("us_country_premium") or 0.0))


def terminal_tax(inp: Dict[str, Any]) -> float:
    """The long-run tax rate: today's effective rate within [the 15% global minimum, the marginal rate]; the marginal
    rate when there's no effective rate."""
    marginal = inp["tax_marginal"]
    eff = inp.get("tax_effective")
    if eff is None or not math.isfinite(eff):
        return marginal
    return min(marginal, max(TAX_FLOOR_TERMINAL, eff))


EDGAR_MAX_AGE_DAYS = 550        # a TTM ending more than ~18 months ago is not today's business


def edgar_stale(as_of: Optional[str], today=None) -> bool:
    """True when the filings' latest period ended more than EDGAR_MAX_AGE_DAYS ago (an unknown date is not stale)."""
    from datetime import date
    if not as_of:
        return False
    try:
        return ((today or date.today()) - date.fromisoformat(str(as_of)[:10])).days > EDGAR_MAX_AGE_DAYS
    except ValueError:
        return False


# Country premium. "sovereign": Damodaran's default-spread-based country risk premium. "market_calibrated" (default since
# 2026-11-29): the higher of that and the home market's own implied premium (api/marketdata/market_premium.py, at most
# market_premium.MAX_EXCESS above it) — markets outside the US price higher premiums, and one US-derived premium made
# 68% of 40 large non-US companies look undervalued.
COUNTRY_PREMIUM_BASIS = "market_calibrated"


def _market_calibrated_crp(out: Dict[str, Any], sovereign_crp: float) -> float:
    from api.marketdata import market_premium
    mature = out.get("erp_implied_mature")
    if mature is None:
        return sovereign_crp
    mp = market_premium.for_country(out.get("country"), out.get("erp_implied"))
    if mp is None:
        return sovereign_crp
    used = market_premium.calibrate(mature + sovereign_crp, mp["total"])
    crp = round(max(sovereign_crp, used - mature), 4)
    out["market_premium"] = {**mp, "used_total": round(used, 4), "sovereign_total": round(mature + sovereign_crp, 4)}
    if crp > sovereign_crp:
        out["country_risk_premium"] = crp
        out["country_risk_source"] = (f"home-market implied premium: {mp['source']}; above the sovereign-based "
                                      f"{mature + sovereign_crp:.2%}" + (" (capped)" if used < mp["total"] else ""))
    return crp


def _us_company(country: Optional[str]) -> bool:
    return (country or "").strip().lower() in ("united states", "usa", "us", "united states of america")


HOME_BETA_PERIOD, HOME_BETA_FREQ, HOME_BETA_MIN_OBS = "5y", "M", 36


def home_regression_beta(symbol: str) -> Optional[Dict[str, Any]]:
    """A non-US listing's own beta against its home market's main index (5 years of monthly returns, Blume-adjusted —
    the same window as Yahoo's US betas). Yahoo's quoted beta is always against the S&P 500: for a stock that trades
    on its own market's cycle and in another currency that regression is mostly noise and pulls beta towards zero
    (Shell 0.16, Saudi Aramco 0.32, Walmex 0.30), which cut those companies' cost of equity and inflated their
    values. A foreign company's US listing (an ADR) returns None: against the S&P 500 it has the same problem, and
    against its home index the exchange rate adds noise; the industry beta is used alone."""
    from api.marketdata.countries import MAIN_INDEX, country_of_symbol
    home = country_of_symbol(symbol)
    if not home or home == "US" or home not in MAIN_INDEX:
        return None
    index, name = MAIN_INDEX[home]
    try:
        from api.marketdata import security
        b = security.beta(symbol, benchmark=index, period=HOME_BETA_PERIOD, freq=HOME_BETA_FREQ)
    except Exception:
        return None
    raw = b.get("beta")
    if raw is None or not math.isfinite(raw) or (b.get("observations") or 0) < HOME_BETA_MIN_OBS:
        return None
    return {"raw": round(raw, 3), "adjusted": round(0.67 * raw + 0.33, 3), "index": index, "observations": b["observations"],
            "source": f"{b['observations']} monthly returns against the {name} ({index})"}


def decay_weight(k: float, n: float, half_life: float, land: bool = False) -> float:
    """Share of the excess growth (g0 − g∞) left k years after the consensus years. With land=True (two-stage: the
    perpetuity starts after the explicit years) a linear correction makes it exactly 0 at year n, so growth meets
    g∞ where the terminal value takes over; the path still only falls and never goes below g∞."""
    w = 0.5 ** (k / half_life)
    if land and n > 0:
        w -= 0.5 ** (n / half_life) * min(1.0, k / n)
    return max(0.0, w)


def blend_beta(bottom_up: float, own: Optional[float], size_usd: Optional[float]) -> float:
    """The beta used: a large, heavily traded company's own (Blume-adjusted) beta is measured precisely, and its
    industry group can be a poor match (Apple in "Computers/Peripherals" with smaller hardware makers: 1.34 against its
    own 1.06), so at BETA_BLEND_MIN_CAP_USD and above the two are averaged. Smaller firms keep the bottom-up beta:
    their own regression is too noisy."""
    if own is None or not size_usd or size_usd < BETA_BLEND_MIN_CAP_USD:
        return bottom_up
    return round(0.5 * (bottom_up + own), 3)


def moat(inp: Dict[str, Any], r: float) -> Dict[str, Any]:
    """A data-driven stand-in for an economic-moat rating: how persistently the firm has earned more than its cost of
    capital. Wide — median spread ≥ 10 points and ≥ 3 in every year but the worst, over ≥ 3 years; narrow — median
    spread ≥ 2 points and above the cost of capital in ≥ 60% of years; none otherwise. ROIC excludes goodwill. Cyclicals are capped at narrow (their returns move with
    the cycle). The rating sets the length of the fade stage (MOAT_FADE_YEARS)."""
    hist = [v for v in (inp.get("roic_history") or []) if v is not None and v == v]
    vals = hist if len(hist) >= 3 else [v for v in [inp.get("roic")] + hist if v is not None and v == v]
    if not vals:
        return {"rating": "none", "fade_years": MOAT_FADE_YEARS["none"], "basis": "no return-on-capital history"}
    spreads = sorted(v - r for v in vals)
    med = spreads[len(spreads) // 2] if len(spreads) % 2 else 0.5 * (spreads[len(spreads) // 2 - 1] + spreads[len(spreads) // 2])
    above = sum(x > 0 for x in spreads) / len(spreads)
    # wide: a large median spread, and still ≥ 3 points in every year but the worst (one write-off year is forgiven)
    if med >= 0.10 and len(vals) >= 3 and spreads[1] >= 0.03:
        rating = "wide"
    elif med >= 0.02 and above >= 0.6:
        rating = "narrow"
    else:
        rating = "none"
    capped = rating == "wide" and inp.get("cyclical")
    if capped:
        rating = "narrow"
    # The returns above exclude goodwill (the underlying business). An advantage the firm paid away in acquisitions
    # isn't one its owners keep: with goodwill counted, a wide moat must still clear the cost of capital by
    # MOAT_WIDE_WITH_GOODWILL and a narrow one must clear it at all. Without this 41 of 59 US large caps rated wide —
    # Verizon, AT&T and Comcast among them (+2 to +4 points over their cost of capital once goodwill counts) (§89).
    gw = [v for v in (inp.get("roic_history_with_goodwill") or []) if v is not None and v == v]
    gw_note = ""
    if len(gw) >= 3:
        gws = sorted(v - r for v in gw)
        gmed = gws[len(gws) // 2] if len(gws) % 2 else 0.5 * (gws[len(gws) // 2 - 1] + gws[len(gws) // 2])
        if rating == "wide" and gmed < MOAT_WIDE_WITH_GOODWILL:
            rating, gw_note = "narrow", f" — narrow: {gmed:+.1%} over the cost of capital once goodwill counts"
        elif rating == "narrow" and gmed <= 0:
            rating, gw_note = "none", f" — none: {gmed:+.1%} over the cost of capital once goodwill counts"
    basis = (f"ROIC above the cost of capital ({r:.1%}) in {above:.0%} of {len(vals)} years, median spread {med:+.1%}"
             + (" — capped at narrow: cyclical returns" if capped else "") + gw_note)
    return {"rating": rating, "fade_years": MOAT_FADE_YEARS[rating], "median_spread": round(med, 4), "share_above": round(above, 2),
            "years": len(vals), "basis": basis}


def equity_risk_components(inp: Dict[str, Any], beta: float, erp: Optional[float] = None, risk_free: Optional[float] = None) -> Dict[str, Any]:
    """Decompose the legacy total-ERP input into mature MRP plus additive CRP/GRP.

    Existing API ERP controls include country risk. Deduct CRP once before beta scaling;
    governance is separately named and never silently folded into beta or counted twice.
    """
    crp = inp.get("country_risk_premium") or 0.0
    grp = inp.get("governance_risk_premium") or 0.0
    if erp is not None:
        mature = erp - crp
    elif inp.get("erp_mature") is not None and not inp.get("erp_is_total_override"):
        mature = inp["erp_mature"]
    elif inp.get("erp") is not None:
        mature = inp["erp"] - crp
    else:
        mature = ERP_FALLBACK
    rf = risk_free if risk_free is not None else inp.get("risk_free") if inp.get("risk_free") is not None else 0.04
    # Keep the archived forecast kernel self-contained for offline standard-library replay.
    for label,number,lo,hi in (("risk-free",rf,-.5,1.),("beta",beta,-1.,5.),("mature premium",mature,0.,1.),("country premium",crp,0.,1.),("governance premium",grp,0.,1.)):
        if isinstance(number,bool) or not isinstance(number,(int,float)) or not math.isfinite(number) or not lo<=number<=hi:
            raise NotFound(f"Invalid {label}")
    ke_model=rf+beta*mature+crp+grp
    result={"cost_of_equity_model":ke_model,"cost_of_equity":max(KE_FLOOR,ke_model)}
    return {"risk_free":rf,"market_risk_premium":mature,"country_risk_premium":crp,
            "governance_risk_premium":grp,"systematic_premium":beta*mature,
            "cost_of_equity_model":result["cost_of_equity_model"],"cost_of_equity":result["cost_of_equity"],
            "erp":mature+crp,"formula":"risk_free + beta × mature_market_premium + country_risk_premium + governance_risk_premium"}


def building_block_ke(inp: Dict[str, Any], beta: float) -> Dict[str, Any]:
    """Morningstar-style cost of equity: real market return + long-run inflation (the currency's, so a low-inflation
    currency gets a lower nominal rate) + a systematic-risk step by beta bucket + the country risk premium."""
    ccy = (inp.get("currency") or "USD").upper()
    infl = LT_INFLATION.get(ccy, {"EUR": 0.02, "GBP": 0.02, "JPY": 0.015, "CHF": 0.01, "CAD": 0.02, "AUD": 0.025,
                                  "HKD": 0.0225}.get(ccy, BB_INFLATION_USD))
    if ccy == "USD":
        infl = BB_INFLATION_USD
    step = next(p for cap, p in BB_SYSTEMATIC if beta <= cap)
    crp = inp.get("country_risk_premium") or 0.0
    return {"cost_of_equity": BB_REAL_RETURN + infl + step + crp + (inp.get("governance_risk_premium") or 0.0), "real_return": BB_REAL_RETURN, "inflation": infl,
            "systematic_step": step, "country_risk_premium": crp, "governance_risk_premium": inp.get("governance_risk_premium") or 0.0}


def uncertainty(sigma: Optional[float], terminal_share: Optional[float] = None) -> Dict[str, Any]:
    """Uncertainty rating from the stock's realised volatility (the market's own measure of how wide the outcomes
    are), raised one notch when over 85% of the value sits in the terminal value. Returns the rating and the
    buy / sell prices relative to fair value (Morningstar's margin-of-safety rule)."""
    if sigma is None:
        rating = "medium"
    else:
        # bands set so most large caps (20–35% volatility) are "medium", as in Morningstar's own coverage
        rating = "low" if sigma < 0.20 else "medium" if sigma < 0.35 else "high" if sigma < 0.50 else "very high" if sigma < 0.75 else "extreme"
    order = list(UNCERTAINTY_DISCOUNT)
    if terminal_share is not None and terminal_share > 0.85 and rating != "extreme":
        rating = order[order.index(rating) + 1]
    d = UNCERTAINTY_DISCOUNT[rating]
    # nearest 5 points, halves up (low: 1.225 → 1.25, as Morningstar publishes)
    sell = 1 / (1 - d) if rating == "extreme" else math.floor((0.5 * (1 + d) + 0.5 / (1 - d)) * 20 + 0.5 + 1e-9) / 20
    return {"rating": rating, "buy_below": round(1 - d, 2), "sell_above": round(sell, 2), "volatility": sigma}


def _valuation_usd(inp, amount, currency):
    if "snapshot_fx" in inp:
        rate = inp["snapshot_fx"].get(currency)
        return amount * rate if amount is not None and rate is not None else None
    return to_usd(amount, currency)


def wacc(inp: Dict[str, Any], beta: Optional[float] = None, erp: Optional[float] = ERP_DEFAULT, include_leases: bool = False,
         ke_method: Optional[str] = None) -> Dict[str, Any]:
    """Cost of capital: cost of equity (CAPM: risk-free + β × ERP, or Morningstar's building blocks), after-tax cost
    of debt and their market-value weights, optionally with leases as debt.
    """
    rf = inp.get("risk_free") if inp.get("risk_free") is not None else 0.04
    b = beta if beta is not None else (inp.get("beta") if inp.get("beta") is not None else 1.0)
    risk = equity_risk_components(inp, b, erp)
    erp = risk["erp"]
    method = ke_method or KE_METHOD
    bb = building_block_ke(inp, b) if method == "building_block" else None
    ke_model = bb["cost_of_equity"] if bb else risk["cost_of_equity_model"]
    ke = max(ke_model, KE_FLOOR)
    debt = (inp.get("debt") or 0) + ((inp.get("leases") or 0) if include_leases else 0)
    # Equity at market value; convert to the financial-statement currency if needed
    mcap = inp.get("market_cap")
    if mcap and inp.get("price_currency") and inp.get("currency") and inp["price_currency"] != inp["currency"]:
        usd = _valuation_usd(inp, mcap, inp["price_currency"])
        per_fin = _valuation_usd(inp, 1.0, inp["currency"])
        mcap = usd / per_fin if usd and per_fin else None
    # A missing market cap is not the same fact as "no equity". E=0 collapses WACC to the
    # after-tax cost of debt, which measured +121% to +132% on fair value across terminal growth
    # of 2.0-3.5% on the base fixture; only an incidental g>=WACC guard stopped it at 4.0%. The
    # currency conversion above can also null this out when to_usd fails, so a rate-limited FX
    # feed used to arrive here as a missing number rather than an error. Raise like the revenue
    # and share-count guards in value() instead of weighting the cost of equity by zero.
    if not mcap or mcap <= 0:
        raise NotFound("Market capitalisation unavailable — cannot weight the cost of equity against debt.")
    E, D = mcap, debt
    kd_after = inp["cost_of_debt"] * (1 - inp["tax_marginal"])
    # E > 0 is guaranteed above, so the total is never zero and the weights are always defined.
    w = (E * ke + D * kd_after) / (E + D)
    return {"wacc": w, "cost_of_equity": ke, "cost_of_equity_model": ke_model, "ke_floored": ke > ke_model + 1e-12,
            "ke_method": method, "building_blocks": bb, "risk_components": risk,
            "market_risk_premium":risk["market_risk_premium"], "country_risk_premium":risk["country_risk_premium"], "governance_risk_premium":risk["governance_risk_premium"],
            "cost_of_debt_after_tax": kd_after, "beta": b, "erp": erp, "risk_free": rf,
            "weight_equity": E / (E + D), "weight_debt": D / (E + D)}


def value(inp: Dict[str, Any], growth: Optional[float] = None, terminal_growth: Optional[float] = None, years: Optional[int] = None,
          target_margin: Optional[float] = None, sales_to_capital: Optional[float] = None, ronic: Optional[float] = None,
          discount: Optional[float] = None, beta: Optional[float] = None, erp: Optional[float] = ERP_DEFAULT, tax: Optional[float] = None,
          include_leases: bool = False, mid_year: bool = True, method: Optional[str] = None, fade_years: Optional[int] = None,
          ke_method: Optional[str] = None, working_capital_ratio: Optional[float] = None,
          discount_shift: float = 0.0) -> Dict[str, Any]:
    """A discounted cash-flow valuation of the firm (FCFF at WACC, mid-year by default).

    `discount_shift` moves the whole discount-rate path (today's WACC and the long-run rate) by the same amount; the
    sensitivity grid uses it so that its centre cell is exactly the headline valuation.

    three_stage (default, Morningstar's structure): `years` explicit years (default 5) of revenue growth, margins
    converging to target, tax and reinvestment; then a fade stage of `fade_years` (default from the moat rating:
    1 / 10 / 15) in which growth keeps fading and the return on new capital moves from today's ROIC to the cost of
    capital, reinvestment = growth ÷ RONIC; then perpetuity with RONIC = WACC (growth adds no value) unless `ronic`
    is set. two_stage (Damodaran): `years` explicit years (default 10), then g∞ with a RONIC (default: half of
    today's excess return persists).

    Returns:
        The per-share value, the projection, the WACC breakdown and the assumptions used.
    """
    method = method or VALUATION_METHOD
    three = method == "three_stage"
    if years is None:
        years = EXPLICIT_YEARS if three else 10
    rev0, ebit0 = inp.get("revenue"), inp.get("ebit")
    if not rev0 or ebit0 is None:
        raise NotFound("Revenue or operating profit is unavailable for an operating-company DCF. Verify the statements and "
                       "model suitability: a pre-revenue business needs explicit funding and milestone assumptions; banks and "
                       "holding companies may need excess-return or asset-based valuation. ETFs, indices, currencies and "
                       "commodities are not operating companies; use DES, GP or COMP for those instruments.")
    shares = inp.get("shares")
    if not shares or shares <= 0:
        raise NotFound("Share count unavailable.")
    # `not x` and `x <= 0` are both False for NaN, so the two guards above let a non-finite input
    # through to a reported per_share of nan. inputs() rejects non-finite values on the live
    # ingestion path, but value() is public and also called directly by operating_scenarios,
    # market_views, expectations and model_archive.replay_forecast, none of which re-validate.
    for label, number in (("revenue", rev0), ("operating profit", ebit0), ("share count", shares)):
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
            raise NotFound(f"Invalid {label}")
    if not 3 <= years <= 30:
        raise NotFound("Use 3–30 projection years.")
    w = wacc(inp, beta, erp, include_leases, ke_method)
    r = discount if discount is not None else w["wacc"]
    rf = inp.get("risk_free") if inp.get("risk_free") is not None else 0.04
    g0 = inp["growth"] if growth is None else growth                     # years 2–3 (or 1–3 when set by hand)
    g1 = (inp.get("growth_y1", g0) if growth is None else growth)
    gT = terminal_growth if terminal_growth is not None else fcff_terminal_growth(inp)
    hg = min(HIGH_GROWTH_YEARS, years - 1)
    # Stable-growth cost of capital (Damodaran): a mature firm's beta drifts toward the market's,
    # so the terminal beta is bounded to 0.8–1.2, and the rate moves linearly from today's WACC
    # to it over the fade years. An explicit discount-rate override keeps one rate throughout.
    if discount is not None:
        rT, beta_T = r, None
    else:
        beta_T = min(1.2, max(0.8, w["beta"]))
        ke_T = building_block_ke(inp, beta_T)["cost_of_equity"] if w["ke_method"] == "building_block" else equity_risk_components(inp, beta_T, w["erp"])["cost_of_equity_model"]
        ke_T = max(ke_T, KE_FLOOR)
        rT = w["weight_equity"] * ke_T + w["weight_debt"] * w["cost_of_debt_after_tax"]
    if discount_shift and discount is None:
        r, rT = r + discount_shift, rT + discount_shift
    if rT - gT < 0.005:
        raise NotFound(f"Terminal growth ({gT:.2%}) must be at least 0.5 points below the long-run discount rate ({rT:.2%}) — "
                       "otherwise the terminal value explodes. Lower the terminal growth or raise the discount rate.")
    m0 = inp.get("margin_normalized") or ebit0 / rev0
    mT = (inp.get("target_margin_default") if inp.get("target_margin_default") is not None else m0) if target_margin is None else target_margin
    stc = sales_to_capital or inp["sales_to_capital"]
    t_now = tax if tax is not None else (inp.get("tax_effective") if inp.get("tax_effective") is not None else inp["tax_marginal"])
    t_term = terminal_tax(inp) if tax is None else tax
    # Default RONIC: half of today's excess return persists (between WACC and current ROIC,
    # capped at 30%). RONIC = WACC (McKinsey's no-moat case) is available as an input.
    roic = inp.get("roic")
    cyclical = inp.get("cyclical", (inp.get("industry_benchmark") or {}).get("industry") in CYCLICAL)
    # Commodity and cyclical businesses earn their cost of capital on new investment over a cycle (McKinsey,
    # Damodaran): no excess return in perpetuity. Others keep half of today's excess return (capped at 30%).
    default_ron = rT if (cyclical or three) else (min(0.30, rT + 0.5 * (roic - rT)) if roic is not None and roic > rT else rT)
    ron = default_ron if ronic is None else ronic
    # the fade stage (three-stage only): its length from the moat, RONIC from today's ROIC to the cost of capital
    mo = moat(inp, rT) if three else None
    n_fade = (fade_years if fade_years is not None else mo["fade_years"]) if three else 0
    # the fade starts from the firm's typical return on organic investment: the median ROIC ex goodwill of recent
    # years (Morningstar's "average RONIC"), else today's ROIC
    ron0 = rT
    rh = sorted(v for v in (inp.get("roic_history") or []) if v is not None and v == v)
    ron_base = (rh[len(rh) // 2] if len(rh) % 2 else 0.5 * (rh[len(rh) // 2 - 1] + rh[len(rh) // 2])) if len(rh) >= 3 else roic
    if three and ron_base is not None:
        ron0 = min(RONIC_FADE_CAP, ron_base) if ron_base > rT else max(ron_base, 0.5 * rT)
    # growth and the discount rate reach their long-run levels by the end of the explicit stage (GROWTH_FADE "explicit",
    # Morningstar: stage II uses a modest average growth) or of the fade stage ("fade")
    horizon = years + (n_fade if GROWTH_FADE == "fade" else 0)
    if ron <= max(0.0, gT):
        raise NotFound(f"Return on new capital ({ron:.2%}) must exceed terminal growth ({gT:.2%}): growing faster than the "
                       "return on reinvestment would need more than 100% of profits reinvested, forever.")

    # the firm's actual net capital spending per unit of revenue anchors the first years' reinvestment
    anchor = inp.get("reinvestment_to_revenue")
    if anchor is None:
        anchor = inp.get("net_capex_to_revenue")
    if anchor is not None and anchor < 0:
        anchor = 0.0                                                         # depreciation above capex: not a source of cash
    wc_ratio = working_capital_ratio if working_capital_ratio is not None else (inp.get("working_capital_to_sales") if WORKING_CAPITAL_FORECAST else None)
    if wc_ratio is not None and (not math.isfinite(wc_ratio) or not -1 <= wc_ratio <= 1):
        raise NotFound("Working-capital/revenue ratio must be finite and between -1 and 1.")
    if working_capital_ratio is not None and sales_to_capital is not None:
        raise NotFound("Use a working-capital ratio with the net-capex anchor, or an aggregate sales-to-capital override, not both.")
    if sales_to_capital is not None:
        wc_ratio = None
    if working_capital_ratio is not None and anchor is None:
        raise NotFound("An explicit working-capital ratio needs matched net-capex data to avoid double-counting sales-to-capital reinvestment.")
    rows: List[Dict[str, Any]] = []
    rev, pv_sum, cum = rev0, 0.0, 1.0
    step = inp.get("growth_step_y2") if growth is None else None
    for y in range(1, years + 1):
        if y == 1:
            g = g1
        elif y == 2 and step is not None:
            g = step                                                         # a one-off step (see inputs())
        elif y <= hg:
            g = g0
        elif GROWTH_HALF_LIFE and (three or GROWTH_DECAY_TWO_STAGE):        # exponential decay toward g∞
            g = gT + (g0 - gT) * decay_weight(y - hg, horizon - hg, GROWTH_HALF_LIFE, land=not three)
        else:                                                               # linear fade to g∞ by the end of the fade
            g = g0 + (gT - g0) * (y - hg) / (horizon - hg)
        fade = inp.get("margin_fade_years") if target_margin is None else None
        m = m0 + (mT - m0) * min(1.0, y / fade) if fade else m0 + (mT - m0) * (y / years)
        tx = t_now + (t_term - t_now) * (y / years)
        new_rev = rev * (1 + g)
        ebit = new_rev * m
        nopat = ebit * (1 - tx) if ebit > 0 else ebit                       # no tax shield modelled on losses
        reinvest = (new_rev - rev) / stc
        ratio_reinvestment = reinvest
        anchor_weight = 0.0
        if anchor is not None and y <= REINVEST_ANCHOR_YEARS and sales_to_capital is None:
            w_a = 1 - (y - 1) / REINVEST_ANCHOR_YEARS             # 1 in year 1 → 0.2 in year 5 → the ratio rule after
            anchor_weight = w_a
            reinvest = w_a * (anchor * new_rev + (wc_ratio or 0.0) * (new_rev - rev)) + (1 - w_a) * reinvest
        fcff = nopat - reinvest
        r_y = r if y <= hg else r + (rT - r) * (y - hg) / (horizon - hg)
        df = cum / (1 + r_y) ** (0.5 if mid_year else 1.0)
        cum /= (1 + r_y)
        pv_sum += fcff * df
        rows.append({"year": y, "stage": "explicit", "growth": g, "revenue": new_rev, "margin": m, "ebit": ebit, "tax_rate": tx, "nopat": nopat,
                     "reinvestment": reinvest, "fcff": fcff, "discount_rate": r_y, "discount_factor": df, "pv": fcff * df})
        # Value-driver identity: new NOPAT divided by the investment that supports it.
        previous_nopat = ebit0 * (1 - t_now) if y == 1 and ebit0 > 0 else (ebit0 if y == 1 else rows[-2]["nopat"])
        rows[-1].update(modeled_tax=ebit-nopat, ratio_reinvestment=ratio_reinvestment,
                        anchor_weight=anchor_weight, anchored_reinvestment=anchor_weight * (anchor or 0.0) * new_rev,
                        working_capital_investment=anchor_weight * (wc_ratio or 0.0) * (new_rev - rev),
                        incremental_return=(nopat-previous_nopat)/reinvest if reinvest > 0 else None)
        rev = new_rev
    # Stage II (fade): value-driver cash flows — NOPAT grows at the fading rate, reinvestment = growth ÷ RONIC.
    nopat = rows[-1]["nopat"]
    for k in range(1, n_fade + 1):
        y = years + k
        if GROWTH_HALF_LIFE and y > hg:
            g = gT + (g0 - gT) * 0.5 ** ((y - hg) / GROWTH_HALF_LIFE)
        else:
            g = (g0 + (gT - g0) * min(1.0, (y - hg) / (horizon - hg))) if y > hg else g0
        ron_k = rT + (ron0 - rT) * (1 - k / n_fade) ** RONIC_FADE_SHAPE   # 1 = linear; < 1 holds excess returns longer
        new_rev = rev * (1 + g)
        if nopat > 0:
            nopat = nopat * (1 + g)
            reinvest = nopat * min(0.95, g / ron_k)
        else:                                                               # a loss-maker: the target margin, sales-to-capital reinvestment
            nopat = new_rev * mT * (1 - t_term)
            reinvest = (new_rev - rev) / stc
        fcff = nopat - reinvest
        r_y = r + (rT - r) * min(1.0, (y - hg) / (horizon - hg)) if y > hg else r
        df = cum / (1 + r_y) ** (0.5 if mid_year else 1.0)
        cum /= (1 + r_y)
        pv_sum += fcff * df
        rows.append({"year": y, "stage": "fade", "growth": g, "revenue": new_rev, "margin": nopat / (1 - t_term) / new_rev if new_rev else None,
                     "ebit": nopat / (1 - t_term), "tax_rate": t_term, "nopat": nopat, "ronic": ron_k, "reinvestment": reinvest,
                     "fcff": fcff, "discount_rate": r_y, "discount_factor": df, "pv": fcff * df})
        rev = new_rev
    last = rows[-1]
    nopat_next = (last["nopat"] * (1 + gT) if three and last["nopat"] > 0
                  else last["revenue"] * (1 + gT) * mT * (1 - t_term))
    fcff_next = nopat_next * (1 - gT / ron)
    tv = fcff_next / (rT - gT)
    tv_df = cum * ((1 + rT) ** 0.5 if mid_year else 1.0)                    # mid-year consistent with the flows
    pv_tv = tv * tv_df
    ev = pv_sum + pv_tv
    debt = (inp.get("debt") or 0) + ((inp.get("leases") or 0) if include_leases else 0)
    eq = ev - debt + (inp.get("cash") or 0) + (inp.get("investments") or 0) - (inp.get("minority_interest") or 0)
    equity_negative = eq < 0
    eq_raw = eq
    if equity_negative:
        eq = 0.0           # limited liability: shareholders can't lose more than their stake
    per_share = eq / shares
    price = inp.get("price")
    per_share_fin = per_share
    quote_factor = 1.0
    if inp.get("currency") != inp.get("price_currency"):
        # Reports in one currency, trades in another (or as an ADR): scale by market cap so the
        # value per share is in the trading currency and units (pence, ADR ratios) are right.
        mc = inp.get("market_cap")
        usd_per_unit = _valuation_usd(inp, 1.0, inp.get("currency"))
        mc_usd = _valuation_usd(inp, mc, inp.get("price_currency")) if mc else None
        quote_factor = price * shares * usd_per_unit / mc_usd if all(
            x is not None and math.isfinite(x) and x > 0 for x in (price, usd_per_unit, mc_usd)
        ) else None
        per_share = per_share_fin * quote_factor if quote_factor is not None else None
        if per_share is None:
            price = None
    checks = []
    missing_bridge = [label for key, label in (("debt", "debt"), ("cash", "cash"),
                      ("investments", "non-operating investments"), ("minority_interest", "minority interest"))
                      if inp.get(key) is None]
    if missing_bridge:
        checks.append("Equity bridge assumes zero for unavailable inputs: " + ", ".join(missing_bridge) + ".")
    if gT > rf + 1e-9:
        checks.append(f"Terminal growth {gT:.1%} is above the risk-free rate {rf:.1%} — no company can outgrow the economy forever (Damodaran).")
    if w.get("ke_floored"):
        checks.append(f"Cost of equity floored at {KE_FLOOR:.0%}: the local risk-free rate ({rf:.2%}) would give only "
                      f"{w['cost_of_equity_model']:.1%}, a return no equity investor accepts.")
    if ev > 0 and pv_tv > ev:
        checks.append("The next ten years' cash flows are negative in present value (heavy reinvestment): all of the value, and more, "
                      "sits in the terminal value — treat the result as highly uncertain.")
    elif ev > 0 and pv_tv / ev > 0.8:
        checks.append(f"{pv_tv / ev:.0%} of the value is in the terminal value — the answer depends mostly on the long run.")
    if equity_negative:
        checks.insert(0, f"The operating business is worth less than its debt (equity {eq_raw / 1e6:,.0f}m before the floor): on these "
                         "assumptions the shares are worth only their option value on a turnaround — shown as 0.")
    if inp.get("margin_note"):
        checks.append(inp["margin_note"] + ".")
    multiple = rows[-1]["revenue"] / rev0 if rev0 and rev0 > 0 else None
    if multiple is not None and multiple >= REVENUE_MULTIPLE_WARN:
        checks.append(f"The forecast has revenue growing {multiple:.1f}× in {years} years — very few companies of this size have done "
                      "that (Mauboussin's base rates); the value rests on analysts' near-term growth persisting.")
    for key in ("currency_note", "estimate_currency_note"):
        if inp.get(key):
            checks.append(inp[key])
    if inp.get("growth_note"):
        checks.append(inp["growth_note"])
    if ebit0 <= 0 and not inp.get("margin_normalized"):
        checks.append("Operating income is negative today: the value rests on the margin reaching your target.")
    if ron < rT:
        checks.append("RONIC below WACC means growth destroys value in the terminal period.")
    if inp.get("currency") != inp.get("price_currency"):
        checks.append(f"Financials are in {inp.get('currency')}, the shares trade in {inp.get('price_currency')}: the value is converted "
                      f"at today's exchange rate ({per_share_fin:,.2f} {inp.get('currency')} per reported share)." if price else
                      f"Financials are in {inp.get('currency')} but the shares trade in {inp.get('price_currency')}, and no exchange rate was available.")
    if inp.get("is_financial"):
        checks.insert(0, "Financial firm: for banks and insurers debt is raw material, not financing, so an FCFF model is not "
                         "meaningful — use dividend or excess-return (book value × (ROE − cost of equity)) models instead.")
    if w["weight_debt"] > 0.5 and not inp.get("is_financial"):
        checks.append(f"Debt is {w['weight_debt']:.0%} of capital — if it funds a captive finance arm (e.g. car loans), "
                      "value that arm separately; mixing it into FCFF overstates the operating business.")
    if not inp.get("risk_free_matched", True):
        checks.append(f"No government yield in {inp.get('currency')} is available, so the US rate is used — the discount rate "
                      "should be in the currency of the cash flows (adjust it for the inflation difference).")
    if (inp.get("leases") or 0) > 0 and not include_leases:
        checks.append("Operating leases are excluded from debt (enable them for a lease-adjusted value, as Damodaran does).")
    nonop = (inp.get("cash") or 0) + (inp.get("investments") or 0)
    if eq > 0 and nonop > 0.35 * eq:
        checks.append(f"Cash and stakes in other companies are {nonop / eq:.0%} of the equity value"
                      + (" — with a captive finance arm, part of them back its loan book rather than being free to shareholders"
                         if inp.get("captive_finance_receivables") else "")
                      + "; markets usually discount cross-holdings and trapped cash, so treat this part of the value with care.")
    roic_now = inp.get("roic")
    bridge = {"enterprise_value": ev, "debt": -debt, "cash": inp.get("cash") or 0, "investments": inp.get("investments") or 0,
              "minority_interest": -(inp.get("minority_interest") or 0), "equity_value": eq,
              "captive_finance_excluded": inp.get("captive_finance_receivables")}
    # Backstop. A NaN in growth or sales_to_capital propagates through the projection and the
    # terminal value without tripping any comparison on the way, so check the results rather than
    # every input. None is legitimate — the currency conversion above sets per_share to None when
    # the trading-currency market cap is unavailable — but a non-finite number is never a valuation.
    for label, number in (("per_share", per_share), ("per_share_reporting_ccy", per_share_fin),
                          ("enterprise_value", ev), ("equity_value", eq)):
        if number is not None and not math.isfinite(number):
            raise NotFound(f"Valuation produced a non-finite {label}; an input was missing or non-finite.")
    return {"model": "fcff", "quote_factor": quote_factor, "per_share": per_share, "per_share_reporting_ccy": per_share_fin, "bridge": bridge, "equity_negative": equity_negative, "upside": (per_share / price - 1) if price and not equity_negative else None, "enterprise_value": ev, "equity_value": eq,
            "pv_explicit": pv_sum, "pv_terminal": pv_tv, "terminal_share": pv_tv / ev if ev > 0 else None, "terminal_value": tv,
            "terminal_fcff": fcff_next, "terminal_reinvestment_rate": gT / ron,
            "implied_ev_ebit_exit": tv / (nopat_next / (1 - t_term)) if nopat_next > 0 else None,
            "method": method, "moat": mo,
            "assumptions": {"method": method, "fade_years": n_fade, "ronic_fade_start": ron0 if three else None,
                            "ronic_fade_shape": RONIC_FADE_SHAPE, "growth_half_life": GROWTH_HALF_LIFE if (three or GROWTH_DECAY_TWO_STAGE) else None,
                            "moat": mo["rating"] if mo else None, "growth": g0, "growth_y1": g1, "growth_step_y2": step, "high_growth_years": hg, "terminal_growth": gT, "years": years, "margin_now": m0, "target_margin": mT,
                            "sales_to_capital": stc, "net_capex_to_revenue": max(0.0, inp["net_capex_to_revenue"]) if inp.get("net_capex_to_revenue") is not None else None,
                            "reinvestment_to_revenue": anchor, "working_capital_ratio": wc_ratio, "working_capital_source": inp.get("working_capital_source"), "margin_fade_years": (inp.get("margin_fade_years") if target_margin is None else None), "reinvestment_source": inp.get("reinvestment_source", "net-capex anchor; working capital unavailable"), "reinvestment_anchor_years": REINVEST_ANCHOR_YEARS if anchor is not None and sales_to_capital is None else None,
                            "ronic": ron, "discount": r, "discount_terminal": rT, "beta_terminal": beta_T, "tax_now": t_now, "tax_terminal": t_term,
                            "mid_year": mid_year, "include_leases": include_leases, "roic_now": roic_now},
            "wacc": w, "net_debt": debt - (inp.get("cash") or 0), "projection": rows, "checks": checks, "price": price}


def directional_inputs(base, proposed, view, overrides):
    """Keep the combined operating thesis if directional; otherwise compare single-driver cases."""
    reference = value(base, **overrides)
    sign = 1 if view == "bullish" else -1
    def change(inputs):
        return sign * (value(inputs, **overrides)["equity_value"] - reference["equity_value"])

    if change(proposed) > 0:
        return proposed, reference
    choices = [(0, {**base, "analyst_view": view}, "base operating assumptions")]
    for keys, description in (
        (("target_margin_default", "target_margin_source"), "target margin only"),
        (("growth", "growth_y1", "growth_source"), "revenue growth only"),
    ):
        candidate = {**base, "analyst_view": view}
        candidate.update({key: proposed[key] for key in keys if key in proposed})
        choices.append((change(candidate), candidate, description))
    movement, selected, description = max(choices, key=lambda choice: choice[0])
    selected["analyst_view_note"] = (
        f"Applied {description} because the combined preset did not move equity value in the selected direction."
        if movement > 0 else "Fair value equals Base. The available operating shifts and current overrides produce no directional change."
    )
    return selected, reference


LR_REAL_GROWTH_FALLBACK = 0.02   # conservative potential real growth for a currency without a configured ceiling


def lr_nominal_growth(currency: Optional[str]) -> Optional[float]:
    """The currency's long-run nominal growth ceiling: the configured value; for a currency pegged to the dollar the
    US value (its rates and inflation follow the Fed's); otherwise its long-run inflation (LT_INFLATION) plus a
    conservative 2% real growth. None only when nothing is known about the currency."""
    ccy = (currency or "USD").upper()
    if ccy in LR_NOMINAL_GROWTH:
        return LR_NOMINAL_GROWTH[ccy]
    if ccy in PEGGED_USD:
        return LR_NOMINAL_GROWTH["USD"]
    if ccy in LT_INFLATION:
        return round((1 + LT_INFLATION[ccy]) * (1 + LR_REAL_GROWTH_FALLBACK) - 1, 4)
    return None


def default_terminal_growth(inp: Dict[str, Any]) -> float:
    """Perpetual growth: the risk-free rate (Damodaran), capped under TERMINAL_RULE "gdp" at the currency's long-run
    nominal GDP growth — never negative."""
    rf = max(0.0, inp.get("risk_free") if inp.get("risk_free") is not None else 0.04)
    if TERMINAL_RULE == "gdp":
        cap = lr_nominal_growth(inp.get("currency"))
        if cap is not None:
            return min(rf, cap)
    return rf


TERMINAL_CEILING_FOR_SLOW_GROWERS = True   # the user's choice, 1 Dec 2026 (docs/UPGRADE_ROUND_2026-11-23.md §86–87)


def fcff_terminal_growth(inp: Dict[str, Any]) -> float:
    """Perpetual growth for the cash-flow model. The economy's long-run nominal growth (default_terminal_growth) is a
    ceiling, not a target: a firm whose consensus growth for years 2–3 is below it is held at that growth, never below
    the currency's long-run inflation (flat in real terms), instead of being faded up to the economy's rate — Verizon's
    path rose from 1.9% to 4.0% and AT&T's from 0% to 4%, an acceleration nobody forecast.

    Measured on 59 US large caps: mean gap to price 37.1% → 34.0%; slow growers the model overvalued came closer
    (Verizon +85% → +48%, Comcast +131% → +88%), but staples and large retailers it already undervalued went further
    (Colgate −32% → −49%, McDonald's +7% → −23%)."""
    base = default_terminal_growth(inp)
    g = inp.get("growth")
    if not TERMINAL_CEILING_FOR_SLOW_GROWERS or g is None or g >= base:
        return base
    infl = LT_INFLATION.get(inp.get("currency") or "USD", LT_INFLATION["USD"])
    return max(min(infl, base), min(base, g))


def implied_discount(inp: Dict[str, Any], **kw) -> Optional[float]:
    """Flat WACC implied by price, holding captured FCFF and terminal FCFF fixed.

    Previously, re-running value() at every trial rate also changed terminal RONIC
    and reinvestment. That was a joint operating/risk solve, not pure implied WACC.
    """
    from api.marketdata.dcf_scenarios import price_cashflows, solve_bounded
    try:
        captured=value(inp,**kw)
        price=captured.get("price")
        if price is None or price<=0:return None
        reporting=captured.get("per_share_reporting_ccy")
        if inp.get("currency")==inp.get("price_currency"):
            factor=1.0
        elif reporting and reporting>0 and captured.get("per_share") is not None:
            factor=captured["per_share"]/reporting
        else:return None
        shares=inp["shares"];a=captured["assumptions"];g=a["terminal_growth"]
        debt=(inp.get("debt") or 0)+((inp.get("leases") or 0) if kw.get("include_leases") else 0)
        net_debt=debt-(inp.get("cash") or 0)
        other=(inp.get("investments") or 0)-(inp.get("minority_interest") or 0)
        cf=[r["fcff"] for r in captured["projection"]]
        def gap(rate):
            return price_cashflows(cf,captured["terminal_fcff"],rate,g,shares,net_debt,other,a.get("mid_year",True))["per_share"]*factor-price
        result=solve_bounded(gap,max(.0001,g+.0050001),.60,tolerance=max(1e-8,price*1e-10))
        return result["value"]
    except (NotFound,ValueError,TypeError,KeyError):
        return None


def reverse_bound(inp: Dict[str, Any], **kw) -> Optional[str]:
    """When reverse() finds no root: 'below' if even −60% growth is worth more than the price,
    'above' if even +150% growth is worth less."""
    try:
        lo, hi = value(inp, growth=-0.6, **kw), value(inp, growth=1.5, **kw)
    except NotFound:
        return None
    if lo["per_share"] is None or hi["per_share"] is None:
        return None
    return "below" if lo["per_share"] > lo["price"] else "above" if hi["per_share"] < hi["price"] else None


def reverse(inp: Dict[str, Any], **kw) -> Optional[float]:
    """Initial revenue growth g₀ at which the model value equals today's price (bisection)."""
    price = inp.get("price")
    if not price:
        return None
    lo, hi = -0.6, 1.5
    def f(g):
        v = value(inp, growth=g, **kw)
        if v["per_share"] is None:
            raise NotFound("no comparable price")
        return v["per_share"] - v["price"]
    try:
        flo, fhi = f(lo), f(hi)
    except NotFound:
        return None
    if flo * fhi > 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        try:
            fm = f(mid)
        except NotFound:
            return None
        if (fm > 0) == (fhi > 0):
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def sensitivity(inp: Dict[str, Any], base: Dict[str, Any], **kw) -> Dict[str, Any]:
    """Value per share over a grid of WACC and terminal growth.

    Without a hand-set discount rate, each row shifts the model's whole discount-rate path (today's WACC fading to the
    long-run rate) by the row's offset, so the centre cell reproduces the headline value; a hand-set rate is varied
    as one rate, as the headline then uses it."""
    a = base["assumptions"]
    shifts = (-0.02, -0.01, 0, 0.01, 0.02)
    rs = [round(a["discount"] + d, 4) for d in shifts]
    gs = [round(a["terminal_growth"] + d, 4) for d in (-0.01, -0.005, 0, 0.005, 0.01)]
    flat = kw.get("discount") is not None
    grid = []
    for r, d in zip(rs, shifts):
        row = []
        for g in gs:
            try:
                args = {**kw, "discount": r} if flat else {**kw, "discount_shift": d}
                row.append(value(inp, **{**args, "terminal_growth": g})["per_share"] if r > g else None)
            except NotFound:
                row.append(None)
        grid.append(row)
    ms = [round(a["target_margin"] + d, 4) for d in (-0.05, -0.025, 0, 0.025, 0.05)]
    g0s = [round(a["growth"] + d, 4) for d in (-0.05, -0.025, 0, 0.025, 0.05)]
    grid2 = []
    for m in ms:
        row = []
        for g in g0s:
            try:
                row.append(value(inp, **{**kw, "target_margin": m, "growth": g})["per_share"])
            except NotFound:
                row.append(None)
        grid2.append(row)
    return {"discount_rates": rs, "terminal_growth": gs, "per_share": grid,
            "discount_basis": ("one discount rate (set by hand)" if flat else
                               "rows shift today's WACC and the long-run rate together; the label is today's rate"),
            "target_margins": ms, "growth_rates": g0s, "per_share_growth_margin": grid2}



# ── Banks and insurers: excess-return model (Damodaran) ──────────────────────
def value_financial(inp: Dict[str, Any], years: int = 10, roe: Optional[float] = None, terminal_roe: Optional[float] = None,
                    payout: Optional[float] = None, terminal_growth: Optional[float] = None, beta: Optional[float] = None,
                    erp: Optional[float] = ERP_DEFAULT, discount: Optional[float] = None, **_ignored) -> Dict[str, Any]:
    """Equity = book value + PV of future excess returns, (ROE − cost of equity) × book value.
    For banks and insurers debt is raw material, not financing, so FCFF and WACC don't apply."""
    bv0, ni = inp.get("equity_book"), inp.get("net_income")
    if not bv0 or bv0 <= 0 or ni is None:
        raise NotFound("Book equity and net income are needed for the excess-return model (not available).")
    shares = inp.get("shares")
    if not shares or shares <= 0:
        raise NotFound("Share count unavailable.")
    if not 3 <= years <= 30:
        raise NotFound("Use 3–30 projection years.")
    rf = inp.get("risk_free") if inp.get("risk_free") is not None else 0.04
    b = beta if beta is not None else (inp.get("beta") if inp.get("beta") is not None else 1.0)
    e = erp if erp is not None else (inp.get("erp") if inp.get("erp") is not None else ERP_FALLBACK)
    risk = equity_risk_components(inp, b, e)
    ke_floored = discount is None and risk["cost_of_equity_model"] < KE_FLOOR
    ke = discount if discount is not None else risk["cost_of_equity"]
    roe0 = roe if roe is not None else min(0.40, max(-0.10, ni / bv0))
    # stable ROE: half of today's excess return persists (as for RONIC in the FCFF model)
    roeT = terminal_roe if terminal_roe is not None else (ke + 0.5 * (roe0 - ke) if roe0 > ke else roe0 + 0.5 * (ke - roe0))
    g = max(0.0, min(default_terminal_growth(inp), ke - 0.01)) if terminal_growth is None else terminal_growth
    if terminal_roe is None and roeT <= g + 0.005:
        roeT = max(ke, g + 0.01)          # a weak franchise reverts to earning its cost of equity, not to shrinking forever
    if ke - g < 0.005:
        raise NotFound(f"Terminal growth ({g:.2%}) must be at least 0.5 points below the cost of equity ({ke:.2%}).")
    if roeT <= g:
        raise NotFound(f"Stable ROE ({roeT:.2%}) must exceed terminal growth ({g:.2%}).")
    p0 = payout if payout is not None else (inp.get("payout_ratio") if inp.get("payout_ratio") is not None else 0.4)
    pT = 1 - g / roeT                                        # payout consistent with stable growth
    rows, bv, pv_sum = [], bv0, 0.0
    for y in range(1, years + 1):
        f = y / years
        r_y = roe0 + (roeT - roe0) * f
        p_y = p0 + (pT - p0) * f
        excess = (r_y - ke) * bv
        df = 1 / (1 + ke) ** y
        pv_sum += excess * df
        ni_y = r_y * bv
        new_bv = bv + ni_y * (1 - p_y)
        rows.append({"year": y, "roe": r_y, "book_value_start": bv, "net_income": ni_y, "payout": p_y, "dividends": ni_y * p_y,
                     "excess_return": excess, "discount_factor": df, "pv": excess * df, "book_growth": new_bv / bv - 1 if bv else None})
        bv = new_bv
    tv = (roeT - ke) * bv / (ke - g)
    pv_tv = tv / (1 + ke) ** years
    eq = bv0 + pv_sum + pv_tv
    equity_negative = eq < 0
    eq = max(0.0, eq)
    per_share_fin = eq / shares
    price, per_share = inp.get("price"), per_share_fin
    if inp.get("currency") != inp.get("price_currency"):
        mc = inp.get("market_cap")
        eq_usd, mc_usd = _valuation_usd(inp, eq, inp.get("currency")), (_valuation_usd(inp, mc, inp.get("price_currency")) if mc else None)
        per_share = price * eq_usd / mc_usd if price and eq_usd is not None and mc_usd else None
    checks = ["Bank / insurer: valued with Damodaran's excess-return model — book equity plus the present value of returns above "
              "the cost of equity — because debt is a raw material for financial firms, not financing."]
    if ke_floored:
        checks.append(f"Cost of equity floored at {KE_FLOOR:.0%}: the local risk-free rate ({rf:.2%}) would give only {rf + b * e:.1%}.")
    if roe0 < ke:
        checks.append(f"ROE today ({roe0:.1%}) is below the cost of equity ({ke:.1%}): the firm is worth less than its book value "
                      "unless returns improve.")
    if equity_negative:
        checks.insert(0, "The model value is below zero — shown as 0.")
    return {"model": "excess_return", "per_share": per_share, "per_share_reporting_ccy": per_share_fin, "price": price,
            "upside": (per_share / price - 1) if price and per_share is not None else None,
            "equity_value": eq, "book_value": bv0, "pv_excess": pv_sum, "pv_terminal": pv_tv, "terminal_value": tv,
            "terminal_share": pv_tv / eq if eq > 0 else None, "price_to_book_implied": eq / bv0,
            "assumptions": {"years": years, "roe_now": roe0, "roe_terminal": roeT, "payout_now": p0, "payout_terminal": pT,
                            "terminal_growth": g, "cost_of_equity": ke, "beta": b, "erp": e, "risk_free": rf},
            "wacc": {"wacc": ke, "cost_of_equity": ke, "beta": b, "erp": e, "risk_free": rf, "weight_equity": 1.0, "weight_debt": 0.0,
                     "cost_of_debt_after_tax": None},
            "projection": rows, "checks": checks, "equity_negative": equity_negative}


def reverse_financial(inp: Dict[str, Any], **kw) -> Optional[float]:
    """The sustained ROE (held through the projection and in stable growth) that justifies today's price."""
    price = inp.get("price")
    if not price:
        return None
    def f(r):
        v = value_financial(inp, **{**kw, "roe": r, "terminal_roe": r})
        if v["per_share"] is None:
            raise NotFound("no comparable price")
        return v["per_share"] - price
    lo, hi = (inp.get("risk_free") or 0.04) + 0.006, 0.6      # ROE must exceed stable growth (≤ risk-free)
    try:
        flo, fhi = f(lo), f(hi)
    except NotFound:
        return None
    if flo * fhi > 0:
        return None
    for _ in range(50):
        mid = (lo + hi) / 2
        try:
            fm = f(mid)
        except NotFound:
            return None
        if (fm > 0) == (fhi > 0):
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def sensitivity_financial(inp: Dict[str, Any], base: Dict[str, Any], **kw) -> Dict[str, Any]:
    """Value per share of a bank or insurer (excess-return model) over cost of equity and growth."""
    a = base["assumptions"]
    kes = [round(a["cost_of_equity"] + d, 4) for d in (-0.02, -0.01, 0, 0.01, 0.02)]
    roes = [round(a["roe_terminal"] + d, 4) for d in (-0.04, -0.02, 0, 0.02, 0.04)]
    grid = []
    for k in kes:
        row = []
        for r in roes:
            try:
                row.append(value_financial(inp, **{**kw, "discount": k, "terminal_roe": r})["per_share"])
            except NotFound:
                row.append(None)
        grid.append(row)
    return {"costs_of_equity": kes, "terminal_roes": roes, "per_share": grid}


# ── Dividend discount model ─────────────────────────────────────────────────
def _dividend_history(symbol: str) -> List[Dict[str, Any]]:
    """Dividends per share by calendar year (complete years only), in the trading currency."""
    from api.marketdata.core import _cached

    def fetch():
        import yfinance as yf
        d = yf.Ticker(symbol).dividends
        if d is None or d.empty:
            return []
        by = d.groupby(d.index.year).sum()
        from datetime import date as _d
        return [{"year": int(y), "dps": float(v)} for y, v in by.items() if int(y) < _d.today().year and v > 0]
    try:
        return _cached(f"divhist:{symbol}", 86400, fetch)
    except Exception:
        return []


def value_ddm(inp: Dict[str, Any], years: int = 10, high_years: int = 5, growth: Optional[float] = None,
              terminal_growth: Optional[float] = None, discount: Optional[float] = None, beta: Optional[float] = None,
              erp: Optional[float] = ERP_DEFAULT, **_ignored) -> Dict[str, Any]:
    """Dividend discount model (Damodaran's two-stage with a transition): value = PV of dividends per share.

    Dividends grow at g for `high_years`, then the rate fades linearly to stable growth by year N; the
    terminal value is D_{N+1} ÷ (kₑ − g∞). For firms that retain a real share of earnings, the payout
    ratio also moves to the stable payout 1 − g∞ ÷ ROE∞ (growth has to be paid for). REITs, utilities
    and any firm already paying out ≥ 90% grow the dividend directly. Works in the trading currency, so
    there is no FX step; it suits banks, insurers, REITs, utilities and mature payers — the firms where
    free cash flow is hard to define or the dividend is the cash flow investors actually receive."""
    s = inp["symbol"]
    i = _info(s)
    price = inp.get("price")
    from api.marketdata.core import div_yield
    dy = div_yield(i)
    dps0 = (dy * price) if dy and price else None
    hist = _dividend_history(s)
    if not dps0 and hist:
        dps0 = hist[-1]["dps"]
    if not dps0 or dps0 <= 0 or not price:
        raise NotFound(f"{s} pays no regular dividend, so a dividend discount model doesn't apply — use the DCF or peer multiples.")
    if not 5 <= years <= 30:
        raise NotFound("Use 5–30 projection years.")
    from api.marketdata.core import MINOR_UNITS
    ccy = MINOR_UNITS.get(inp.get("price_currency"), (inp.get("price_currency") or inp.get("currency") or "USD").upper())
    if ccy != inp.get("currency") and inp.get("dividend_risk_free") is None:
        raise NotFound("Dividend cash flows are in the trading currency; a matching dividend-currency risk-free rate is required.")
    rf = inp.get("dividend_risk_free") if inp.get("dividend_risk_free") is not None else (inp.get("risk_free") if inp.get("risk_free") is not None else 0.04)
    b = beta if beta is not None else (inp.get("beta") if inp.get("beta") is not None else 1.0)
    e = erp if erp is not None else (inp.get("erp") if inp.get("erp") is not None else ERP_FALLBACK)
    ke_model = equity_risk_components(inp, b, e, rf)["cost_of_equity_model"]
    ke = discount if discount is not None else max(ke_model, KE_FLOOR)
    infl = LT_INFLATION.get(ccy, 0.02 if ccy in ("EUR", "JPY", "GBP", "CHF", "CAD", "AUD") else LT_INFLATION["USD"])
    g_cap = 0.02 + infl                                   # ≈ 2% real growth plus the currency's inflation
    # stable phase: a mature firm's beta drifts toward the market's (bounded 0.8–1.2, as in the DCF)
    keT = ke if discount is not None else max(KE_FLOOR, equity_risk_components(inp, min(1.2, max(0.8, b)), e, rf)["cost_of_equity_model"])
    gT = min(rf, keT - 0.03, g_cap) if terminal_growth is None else terminal_growth
    gT = max(gT, 0.0) if terminal_growth is None else gT
    if keT - gT < 0.005:
        raise NotFound(f"Terminal growth ({gT:.2%}) must be at least 0.5 points below the cost of equity ({keT:.2%}).")
    ind = (inp.get("industry") or "")
    payout = inp.get("payout_ratio")
    ni, bv = inp.get("net_income"), inp.get("equity_book")
    roe = ni / bv if ni is not None and bv and bv > 0 else None
    # dividend growth history (5-year CAGR of complete years)
    cagr = None
    if len(hist) >= 6 and hist[-6]["dps"] > 0:
        cagr = (hist[-1]["dps"] / hist[-6]["dps"]) ** (1 / 5) - 1
    elif len(hist) >= 3 and hist[0]["dps"] > 0:
        n = len(hist) - 1
        cagr = (hist[-1]["dps"] / hist[0]["dps"]) ** (1 / n) - 1
    pass_through = ind.startswith("REIT") or ind.startswith("Utilities") or (payout is not None and payout >= 0.9) or roe is None
    sustainable = roe * (1 - min(1.0, payout or 0.0)) if roe is not None and payout is not None and not pass_through else None
    cands = [x for x in (sustainable, cagr) if x is not None]
    g_src = []
    if growth is not None:
        g1 = growth
        g_src.append("your input")
    elif cands:
        g1 = min(cands)          # the more conservative signal: ROE is often flattered by buybacks, history by one-offs
        if sustainable is not None:
            g_src.append(f"sustainable growth ROE × retention = {roe:.1%} × {1 - payout:.0%} = {sustainable:.1%}")
        if cagr is not None:
            g_src.append(f"5-year dividend growth {cagr:.1%}")
    else:
        g1 = gT
        g_src.append("no history: stable growth from the start")
    g1 = min(0.10 if not pass_through else 0.08, max(-0.05, g1)) if growth is None else g1
    if pass_through and terminal_growth is None:
        gT = min(gT, max(g1, infl))          # a firm paying out everything can't grow its dividend faster forever
    roeT = (keT + 0.5 * (roe - keT) if roe is not None and roe > keT else keT) if roe is not None else None
    pT = (1 - gT / roeT) if roeT and roeT > gT else None
    p0 = min(1.0, payout) if payout else None
    use_payout = not pass_through and p0 and pT and p0 > 0.05
    eps0 = dps0 / p0 if use_payout else None
    rows, pv, d, eps, cum = [], 0.0, dps0, eps0, 1.0
    for y in range(1, years + 1):
        f = 0.0 if y <= high_years else (y - high_years) / (years - high_years)
        g = g1 + (gT - g1) * f
        k_y = ke + (keT - ke) * f
        if use_payout:
            eps = eps * (1 + g)
            p = p0 + (pT - p0) * max(0.0, (y - high_years) / (years - high_years))
            d = eps * p
        else:
            p = None
            d = d * (1 + g)
        cum /= (1 + k_y)
        pv += d * cum
        rows.append({"year": y, "growth": g, "eps": eps, "payout": p, "dividend": d, "cost_of_equity": k_y, "discount_factor": cum, "pv": d * cum})
    d_next = (eps * (1 + gT) * pT) if use_payout else d * (1 + gT)
    tv = d_next / (keT - gT)
    pv_tv = tv * cum
    per_share = pv + pv_tv
    checks = []
    if pv_tv / per_share > 0.75:
        checks.append(f"{pv_tv / per_share:.0%} of the value is in the terminal value — the answer depends mostly on long-run dividend growth.")
    if discount is None and ke_model < KE_FLOOR:
        checks.append(f"Cost of equity floored at {KE_FLOOR:.0%}: the local risk-free rate ({rf:.2%}) would give only {ke_model:.1%}.")
    if payout is not None and payout > 1.0 and not ind.startswith("REIT"):
        checks.append(f"The dividend is {payout:.0%} of earnings — not covered by profits; the model assumes it is sustained.")
    if dy is not None and dy < 0.01:
        checks.append(f"The yield is only {dy:.1%}: most of this company's return comes from retained earnings and buybacks, "
                      "so a dividend model understates it — prefer the DCF.")
    if not inp.get("dividend_risk_free_matched", inp.get("risk_free_matched", True)):
        checks.append(f"No government yield in {ccy}: the US rate is used for the risk-free rate.")
    # reverse DDM: the constant dividend growth today's price implies at the long-run cost of equity (Gordon)
    implied_g = (keT * price - dps0) / (price + dps0)
    return {"model": "ddm", "per_share": per_share, "price": price, "upside": per_share / price - 1, "implied_growth": implied_g,
            "dps": dps0, "dividend_yield": dps0 / price, "pv_dividends": pv, "pv_terminal": pv_tv, "terminal_value": tv,
            "terminal_share": pv_tv / per_share if per_share > 0 else None, "variant": "payout" if use_payout else "dividend_growth",
            "dividend_history": hist[-12:], "dividend_cagr_5y": cagr,
            "assumptions": {"growth": g1, "growth_source": "; ".join(g_src), "high_years": high_years, "years": years, "terminal_growth": gT,
                            "terminal_growth_cap": g_cap, "cost_of_equity": ke, "cost_of_equity_terminal": keT, "cost_of_equity_model": ke_model, "beta": b, "erp": e,
                            "risk_free": rf, "cashflow_currency": ccy, "payout_now": payout, "payout_terminal": pT if use_payout else None, "roe_now": roe, "roe_terminal": roeT},
            "projection": rows, "checks": checks}


def sensitivity_ddm(inp: Dict[str, Any], base: Dict[str, Any], **kw) -> Dict[str, Any]:
    """Dividend-discount value over cost of equity and dividend growth."""
    a = base["assumptions"]
    kes = [a["cost_of_equity"] + d for d in (-0.01, -0.005, 0.0, 0.005, 0.01)]
    gs = [a["terminal_growth"] + d for d in (-0.01, -0.005, 0.0, 0.005, 0.01)]
    grid = []
    for k in kes:
        row = []
        for g in gs:
            try:
                row.append(value_ddm(inp, **{**kw, "discount": k, "terminal_growth": g})["per_share"] if k - g >= 0.005 else None)
            except NotFound:
                row.append(None)
        grid.append(row)
    return {"rows_label": "cost of equity", "cols_label": "stable dividend growth", "rows": kes, "cols": gs, "grid": grid}


# ── Price outlook: from a value today to expected prices over the next 24 months ─────────────
def _realized_vol(symbol: str) -> Optional[float]:
    from api.marketdata.core import _cached

    def fetch():
        import numpy as np
        import yfinance as yf
        c = yf.Ticker(symbol).history(period="1y", auto_adjust=True)["Close"].dropna()
        if len(c) < 60:
            return None
        r = np.diff(np.log(c.values))
        return float(r.std() * math.sqrt(252))
    try:
        return _cached(f"rvol1y:{symbol}", 6 * 3600, fetch)
    except Exception:
        return None


def outlook(symbol: str, price: Optional[float], value: Optional[float], cost_of_equity: Optional[float],
            dividend_yield: Optional[float], half_life_years: float = 3.0, months: int = 24) -> Optional[Dict[str, Any]]:
    """Expected price path. An intrinsic value says where the price should be, not when it gets there, so:

      median log price  ln P_t = ln P₀ + (kₑ − yield)·t + (1 − e^(−λt))·ln(V / P₀)

    The price earns its cost of equity (less the dividend paid out), and the gap to the model value closes
    with a half-life (default 3 years — value spreads mean-revert slowly; Fama-French, Damodaran). Bands are
    lognormal with the stock's 1-year realised volatility: 10th–90th percentile = median × e^(∓1.28 σ√t)."""
    if not price or price <= 0 or cost_of_equity is None:
        return None
    sigma = _realized_vol(symbol) or 0.30
    dy = max(0.0, dividend_yield or 0.0)
    drift = cost_of_equity - dy
    lam = math.log(2) / max(0.25, half_life_years)
    gap = math.log(value / price) if value and value > 0 else 0.0
    i = _info(symbol)
    from datetime import date as _d
    today = _d.today()

    def at(t: float) -> Dict[str, Any]:
        m = math.log(price) + drift * t + (1 - math.exp(-lam * t)) * gap
        sd = sigma * math.sqrt(t) if t > 0 else 0.0
        med = math.exp(m)
        p_up = 0.5 * (1 + math.erf(((m - math.log(price)) / sd) / math.sqrt(2))) if sd else None
        return {"median": med, "p10": med * math.exp(-1.2816 * sd), "p90": med * math.exp(1.2816 * sd),
                "p25": med * math.exp(-0.6745 * sd), "p75": med * math.exp(0.6745 * sd), "prob_above_today": p_up,
                "expected_return": med / price - 1}
    path = []
    for k in range(0, months + 1):
        y, mth = today.year + (today.month - 1 + k) // 12, (today.month - 1 + k) % 12 + 1
        path.append({"date": f"{y}-{mth:02d}", **{kk: round(v, 4) if isinstance(v, float) else v for kk, v in at(k / 12).items()}})
    table = [{"months": k, **at(k / 12)} for k in (1, 3, 6, 12, 18, 24) if k <= months]
    tgt, n = _f(i.get("targetMeanPrice")), i.get("numberOfAnalystOpinions")
    return {"path": path, "horizons": table, "volatility": sigma, "drift": drift, "half_life_years": half_life_years,
            "value": value, "price": price, "cost_of_equity": cost_of_equity, "dividend_yield": dy,
            "gap_closed_12m": 1 - math.exp(-lam), "analyst_target": tgt, "analysts": n,
            "analyst_low": _f(i.get("targetLowPrice")), "analyst_high": _f(i.get("targetHighPrice")),
            "note": "Median = the price earning its cost of equity (net of dividends) while closing the gap to the model value "
                    f"with a {half_life_years:g}-year half-life; bands from 1-year realised volatility ({sigma:.0%}). "
                    "A model-based expectation, not a forecast of short-term moves — over 1–3 months volatility dominates."}


# Illustrative stress assumptions, expressed as percentage-point changes, not fitted forecasts.
# Growth/margin/ROE and credit conditions move together; no sentiment multiplier on value.
MARKET_SCENARIOS = {
    "base": {"growth": 0.0, "margin": 0.0, "erp": 0.0, "debt": 0.0, "roe": 0.0},
    "expansion": {"growth": 0.02, "margin": 0.01, "erp": -0.005, "debt": -0.0025, "roe": 0.01},
    "recession": {"growth": -0.04, "margin": -0.03, "erp": 0.015, "debt": 0.015, "roe": -0.03},
    "inflation_shock": {"growth": -0.01, "margin": -0.02, "erp": 0.01, "debt": 0.01, "roe": -0.01},
}


def exposure_risk(inp: Dict[str, Any], weights: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Optional operating-country weights; missing exposure data retains the home-country estimate.

    Weights must cover the whole business; partial weights are never silently rescaled.
    """
    if weights is None:
        return {"premium": inp.get("country_risk_premium") or 0.0, "basis": "home country (exposure unavailable)", "weights": None}
    if not weights or any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in weights.values()) or not math.isclose(sum(weights.values()), 1.0, abs_tol=0.001):
        raise NotFound("Country exposure weights must be finite, non-negative and sum to 1.")
    from api.providers import damodaran
    premium = 0.0
    for country, weight in weights.items():
        if weight == 0:
            continue
        record = damodaran.country_risk(country)
        risk = record.get("crp")
        if risk is None or not record.get("rating"):
            raise NotFound(f"Country risk unavailable for {country}.")
        premium += weight * max(0.0, risk)
    return {"premium": premium, "basis": "operating-country weights", "weights": dict(weights)}


def market_views(inp: Dict[str, Any], model: str = "fcff", overrides: Optional[Dict[str, Any]] = None,
                 normalized_erp: float = ERP_STANDARD, country_weights: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Comparable normalized/current-market lenses using the existing valuation engines.

    Keep currency, sector inputs and manual operating assumptions. Explicit discount/ERP and
    building-block choices remain in the primary valuation; these comparison lenses use CAPM
    with their stated premiums so that a manual rate cannot hide the difference between them.
    """
    if not math.isfinite(normalized_erp) or not 0 <= normalized_erp <= 0.15:
        raise NotFound("Normalized mature-market ERP must be between 0 and 15%.")
    engine = {"fcff": value, "excess_return": value_financial, "ddm": value_ddm}[model]
    allowed = {
        "fcff": {"growth", "years", "terminal_growth", "target_margin", "sales_to_capital", "ronic", "beta", "tax", "include_leases", "mid_year", "method", "fade_years", "working_capital_ratio"},
        "excess_return": {"years", "roe", "terminal_roe", "payout", "terminal_growth", "beta"},
        "ddm": {"years", "growth", "terminal_growth", "beta"},
    }[model]
    kw = {k: v for k, v in (overrides or {}).items() if k in allowed and v is not None}
    exposure = exposure_risk(inp, country_weights)
    market_erp = implied_mature_erp(inp)
    if market_erp is None:
        market_erp = inp.get("erp_mature")
    if market_erp is None:
        market_erp = max(0.0, (inp.get("erp") if inp.get("erp") is not None else ERP_FALLBACK) - (inp.get("country_risk_premium") or 0.0))
    lenses = {}
    for name, mature in (("fundamental", normalized_erp), ("current_market", market_erp)):
        cases = {}
        for regime, shift in MARKET_SCENARIOS.items():
            data, args = dict(inp), dict(kw)
            data["country_risk_premium"] = exposure["premium"]
            data["cost_of_debt"] = max(0.0, (inp.get("cost_of_debt") or 0.0) + shift["debt"])
            args["erp"] = max(0.0, mature + exposure["premium"] + shift["erp"])
            if model == "fcff":
                # Preserve distinct year-one consensus; stresses flow through the existing reinvestment rule.
                data["growth"] = max(-0.5, min(2.0, kw.get("growth", inp["growth"]) + shift["growth"]))
                data["growth_y1"] = max(-0.5, min(2.0, kw.get("growth", inp.get("growth_y1", inp["growth"])) + shift["growth"]))
                args.pop("growth", None)
                margin = kw.get("target_margin", inp.get("target_margin_default"))
                if margin is None:
                    margin = inp["ebit"] / inp["revenue"]
                if shift["margin"]:
                    args["target_margin"] = max(-1.0, min(0.9, margin + shift["margin"]))
                args["ke_method"] = "capm"
            elif model == "excess_return":
                if shift["roe"] and inp.get("equity_book"):
                    roe0 = min(0.40, max(-0.10, (inp.get("net_income") or 0.0) / inp["equity_book"]))
                    args["roe"] = kw.get("roe", roe0) + shift["roe"]
                if "terminal_roe" in args:
                    args["terminal_roe"] += shift["roe"]
            elif shift["growth"]:
                # DDM growth is constrained by the same engine's sustainable-growth defaults.
                try:
                    start = engine(data, **args)["assumptions"]["growth"]
                    args["growth"] = start + shift["growth"]
                except NotFound as exc:
                    cases[regime] = {"per_share": None, "error": str(exc)}
                    continue
            try:
                result = engine(data, **args)
                cases[regime] = {"per_share": result["per_share"], "terminal_share": result.get("terminal_share"),
                                 "assumptions": result["assumptions"], "checks": result.get("checks", []),
                                 "cost_of_debt": data["cost_of_debt"], "erp": args["erp"]}
            except NotFound as exc:
                cases[regime] = {"per_share": None, "error": str(exc)}
        values = [c["per_share"] for c in cases.values() if c["per_share"] is not None]
        lenses[name] = {"mature_erp": mature, "scenarios": cases,
                        "range": {"low": min(values), "high": max(values)} if values else None}
    return {"model": model, "country_risk": exposure, "suitability": model_suitability(inp, model), **lenses,
            "scenario_shifts": MARKET_SCENARIOS,
            "note": "Illustrative scenario ranges, not confidence intervals. Both lenses use CAPM and retain the cash-flow currency. "
                    "Normalized ERP is an assumption, not a calibrated estimate. Inflation shock stresses margins and credit; "
                    "it does not forecast inflation or FX. Price-gap convergence is a separate, unvalidated outlook assumption."}
