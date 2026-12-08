"""
Fundamental screener (FSCR) — every US-listed SEC filer ranked on figures from its own filings.

Where the numbers come from (all free):
  * Fundamentals: SEC XBRL company facts. Read from the unpacked bulk archive on disk (api/providers/sec_edgar.bulk_dirs)
    when it already holds the company's latest 10-Q / 10-K; otherwise fetched from data.sec.gov (rate-limited, ≤ 8/s).
    Which companies filed since the archive was made comes from EDGAR's quarterly form index (one file per quarter),
    so a stale archive costs one request per company that actually filed, not one per company.
  * Prices, traded value and momentum: the Massive grouped-daily store (api/providers/massive) — every US stock's bar.
  * Sector: from the SEC's SIC code (bulk submissions file, else the live submissions feed), mapped to 11 broad sectors.
    This is an SIC-based approximation of GICS, labelled as such.

What is computed per company (trailing twelve months where quarters allow, else the latest fiscal year): size, valuation,
growth, profitability, balance-sheet, capital-allocation / earnings-quality and momentum figures — see METRICS. Every
figure is also ranked as a percentile within its sector, so "top 20% ROIC in its sector" is one filter.

The table is rebuilt in the background (nightly after the price top-up, or on request). Each company's fundamentals are
cached with the date of the filing they came from and recomputed only when a newer filing exists, so a nightly rebuild
reads a handful of companies. Saved screens are re-run after every rebuild; stocks that newly pass a screen are recorded
and, if the screen has alerts on, raise an in-app alert (the ALRT inbox).

Foreign filers (20-F / 40-F, US GAAP or IFRS, any reporting currency) are normalised into the same shape
(normalize_facts): ratios and growth stay in the reporting currency; valuation converts statement figures to USD at
today's FX rate and uses the US listing's own share count (ADR-equivalent, from Yahoo, cached 30 days). Annual-only
and half-year reporters get trailing figures from year-to-date reports where they file them, else the latest year.

Coverage limits, stated in the UI: a Massive-priced US listing, a periodic filing in the last 15 months, XBRL
statements, and no blank-check companies (SIC 6770).
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "fscreen"
TABLE_FILE = STORE / "table.json"
CACHE_FILE = STORE / "fundamentals_cache.json"
SIC_FILE = STORE / "sic.json"
INDEX_DIR = STORE / "form_index"
CACHE_VERSION = 3                       # bump when the fundamentals calculation changes: every company is recomputed
ACTIVE_DAYS = 460                       # a periodic filing within ~15 months, else the company is treated as inactive
MAX_API_FETCH = int(os.getenv("FSCREEN_MAX_API_FETCH", "6000"))   # per build; the rest wait for the next build
# More stale companies than this (an archive from before an earnings season): download SEC's nightly companyfacts.zip
# (~1.4 GB, one request) and read the needed members in place, instead of thousands of per-company requests.
ZIP_THRESHOLD = int(os.getenv("FSCREEN_ZIP_THRESHOLD", "800"))
ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
ZIP_FILE = STORE / "companyfacts.zip"
WORKERS = max(1, min(6, (os.cpu_count() or 2) - 1))

_lock = threading.Lock()
_state: Dict[str, Any] = {"running": False, "started": None, "finished": None, "error": None, "stage": None,
                          "done": 0, "todo": 0}
_table_mem: Dict[str, Any] = {"mtime": None, "data": None}

# ── Metric catalogue ──────────────────────────────────────────────────────────────────────────────────────────────────
# key, label, group, unit (usd | pct | x | num | score), better (high | low | None), description
METRICS: List[Dict[str, Any]] = [
    {"key": "market_cap", "label": "Market cap", "group": "Size", "unit": "usd", "better": None,
     "desc": "Last close × shares outstanding from the latest filing's cover page."},
    {"key": "enterprise_value", "label": "Enterprise value", "group": "Size", "unit": "usd", "better": None,
     "desc": "Market cap + debt + minority interest − cash and short-term investments."},
    {"key": "adv_20d", "label": "Avg daily traded $ (20d)", "group": "Size", "unit": "usd", "better": "high",
     "desc": "Average close × volume over the last 20 sessions — a liquidity floor."},
    {"key": "pe", "label": "P/E", "group": "Valuation", "unit": "x", "better": "low",
     "desc": "Market cap ÷ trailing net income. Blank when earnings are negative."},
    {"key": "earnings_yield", "label": "Earnings yield", "group": "Valuation", "unit": "pct", "better": "high",
     "desc": "Trailing net income ÷ market cap (the inverse of P/E, defined for losses too)."},
    {"key": "ev_ebit", "label": "EV / EBIT", "group": "Valuation", "unit": "x", "better": "low",
     "desc": "Enterprise value ÷ trailing operating income. Blank when EBIT ≤ 0 or for banks and insurers."},
    {"key": "ev_sales", "label": "EV / Sales", "group": "Valuation", "unit": "x", "better": "low",
     "desc": "Enterprise value ÷ trailing revenue."},
    {"key": "pb", "label": "P / Book", "group": "Valuation", "unit": "x", "better": "low",
     "desc": "Market cap ÷ shareholders' equity. Blank when equity is negative."},
    {"key": "fcf_yield", "label": "FCF yield", "group": "Valuation", "unit": "pct", "better": "high",
     "desc": "Trailing free cash flow (operating cash flow − capex) ÷ market cap."},
    {"key": "dividend_yield", "label": "Dividend yield", "group": "Valuation", "unit": "pct", "better": "high",
     "desc": "Trailing dividends paid ÷ market cap."},
    {"key": "shareholder_yield", "label": "Shareholder yield", "group": "Valuation", "unit": "pct", "better": "high",
     "desc": "Trailing dividends + share repurchases ÷ market cap."},
    {"key": "revenue_growth", "label": "Revenue growth (1y)", "group": "Growth", "unit": "pct", "better": "high",
     "desc": "Trailing revenue vs the same twelve months a year earlier."},
    {"key": "revenue_cagr_3y", "label": "Revenue CAGR (3y)", "group": "Growth", "unit": "pct", "better": "high",
     "desc": "Compound annual revenue growth over three years."},
    {"key": "revenue_acceleration", "label": "Revenue acceleration", "group": "Growth", "unit": "pct", "better": "high",
     "desc": "Latest quarter's year-on-year growth minus the previous quarter's (percentage points)."},
    {"key": "eps_growth", "label": "EPS growth (1y)", "group": "Growth", "unit": "pct", "better": "high",
     "desc": "Trailing diluted EPS vs a year earlier. Blank when either is negative."},
    {"key": "gross_margin", "label": "Gross margin", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing gross profit ÷ revenue (revenue − cost of revenue when gross profit isn't tagged)."},
    {"key": "operating_margin", "label": "Operating margin", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing operating income ÷ revenue."},
    {"key": "op_margin_change", "label": "Operating margin change (1y)", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing operating margin minus the same a year earlier (percentage points)."},
    {"key": "net_margin", "label": "Net margin", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing net income ÷ revenue."},
    {"key": "fcf_margin", "label": "FCF margin", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing free cash flow ÷ revenue."},
    {"key": "roe", "label": "ROE", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing net income ÷ shareholders' equity. Blank when equity is negative."},
    {"key": "roa", "label": "ROA", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Trailing net income ÷ total assets."},
    {"key": "roic", "label": "ROIC", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Operating income after tax ÷ (equity + debt − cash). Blank for banks and insurers or when capital ≤ 0."},
    {"key": "gp_to_assets", "label": "Gross profit / assets", "group": "Profitability", "unit": "pct", "better": "high",
     "desc": "Novy-Marx (2013) gross profitability: trailing gross profit ÷ total assets."},
    {"key": "net_debt_to_ebitda", "label": "Net debt / EBITDA", "group": "Balance sheet", "unit": "x", "better": "low",
     "desc": "(Debt − cash − short-term investments) ÷ trailing EBITDA. Negative = net cash. Blank when EBITDA ≤ 0."},
    {"key": "debt_to_equity", "label": "Debt / equity", "group": "Balance sheet", "unit": "x", "better": "low",
     "desc": "Interest-bearing debt ÷ shareholders' equity. Blank when equity is negative."},
    {"key": "current_ratio", "label": "Current ratio", "group": "Balance sheet", "unit": "x", "better": "high",
     "desc": "Current assets ÷ current liabilities."},
    {"key": "interest_coverage", "label": "Interest coverage", "group": "Balance sheet", "unit": "x", "better": "high",
     "desc": "Trailing operating income ÷ interest expense."},
    {"key": "share_change_1y", "label": "Share count change (1y)", "group": "Quality", "unit": "pct", "better": "low",
     "desc": "Change in shares outstanding over a year: negative = buybacks, positive = dilution."},
    {"key": "sbc_to_revenue", "label": "Stock comp / revenue", "group": "Quality", "unit": "pct", "better": "low",
     "desc": "Trailing stock-based compensation ÷ revenue."},
    {"key": "accruals", "label": "Accruals (Sloan)", "group": "Quality", "unit": "pct", "better": "low",
     "desc": "(Net income − operating cash flow) ÷ total assets. High accruals predict weaker returns (Sloan 1996)."},
    {"key": "piotroski", "label": "Piotroski F-score", "group": "Quality", "unit": "score", "better": "high",
     "desc": "Nine yes/no tests on the last two fiscal years (Piotroski 2000): 8–9 strong, 0–2 weak."},
    {"key": "ret_1m", "label": "Return 1m", "group": "Momentum", "unit": "pct", "better": None,
     "desc": "Price change over the last 21 sessions."},
    {"key": "ret_6m", "label": "Return 6m", "group": "Momentum", "unit": "pct", "better": "high",
     "desc": "Price change over the last 126 sessions."},
    {"key": "ret_12_1", "label": "Momentum 12-1", "group": "Momentum", "unit": "pct", "better": "high",
     "desc": "Return from 12 months to 1 month ago (Jegadeesh & Titman), skipping the latest month."},
    {"key": "off_52w_high", "label": "Distance from 52w high", "group": "Momentum", "unit": "pct", "better": "high",
     "desc": "Last close vs the highest close of the last 252 sessions (0% = at the high)."},
    {"key": "volatility", "label": "Volatility (1y)", "group": "Momentum", "unit": "pct", "better": "low",
     "desc": "Annualised standard deviation of daily returns over the last 252 sessions."},
]

# ── Factor profile ────────────────────────────────────────────────────────────────────────────────────────────────────
# Five style scores, 0–100 within the sector: the average of the component metrics' sector percentiles, flipped where a
# lower value is the "more" end (a low EV/EBIT is more value). They DESCRIBE a stock; they are not a return forecast —
# the platform's own signal lab (api/quant/alphalab.py) finds little reliable edge in these factors, and that evidence is
# shown next to each score (factor_evidence).
FACTORS: List[Dict[str, Any]] = [
    {"key": "factor_value", "label": "Value", "lab": ["value"],
     "components": [("earnings_yield", 1), ("fcf_yield", 1), ("ev_ebit", -1), ("pb", -1)]},
    {"key": "factor_quality", "label": "Quality", "lab": ["profitability"],
     "components": [("roic", 1), ("roe", 1), ("gp_to_assets", 1), ("fcf_margin", 1), ("piotroski", 1), ("accruals", -1),
                    ("net_debt_to_ebitda", -1)]},
    {"key": "factor_growth", "label": "Growth", "lab": ["earnings"],
     "components": [("revenue_growth", 1), ("revenue_cagr_3y", 1), ("eps_growth", 1), ("op_margin_change", 1)]},
    {"key": "factor_momentum", "label": "Momentum", "lab": ["momentum", "high52"],
     "components": [("ret_12_1", 1), ("off_52w_high", 1), ("ret_6m", 1)]},
    {"key": "factor_low_vol", "label": "Low volatility", "lab": ["low_vol"], "components": [("volatility", -1)]},
]
_LABELS = {m["key"]: m["label"] for m in METRICS}
for _f in FACTORS:
    METRICS.append({"key": _f["key"], "label": f"{_f['label']} score", "group": "Factor profile", "unit": "score", "better": None,
                    "desc": f"0–100 within the sector: the average sector percentile of "
                            f"{', '.join(('low ' if d < 0 else '') + _LABELS[c] for c, d in _f['components'])}. "
                            "Describes the stock's style; not a return forecast."})
METRIC_KEYS = [m["key"] for m in METRICS]
SECTORS = ["Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy", "Financials", "Health Care",
           "Industrials", "Information Technology", "Materials", "Real Estate", "Utilities"]
NOT_MEANINGFUL_FOR_FINANCIALS = {"operating_margin", "op_margin_change", "ev_ebit", "ev_sales", "enterprise_value", "roic", "net_debt_to_ebitda", "current_ratio",
                                 "gross_margin", "gp_to_assets", "interest_coverage", "fcf_yield", "fcf_margin"}

EXTRA_DURATION = {"buybacks": ["PaymentsForRepurchaseOfCommonStock"]}
# Banks rarely tag "revenue": net revenue = net interest income + non-interest income.
BANK_NII = ["InterestIncomeExpenseNet", "InterestIncomeExpenseAfterProvisionForLoanLoss"]
BANK_NONINTEREST = ["NoninterestIncome"]


# ── SIC → sector ──────────────────────────────────────────────────────────────────────────────────────────────────────
def sic_sector(sic: Any) -> Optional[str]:
    """A broad sector from a 4-digit SIC code (an approximation of GICS), or None for blank checks / unknown."""
    try:
        s = int(str(sic).strip())
    except (TypeError, ValueError):
        return None
    if s == 6770 or s <= 0:                                      # blank checks (SPACs)
        return None
    d2 = s // 100
    if d2 <= 9:
        return "Consumer Staples"
    if 10 <= d2 <= 14:
        return "Energy" if d2 in (12, 13) else "Materials"
    if 15 <= d2 <= 17:
        return "Industrials"
    if d2 in (20, 21):
        return "Consumer Staples"
    if d2 in (22, 23, 25, 31, 39):
        return "Consumer Discretionary"
    if d2 in (24, 26, 30, 32, 33):
        return "Materials"
    if d2 == 27:
        return "Communication Services"
    if d2 == 28:
        if 2830 <= s <= 2836:
            return "Health Care"
        if 2840 <= s <= 2844:
            return "Consumer Staples"
        return "Materials"
    if d2 == 29:
        return "Energy"
    if d2 == 34:
        return "Industrials"
    if d2 == 35:
        return "Information Technology" if 3570 <= s <= 3579 else "Industrials"
    if d2 == 36:
        return "Consumer Discretionary" if 3630 <= s <= 3639 else "Information Technology"
    if d2 == 37:
        return "Consumer Discretionary" if (3710 <= s <= 3716 or s in (3751, 3790, 3792, 3799)) else "Industrials"
    if d2 == 38:
        return "Health Care" if 3840 <= s <= 3851 else "Information Technology"
    if 40 <= d2 <= 47:
        return "Industrials"
    if d2 == 48:
        return "Communication Services"
    if d2 == 49:
        return "Utilities"
    if d2 in (50, 51):
        if s == 5122:
            return "Health Care"
        if 5140 <= s <= 5149 or s == 5180:
            return "Consumer Staples"
        return "Industrials"
    if 52 <= d2 <= 59:
        return "Consumer Staples" if (d2 == 54 or s == 5912) else "Consumer Discretionary"
    if 60 <= d2 <= 67:
        return "Real Estate" if (d2 == 65 or s == 6798) else "Financials"
    if d2 == 70 or d2 == 72 or d2 == 82 or s in (7990, 7991, 7993, 7996, 7997):
        return "Consumer Discretionary"
    if d2 == 73:
        return "Information Technology" if 7370 <= s <= 7379 else "Industrials"
    if d2 in (78, 79):
        return "Communication Services"
    if d2 == 80:
        return "Health Care"
    if 70 <= d2 <= 89:
        return "Industrials"
    return None


# ── Fundamentals from one company's XBRL facts (pure; no prices) ─────────────────────────────────────────────────────
def _d(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _ratio(a: Optional[float], b: Optional[float], positive_denominator: bool = True) -> Optional[float]:
    if a is None or b is None or b == 0 or (positive_denominator and b < 0):
        return None
    r = a / b
    return r if math.isfinite(r) else None


# ── Foreign filers: IFRS tags, reporting currency, 20-F / 40-F annual reports ───────────────────────────────────────
# fundamentals() reads us-gaap tags in "USD" units from 10-K / 10-Q forms. normalize_facts() rewrites any filer into that
# shape WITHOUT converting values: the reporting currency is relabelled (ratios and growth stay in local currency, which
# is what they should be), IFRS tags are mapped onto the us-gaap names the calculations use, and 20-F / 40-F become the
# annual report (6-K interim reports the interim). Valuation converts to USD later, at the current FX rate.
IFRS_MAP: Dict[str, List[str]] = {
    "Revenues": ["Revenue", "RevenueFromContractsWithCustomers"],
    "GrossProfit": ["GrossProfit"],
    "CostOfRevenue": ["CostOfSales"],
    "OperatingIncomeLoss": ["ProfitLossFromOperatingActivities"],
    "NetIncomeLoss": ["ProfitLossAttributableToOwnersOfParent", "ProfitLossAttributableToOrdinaryEquityHoldersOfParentEntity", "ProfitLoss"],
    "EarningsPerShareDiluted": ["DilutedEarningsLossPerShare", "BasicAndDilutedEarningsLossPerShare", "BasicEarningsLossPerShare"],
    "NetCashProvidedByUsedInOperatingActivities": ["CashFlowsFromUsedInOperatingActivities"],
    "PaymentsToAcquirePropertyPlantAndEquipment": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                                                   "PurchaseOfPropertyPlantAndEquipment"],
    "PaymentsOfDividends": ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities",
                            "DividendsPaid", "DividendsPaidOrdinaryShares"],
    "ResearchAndDevelopmentExpense": ["ResearchAndDevelopmentExpense"],
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": ["ProfitLossBeforeTax"],
    "IncomeTaxExpenseBenefit": ["IncomeTaxExpenseContinuingOperations"],
    "InterestExpense": ["InterestExpense", "FinanceCosts"],
    "DepreciationDepletionAndAmortization": ["DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense",
                                             "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss"],
    "ShareBasedCompensation": ["AdjustmentsForSharebasedPayments", "ExpenseFromSharebasedPaymentTransactionsWithEmployees"],
    "PaymentsForRepurchaseOfCommonStock": ["PaymentsToAcquireOrRedeemEntitysShares", "PurchaseOfTreasuryShares"],
    "Assets": ["Assets"],
    "Liabilities": ["Liabilities"],
    "StockholdersEquity": ["EquityAttributableToOwnersOfParent", "Equity"],
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": ["Equity"],
    "CashAndCashEquivalentsAtCarryingValue": ["CashAndCashEquivalents", "Cash"],
    "AssetsCurrent": ["CurrentAssets"],
    "LiabilitiesCurrent": ["CurrentLiabilities"],
    "ShortTermInvestments": ["CurrentInvestments", "ShorttermDepositsNotClassifiedAsCashEquivalents"],
    "MinorityInterest": ["NoncontrollingInterests"],
    "CommonStockSharesOutstanding": ["NumberOfSharesOutstanding"],
    "WeightedAverageNumberOfDilutedSharesOutstanding": ["AdjustedWeightedAverageShares"],
    "NoninterestIncome": ["FeeAndCommissionIncomeExpense"],
}
# Debt: long-term + current when split, else total borrowings alone (never total + current: that double counts).
IFRS_LONG_DEBT = ["LongtermBorrowings", "NoncurrentPortionOfNoncurrentBorrowings"]
IFRS_CURRENT_DEBT = ["CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings", "ShorttermBorrowings", "CurrentPortionOfLongtermBorrowings"]
FORM_MAP = {"20-F": "10-K", "40-F": "10-K", "20-F/A": "10-K/A", "40-F/A": "10-K/A", "6-K": "10-Q", "6-K/A": "10-Q/A"}
FOREIGN_FORMS = ("20-F", "40-F", "20-F/A", "40-F/A")
_CCY = re.compile(r"^[A-Z]{3}$")


def _reporting(facts: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """(namespace, currency) the company reports its income in: the one with the most recent net income figure."""
    best: Tuple[str, int, Optional[str], Optional[str]] = ("", 0, None, None)
    for ns, tags in (("us-gaap", ("NetIncomeLoss", "ProfitLoss")), ("ifrs-full", ("ProfitLoss", "ProfitLossAttributableToOwnersOfParent"))):
        g = (facts.get("facts") or {}).get(ns) or {}
        for t in tags:
            for unit, pts in ((g.get(t) or {}).get("units") or {}).items():
                if not _CCY.match(unit) or not pts:
                    continue
                last = max(p["end"] for p in pts)
                if (last, len(pts)) > best[:2]:
                    best = (last, len(pts), ns, unit)
    return best[2], best[3]


def _relabel(points: List[Dict]) -> List[Dict]:
    return [{**p, "form": FORM_MAP.get(p.get("form", ""), p.get("form"))} if p.get("form") in FORM_MAP else p for p in points]


def _units(tag: Dict[str, Any], ccy: str) -> Dict[str, List[Dict]]:
    """A tag's units with the reporting currency relabelled as USD (other currencies dropped)."""
    out = {}
    for unit, pts in (tag.get("units") or {}).items():
        if unit == ccy:
            out["USD"] = _relabel(pts)
        elif unit == f"{ccy}/shares":
            out["USD/shares"] = _relabel(pts)
        elif unit == "shares":
            out["shares"] = _relabel(pts)
    return out


def _merged(src: Dict[str, Any], cands: List[str], ccy: str) -> Dict[str, List[Dict]]:
    """Units of all candidate tags merged per period and filing; an earlier candidate wins a conflict. Filers switch
    tags over time (Infosys' revenue tag stops in 2018), so taking the first tag present would freeze old figures."""
    out: Dict[str, Dict[Tuple, Dict]] = {}
    for c in cands:
        if c not in src:
            continue
        for unit, pts in _units(src[c], ccy).items():
            dst = out.setdefault(unit, {})
            for p in pts:
                dst.setdefault((p.get("start"), p["end"], p.get("accn")), p)
    return {u: list(v.values()) for u, v in out.items() if v}


def _span_diff(a: List[Dict], b: List[Dict]) -> List[Dict]:
    """a − b for points of the same period (start, end); the later filing date is kept."""
    bm = {(p.get("start"), p["end"]): p for p in b}
    out = []
    for p in a:
        q = bm.get((p.get("start"), p["end"]))
        if q is not None:
            out.append({**p, "val": float(p["val"]) - float(q["val"]), "filed": max(p["filed"], q["filed"])})
    return out


REVENUE_PARTS = ["RevenueFromRenderingOfServices", "RevenueFromRoyalties", "OtherRevenue"]


def _span_sum(base: List[Dict], parts: List[List[Dict]]) -> List[Dict]:
    """base + every part reported for the same period (start, end); parts missing a period count as zero."""
    maps = [{(p.get("start"), p["end"]): p for p in part} for part in parts]
    out = []
    for p in base:
        k = (p.get("start"), p["end"])
        extra = [m[k] for m in maps if k in m]
        out.append({**p, "val": float(p["val"]) + sum(float(x["val"]) for x in extra),
                    "filed": max([p["filed"], *(x["filed"] for x in extra)])})
    return out


def normalize_facts(facts: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(facts in the us-gaap / 10-K shape, {currency, namespace, foreign}). A US-GAAP filer reporting in USD on 10-K /
    10-Q is returned unchanged."""
    ns, ccy = _reporting(facts)
    all_facts = facts.get("facts") or {}
    foreign = any(p.get("form") in FOREIGN_FORMS for t in (all_facts.get(ns or "us-gaap") or {}).values()
                  for pts in (t.get("units") or {}).values() for p in pts[-3:])
    info = {"currency": ccy or "USD", "namespace": ns or "us-gaap", "foreign": foreign}
    if ns in (None, "us-gaap") and ccy in (None, "USD") and not foreign:
        return facts, info
    src = all_facts.get(ns) or {}
    gaap: Dict[str, Any] = {}
    if ns == "us-gaap":
        for tag, v in src.items():
            u = _units(v, ccy)
            if u:
                gaap[tag] = {"units": u}
    else:
        for target, cands in IFRS_MAP.items():
            u = _merged(src, cands, ccy)
            if u:
                gaap[target] = {"units": u}
        long_ = _merged(src, IFRS_LONG_DEBT, ccy)
        if long_:
            gaap["LongTermDebt"] = {"units": long_}
            cur = _merged(src, IFRS_CURRENT_DEBT, ccy)
            if cur:
                gaap["DebtCurrent"] = {"units": cur}
        elif "Borrowings" in src:
            gaap["LongTermDebt"] = {"units": _units(src["Borrowings"], ccy)}     # total borrowings, current included
        if "Revenues" not in gaap and "RevenueFromSaleOfGoods" in src:
            # no total revenue tagged (Novartis): goods + services + royalties + other revenue
            base = _units(src["RevenueFromSaleOfGoods"], ccy).get("USD", [])
            parts = [_units(src[c], ccy).get("USD", []) for c in REVENUE_PARTS if c in src]
            gaap["Revenues"] = {"units": {"USD": _span_sum(base, parts)}}
        if "Revenues" not in gaap and "RevenueFromInterest" in src and "InterestExpense" in src:
            # a bank: net interest income = interest revenue − interest expense (fees come from NoninterestIncome)
            ri = _units(src["RevenueFromInterest"], ccy).get("USD", [])
            ie = _units(src["InterestExpense"], ccy).get("USD", [])
            gaap["InterestIncomeExpenseNet"] = {"units": {"USD": _span_diff(ri, ie)}}
            gaap.pop("InterestExpense", None)                     # depositors' interest is not a financing cost
    dei = {k: {**v, "units": {u: _relabel(pts) for u, pts in (v.get("units") or {}).items()}}
           for k, v in (all_facts.get("dei") or {}).items()}
    return {**facts, "facts": {"us-gaap": gaap, "dei": dei}}, info


def _ytd_ttm(se, points: List[Dict], annual_rows: List[Dict]) -> List[Dict]:
    """Twelve months to an interim date for filers that report year-to-date (half-year 6-Ks, many 20-F filers):
    year-to-date + the last full year − the same year-to-date a year earlier."""
    spans = se._first_filed([p for p in points if p.get("start") and 80 <= _d(p["start"], p["end"]) <= 300],
                            key=lambda p: (p["start"], p["end"]))
    years = {r["end"]: r for r in annual_rows}
    out = []
    for (s, e), p in spans.items():
        fy = next((y for ye, y in years.items() if 0 <= _d(ye, s) <= 7), None)       # the year ending just before
        prev = next((q for (s0, e0), q in spans.items() if 355 <= _d(s0, s) <= 375 and 355 <= _d(e0, e) <= 375), None)
        if fy is None or prev is None:
            continue
        out.append({"end": e, "val": float(p["val"]) + fy["val"] - float(prev["val"]),
                    "filed": max(p["filed"], fy["filed"], prev["filed"]), "derived": True,
                    "method": "year-to-date + last fiscal year − prior year-to-date"})
    return out


def _series(se, facts: Dict[str, Any], tags: List[str]) -> Tuple[List[Dict], List[Dict]]:
    """(twelve-month rows, discrete quarters) for a flow item: TTM sums merged with fiscal years, by period end."""
    _, pts = se._pick_tag(facts, tags)
    if not pts:
        return [], []
    q = se.quarterly(pts)
    ann = se.annual(pts)
    rows = {r["end"]: r for r in ann}
    for r in _ytd_ttm(se, pts, ann):
        rows.setdefault(r["end"], r)
    for r in se.ttm(q):
        rows[r["end"]] = r                                         # a TTM at a fiscal-year end equals the year
    return sorted(rows.values(), key=lambda r: r["end"]), q


def _at(rows: List[Dict], end: str, lo: int, hi: int) -> Optional[float]:
    """Value of the row whose end is lo..hi days before `end` (closest to the middle)."""
    best, gap = None, None
    mid = (lo + hi) / 2
    for r in rows:
        k = _d(r["end"], end)
        if lo <= k <= hi and (gap is None or abs(k - mid) < gap):
            best, gap = r["val"], abs(k - mid)
    return best


def _cover_shares(facts: Dict[str, Any]) -> Tuple[Optional[float], Optional[str], int]:
    """(shares, as-of, number of share classes) from the latest cover page — classes summed."""
    dei = (facts.get("facts") or {}).get("dei") or {}
    pts = ((dei.get("EntityCommonStockSharesOutstanding") or {}).get("units") or {}).get("shares") or []
    pts = [p for p in pts if p.get("filed") and p.get("val") is not None]
    if not pts:
        return None, None, 0
    last = max(p["filed"] for p in pts)
    cur = [p for p in pts if p["filed"] == last]
    by_end: Dict[str, List[Dict]] = {}
    for p in cur:
        by_end.setdefault(p["end"], []).append(p)
    end = max(by_end)
    vals = {(p.get("frame"), float(p["val"])) for p in by_end[end]}
    return sum(v for _, v in vals), end, len(vals)


def _shares_year_ago(facts: Dict[str, Any], as_of: str) -> Optional[float]:
    dei = (facts.get("facts") or {}).get("dei") or {}
    pts = ((dei.get("EntityCommonStockSharesOutstanding") or {}).get("units") or {}).get("shares") or []
    by_end: Dict[str, Dict[str, float]] = {}
    for p in pts:
        if p.get("val") is not None:
            by_end.setdefault(p["end"], {})[p.get("frame") or p.get("accn") or ""] = float(p["val"])
    cands = [(abs(_d(e, as_of) - 365), sum(by_end[e].values())) for e in by_end if 300 <= _d(e, as_of) <= 430]
    return min(cands)[1] if cands else None


SHARES_FRESH_DAYS = 200


def share_count(facts: Dict[str, Any], period_end: str) -> Dict[str, Any]:
    """Shares outstanding now and a year earlier, from the freshest of: the cover page (classes summed), the balance-sheet
    count, or diluted weighted-average shares of the latest quarter. A count older than SHARES_FRESH_DAYS before the
    latest period is not used (Berkshire's cover count stops in 2011)."""
    from api.providers import sec_edgar as se
    fresh = lambda e: e is not None and _d(e, period_end) <= SHARES_FRESH_DAYS
    shares, asof, classes = _cover_shares(facts)
    if shares and fresh(asof):
        return {"shares": shares, "as_of": asof, "classes": classes, "source": "cover page",
                "year_ago": _shares_year_ago(facts, asof)}
    _, pts = se._pick_tag(facts, ["CommonStockSharesOutstanding"], ("shares",))
    rows = se.instants(pts) if pts else []
    if rows and fresh(rows[-1]["end"]):
        return {"shares": rows[-1]["val"], "as_of": rows[-1]["end"], "classes": 1, "source": "balance sheet",
                "year_ago": _at(rows, rows[-1]["end"], 300, 430)}
    _, pts = se._pick_tag(facts, ["WeightedAverageNumberOfDilutedSharesOutstanding"], ("shares",))
    q = [p for p in pts if p.get("start") and 75 <= _d(p["start"], p["end"]) <= 105]
    if q:
        byend = {r["end"]: r for r in sorted(q, key=lambda p: p["filed"])}       # latest filing per quarter
        rows = [{"end": e, "val": float(byend[e]["val"])} for e in sorted(byend)]
        if fresh(rows[-1]["end"]):
            return {"shares": rows[-1]["val"], "as_of": rows[-1]["end"], "classes": 1, "source": "diluted weighted average",
                    "year_ago": _at(rows, rows[-1]["end"], 300, 430)}
    return {"shares": None, "as_of": None, "classes": 0, "source": None, "year_ago": None}


def latest_periodic_filed(facts: Dict[str, Any]) -> Optional[str]:
    from api.providers import sec_edgar as se
    return se._latest_filed(facts) or None


def fundamentals(facts: Dict[str, Any], today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """Price-independent fundamentals for one company, or None when there is too little recent data."""
    from api.providers import sec_edgar as se
    today = today or date.today()
    facts, rep_info = normalize_facts(facts)
    flows: Dict[str, Tuple[List[Dict], List[Dict]]] = {}
    for name, tags in {**se.DURATION, **EXTRA_DURATION}.items():
        if name in ("cost_of_revenue",):
            continue
        flows[name] = _series(se, facts, tags)
    gpq = se.gross_profit_quarters(facts)
    if gpq:                                                         # gross profit often derived (revenue − cost)
        rows = {r["end"]: r for r in flows["gross_profit"][0]}
        for r in se.ttm(gpq):
            rows.setdefault(r["end"], r)
        flows["gross_profit"] = (sorted(rows.values(), key=lambda r: r["end"]), gpq)
    if not flows["revenue"][0]:
        nii, niiq = _series(se, facts, BANK_NII)
        non, nonq = _series(se, facts, BANK_NONINTEREST)
        if nii and non:
            nm = {r["end"]: r["val"] for r in non}
            qm = {r["end"]: r["val"] for r in nonq}
            flows["revenue"] = ([{**r, "val": r["val"] + nm[r["end"]]} for r in nii if r["end"] in nm],
                                [{**r, "val": r["val"] + qm[r["end"]]} for r in niiq if r["end"] in qm])
    if not flows["operating_income"][0] and flows["pretax_income"][0]:
        # EBIT ≈ pretax income + interest expense when operating income isn't tagged (Eli Lilly, many pharma)
        im = {r["end"]: r["val"] for r in flows["interest_expense"][0]}
        flows["operating_income"] = ([{**r, "val": r["val"] + im.get(r["end"], 0.0)} for r in flows["pretax_income"][0]], [])
    rev_rows, rev_q = flows["revenue"]
    ni_rows = flows["net_income"][0]
    if not ni_rows:
        return None
    end = max(rev_rows[-1]["end"] if rev_rows else "", ni_rows[-1]["end"])     # pre-revenue companies count too
    if _d(end, today.isoformat()) > ACTIVE_DAYS + 120:              # latest period ended ~19+ months ago
        return None

    def cur(name) -> Optional[float]:
        rows = flows[name][0]
        hit = [r for r in rows if r["end"] == end]
        if hit:
            return hit[-1]["val"]
        near = [r for r in rows if 0 <= _d(r["end"], end) <= 100]   # the item's latest twelve months, ≤ 1 quarter older
        return near[-1]["val"] if near else None

    def prev(name, lo=320, hi=410) -> Optional[float]:
        return _at(flows[name][0], end, lo, hi)

    def inst(name) -> List[Dict]:
        if name == "total_liabilities":
            return se.liabilities_instants(facts)
        _, pts = se._pick_tag(facts, se.INSTANT[name])
        return se.instants(pts) if pts else []

    def bal(name, ago: int = 0) -> Optional[float]:
        rows = inst(name)
        if not rows:
            return None
        if not ago:
            ok = [r for r in rows if -10 <= _d(r["end"], end) <= 120]
            return ok[-1]["val"] if ok else None
        return _at(rows, end, ago - 60, ago + 60)

    rev, ni, ebit = cur("revenue"), cur("net_income"), cur("operating_income")
    gp, ocf, capex = cur("gross_profit"), cur("operating_cash_flow"), cur("capex")
    fcf = ocf - capex if ocf is not None and capex is not None else (ocf if ocf is not None and not flows["capex"][0] else None)
    ta, eq = bal("total_assets"), bal("equity")
    cash = (bal("cash") or 0) + (bal("short_term_investments") or 0) if bal("cash") is not None else None
    ltd = bal("long_term_debt")
    debt = (ltd or 0) + (bal("short_term_debt") or 0) if (ltd is not None or bal("short_term_debt") is not None) else None
    pretax, tax = cur("pretax_income"), cur("income_tax")
    interest, dna = cur("interest_expense"), cur("dna")
    tax_rate = _ratio(tax, pretax)
    tax_rate = min(max(tax_rate, 0.0), 0.35) if tax_rate is not None else 0.21
    ic = (eq or 0) + (debt or 0) - (cash or 0) if eq is not None else None
    ebitda = ebit + (dna or 0) if ebit is not None else None
    rev_prev, ni_prev, ebit_prev = prev("revenue"), prev("net_income"), prev("operating_income")
    rev_3y = _at(rev_rows, end, 1040, 1150)
    eps, eps_prev = cur("eps_diluted"), prev("eps_diluted")
    # revenue acceleration from discrete quarters
    accel = None
    if len(rev_q) >= 6:
        qm = {r["end"]: r["val"] for r in rev_q}

        def yoy(e):
            p = _at(rev_q, e, 340, 390)
            return _ratio(qm[e], p) - 1 if p and qm.get(e) is not None and _ratio(qm[e], p) is not None else None
        g1, g0 = yoy(rev_q[-1]["end"]), yoy(rev_q[-2]["end"])
        if g1 is not None and g0 is not None and _d(rev_q[-1]["end"], end) <= 100:
            accel = g1 - g0
    ta_prev = bal("total_assets", 365)
    avg_ta = (ta + ta_prev) / 2 if ta and ta_prev else ta
    sc = share_count(facts, end)
    shares, shares_asof, classes, sh_prev = sc["shares"], sc["as_of"], sc["classes"], sc["year_ago"]
    implied = _ratio(ni, eps) if ni is not None and eps not in (None, 0) and ni and eps and (ni > 0) == (eps > 0) else None

    out: Dict[str, Any] = {
        "name": facts.get("entityName"), "period_end": end, "filed": latest_periodic_filed(facts),
        "basis": "ttm" if any(r.get("method") for r in rev_rows if r["end"] == end) else "fiscal year",
        "revenue": rev, "net_income": ni, "ebit": ebit, "ebitda": ebitda, "fcf": fcf, "equity": eq, "total_assets": ta,
        "debt": debt, "cash": cash, "minority_interest": bal("minority_interest"), "dividends": cur("dividends_paid"),
        "buybacks": cur("buybacks"), "shares": shares, "shares_as_of": shares_asof, "share_classes": classes, "shares_source": sc["source"],
        "implied_shares": implied,
        "revenue_growth": (_ratio(rev, rev_prev) - 1) if _ratio(rev, rev_prev) is not None else None,
        "revenue_cagr_3y": (_ratio(rev, rev_3y) ** (1 / 3) - 1) if _ratio(rev, rev_3y) not in (None, 0) and _ratio(rev, rev_3y) > 0 else None,
        "revenue_acceleration": accel,
        "eps_growth": (eps / eps_prev - 1) if eps is not None and eps_prev and eps > 0 and eps_prev > 0 else None,
        "gross_margin": _ratio(gp, rev), "operating_margin": _ratio(ebit, rev), "net_margin": _ratio(ni, rev),
        "op_margin_change": (_ratio(ebit, rev) - _ratio(ebit_prev, rev_prev))
        if _ratio(ebit, rev) is not None and _ratio(ebit_prev, rev_prev) is not None else None,
        "fcf_margin": _ratio(fcf, rev), "roe": _ratio(ni, eq), "roa": _ratio(ni, ta),
        "roic": _ratio(ebit * (1 - tax_rate), ic) if ebit is not None and ic and ic > 0 else None,
        "gp_to_assets": _ratio(gp, ta),
        "net_debt_to_ebitda": _ratio((debt or 0) - (cash or 0), ebitda) if debt is not None and ebitda and ebitda > 0 else None,
        "debt_to_equity": _ratio(debt, eq) if debt is not None else None,
        "current_ratio": _ratio(bal("current_assets"), bal("current_liabilities")),
        "interest_coverage": _ratio(ebit, interest) if interest and interest > 0 else None,
        "share_change_1y": (shares / sh_prev - 1) if shares and sh_prev else None,
        "sbc_to_revenue": _ratio(cur("sbc"), rev),
        "accruals": _ratio(ni - ocf, avg_ta) if ni is not None and ocf is not None else None,
        "piotroski": _piotroski(se, facts, flows),
    }
    if rev is not None and rev <= 0:                                 # pre-revenue: margins are not meaningful
        for k in ("gross_margin", "operating_margin", "net_margin", "fcf_margin", "sbc_to_revenue", "revenue_growth"):
            out[k] = None
    out["currency"], out["foreign"] = rep_info["currency"], rep_info["foreign"]
    return out


def _piotroski(se, facts, flows) -> Optional[int]:
    ni_a = se.annual(se._pick_tag(facts, se.DURATION["net_income"])[1])
    rev_a = se.annual(se._pick_tag(facts, se.DURATION["revenue"])[1])
    cfo_a = se.annual(se._pick_tag(facts, se.DURATION["operating_cash_flow"])[1])
    if len(ni_a) < 2 or len(rev_a) < 2:
        return None
    e1, e0 = ni_a[-1]["end"], ni_a[-2]["end"]

    def at(rows, e):
        v = [r["val"] for r in rows if r["end"] <= e and _d(r["end"], e) <= 120]
        return v[-1] if v else None

    def inst(name):
        _, pts = se._pick_tag(facts, se.INSTANT[name])
        return se.instants(pts) if pts else []
    ta, ltd, ca, cl = inst("total_assets"), inst("long_term_debt"), inst("current_assets"), inst("current_liabilities")
    A1, A0 = at(ta, e1), at(ta, e0)
    if not A1 or not A0:
        return None
    rev1, rev0 = at(rev_a, e1), at(rev_a, e0)
    gp_a = flows["gross_profit"][0]
    gp1, gp0 = at(gp_a, e1), at(gp_a, e0)
    roa1, roa0 = ni_a[-1]["val"] / A1, ni_a[-2]["val"] / A0
    cfo1 = at(cfo_a, e1)
    sh = se.shares_series(facts)
    s1, s0 = at(sh, e1), at(sh, e0)
    cr1 = _ratio(at(ca, e1), at(cl, e1))
    cr0 = _ratio(at(ca, e0), at(cl, e0))
    tests = [roa1 > 0, cfo1 is not None and cfo1 > 0, roa1 > roa0, cfo1 is not None and cfo1 > ni_a[-1]["val"],
             (at(ltd, e1) or 0) / A1 <= (at(ltd, e0) or 0) / A0,
             cr1 is not None and cr0 is not None and cr1 > cr0,
             s1 is not None and s0 is not None and s1 <= s0 * 1.005,
             bool(gp1 is not None and gp0 is not None and rev1 and rev0 and gp1 / rev1 > gp0 / rev0),
             bool(rev1 and rev0 and rev1 / A1 > rev0 / A0)]
    return int(sum(bool(t) for t in tests))


MONEY_FIELDS = ("revenue", "net_income", "ebit", "ebitda", "fcf", "equity", "total_assets", "debt", "cash",
                "minority_interest", "dividends", "buybacks")


def price_metrics(f: Dict[str, Any], price: Optional[float], closes: Optional[List[float]], volumes: Optional[List[float]],
                  sector: Optional[str], class_spread: float = 1.0, fx: Optional[float] = None,
                  listing_shares: Optional[float] = None, listing_required: Optional[bool] = None) -> Dict[str, Any]:
    """Valuation and momentum for one company from its fundamentals and recent daily closes (oldest first).

    Foreign filers: `fx` is units of the reporting currency per USD (statement figures are converted at today's rate, so
    multiples compare like with like; growth and margins stay in the reporting currency), and `listing_shares` is the
    share count of the US listing in its own units (ADR-equivalent), since one ADR can be several ordinary shares."""
    out: Dict[str, Any] = {"price": price}
    ccy = f.get("currency") or "USD"
    if ccy != "USD":
        if not fx:
            f = {**f, **{k: None for k in MONEY_FIELDS}}
            out["note"] = f"Reports in {ccy}; no exchange rate available — valuation not computed."
        else:
            f = {**f, **{k: (f[k] / fx if isinstance(f.get(k), (int, float)) else None) for k in MONEY_FIELDS}}
    shares = f.get("shares")
    required = bool(f.get("foreign")) if listing_required is None else listing_required
    listing_used = False
    filing = shares
    if listing_shares and (not filing or 0.005 <= listing_shares / filing <= 200):
        # A depositary share (ADS) is several ordinary shares (BeOne: 13), so the filing's count times the ADS price
        # overstates the value. Foreign-format filers always use the listing's own count; a 10-K filer based abroad
        # does when the two counts differ materially.
        if required or not filing or abs(listing_shares / filing - 1) > 0.15:
            shares, listing_used = listing_shares, True
            if filing and abs(listing_shares / filing - 1) > 0.15:
                out["ads_note"] = f"1 US-listed share ≈ {filing / listing_shares:.3g} ordinary shares (depositary share)"
    elif required:
        shares = None
        if "note" not in out:
            out["note"] = "Foreign filer without a known US-listing share count (ADR ratio) — valuation not computed."
    if listing_used or required:
        class_spread = 1.0                                      # the listing count already fixes the class question
    # Multi-class companies whose cover-page classes trade at very different prices (BRK.A/B): the cover count can't be
    # multiplied by one class's price. When the summed count disagrees with the shares implied by EPS, leave valuation
    # blank rather than show a wrong market cap.
    impl = f.get("implied_shares")
    if listing_used or required:
        pass
    elif shares and (class_spread > 5 or (impl and f.get("share_classes", 1) > 1 and not 0.65 <= shares / impl <= 1.5)):
        shares = None
        out["note"] = "Share classes trade at very different prices — valuation not computed."
    elif not shares and "note" not in out:
        out["note"] = "No current share count in the filings — valuation not computed."
    mcap = price * shares if price and shares else None
    out["market_cap"] = mcap
    fin = sector == "Financials"
    ev = None
    if mcap is not None and not fin:
        ev = mcap + (f.get("debt") or 0) + (f.get("minority_interest") or 0) - (f.get("cash") or 0)
    out["enterprise_value"] = ev
    ni, rev, ebit, fcf, eq = f.get("net_income"), f.get("revenue"), f.get("ebit"), f.get("fcf"), f.get("equity")
    out["pe"] = _ratio(mcap, ni) if ni and ni > 0 else None
    out["earnings_yield"] = _ratio(ni, mcap)
    out["ev_ebit"] = _ratio(ev, ebit) if ev and ebit and ebit > 0 and ev > 0 else None
    out["ev_sales"] = _ratio(ev, rev) if ev and ev > 0 and rev and rev > 0 else None
    out["pb"] = _ratio(mcap, eq)
    out["fcf_yield"] = _ratio(fcf, mcap)
    div = abs(f["dividends"]) if f.get("dividends") is not None else None
    bb = abs(f["buybacks"]) if f.get("buybacks") is not None else None
    out["dividend_yield"] = _ratio(div, mcap) if div is not None else (0.0 if mcap else None)
    out["shareholder_yield"] = _ratio((div or 0) + (bb or 0), mcap) if mcap else None
    c = [x for x in (closes or []) if x is not None and math.isfinite(x) and x > 0]
    if c:
        last = c[-1]
        out["ret_1m"] = last / c[-22] - 1 if len(c) >= 22 else None
        out["ret_6m"] = last / c[-127] - 1 if len(c) >= 127 else None
        out["ret_12_1"] = c[-22] / c[-253] - 1 if len(c) >= 253 else None
        out["off_52w_high"] = last / max(c[-252:]) - 1 if len(c) >= 120 else None
        w = c[-253:]
        if len(w) >= 121:
            rets = [b / a - 1 for a, b in zip(w, w[1:])]
            m = sum(rets) / len(rets)
            out["volatility"] = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1)) * math.sqrt(252)
    v = volumes or []
    if c and v and len(v) == len(closes or []):
        pairs = [(a, b) for a, b in zip((closes or [])[-20:], v[-20:]) if a and b and math.isfinite(a) and math.isfinite(b)]
        out["adv_20d"] = sum(a * b for a, b in pairs) / len(pairs) if pairs else None
    if fin:
        for k in NOT_MEANINGFUL_FOR_FINANCIALS:
            out[k] = None
    return out


# ── Percentiles ───────────────────────────────────────────────────────────────────────────────────────────────────────
def add_percentiles(rows: List[Dict[str, Any]]) -> None:
    """For every metric, each row's percentile (0–100, higher value → higher percentile) within its sector, in place."""
    by_sector: Dict[str, List[Dict]] = {}
    for r in rows:
        by_sector.setdefault(r.get("sector") or "Other", []).append(r)
    for r in rows:
        r["pct"] = {}
    for group in by_sector.values():
        for k in METRIC_KEYS:
            vals = sorted((r[k], i) for i, r in enumerate(group) if r.get(k) is not None)
            n = len(vals)
            if n < 5:                                              # too few peers to rank
                continue
            pos = 0
            while pos < n:                                        # ties share the average rank
                j = pos
                while j + 1 < n and vals[j + 1][0] == vals[pos][0]:
                    j += 1
                p = round(100 * ((pos + j) / 2) / (n - 1), 1) if n > 1 else 50.0
                for t in range(pos, j + 1):
                    group[vals[t][1]]["pct"][k] = p
                pos = j + 1


def add_factor_scores(rows: List[Dict[str, Any]]) -> None:
    """Factor scores from the sector percentiles already on each row (run add_percentiles first), in place. A score needs
    at least two of its components (one for low volatility); otherwise it is blank."""
    for r in rows:
        pct = r.get("pct") or {}
        for f in FACTORS:
            vals = [(pct[c] if d > 0 else 100 - pct[c]) for c, d in f["components"] if pct.get(c) is not None]
            need = 1 if len(f["components"]) == 1 else 2
            r[f["key"]] = round(sum(vals) / len(vals), 1) if len(vals) >= need else None


def _verdict(t: Optional[float], ic: Optional[float]) -> str:
    if t is None or ic is None:
        return "not tested"
    return "supported" if t >= 2 else "weak" if t >= 1 else "no evidence"


def factor_evidence() -> Dict[str, Any]:
    """What the platform's signal lab found for each factor: rank IC and its t-statistic of the matching signals, per
    universe tested (S&P 500; mid + small caps), from the lab's last saved run."""
    from api.quant import alphalab
    runs = []
    for uni in ("sp500", "sp1000"):
        try:
            r = alphalab.saved_result(uni)
        except Exception:                                        # noqa: BLE001
            r = None
        if r:
            runs.append(r)
    out = {}
    for f in FACTORS:
        tests = []
        for r in runs:
            by = {x.get("id"): x for x in r.get("signals") or []}
            for sid in f["lab"]:
                x = by.get(sid) or {}
                ic, t = x.get("ic_mean"), x.get("ic_t")
                tests.append({"universe": r.get("universe_label"), "as_of": r.get("as_of"), "since": r.get("start"),
                              "signal": x.get("name") or sid, "ic": ic, "t": t, "verdict": _verdict(t, ic)})
        best = max((x["t"] for x in tests if x["t"] is not None), default=None)
        out[f["key"]] = {"label": f["label"], "tests": tests,
                         "verdict": _verdict(best, 0.0 if best is not None else None) if tests else "not tested"}
    return {"factors": out, "note": "Rank IC = correlation of the signal with next month's return across stocks; |t| ≥ 2 is "
                                    "the usual bar for a reliable effect. Lab results: Stock signal lab (ALPHA)."}


def profile(symbol: str) -> Dict[str, Any]:
    """One stock's factor profile: the five scores, each component with its value and sector percentile, and the lab's
    evidence for each factor."""
    t = load_table()
    if not t:
        raise LookupError("The fundamental table hasn't been built yet.")
    sym = symbol.strip().upper().replace(".", "-")
    row = next((r for r in t["rows"] if r["symbol"] == sym), None)
    if row is None:                                              # an answer, not an error: most of the world isn't covered
        return {"symbol": sym, "available": False, "source": SOURCE,
                "reason": f"{sym} isn't in the fundamental table (not a US-listed SEC filer with current XBRL statements)."}
    peers = sum(1 for r in t["rows"] if r.get("sector") == row.get("sector"))
    pct = row.get("pct") or {}
    ev = factor_evidence()
    factors = []
    for f in FACTORS:
        factors.append({"key": f["key"], "label": f["label"], "score": row.get(f["key"]),
                        "components": [{"metric": c, "label": _LABELS[c], "direction": "higher" if d > 0 else "lower",
                                        "value": row.get(c), "sector_pct": pct.get(c)} for c, d in f["components"]],
                        "evidence": ev["factors"][f["key"]]})
    return {"symbol": sym, "available": True, "name": row.get("name"), "sector": row.get("sector"), "industry": row.get("industry"),
            "peers": peers, "period_end": row.get("period_end"), "currency": row.get("currency"), "note": row.get("note"),
            "factors": factors, "evidence_note": ev["note"], "built_at": t.get("built_at"), "price_date": t.get("price_date"),
            "source": SOURCE, "method": "Each score is the average of its components' percentiles within the sector (0–100); "
                                        "a style description, not a forecast."}


# ── Screening ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _validate_spec(spec: Dict[str, Any]) -> Dict[str, Any]:
    filters = spec.get("filters") or []
    if not isinstance(filters, list) or len(filters) > 25:
        raise ValueError("Up to 25 filters.")
    clean = []
    for f in filters:
        k = (f or {}).get("metric")
        if k not in METRIC_KEYS:
            raise ValueError(f"Unknown metric: {k!r}.")
        row = {"metric": k}
        for b in ("min", "max", "pct_min", "pct_max"):
            v = f.get(b)
            if v is None or v == "":
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k} {b} must be a number.")
            if not math.isfinite(v):
                raise ValueError(f"{k} {b} must be finite.")
            if b.startswith("pct") and not 0 <= v <= 100:
                raise ValueError("Sector percentiles run from 0 to 100.")
            row[b] = v
        if len(row) > 1:
            clean.append(row)
    sectors = [s for s in (spec.get("sectors") or []) if s in SECTORS]
    sort = spec.get("sort") or "market_cap"
    if sort not in METRIC_KEYS and sort not in ("symbol", "name", "sector"):
        raise ValueError(f"Unknown sort: {sort!r}.")
    return {"filters": clean, "sectors": sectors, "sort": sort, "desc": bool(spec.get("desc", True)),
            "exclude_financials": bool(spec.get("exclude_financials", False))}


def passes(row: Dict[str, Any], spec: Dict[str, Any]) -> bool:
    if spec["sectors"] and row.get("sector") not in spec["sectors"]:
        return False
    if spec.get("exclude_financials") and row.get("sector") in ("Financials", "Real Estate"):
        return False
    for f in spec["filters"]:
        k = f["metric"]
        v = row.get(k)
        if ("min" in f or "max" in f) and v is None:
            return False
        if "min" in f and v < f["min"]:
            return False
        if "max" in f and v > f["max"]:
            return False
        if "pct_min" in f or "pct_max" in f:
            p = (row.get("pct") or {}).get(k)
            if p is None or ("pct_min" in f and p < f["pct_min"]) or ("pct_max" in f and p > f["pct_max"]):
                return False
    return True


def run_spec(spec: Dict[str, Any], table: Optional[Dict[str, Any]] = None, limit: int = 100, offset: int = 0) -> Dict[str, Any]:
    """Rows of the current table that pass a screen, sorted and paged, with a sector breakdown of all matches."""
    spec = _validate_spec(spec)
    table = table or load_table()
    if not table:
        raise LookupError("The fundamental table hasn't been built yet — start a build (it takes a few minutes the first time).")
    hits = [r for r in table["rows"] if passes(r, spec)]
    key = spec["sort"]
    present = [r for r in hits if r.get(key) is not None]
    missing = [r for r in hits if r.get(key) is None]
    present.sort(key=lambda r: (r[key].lower() if isinstance(r[key], str) else r[key]), reverse=spec["desc"])
    ordered = present + missing
    sectors: Dict[str, int] = {}
    for r in hits:
        sectors[r.get("sector") or "Other"] = sectors.get(r.get("sector") or "Other", 0) + 1
    limit = max(1, min(int(limit), 500))
    return {"total": len(table["rows"]), "matched": len(hits), "rows": ordered[offset:offset + limit],
            "symbols": [r["symbol"] for r in ordered], "sectors": sorted(sectors.items(), key=lambda x: -x[1]),
            "spec": spec, "built_at": table.get("built_at"), "price_date": table.get("price_date"),
            "source": SOURCE, "coverage": table.get("coverage"),
            "method": "Trailing twelve months from discrete quarters as first filed, else the latest fiscal year."}


# ── Table storage ─────────────────────────────────────────────────────────────────────────────────────────────────────
def load_table() -> Optional[Dict[str, Any]]:
    try:
        m = TABLE_FILE.stat().st_mtime
    except OSError:
        return None
    if _table_mem["mtime"] != m:
        _table_mem.update(mtime=m, data=json.loads(TABLE_FILE.read_text()))
    return _table_mem["data"]


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    tmp.replace(path)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


# ── EDGAR form index: who filed a periodic report when ───────────────────────────────────────────────────────────────
def _quarters_since(d: date, until: date) -> List[Tuple[int, int]]:
    out, y, q = [], d.year, (d.month - 1) // 3 + 1
    while (y, q) <= (until.year, (until.month - 1) // 3 + 1):
        out.append((y, q))
        y, q = (y + 1, 1) if q == 4 else (y, q + 1)
    return out


def parse_form_index(text: str) -> Dict[int, str]:
    """{CIK: latest periodic filing date} from an EDGAR form.idx file."""
    from api.providers.sec_edgar import PERIODIC_FORMS
    out: Dict[int, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0] not in PERIODIC_FORMS:
            continue
        try:
            cik, filed = int(parts[-3]), parts[-2]
        except ValueError:
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", filed) and filed > out.get(cik, ""):
            out[cik] = filed
    return out


def recent_periodic_filers(since: date, today: Optional[date] = None) -> Dict[int, str]:
    """{CIK: latest 10-Q/10-K/20-F/40-F filing date} for filings since `since` (EDGAR quarterly form index; past quarters
    cached for good, the current one for 12 hours)."""
    import requests
    from api.providers import sec_edgar as se
    today = today or date.today()
    cur = (today.year, (today.month - 1) // 3 + 1)
    out: Dict[int, str] = {}
    for y, q in _quarters_since(since, today):
        path = INDEX_DIR / f"{y}Q{q}.json"
        parsed = None
        if path.exists() and ((y, q) != cur or time.time() - path.stat().st_mtime < 12 * 3600):
            parsed = {int(k): v for k, v in _read_json(path, {}).items()}
        if parsed is None:
            se.wait_for_request_slot()
            r = requests.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx",
                             headers={"User-Agent": se.USER_AGENT, "Accept-Encoding": "gzip, deflate"}, timeout=120)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            parsed = parse_form_index(r.text)
            _write_json(path, {str(k): v for k, v in parsed.items()})
        for k, v in parsed.items():
            if v >= since.isoformat() and v > out.get(k, ""):
                out[k] = v
    return out


# ── Building the table ────────────────────────────────────────────────────────────────────────────────────────────────
def _from_facts(cik: int, facts: Dict[str, Any]) -> Tuple[int, Optional[str], Optional[Dict[str, Any]], Optional[str]]:
    from api.providers import sec_edgar as se
    fund = fundamentals(facts)
    # A new holding company (ExxonMobil 2026) files under a new CIK with little history: flag it for the main process,
    # which merges the predecessor's facts (sec_edgar.company_facts).
    if fund is None and se._predecessor_cik(facts, cik):
        return cik, latest_periodic_filed(facts), None, "predecessor"
    return cik, latest_periodic_filed(facts), fund, None


def _bulk_job(args: Tuple[int, str]) -> Tuple[int, Optional[str], Optional[Dict[str, Any]], Optional[str]]:
    """(cik, latest filed, fundamentals, error) for one bulk companyfacts file — runs in a worker process."""
    cik, path = args
    try:
        return _from_facts(cik, json.loads(Path(path).read_text()))
    except Exception as e:                                       # noqa: BLE001 — one bad file never stops a build
        return cik, None, None, f"{type(e).__name__}: {e}"


_zip_handles: Dict[str, Any] = {}


def _zip_job(args: Tuple[int, str]) -> Tuple[int, Optional[str], Optional[Dict[str, Any]], Optional[str]]:
    """Like _bulk_job, reading the member from the companyfacts.zip archive (one open handle per worker)."""
    import zipfile
    cik, path = args
    try:
        z = _zip_handles.get(path)
        if z is None:
            z = _zip_handles[path] = zipfile.ZipFile(path)
        return _from_facts(cik, json.loads(z.read(f"CIK{cik:010d}.json")))
    except KeyError:
        return cik, None, None, "not in archive"
    except Exception as e:                                       # noqa: BLE001
        return cik, None, None, f"{type(e).__name__}: {e}"


def _download_zip() -> Path:
    """SEC's nightly companyfacts.zip, streamed to disk (kept only for the build that needed it)."""
    import requests
    from api.providers import sec_edgar as se
    STORE.mkdir(parents=True, exist_ok=True)
    if ZIP_FILE.exists() and time.time() - ZIP_FILE.stat().st_mtime < 20 * 3600:
        return ZIP_FILE
    part = ZIP_FILE.with_suffix(".part")
    se.wait_for_request_slot()
    with requests.get(ZIP_URL, headers={"User-Agent": se.USER_AGENT}, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        got = 0
        with open(part, "wb") as fh:
            for chunk in r.iter_content(chunk_size=4 << 20):
                fh.write(chunk)
                got += len(chunk)
                _progress("downloading SEC bulk archive (MB)", got >> 20, total >> 20)
    part.replace(ZIP_FILE)
    return ZIP_FILE


US_STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH "
                 "OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR VI GU AS MP".split())


def _company_rec(d: Dict[str, Any]) -> Dict[str, Any]:
    """Sector code and whether the company is based or incorporated abroad (its US listing may be a depositary share)."""
    addr = (d.get("addresses") or {}).get("business") or {}
    inc = (d.get("stateOfIncorporation") or "").strip().upper()
    return {"sic": d.get("sic"), "sic_desc": d.get("sicDescription"),
            "foreign_loc": bool(addr.get("isForeignLocation") == 1 or (inc and inc not in US_STATES))}


def _sic_for(ciks: Iterable[int], fetch_missing: bool) -> Dict[str, Any]:
    """{cik: {sic, sic_desc, foreign_loc}} — cached; bulk submissions files first, then the live feed for the rest."""
    from api.providers import sec_edgar as se
    cache = _read_json(SIC_FILE, {})
    changed = False
    for cik in ciks:
        if "foreign_loc" in (cache.get(str(cik)) or {}):
            continue
        rec = None
        f = se._bulk_file("submissions", cik)
        if f:
            try:
                rec = _company_rec(json.loads(f.read_text()))
            except Exception:
                rec = None
        if rec is None and fetch_missing:
            try:
                rec = _company_rec(se._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json") or {})
            except Exception as e:                               # noqa: BLE001
                logger.info("[fscreen] SIC for CIK %s: %s", cik, e)
        if rec is not None:
            cache[str(cik)] = rec
            changed = True
    if changed:
        _write_json(SIC_FILE, cache)
    return cache


def _prices() -> Tuple[Optional[str], Dict[str, Dict[str, Any]]]:
    """(price date, {ticker: {close, closes[], volumes[]}}) from the Massive store — last ~260 sessions, split-adjusted."""
    from api.providers import massive
    days = massive.stored_days()
    if not days:
        return None, {}
    last = massive.read_day(days[-1])
    if last is None or last.empty:
        return None, {}
    # a blank ticker comes back as NaN on newer pandas even after astype(str): keep real strings only
    tickers = [t for t in last["ticker"].tolist() if isinstance(t, str) and re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", t)]
    yahoo = [t.replace(".", "-") for t in tickers]
    closes = massive.panel(yahoo, days=260, field="c")
    vols = massive.panel(yahoo, days=260, field="v")
    out: Dict[str, Dict[str, Any]] = {}
    for t in closes.columns:
        c = closes[t].tolist()
        v = vols[t].tolist() if t in vols.columns else []
        lastc = next((x for x in reversed(c) if x == x), None)
        if lastc:
            out[t] = {"close": float(lastc), "closes": [float(x) if x == x else None for x in c],
                      "volumes": [float(x) if x == x else None for x in v]}
    return days[-1].isoformat(), out


LISTING_FILE = STORE / "listing_shares.json"
LISTING_TTL_DAYS = 30


def fx_per_usd(ccys: Iterable[str]) -> Dict[str, float]:
    """Units of each currency per 1 USD: the latest ECB reference rate (one request, ~30 currencies), then Yahoo's daily
    close for currencies the ECB doesn't publish (TWD, CLP, …). USD is 1; a currency with neither is left out."""
    from api.marketdata.core import _download_nolock, ecb_fixings
    out = {"USD": 1.0}
    want = {c for c in ccys if c and c != "USD"}
    ecb = ecb_fixings(10)
    if ecb:
        latest = ecb[max(ecb)]
        out.update({c: float(latest[c]) for c in want if latest.get(c)})
    need = sorted(want - set(out))
    if not need:
        return out
    try:
        df = _download_nolock([f"{c}=X" for c in need], period="10d", progress=False, group_by="ticker", threads=True)
    except Exception as e:                                       # noqa: BLE001 — valuation for those rows stays blank
        logger.warning("[fscreen] FX download failed: %s", e)
        return out
    for c in need:
        try:
            ser = (df[f"{c}=X"]["Close"] if len(need) > 1 else df["Close"]).dropna()
            v = float(ser.iloc[-1])
            if math.isfinite(v) and v > 0:
                out[c] = v
        except Exception:                                        # noqa: BLE001
            pass
    return out


def listing_shares(tickers: List[str]) -> Dict[str, float]:
    """Shares of each US listing in its own units (ADR-equivalent for an ADR): Yahoo's market cap ÷ its price, from the
    same quote. Cached for LISTING_TTL_DAYS — share counts move slowly — so a nightly build asks Yahoo about a few."""
    from api.marketdata.core import _info
    cache = _read_json(LISTING_FILE, {})
    now = time.time()
    todo = [t for t in tickers if now - (cache.get(t) or {}).get("at", 0) > LISTING_TTL_DAYS * 86400]
    for i, t in enumerate(todo):
        if i % 20 == 0:
            _progress("US-listing share counts (Yahoo)", i, len(todo))
        rec: Dict[str, Any] = {"at": now, "shares": None}
        try:
            info = _info(t)
            px_ = info.get("regularMarketPrice") or info.get("previousClose")
            mc = info.get("marketCap")
            if info.get("currency") == "USD" and px_ and mc and px_ > 0:
                rec["shares"] = float(mc) / float(px_)
        except Exception as e:                                   # noqa: BLE001 — retried after the TTL
            logger.info("[fscreen] listing shares %s: %s", t, e)
            rec["at"] = now - (LISTING_TTL_DAYS - 2) * 86400     # a failure is retried in two days, not thirty
        cache[t] = rec
        time.sleep(0.5)                                          # gentle on Yahoo: a first build asks about ~900 listings
        if i % 50 == 49:
            _write_json(LISTING_FILE, cache)
    if todo:
        _write_json(LISTING_FILE, cache)
    return {t: cache[t]["shares"] for t in tickers if (cache.get(t) or {}).get("shares")}


def _pool() -> ProcessPoolExecutor:
    """Worker processes for parsing filings. Always spawned, never forked: the API server is multi-threaded, and a forked
    copy of a threaded process can deadlock on a lock some other thread held at fork time."""
    import multiprocessing
    return ProcessPoolExecutor(max_workers=WORKERS, mp_context=multiprocessing.get_context("spawn"))


def _progress(stage: str, done: int = 0, todo: int = 0) -> None:
    _state.update(stage=stage, done=done, todo=todo)


def build(max_api_fetch: int = MAX_API_FETCH) -> Dict[str, Any]:
    """Rebuild the whole table (blocking). Returns the build summary."""
    from api.providers import sec_edgar as se
    t0 = time.time()
    today = date.today()
    _progress("prices")
    price_date, px = _prices()
    if not px:
        raise RuntimeError("No Massive price store yet — the screener needs the daily-bar store (MASSIVE_API_KEY).")
    _progress("tickers")
    tmap = se.ticker_map()
    by_cik: Dict[int, List[str]] = {}
    for t, v in tmap.items():
        if t in px:
            by_cik.setdefault(v["cik"], []).append(t)
    # one listing per company: the most traded of its tickers
    def adv(t):
        p = px[t]
        pairs = [(a, b) for a, b in zip(p["closes"][-20:], p["volumes"][-20:]) if a and b]
        return sum(a * b for a, b in pairs) / len(pairs) if pairs else 0.0
    primary = {cik: max(ts, key=adv) for cik, ts in by_cik.items()}

    _progress("filing index")
    cache = _read_json(CACHE_FILE, {})
    if cache.get("_version") != CACHE_VERSION:
        cache = {"_version": CACHE_VERSION}
    try:
        recent = recent_periodic_filers(today - timedelta(days=200), today)
    except Exception as e:                                       # noqa: BLE001 — the index is an optimisation, not a must
        logger.warning("[fscreen] EDGAR form index unavailable (%s) — using what is on disk", e)
        recent = {}

    # Decide each company's source: cache (still current) → bulk file → live API
    _progress("reading filings")
    bulk_jobs, api_todo, successors = [], [], []
    sources = {"cached": 0, "bulk": 0, "api": 0, "deferred": 0, "errors": 0}
    for cik in primary:
        hit = cache.get(str(cik))
        known = recent.get(cik)
        if hit and (not known or (hit.get("filed") or "") >= known):
            sources["cached"] += 1
            continue
        f = se._bulk_file("companyfacts", cik)
        if f:
            bulk_jobs.append((cik, str(f)))
        else:
            api_todo.append(cik)
    done = 0
    _progress("reading filings", 0, len(bulk_jobs))
    if bulk_jobs:
        with _pool() as ex:
            for cik, filed, fund, err in ex.map(_bulk_job, bulk_jobs, chunksize=16):
                done += 1
                if done % 200 == 0:
                    _progress("reading filings", done, len(bulk_jobs))
                known = recent.get(cik)
                if err == "predecessor":
                    successors.append(cik)
                    continue
                if err:
                    sources["errors"] += 1
                    continue
                if known and (filed or "") < known:              # the archive predates the newest filing
                    api_todo.append(cik)
                    continue
                cache[str(cik)] = {"filed": filed, "f": fund}
                sources["bulk"] += 1
    _write_json(CACHE_FILE, cache)

    # Many stale companies: read them from SEC's nightly archive instead of one request each
    if len(api_todo) > ZIP_THRESHOLD:
        try:
            zpath = str(_download_zip())
            jobs, api_todo = [(c, zpath) for c in api_todo], []
            done = 0
            with _pool() as ex:
                for cik, filed, fund, err in ex.map(_zip_job, jobs, chunksize=16):
                    done += 1
                    if done % 200 == 0:
                        _progress("reading SEC bulk archive", done, len(jobs))
                    known = recent.get(cik)
                    if err == "predecessor":
                        successors.append(cik)
                        continue
                    if err or (known and (filed or "") < known):
                        api_todo.append(cik)                      # filed after tonight's archive, or not in it
                        continue
                    cache[str(cik)] = {"filed": filed, "f": fund}
                    sources["bulk"] += 1
            _write_json(CACHE_FILE, cache)
        except Exception as e:                                   # noqa: BLE001 — fall back to per-company requests
            logger.warning("[fscreen] bulk archive unavailable (%s) — fetching companies one by one", e)
        finally:
            if os.getenv("FSCREEN_KEEP_ZIP") != "1":
                ZIP_FILE.unlink(missing_ok=True)

    # Live API for companies with no bulk file or a newer filing than the archive — largest companies first
    api_todo.sort(key=lambda c: -adv(primary[c]))
    deferred = api_todo[max_api_fetch:]
    api_todo = api_todo[:max_api_fetch]
    sources["deferred"] = len(deferred)
    for i, cik in enumerate(api_todo):
        if i % 25 == 0:
            _progress("fetching new filings from SEC", i, len(api_todo))
        try:
            facts = se._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
            if facts:
                _, filed, fund, err = _from_facts(cik, facts)
                if err == "predecessor":
                    successors.append(cik)
                    continue
                cache[str(cik)] = {"filed": filed, "f": fund}
                sources["api"] += 1
        except se.EdgarError:
            raise
        except Exception as e:                                   # noqa: BLE001
            sources["errors"] += 1
            logger.info("[fscreen] CIK %s: %s", cik, e)
        if i % 250 == 249:
            _write_json(CACHE_FILE, cache)
    # New holding companies: merge the predecessor registrant's history (a handful; uses the live API when needed)
    for cik in successors:
        try:
            facts = se.company_facts(cik)
            if facts:
                cache[str(cik)] = {"filed": latest_periodic_filed(facts), "f": fundamentals(facts)}
                sources["api"] += 1
        except Exception as e:                                   # noqa: BLE001
            sources["errors"] += 1
            logger.info("[fscreen] successor CIK %s: %s", cik, e)
    _write_json(CACHE_FILE, cache)

    _progress("sectors")
    sic = _sic_for(primary, fetch_missing=True)
    live = {cik: cache[str(cik)]["f"] for cik in primary if (cache.get(str(cik)) or {}).get("f")}
    _progress("exchange rates")
    fx = fx_per_usd(f.get("currency") or "USD" for f in live.values())
    # US-listing share counts: foreign-format filers, and 10-K filers based abroad (their listing may be an ADS)
    abroad = [primary[c] for c, f in live.items() if f.get("foreign") or (sic.get(str(c)) or {}).get("foreign_loc")]
    ls = listing_shares(abroad) if abroad else {}
    _progress("assembling")
    rows, excluded = [], {"no_fundamentals": 0, "inactive": 0, "blank_check_or_unknown_sector": 0}
    for cik, ticker in primary.items():
        hit = cache.get(str(cik))
        fund = (hit or {}).get("f")
        if not fund:
            excluded["no_fundamentals"] += 1
            continue
        filed = hit.get("filed") or ""
        if not filed or (today - date.fromisoformat(filed)).days > ACTIVE_DAYS:
            excluded["inactive"] += 1
            continue
        s = sic.get(str(cik)) or {}
        sector = sic_sector(s.get("sic"))
        if sector is None:
            excluded["blank_check_or_unknown_sector"] += 1
            continue
        p = px[ticker]
        # other share classes worth comparing: actively traded common lines, not preferreds, notes or ETNs (JPM's VYLD)
        floor = 0.05 * adv(ticker)
        cls = [px[t]["close"] for t in by_cik[cik] if adv(t) >= floor and not re.search(r"-(P[A-Z]?|WT|U|R)$", t)]
        ccy = fund.get("currency") or "USD"
        pm = price_metrics(fund, p["close"], p["closes"], p["volumes"], sector,
                           class_spread=max(cls) / min(cls) if len(cls) > 1 and min(cls) > 0 else 1.0,
                           fx=fx.get(ccy), listing_shares=ls.get(ticker), listing_required=bool(fund.get("foreign")))
        row = {"symbol": ticker, "cik": cik, "name": fund.get("name") or tmap[ticker]["name"], "sector": sector,
               "industry": s.get("sic_desc"), "sic": s.get("sic"), "filed": filed, "period_end": fund.get("period_end"),
               "basis": fund.get("basis"), "currency": ccy, "foreign": bool(fund.get("foreign"))}
        if fund.get("foreign") and not pm.get("note"):
            pm["note"] = (f"Foreign filer reporting in {ccy}" + (f", converted at {fx[ccy]:.4g} per USD" if ccy != "USD" else "")
                          + "; US-listing (ADR-equivalent) shares from Yahoo.")
        if pm.get("ads_note"):
            pm["note"] = "; ".join(x.rstrip(".") for x in (pm.get("note"), pm["ads_note"] + ", share count from Yahoo") if x) + "."
        for k in METRIC_KEYS:
            v = pm[k] if k in pm else fund.get(k)
            row[k] = round(v, 6) if isinstance(v, float) and math.isfinite(v) else (v if isinstance(v, int) else None)
        if sector == "Financials":
            for k in NOT_MEANINGFUL_FOR_FINANCIALS:
                row[k] = None
        row["price"] = p["close"]
        if pm.get("note"):
            row["note"] = pm["note"]
        rows.append(row)
    add_percentiles(rows)
    add_factor_scores(rows)
    add_percentiles(rows)                                         # again, so the factor scores get percentiles too
    table = {"built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "price_date": price_date,
             "rows": rows, "sources": sources, "excluded": excluded, "seconds": round(time.time() - t0, 1),
             "coverage": "US-listed SEC filers with XBRL statements — US GAAP and IFRS, any reporting currency (valuation at today's "
                         "FX rate; ADR share counts from Yahoo) — priced by Massive; sectors from SIC codes."}
    _write_json(TABLE_FILE, table)
    logger.info("[fscreen] built %d rows in %.0fs (sources %s, excluded %s)", len(rows), time.time() - t0, sources, excluded)
    try:
        evaluate_saved(table)
    except Exception as e:                                       # noqa: BLE001 — the table is built; alerts are extra
        logger.warning("[fscreen] saved-screen evaluation failed: %s", e)
    return {k: v for k, v in table.items() if k != "rows"} | {"rows": len(rows)}


def start_build() -> bool:
    """Start a build in a background thread; False if one is already running."""
    with _lock:
        if _state["running"]:
            return False
        _state.update(running=True, started=datetime.now(timezone.utc).isoformat(timespec="seconds"), error=None,
                      stage="starting", done=0, todo=0)

    def run():
        try:
            build()
        except Exception as e:                                   # noqa: BLE001
            logger.warning("[fscreen] build failed: %s", e)
            _state["error"] = f"{type(e).__name__}: {e}"
        finally:
            _state.update(running=False, finished=datetime.now(timezone.utc).isoformat(timespec="seconds"), stage=None)
    threading.Thread(target=run, name="fscreen-build", daemon=True).start()
    return True


def status() -> Dict[str, Any]:
    t = load_table()
    return {**{k: v for k, v in _state.items()},
            "built_at": t.get("built_at") if t else None, "price_date": t.get("price_date") if t else None,
            "rows": len(t["rows"]) if t else 0, "sources": t.get("sources") if t else None,
            "excluded": t.get("excluded") if t else None, "coverage": t.get("coverage") if t else None}


SOURCE = "SEC EDGAR XBRL company facts (as filed) · Massive daily bars"


def meta() -> Dict[str, Any]:
    st = status()
    return {"metrics": METRICS, "sectors": SECTORS, "status": st, "presets": PRESETS, "source": SOURCE,
            "factors": [{"key": f["key"], "label": f["label"]} for f in FACTORS], "factor_evidence": factor_evidence(),
            "price_date": st.get("price_date"), "coverage": st.get("coverage")}


PRESETS = [
    {"id": "quality_compounders", "name": "Quality compounders",
     "desc": "High returns on capital, growing, cash-generative, not diluting.",
     "spec": {"filters": [{"metric": "roic", "pct_min": 80}, {"metric": "revenue_growth", "min": 0.05},
                          {"metric": "fcf_margin", "min": 0.1}, {"metric": "share_change_1y", "max": 0.02},
                          {"metric": "market_cap", "min": 2e9}], "sort": "roic", "desc": True}},
    {"id": "cheap_quality", "name": "Cheap quality",
     "desc": "Bottom third of the sector on EV/EBIT, top third on gross profitability, Piotroski ≥ 6.",
     "spec": {"filters": [{"metric": "ev_ebit", "pct_max": 33}, {"metric": "gp_to_assets", "pct_min": 67},
                          {"metric": "piotroski", "min": 6}, {"metric": "market_cap", "min": 1e9}],
              "sort": "ev_ebit", "desc": False}},
    {"id": "accelerating_growth", "name": "Accelerating growth",
     "desc": "Revenue growth above 15% and speeding up, with margins expanding.",
     "spec": {"filters": [{"metric": "revenue_growth", "min": 0.15}, {"metric": "revenue_acceleration", "min": 0},
                          {"metric": "op_margin_change", "min": 0}, {"metric": "adv_20d", "min": 5e6}],
              "sort": "revenue_acceleration", "desc": True}},
    {"id": "shareholder_yield", "name": "Shareholder yield",
     "desc": "Paying out through dividends and buybacks, without stretching the balance sheet.",
     "spec": {"filters": [{"metric": "shareholder_yield", "min": 0.05}, {"metric": "net_debt_to_ebitda", "max": 2.5},
                          {"metric": "fcf_yield", "min": 0.05}, {"metric": "market_cap", "min": 1e9}],
              "sort": "shareholder_yield", "desc": True}},
    {"id": "value_quality_profile", "name": "Value + quality profile",
     "desc": "Factor profile: top third of the sector on value and on quality. Value is the one factor with some support in "
             "the signal lab; this is a style screen, not a forecast.",
     "spec": {"filters": [{"metric": "factor_value", "min": 67}, {"metric": "factor_quality", "min": 67},
                          {"metric": "market_cap", "min": 1e9}], "sort": "factor_value", "desc": True}},
    {"id": "red_flags", "name": "Earnings-quality red flags",
     "desc": "High accruals, heavy dilution or stock comp, weak F-score — a short-side starting list.",
     "spec": {"filters": [{"metric": "accruals", "pct_min": 85}, {"metric": "piotroski", "max": 3},
                          {"metric": "market_cap", "min": 5e8}], "sort": "accruals", "desc": True}},
]


# ── Saved screens (per user), re-run after every build ───────────────────────────────────────────────────────────────
MAX_SAVED = 30


def _conn() -> sqlite3.Connection:
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    return c


_db_ready = False


def _init_db() -> None:
    global _db_ready
    if _db_ready:
        return
    from api.marketdata import usertools
    usertools.init()                                             # mkt_alerts and the alert outbox exist
    with _conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS mkt_screens (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL,
                     name TEXT NOT NULL, spec TEXT NOT NULL, alert INTEGER NOT NULL DEFAULT 0, symbols TEXT,
                     entered TEXT, exited TEXT, evaluated_at TEXT, built_at TEXT, created_at TEXT, updated_at TEXT)""")
    _db_ready = True


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _screen_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    for k in ("spec", "symbols", "entered", "exited"):
        d[k] = json.loads(d[k]) if d.get(k) else ([] if k != "spec" else {})
    d["alert"] = bool(d["alert"])
    d["count"] = len(d["symbols"])
    d.pop("symbols")
    return d


def list_saved(owner: str) -> List[Dict[str, Any]]:
    _init_db()
    with _conn() as c:
        return [_screen_row(r) for r in c.execute("SELECT * FROM mkt_screens WHERE owner = ? ORDER BY id DESC", (owner,))]


def _baseline(spec: Dict[str, Any]) -> Tuple[List[str], Optional[str]]:
    t = load_table()
    if not t:
        return [], None
    return run_spec(spec, t)["symbols"], t.get("built_at")


def save(owner: str, name: str, spec: Dict[str, Any], alert: bool, sid: Optional[int] = None) -> Dict[str, Any]:
    """Create or update a saved screen; its current matches become the baseline for 'newly passing'."""
    _init_db()
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Give the screen a name.")
    spec = _validate_spec(spec)
    syms, built = _baseline(spec)
    with _conn() as c:
        if sid is None:
            if c.execute("SELECT COUNT(*) FROM mkt_screens WHERE owner = ?", (owner,)).fetchone()[0] >= MAX_SAVED:
                raise ValueError(f"At most {MAX_SAVED} saved screens.")
            sid = c.execute("INSERT INTO mkt_screens (owner, name, spec, alert, symbols, entered, exited, evaluated_at, built_at, "
                            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (owner, name, json.dumps(spec), int(alert), json.dumps(syms), "[]", "[]", _now(), built,
                             _now(), _now())).lastrowid
        elif not c.execute("UPDATE mkt_screens SET name = ?, spec = ?, alert = ?, symbols = ?, entered = '[]', exited = '[]', "
                           "evaluated_at = ?, built_at = ?, updated_at = ? WHERE id = ? AND owner = ?",
                           (name, json.dumps(spec), int(alert), json.dumps(syms), _now(), built, _now(), sid, owner)).rowcount:
            raise LookupError("Saved screen not found.")
    return next(s for s in list_saved(owner) if s["id"] == sid)


def delete(owner: str, sid: int) -> None:
    _init_db()
    with _conn() as c:
        if not c.execute("DELETE FROM mkt_screens WHERE id = ? AND owner = ?", (sid, owner)).rowcount:
            raise LookupError("Saved screen not found.")


def evaluate_saved(table: Dict[str, Any]) -> int:
    """Re-run every saved screen on a new table: record which stocks entered and left; alert on entries if asked.
    Returns how many screens gained stocks."""
    from api.marketdata import usertools
    _init_db()
    built = table.get("built_at")
    gained = 0
    with _conn() as c:
        screens = [dict(r) for r in c.execute("SELECT * FROM mkt_screens")]
        for s in screens:
            if s.get("built_at") == built:
                continue
            try:
                now = run_spec(json.loads(s["spec"]), table)["symbols"]
            except Exception as e:                               # noqa: BLE001 — a bad spec never blocks the rest
                logger.info("[fscreen] screen %s: %s", s["id"], e)
                continue
            before = set(json.loads(s["symbols"] or "[]"))
            entered = [x for x in now if x not in before]
            exited = sorted(before - set(now))
            c.execute("UPDATE mkt_screens SET symbols = ?, entered = ?, exited = ?, evaluated_at = ?, built_at = ? WHERE id = ?",
                      (json.dumps(now), json.dumps(entered), json.dumps(exited), _now(), built, s["id"]))
            if entered:
                gained += 1
            if entered and s["alert"]:
                text = (f"Screen “{s['name']}”: {len(entered)} new — {', '.join(entered[:8])}"
                        + (f" and {len(entered) - 8} more" if len(entered) > 8 else ""))
                aid = c.execute("INSERT INTO mkt_alerts (owner, symbol, kind, value, note, active, created_at, triggered_at, "
                                "triggered_text, seen) VALUES (?,?,?,?,?,0,?,?,?,0)",
                                (s["owner"], f"screen:{s['id']}", "screen_entry", 0.0, "", _now(), _now(), text)).lastrowid
                usertools._outbox(c, {"id": aid, "owner": s["owner"], "note": ""}, text)
    return gained
