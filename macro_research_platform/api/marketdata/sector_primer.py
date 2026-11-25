"""
Sector primers (PRMR): one page per US sector that explains how the sector works and shows where it stands now.

Two kinds of content, kept apart on the page:

  notes    written for this platform (2026-11): how the sector makes money, what drives it, what to watch, the main
           risks, and its sub-industries. Background reading, not data; dated so it can be reviewed.
  live     computed on request from free data:
             performance      the sector's SPDR ETF against SPY over 1M / 3M / YTD / 1Y
             sensitivities    3 years of weekly returns of the sector over SPY regressed on the 10-year yield change, oil,
                              the dollar and credit (HYG over IEF): what has actually moved the sector relative to the
                              market, with t-statistics and R²
             valuation        the ETF's trailing P/E and yield against SPY's; the largest holdings' forward P/E median
             largest holdings State Street's daily holdings file for the ETF, with each name's valuation and margins
             data to watch    official series for the sector (FRED), latest value and change over a year
             macro regime     the platform's current regime and whether its playbook over- or underweights the sector
             headlines        recent news mentioning the sector

Sensitivities describe the past three years only and can change sign when the regime changes; they are shown with
their t-statistics so weak ones read as weak.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, List, Optional

from api.marketdata.core import NotFound, _cached

NOTES_DATE = "2026-11-25"

# id: ETF, name, news query, notes, FRED series (id, label, how to read the change)
SECTORS: Dict[str, Dict[str, Any]] = {
    "tech": {"etf": "XLK", "name": "Information technology", "news": ["semiconductor", "software", "cloud"],
             "summary": "Software, semiconductors and hardware. Earnings are dominated by a few very large, high-margin "
                        "companies; much of the value sits in profits expected years out, which makes the sector sensitive "
                        "to long-term interest rates as well as to the investment cycle.",
             "drivers": ["Corporate and cloud capital spending (data centres, AI accelerators)", "Semiconductor inventory and "
                         "pricing cycle", "Real long-term yields (a discount-rate effect on long-duration earnings)",
                         "Consumer device upgrade cycles", "Export controls and trade policy (chips, China)"],
             "watch": ["Hyperscaler capital-expenditure guidance", "Memory and logic chip prices", "Book-to-bill and lead times",
                       "Software net revenue retention and billings", "Gross margin trends at the largest names"],
             "risks": ["Concentration: a handful of names drive the index", "Capex digestion after a build-out",
                       "Regulation and antitrust", "Geopolitics around Taiwan and chip supply"],
             "industries": ["Semiconductors and equipment", "Software", "Hardware and storage", "IT services"],
             "series": [("IPG3344S", "Industrial production: semiconductors and components", "pct"),
                        ("DGS10", "10-year Treasury yield", "level"), ("DFII10", "10-year real yield (TIPS)", "level")]},
    "fin": {"etf": "XLF", "name": "Financials", "news": ["banks", "lenders", "insurers"],
            "summary": "Banks, insurers, asset managers, exchanges and payment networks. Bank earnings come from the gap "
                       "between what they earn on loans and securities and what they pay depositors, less credit losses; "
                       "fee businesses follow market activity.",
            "drivers": ["Shape of the yield curve (net interest margin)", "Loan growth and deposit costs",
                        "Credit losses (unemployment, commercial property)", "Capital rules and buybacks",
                        "Capital-markets activity (trading, deals, assets under management)"],
            "watch": ["Net interest margin and deposit betas", "Loan-loss provisions and delinquencies",
                      "Capital ratios (CET1) and buyback pace", "Investment-banking fees", "Insurance pricing cycle"],
            "risks": ["Recession-driven credit losses", "Deposit flight or funding stress", "Commercial real-estate exposure",
                      "Regulatory capital changes"],
            "industries": ["Banks", "Insurance", "Capital markets", "Payments and financial services"],
            "series": [("T10Y2Y", "10-year minus 2-year Treasury spread", "level"),
                       ("DRCCLACBS", "Credit-card delinquency rate, banks", "level"),
                       ("TOTLL", "Loans and leases at commercial banks", "pct")],
            "valuation_note": "Banks are usually valued on price to tangible book and return on equity rather than P/E."},
    "health": {"etf": "XLV", "name": "Health care", "news": ["pharma", "biotech", "health insurer"],
               "summary": "Drug makers, biotech, medical devices, insurers and service providers. Demand is steady, so the "
                          "sector is usually defensive; returns depend on product pipelines, patent expiries and policy on "
                          "drug pricing and reimbursement.",
               "drivers": ["Drug pipelines and approvals", "Patent expiries (loss of exclusivity)", "Drug-pricing policy",
                           "Medical cost trends at insurers", "Procedure volumes for devices"],
               "watch": ["Phase 3 readouts and approvals", "Insurers' medical loss ratios", "Policy on drug price negotiation",
                         "Biotech funding conditions", "Hospital and procedure volumes"],
               "risks": ["Pricing regulation", "Trial failures", "Patent cliffs", "Rising utilisation hitting insurers"],
               "industries": ["Pharmaceuticals", "Biotechnology", "Medical devices", "Managed care", "Life-science tools"],
               "series": [("CPIMEDSL", "CPI: medical care", "pct"), ("CES6562000001", "Employment: health care", "pct")]},
    "energy": {"etf": "XLE", "name": "Energy", "news": ["oil", "crude", "OPEC", "natural gas"],
               "summary": "Oil and gas producers, integrated majors, refiners and service companies. Earnings move with "
                          "commodity prices; capital discipline has turned much of the cash flow into dividends and buybacks.",
               "drivers": ["Crude oil and natural gas prices", "OPEC+ supply decisions", "Refining margins (crack spreads)",
                           "Global demand (China, aviation, petrochemicals)", "Upstream capital spending"],
               "watch": ["Crude inventories and rig counts", "OPEC+ quotas and compliance", "Refining crack spreads",
                         "Free cash flow and buyback pace", "Production guidance"],
               "risks": ["Oil price falls on oversupply or recession", "Energy-transition policy", "Windfall taxes",
                         "Cost inflation in services"],
               "industries": ["Integrated oil and gas", "Exploration and production", "Refining and marketing",
                              "Equipment and services", "Pipelines"],
               "series": [("DCOILWTICO", "WTI crude oil price", "pct"), ("DHHNGSP", "Henry Hub natural gas price", "pct")]},
    "indu": {"etf": "XLI", "name": "Industrials", "news": ["aerospace", "machinery", "freight", "defense"],
             "summary": "Aerospace and defence, machinery, transport, building products and business services. A cyclical "
                        "sector tied to manufacturing, construction and freight volumes; many companies run long order books.",
             "drivers": ["Manufacturing activity and capital spending", "Aerospace build rates and air traffic",
                         "Defence budgets", "Infrastructure and construction", "Freight volumes and pricing"],
             "watch": ["Order backlogs and book-to-bill", "Manufacturing surveys and industrial production",
                       "Aircraft delivery rates", "Freight rates and volumes", "Input costs (steel, labour)"],
             "risks": ["Industrial recession", "Supply-chain disruption", "Tariffs on inputs", "Project delays"],
             "industries": ["Aerospace and defence", "Machinery", "Transportation", "Building products", "Business services"],
             "series": [("INDPRO", "Industrial production", "pct"), ("TSIFRGHT", "Freight transportation index", "pct")]},
    "discr": {"etf": "XLY", "name": "Consumer discretionary", "news": ["retailers", "consumer spending", "automakers"],
              "summary": "Retail, e-commerce, autos, restaurants, travel and homebuilders: what people buy when they can choose "
                         "to. Earnings follow real income, jobs and credit; a few large e-commerce and auto names dominate "
                         "the index.",
              "drivers": ["Real disposable income and employment", "Consumer credit and interest rates",
                          "Consumer confidence", "Housing activity (homebuilders, home improvement)", "Fuel prices"],
              "watch": ["Retail sales and same-store sales", "Consumer sentiment", "Auto sales and pricing",
                        "Credit-card spending and delinquencies", "Inventory levels at retailers"],
              "risks": ["Job losses and falling real income", "Higher borrowing costs", "Tariffs on imported goods",
                        "Concentration in the largest names"],
              "industries": ["Broadline and specialty retail", "Autos", "Hotels, restaurants and leisure", "Homebuilding",
                             "Apparel"],
              "series": [("RSXFS", "Retail sales excluding food services", "pct"),
                         ("UMCSENT", "University of Michigan consumer sentiment", "level"),
                         ("TOTALSA", "Light-vehicle sales (annual rate)", "pct")]},
    "staples": {"etf": "XLP", "name": "Consumer staples", "news": ["consumer staples", "grocery", "packaged food"],
                "summary": "Food, beverages, household products, tobacco and grocery retail. Demand is steady, so the sector "
                           "is defensive; profits depend on passing input-cost inflation through to prices without losing volume.",
                "drivers": ["Pricing power versus input costs (grains, packaging, freight)", "Volumes and private-label "
                            "competition", "Bond yields (often held as bond proxies)", "The dollar (large overseas sales)"],
                "watch": ["Price versus volume in organic growth", "Gross margins and commodity costs",
                          "Food inflation", "Market share against private label", "Weight-loss drug effects on food demand"],
                "risks": ["Volume losses after price rises", "Input-cost spikes", "Rising yields", "Changing diets"],
                "industries": ["Food and beverages", "Household and personal products", "Tobacco", "Food and staples retail"],
                "series": [("CPIUFDSL", "CPI: food", "pct"), ("PPIACO", "Producer prices: all commodities", "pct")]},
    "util": {"etf": "XLU", "name": "Utilities", "news": ["utilities", "power demand", "electricity"],
             "summary": "Regulated electric, gas and water utilities and independent power producers. Returns are set by "
                        "regulators on a growing asset base; the sector trades like a bond, with a new growth story in "
                        "power demand from data centres.",
             "drivers": ["Long-term interest rates", "Allowed returns from regulators", "Rate-base (capital spending) growth",
                         "Electricity demand (data centres, electrification)", "Natural gas and power prices"],
             "watch": ["Regulatory rate cases", "Capital-spending plans", "Power-purchase agreements with data centres",
                       "10-year yield", "Wildfire and storm liabilities"],
             "risks": ["Rising yields", "Adverse regulatory decisions", "Wildfire liabilities", "Equity issuance to fund capex"],
             "industries": ["Electric utilities", "Multi-utilities", "Gas utilities", "Independent power producers", "Water"],
             "series": [("DGS10", "10-year Treasury yield", "level"),
                        ("CUSR0000SEHF01", "CPI: electricity", "pct")]},
    "mat": {"etf": "XLB", "name": "Materials", "news": ["chemicals", "copper", "steel", "mining"],
            "summary": "Chemicals, metals and mining, construction materials and packaging. A commodity-linked, cyclical "
                       "sector driven by global industrial demand, especially China's.",
            "drivers": ["Global industrial production and China's construction", "Metal and chemical prices",
                        "Energy costs (a key input for chemicals)", "The dollar", "Capacity additions"],
            "watch": ["Copper and iron-ore prices", "Chemical spreads and utilisation", "China credit and property data",
                      "Producer prices", "Construction activity"],
            "risks": ["Global slowdown", "Overcapacity (often in China)", "Energy-cost spikes", "Trade restrictions"],
            "industries": ["Chemicals", "Metals and mining", "Construction materials", "Containers and packaging"],
            "series": [("PCOPPUSDM", "Copper price (IMF, monthly)", "pct"), ("PPIACO", "Producer prices: all commodities", "pct")]},
    "re": {"etf": "XLRE", "name": "Real estate", "news": ["REIT", "commercial real estate", "property market"],
           "summary": "Real estate investment trusts: towers, data centres, warehouses, housing, retail and offices. Income "
                      "vehicles that pay out most of their earnings, so they are sensitive to interest rates and to "
                      "occupancy and rent growth.",
           "drivers": ["Interest rates and credit spreads", "Occupancy and rent growth by property type",
                       "Property valuations (cap rates)", "Supply pipeline", "Access to capital"],
           "watch": ["Mortgage and Treasury yields", "Cap rates and transaction volumes", "Office occupancy",
                     "Data-centre leasing", "Refinancing walls"],
           "risks": ["Higher-for-longer rates", "Office vacancies", "Oversupply in some property types",
                     "Refinancing at higher costs"],
           "industries": ["Specialised REITs (towers, data centres)", "Industrial", "Residential", "Retail", "Office",
                          "Health-care REITs"],
           "series": [("MORTGAGE30US", "30-year mortgage rate", "level"), ("HOUST", "Housing starts", "pct")],
           "valuation_note": "P/E overstates REIT valuations: depreciation depresses their earnings, so they are judged on "
                             "price to funds from operations (FFO), which this free data does not include."},
    "comm": {"etf": "XLC", "name": "Communication services", "news": ["advertising", "streaming", "telecom"],
             "summary": "Internet platforms, media, entertainment and telecoms. Dominated by two or three advertising-funded "
                        "platforms, so it trades on digital advertising and engagement rather than on telecom's "
                        "slow, utility-like growth.",
             "drivers": ["Digital advertising spending", "User engagement and pricing (streaming, subscriptions)",
                         "AI investment and its returns", "Regulation of platforms", "Content costs"],
             "watch": ["Advertising growth at the largest platforms", "Streaming subscribers and churn",
                       "Capital spending on AI", "Antitrust cases", "Wireless subscriber trends"],
             "risks": ["Advertising recession", "Antitrust and privacy regulation", "Rising content and AI costs",
                       "Concentration in a few names"],
             "industries": ["Interactive media", "Entertainment and streaming", "Telecom services", "Media"],
             "series": [("PCES", "Personal consumption: services", "pct"), ("UNRATE", "Unemployment rate", "level")]},
}
REGIME_NOTES = "Regime tilts are the macro model's own playbook (api/regime_context.py), not a forecast for this sector."
# Credit = HYG's return less the part a rate move explains: IEF scaled by the ratio of their durations (~3.3 / ~7.4),
# so the credit factor carries spreads, not the 10-year yield again.
CREDIT_HEDGE = 0.45
FACTORS = [("rates", "^TNX", "10-year yield, +10 bp"), ("oil", "CL=F", "oil, +10%"), ("dollar", "UUP", "dollar, +1%"),
           ("credit", "HYG/IEF", "credit, +1% (HYG, rate-hedged)")]


def sectors() -> List[Dict[str, str]]:
    return [{"id": k, "etf": v["etf"], "name": v["name"]} for k, v in SECTORS.items()]


def _sector(sid: str) -> Dict[str, Any]:
    s = SECTORS.get((sid or "").strip().lower())
    if not s:
        by_etf = {v["etf"]: k for k, v in SECTORS.items()}
        k = by_etf.get((sid or "").strip().upper())
        if not k:
            raise NotFound(f"Unknown sector — one of {', '.join(SECTORS)} (or its ETF, e.g. XLE).")
        return {"id": k, **SECTORS[k]}
    return {"id": sid.strip().lower(), **s}


# ── sensitivities ──────────────────────────────────────────────────────────
def sensitivities(weekly) -> Dict[str, Any]:
    """OLS of the sector's weekly return over SPY on the four factors. `weekly` is a DataFrame of weekly closes with
    columns SECTOR, SPY, ^TNX, CL=F, UUP, HYG, IEF. Coefficients are scaled to the factor moves named in FACTORS."""
    import numpy as np
    w = weekly.dropna()
    if len(w) < 52:
        raise NotFound("Not enough weekly history for sensitivities.")
    r = w.pct_change().dropna()
    y = (r["SECTOR"] - r["SPY"]).to_numpy()
    X = np.column_stack([np.ones(len(r)), w["^TNX"].diff().dropna().to_numpy(), r["CL=F"].to_numpy(), r["UUP"].to_numpy(),
                         (r["HYG"] - CREDIT_HEDGE * r["IEF"]).to_numpy()])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = max(len(y) - X.shape[1], 1)
    s2 = float(resid @ resid) / dof
    cov = s2 * np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    r2 = 1 - float(resid @ resid) / float(((y - y.mean()) ** 2).sum()) if y.var() > 0 else None
    scale = {"rates": 0.10, "oil": 0.10, "dollar": 0.01, "credit": 0.01}      # ^TNX is in percent: Δ0.10 = 10 bp
    rows = []
    for i, (key, _sym, label) in enumerate(FACTORS, start=1):
        b, t = float(beta[i]), float(beta[i] / se[i]) if se[i] > 0 else None
        rows.append({"factor": key, "label": label, "effect": b * scale[key], "t": t,
                     "significant": t is not None and abs(t) >= 2})
    mkt = np.polyfit(r["SPY"].to_numpy(), r["SECTOR"].to_numpy(), 1)[0]
    return {"rows": rows, "r2": r2, "weeks": len(r), "market_beta": float(mkt),
            "reading": "Effect = the sector's return over SPY in a week when the factor makes the move shown, the others held "
                       "still; |t| ≥ 2 is marked as clear. Three years of weekly data."}


def _weekly(etf: str):
    import pandas as pd
    from api.marketdata.basket_index import _closes
    d = _closes([etf, "SPY", "^TNX", "CL=F", "UUP", "HYG", "IEF"], "3y")
    if etf not in d.columns:
        raise NotFound(f"No price history for {etf}.")
    d = d.rename(columns={etf: "SECTOR"})
    return d.resample("W-FRI").last(), d


def _perf(daily, col: str) -> Dict[str, Optional[float]]:
    import pandas as pd
    s = daily[col].dropna()
    if s.empty:
        return {}
    last = s.index[-1]

    def since(d0):
        prior = s[s.index <= d0]
        return float(s.iloc[-1] / prior.iloc[-1] - 1) if len(prior) else None
    return {"1m": since(last - pd.DateOffset(months=1)), "3m": since(last - pd.DateOffset(months=3)),
            "ytd": since(pd.Timestamp(last.year - 1, 12, 31)), "1y": since(last - pd.DateOffset(years=1))}


def _series(sid: str, label: str, how: str) -> Dict[str, Any]:
    from api.handlers.macro_inputs import _fetch_fred_history_sync
    try:
        ds = _fetch_fred_history_sync(sid, 800)
        pts = [(d[:10], float(v)) for d, v in zip(ds.dates, ds.values) if v is not None]
    except Exception as e:                                                      # noqa: BLE001
        return {"id": sid, "label": label, "error": str(e)[:120]}
    if not pts:
        return {"id": sid, "label": label, "error": "no observations"}
    d, v = pts[-1]
    from datetime import date as _d
    target = _d.fromisoformat(d).replace(year=_d.fromisoformat(d).year - 1)
    prior = [p for p in pts if _d.fromisoformat(p[0]) <= target]
    chg = None
    if prior:
        pv = prior[-1][1]
        chg = (v / pv - 1) if how == "pct" and pv else (v - pv) if how == "level" else None
    return {"id": sid, "label": label, "as_of": d, "value": v, "change_1y": chg, "change_kind": how,
            "spark": [p[1] for p in pts[-60:]]}


def _regime(etf: str) -> Dict[str, Any]:
    try:
        from types import SimpleNamespace
        from api.marketdata.field_alerts import _dash
        from api.regime_context import RegimeContext
        d = _dash()
        if d is None:
            return {"available": False, "reason": "The macro dashboard hasn't been built yet."}
        cur = str(d.regime.current)
        names = ("Goldilocks", "Reflation", "Stagflation", "Slowdown")      # the playbook's keys; the dashboard may send lower case
        key = next((n for n in names if n.lower() == cur.strip().lower()), cur)
        pb = RegimeContext.sector_playbook.fget(SimpleNamespace(regime=key)) or {}
        cur = key
        stance = "overweight" if etf in pb.get("overweight", []) else "underweight" if etf in pb.get("underweight", []) else "neutral"
        return {"available": True, "regime": cur, "stance": stance, "rationale": pb.get("rationale"), "note": REGIME_NOTES}
    except Exception as e:                                                      # noqa: BLE001
        return {"available": False, "reason": str(e)[:120]}


def primer(sid: str) -> Dict[str, Any]:
    s = _sector(sid)

    def build():
        from concurrent.futures import ThreadPoolExecutor
        from api.marketdata import workbench
        from api.marketdata.funds import ssga_holdings
        etf = s["etf"]
        out: Dict[str, Any] = {"id": s["id"], "etf": etf, "name": s["name"], "notes_date": NOTES_DATE,
                               "notes": {k: s[k] for k in ("summary", "drivers", "watch", "risks", "industries")}
                               | {"valuation_note": s.get("valuation_note")},
                               "sectors": sectors(), "errors": {}}
        with ThreadPoolExecutor(max_workers=4) as ex:
            f_hold = ex.submit(ssga_holdings, etf)
            f_px = ex.submit(_weekly, etf)
            f_val = ex.submit(workbench.data_grid, [etf, "SPY"], ["pe", "div_yield", "expense"])
            f_ser = [ex.submit(_series, *x) for x in s["series"]]
            try:
                weekly, daily = f_px.result()
                out["performance"] = {"sector": _perf(daily, "SECTOR"), "spy": _perf(daily, "SPY")}
                out["sensitivities"] = sensitivities(weekly)
            except Exception as e:                                              # noqa: BLE001
                out["errors"]["prices"] = str(e)[:160]
            try:
                h = f_hold.result()
                top = [{"symbol": str(r.Ticker), "name": str(r.Name).title(), "weight": float(r.Weight)}
                       for r in h.head(10).itertuples()]
                out["holdings"] = {"top": top, "count": int(len(h)), "top10_weight": sum(t["weight"] for t in top)}
            except Exception as e:                                              # noqa: BLE001
                out["errors"]["holdings"] = str(e)[:160]
            try:
                v = {r["symbol"]: r for r in f_val.result()["rows"]}
                out["valuation"] = {"sector_pe": v.get(etf, {}).get("pe"), "spy_pe": v.get("SPY", {}).get("pe"),
                                    "sector_yield": v.get(etf, {}).get("div_yield"), "spy_yield": v.get("SPY", {}).get("div_yield")}
            except Exception as e:                                              # noqa: BLE001
                out["errors"]["valuation"] = str(e)[:160]
            out["series"] = [f.result() for f in f_ser]
        if out.get("holdings"):
            try:
                g = workbench.data_grid([t["symbol"] for t in out["holdings"]["top"]],
                                        ["forward_pe", "op_margin", "rev_growth", "market_cap", "change_pct"])
                by = {r["symbol"]: r for r in g["rows"]}
                for t in out["holdings"]["top"]:
                    t.update({k: by.get(t["symbol"], {}).get(k) for k in ("forward_pe", "op_margin", "rev_growth", "market_cap", "change_pct")})
                fpe = sorted(t["forward_pe"] for t in out["holdings"]["top"] if isinstance(t.get("forward_pe"), (int, float)) and t["forward_pe"] > 0)
                out.setdefault("valuation", {})["top10_forward_pe_median"] = fpe[len(fpe) // 2] if fpe else None
            except Exception as e:                                              # noqa: BLE001
                out["errors"]["holdings_detail"] = str(e)[:160]
        try:
            from api.marketdata.monitors import news_hub
            seen, items = set(), []
            for q in s["news"]:                                     # the news search takes one phrase at a time
                for n in news_hub(q=q, limit=6).get("items") or []:
                    if n.get("title") and n["title"] not in seen:
                        seen.add(n["title"])
                        items.append(n)
            items.sort(key=lambda n: str(n.get("time") or ""), reverse=True)
            out["news"] = [{k: n.get(k) for k in ("title", "source", "url", "time")} for n in items[:8]]
        except Exception as e:                                                  # noqa: BLE001
            out["news"] = []
            out["errors"]["news"] = str(e)[:160]
        out["source"] = ("Notes: written for this platform " + NOTES_DATE + ". Prices: Yahoo Finance. Holdings: State Street SPDR "
                         "daily file. Series: FRED. Headlines: the platform's news feed.")
        out["computed"] = date.today().isoformat()
        return out
    # the regime is read fresh each time: right after a restart the dashboard isn't built yet, and an hour-long cache
    # would keep saying so
    return {**_cached(f"prmr:v4:{s['id']}", 3600, build), "regime": _regime(s["etf"])}
