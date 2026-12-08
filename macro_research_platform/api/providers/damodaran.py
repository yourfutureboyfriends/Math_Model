"""
Aswath Damodaran's public valuation datasets (NYU Stern, free; updated each January, the
implied equity risk premium monthly). These are the inputs a careful DCF uses instead of
single-company estimates, which are noisy:

  implied ERP          ERPbymonth.xlsx — the premium the S&P 500's price implies today
  industry betas       betas / betaEurope / betaJapan / betaemerg / betaGlobal — unlevered,
                       corrected for cash; relevered with the firm's own debt-to-equity
  country risk         ctryprem.xls — sovereign default spread and the country risk premium
  industry margins     margin.xls / marginGlobal.xls — pre-tax operating margin
  sales-to-capital     capex.xls / capexGlobal.xls — revenue per unit of invested capital
  target leverage      wacc.xls / waccGlobal.xls — industry D/(D+E)

Files are cached on disk for 7 days (ERP: 1 day); a failed download falls back to the last
copy on disk, so a valuation never fails because NYU's site is slow.
"""
from __future__ import annotations

import logging
import threading
import time
import warnings
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

BASE = "https://pages.stern.nyu.edu/~adamodar/pc/datasets/"
ERP_URL = "https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx"
CACHE = Path(__file__).resolve().parents[2] / "data" / "processed" / "damodaran"
TTL = 7 * 86400
_lock = threading.Lock()
_mem: Dict[str, Any] = {}

# Yahoo industry → Damodaran industry (his 94 groupings).
YAHOO_TO_DAMODARAN: Dict[str, str] = {
    "Advertising Agencies": "Advertising", "Aerospace & Defense": "Aerospace/Defense", "Agricultural Inputs": "Chemical (Specialty)",
    "Airlines": "Air Transport", "Airports & Air Services": "Transportation", "Aluminum": "Metals & Mining",
    "Apparel Manufacturing": "Apparel", "Apparel Retail": "Retail (Special Lines)", "Asset Management": "Investments & Asset Management",
    "Auto & Truck Dealerships": "Retail (Automotive)", "Auto Manufacturers": "Auto & Truck", "Auto Parts": "Auto Parts",
    "Banks—Diversified": "Bank (Money Center)", "Banks—Regional": "Banks (Regional)", "Beverages—Brewers": "Beverage (Alcoholic)",
    "Beverages—Non-Alcoholic": "Beverage (Soft)", "Beverages—Wineries & Distilleries": "Beverage (Alcoholic)",
    "Biotechnology": "Drugs (Biotechnology)", "Broadcasting": "Broadcasting", "Building Materials": "Building Materials",
    "Building Products & Equipment": "Building Materials", "Business Equipment & Supplies": "Office Equipment & Services",
    "Capital Markets": "Brokerage & Investment Banking", "Chemicals": "Chemical (Diversified)", "Coking Coal": "Coal & Related Energy",
    "Communication Equipment": "Telecom. Equipment", "Computer Hardware": "Computers/Peripherals", "Confectioners": "Food Processing",
    "Conglomerates": "Diversified", "Consulting Services": "Business & Consumer Services", "Consumer Electronics": "Computers/Peripherals",
    "Copper": "Metals & Mining", "Credit Services": "Financial Svcs. (Non-bank & Insurance)", "Department Stores": "Retail (General)",
    "Diagnostics & Research": "Healthcare Products", "Discount Stores": "Retail (General)",
    "Drug Manufacturers—General": "Drugs (Pharmaceutical)", "Drug Manufacturers—Specialty & Generic": "Drugs (Pharmaceutical)",
    "Education & Training Services": "Education", "Electrical Equipment & Parts": "Electrical Equipment",
    "Electronic Components": "Electronics (General)", "Electronic Gaming & Multimedia": "Software (Entertainment)",
    "Electronics & Computer Distribution": "Retail (Distributors)", "Engineering & Construction": "Engineering/Construction",
    "Entertainment": "Entertainment", "Farm & Heavy Construction Machinery": "Machinery", "Farm Products": "Farming/Agriculture",
    "Financial Conglomerates": "Financial Svcs. (Non-bank & Insurance)", "Financial Data & Stock Exchanges": "Information Services",
    "Food Distribution": "Food Wholesalers", "Footwear & Accessories": "Shoe", "Furnishings, Fixtures & Appliances": "Furn/Home Furnishings",
    "Gambling": "Hotel/Gaming", "Gold": "Precious Metals", "Grocery Stores": "Retail (Grocery and Food)",
    "Health Information Services": "Heathcare Information and Technology", "Healthcare Plans": "Healthcare Support Services",
    "Home Improvement Retail": "Retail (Building Supply)", "Household & Personal Products": "Household Products",
    "Industrial Distribution": "Retail (Distributors)", "Information Technology Services": "Computer Services",
    "Infrastructure Operations": "Engineering/Construction", "Insurance Brokers": "Insurance (General)",
    "Insurance—Diversified": "Insurance (General)", "Insurance—Life": "Insurance (Life)", "Insurance—Property & Casualty": "Insurance (Prop/Cas.)",
    "Insurance—Reinsurance": "Reinsurance", "Insurance—Specialty": "Insurance (General)", "Integrated Freight & Logistics": "Transportation",
    "Internet Content & Information": "Software (Internet)", "Internet Retail": "Retail (General)", "Leisure": "Recreation",
    "Lodging": "Hotel/Gaming", "Lumber & Wood Production": "Paper/Forest Products", "Luxury Goods": "Apparel",
    "Marine Shipping": "Shipbuilding & Marine", "Medical Care Facilities": "Hospitals/Healthcare Facilities",
    "Medical Devices": "Healthcare Products", "Medical Distribution": "Healthcare Support Services",
    "Medical Instruments & Supplies": "Healthcare Products", "Metal Fabrication": "Steel", "Mortgage Finance": "Financial Svcs. (Non-bank & Insurance)",
    "Oil & Gas Drilling": "Oilfield Svcs/Equip.", "Oil & Gas E&P": "Oil/Gas (Production and Exploration)",
    "Oil & Gas Equipment & Services": "Oilfield Svcs/Equip.", "Oil & Gas Integrated": "Oil/Gas (Integrated)",
    "Oil & Gas Midstream": "Oil/Gas Distribution", "Oil & Gas Refining & Marketing": "Oil/Gas (Integrated)",
    "Other Industrial Metals & Mining": "Metals & Mining", "Other Precious Metals & Mining": "Precious Metals",
    "Packaged Foods": "Food Processing", "Packaging & Containers": "Packaging & Container", "Paper & Paper Products": "Paper/Forest Products",
    "Personal Services": "Business & Consumer Services", "Pharmaceutical Retailers": "Retail (Special Lines)",
    "Pollution & Treatment Controls": "Environmental & Waste Services", "Publishing": "Publishing & Newspapers",
    "REIT—Diversified": "R.E.I.T.", "REIT—Healthcare Facilities": "R.E.I.T.", "REIT—Hotel & Motel": "R.E.I.T.", "REIT—Industrial": "R.E.I.T.",
    "REIT—Mortgage": "R.E.I.T.", "REIT—Office": "R.E.I.T.", "REIT—Residential": "R.E.I.T.", "REIT—Retail": "Retail (REITs)",
    "REIT—Specialty": "R.E.I.T.", "Railroads": "Transportation (Railroads)", "Real Estate Services": "Real Estate (Operations & Services)",
    "Real Estate—Development": "Real Estate (Development)", "Real Estate—Diversified": "Real Estate (General/Diversified)",
    "Recreational Vehicles": "Recreation", "Rental & Leasing Services": "Business & Consumer Services",
    "Residential Construction": "Homebuilding", "Resorts & Casinos": "Hotel/Gaming", "Restaurants": "Restaurant/Dining",
    "Scientific & Technical Instruments": "Electronics (General)", "Security & Protection Services": "Business & Consumer Services",
    "Semiconductor Equipment & Materials": "Semiconductor Equip", "Semiconductors": "Semiconductor", "Shell Companies": "Diversified",
    "Silver": "Precious Metals", "Software—Application": "Software (System & Application)",
    "Software—Infrastructure": "Software (System & Application)", "Solar": "Green & Renewable Energy",
    "Specialty Business Services": "Business & Consumer Services", "Specialty Chemicals": "Chemical (Specialty)",
    "Specialty Industrial Machinery": "Machinery", "Specialty Retail": "Retail (Special Lines)",
    "Staffing & Employment Services": "Business & Consumer Services", "Steel": "Steel", "Telecom Services": "Telecom. Services",
    "Textile Manufacturing": "Apparel", "Thermal Coal": "Coal & Related Energy", "Tobacco": "Tobacco", "Tools & Accessories": "Machinery",
    "Travel Services": "Transportation", "Trucking": "Trucking", "Uranium": "Metals & Mining", "Utilities—Diversified": "Utility (General)",
    "Utilities—Independent Power Producers": "Power", "Utilities—Regulated Electric": "Utility (General)",
    "Utilities—Regulated Gas": "Utility (General)", "Utilities—Regulated Water": "Utility (Water)", "Utilities—Renewable": "Green & Renewable Energy",
    "Waste Management": "Environmental & Waste Services",
}

EUROPE = {"united kingdom", "germany", "france", "italy", "spain", "netherlands", "switzerland", "sweden", "norway", "denmark",
          "finland", "belgium", "austria", "ireland", "portugal", "luxembourg", "greece", "poland", "czech republic", "hungary"}
DEVELOPED_OTHER = {"canada", "australia", "new zealand", "singapore", "hong kong", "israel", "south korea", "korea", "korea, republic of"}


def _norm_industry(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    n = name.replace(" - ", "—").strip()
    if n in YAHOO_TO_DAMODARAN:
        return YAHOO_TO_DAMODARAN[n]
    for k, v in YAHOO_TO_DAMODARAN.items():                 # tolerate dash / spacing variants
        if k.replace("—", "").replace(" ", "").lower() == n.replace("—", "").replace("-", "").replace(" ", "").lower():
            return v
    return None


def _download(name: str, url: str, ttl: float) -> Optional[Path]:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if path.exists() and time.time() - path.stat().st_mtime < ttl:
        return path
    try:
        import requests
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 (research; macro terminal)"})
        r.raise_for_status()
        if len(r.content) < 5000:
            raise ValueError("file too small")
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(r.content)
        tmp.replace(path)
        return path
    except Exception as e:
        logger.warning("[damodaran] %s download failed (%s) — using the cached copy if any", name, e)
        return path if path.exists() else None


def _table(fname: str, header_label: str = "Industry Name", sheet: str = "Industry Averages"):
    """An industry table as {industry: {column: value}} (header row found by its label)."""
    key = f"t:{fname}"
    with _lock:
        if key in _mem and time.time() - _mem[key][0] < 3600:
            return _mem[key][1]
    path = _download(fname, BASE + fname, TTL)
    if path is None:
        return {}
    import pandas as pd
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = pd.read_excel(path, sheet_name=sheet, header=None)
    hdr = next((r for r in range(min(40, len(raw))) if str(raw.iloc[r, 0]).strip() == header_label), None)
    if hdr is None:
        return {}
    cols = [str(c).strip() for c in raw.iloc[hdr].tolist()]
    out: Dict[str, Dict[str, Any]] = {}
    for r in range(hdr + 1, len(raw)):
        name = raw.iloc[r, 0]
        if not isinstance(name, str) or not name.strip():
            continue
        out[name.strip()] = {c: raw.iloc[r, j] for j, c in enumerate(cols)}
    with _lock:
        _mem[key] = (time.time(), out)
    return out


def _num(v) -> Optional[float]:
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def implied_erp() -> Dict[str, Any]:
    """Damodaran's latest monthly implied ERP for the S&P 500 (mature-market premium)."""
    with _lock:
        if "erp" in _mem and time.time() - _mem["erp"][0] < 3600:
            return _mem["erp"][1]
    out = {"erp": None, "as_of": None, "tbond": None, "source": None}
    path = _download("ERPbymonth.xlsx", ERP_URL, 86400)
    if path is not None:
        try:
            import pandas as pd
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                df = pd.read_excel(path, sheet_name="Last 12 months data")
            df = df.dropna(subset=["Date", "ERP"])
            last = df.iloc[-1]
            out = {"erp": float(last["ERP"]), "as_of": str(pd.Timestamp(last["Date"]).date()),
                   "tbond": _num(last.get("10-year US Treasury")),
                   "source": f"Damodaran implied ERP for the S&P 500, {pd.Timestamp(last['Date']):%b %Y}"}
        except Exception as e:
            logger.warning("[damodaran] ERP parse failed: %s", e)
    with _lock:
        _mem["erp"] = (time.time(), out)
    return out


def _region_files(country: Optional[str]) -> Dict[str, str]:
    c = (country or "").strip().lower()
    if c in ("united states", "usa", "us"):
        return {"beta": "betas.xls", "margin": "margin.xls", "capex": "capex.xls", "wacc": "wacc.xls", "region": "US"}
    groups = {"china": ("China", "China"), "india": ("India", "India"), "japan": ("Japan", "Japan")}
    if c in EUROPE:
        suffix, region = "Europe", "Europe"
    elif c in ("australia", "new zealand", "canada"):
        suffix, region = "Rest", "Australia, New Zealand and Canada"
    elif not c or c in DEVELOPED_OTHER:
        suffix, region = "Global", "Global"
    else:
        suffix, region = groups.get(c, ("emerg", "Emerging markets"))
    return {**{k: f"{k}{suffix}.xls" for k in ("beta", "margin", "capex", "wacc")}, "region": region}


def _peer_metric(filename, industry_name, column, global_file):
    for source in dict.fromkeys((filename, global_file)):
        try:
            value = _num(_table(source).get(industry_name, {}).get(column))
        except (OSError, ValueError, KeyError) as exc:
            logger.warning("Cannot read industry benchmark %s: %s", source, exc)
            continue
        if value is not None:
            return value, source
    return None, None


def industry(yahoo_industry: Optional[str], country: Optional[str]) -> Dict[str, Any]:
    """Industry benchmarks for a company: unlevered beta, operating margin, sales-to-capital,
    D/(D+E), from the regional file that matches the company's home market."""
    dname = _norm_industry(yahoo_industry)
    files = _region_files(country)
    out: Dict[str, Any] = {"industry": dname, "region": files["region"], "unlevered_beta": None, "levered_beta": None, "margin": None,
                           "sales_to_capital": None, "debt_ratio": None, "firms": None}
    if not dname:
        return out
    try:
        b = _table(files["beta"]).get(dname) or {}
        out["unlevered_beta"] = _num(b.get("Unlevered beta corrected for cash"))
        out["levered_beta"] = _num(b.get("Beta"))
        out["firms"] = _num(b.get("Number of firms"))
        for field, dataset, column in (
            ("margin", "margin", "Pre-tax Unadjusted Operating Margin"),
            ("sales_to_capital", "capex", "Sales/ Invested Capital (LTM)"),
            ("debt_ratio", "wacc", "D/(D+E)"),
        ):
            out[field], out[field + "_file"] = _peer_metric(
                files[dataset], dname, column, dataset + "Global.xls")
        out["source"] = f"Damodaran {files['region']} industry data — {dname}"
    except Exception as e:
        logger.warning("[damodaran] industry lookup failed: %s", e)
    return out


def country_risk(country: Optional[str]) -> Dict[str, Any]:
    """Country risk premium and sovereign default spread for a company's home country."""
    out = {"country": country, "crp": 0.0, "default_spread": 0.0, "rating": None}
    if not country:
        return out
    key = "ctry"
    with _lock:
        cached = _mem.get(key)
    if not cached or time.time() - cached[0] > 3600:
        path = _download("ctryprem.xls", BASE + "ctryprem.xls", TTL)
        table: Dict[str, Dict[str, Any]] = {}
        if path is not None:
            try:
                import pandas as pd
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    raw = pd.read_excel(path, sheet_name="ERPs by country", header=None)
                hdr = next(r for r in range(30) if str(raw.iloc[r, 0]).strip() == "Country")
                for r in range(hdr + 1, len(raw)):
                    n = raw.iloc[r, 0]
                    if isinstance(n, str) and n.strip():
                        table[n.strip().lower()] = {"rating": raw.iloc[r, 2], "default_spread": _num(raw.iloc[r, 3]),
                                                    "crp": _num(raw.iloc[r, 5])}
            except Exception as e:
                logger.warning("[damodaran] country table parse failed: %s", e)
        cached = (time.time(), table)
        with _lock:
            _mem[key] = cached
    alias = {"usa": "united states", "uk": "united kingdom", "south korea": "korea", "czechia": "czech republic"}
    c = country.strip().lower()
    row = cached[1].get(alias.get(c, c))
    if row:
        out.update({"crp": row["crp"] or 0.0, "default_spread": row["default_spread"] or 0.0,
                    "rating": row["rating"] if isinstance(row["rating"], str) else None})
    return out


def country_tax(country: Optional[str]) -> Dict[str, Any]:
    """Published country marginal-tax reference, with minimum-tax alternative kept separate.

    This is a reference input, not company tax advice: state/local taxes, treaties,
    special regimes and Pillar Two applicability require company-specific review.
    """
    result={'rate':None,'minimum_tax_rate':None,'source':'Damodaran country marginal tax rates (Tax Foundation reference)','available':False,'as_of':None}
    if not country:return result
    key='country_tax_v2'
    with _lock:hit=_mem.get(key)
    if not hit or time.time()-hit[0]>3600:
        path=_download('countrytaxrates.xls',BASE+'countrytaxrates.xls',TTL)
        table={};updated=None
        if path is not None:
            try:
                import pandas as pd
                raw=pd.read_excel(path,header=None)
                header=next(i for i in range(min(30,len(raw))) if str(raw.iloc[i,0]).strip().lower()=='country')
                for i in range(header):
                    for value in raw.iloc[i]:
                        if hasattr(value,'date') and not isinstance(value,str):updated=str(value.date())
                for i in range(header+1,len(raw)):
                    name=raw.iloc[i,0]
                    if not isinstance(name,str):continue
                    rate=_num(raw.iloc[i,1]);minimum=_num(raw.iloc[i,2]) if raw.shape[1]>2 else None
                    if rate is not None and 0<=rate<=.6 and name.strip().lower() not in table:table[name.strip().lower()]={'rate':rate,'minimum_tax_rate':minimum,'as_of':updated}
            except Exception as exc:logger.warning('[damodaran] country tax reference unavailable: %s',type(exc).__name__)
        hit=(time.time(),table)
        with _lock:_mem[key]=hit
    aliases={'usa':'united states','us':'united states','uk':'united kingdom','south korea':'korea','korea, republic of':'korea','hong kong sar':'hong kong','czechia':'czech republic'}
    aliases.update({'united states':'united states of america','united kingdom':'united kingdom of great britain and northern ireland','hong kong':'china, hong kong special administrative region','korea':'republic of korea'})
    key=country.strip().lower();key=aliases.get(key,key);key=aliases.get(key,key);row=hit[1].get(key)
    if row:result.update(row,available=True)
    return result


# ── Synthetic rating: interest coverage → rating → default spread (ratings.xls, updated each January) ──────────────
# Damodaran's published table, January 2026 values, used when the file can't be read.
RATINGS_FALLBACK = {
    "large": [(-1e9, "D2/D", .19), (.2, "C2/C", .16), (.65, "Ca2/CC", .1261), (.8, "Caa/CCC", .0885), (1.25, "B3/B-", .0509),
              (1.5, "B2/B", .0321), (1.75, "B1/B+", .0275), (2, "Ba2/BB", .0184), (2.25, "Ba1/BB+", .0138), (2.5, "Baa2/BBB", .0111),
              (3, "A3/A-", .0089), (4.25, "A2/A", .0078), (5.5, "A1/A+", .007), (6.5, "Aa2/AA", .0055), (8.5, "Aaa/AAA", .004)],
    "small": [(-1e9, "D2/D", .19), (.5, "C2/C", .16), (.8, "Ca2/CC", .1261), (1.25, "Caa/CCC", .0885), (1.5, "B3/B-", .0509),
              (2, "B2/B", .0321), (2.5, "B1/B+", .0275), (3, "Ba2/BB", .0184), (3.5, "Ba1/BB+", .0138), (4, "Baa2/BBB", .0111),
              (4.5, "A3/A-", .0089), (6, "A2/A", .0078), (7.5, "A1/A+", .007), (9.5, "Aa2/AA", .0055), (12.5, "Aaa/AAA", .004)],
}
LARGE_FIRM_USD = 5e9          # Damodaran: the large-firm table for non-financial firms worth more than $5bn


def _ratings_tables() -> Dict[str, Any]:
    key = "ratings_tables"
    if key in _mem and time.time() - _mem[key][0] < 86400:
        return _mem[key][1]
    out = {"tables": RATINGS_FALLBACK, "source": "Damodaran synthetic-rating table, January 2026 (built-in copy)"}
    p = _download("ratings.xls", "https://pages.stern.nyu.edu/~adamodar/pc/ratings.xls", 30 * 86400)
    if p:
        try:
            import pandas as pd
            df = pd.read_excel(p, sheet_name=0, header=None)
            heads = [i for i in range(len(df)) if str(df.iloc[i, 0]).strip() == ">" or str(df.iloc[i, 0]).strip().lower() == "greater than"]

            def block(start):
                rows = []
                for i in range(start + 1, min(start + 20, len(df))):
                    lo, rating, spread = df.iloc[i, 0], df.iloc[i, 2], df.iloc[i, 3]
                    if not isinstance(rating, str) or "/" not in rating:
                        break
                    rows.append((float(lo), rating.strip(), float(spread)))
                return rows
            if len(heads) >= 2:
                large, small = block(heads[0]), block(heads[1])
                if len(large) >= 10 and len(small) >= 10:
                    out = {"tables": {"large": large, "small": small},
                           "source": "Damodaran synthetic-rating table (ratings.xls, " + time.strftime("%b %Y", time.gmtime(p.stat().st_mtime)) + ")"}
        except Exception as e:                                         # noqa: BLE001 — the built-in copy stands
            logger.warning("[damodaran] ratings.xls unreadable (%s) — using the built-in table", e)
    _mem[key] = (time.time(), out)
    return out


def synthetic_rating(coverage: Optional[float], market_cap_usd: Optional[float]) -> Optional[Dict[str, Any]]:
    """The rating and default spread Damodaran's table gives an interest-coverage ratio (EBIT ÷ interest), using the
    large-firm table above $5bn of market value. None when coverage is unknown."""
    if coverage is None or coverage != coverage:
        return None
    t = _ratings_tables()
    size = "large" if (market_cap_usd or 0) >= LARGE_FIRM_USD else "small"
    rows = sorted(t["tables"][size], key=lambda r: r[0])
    rating, spread = rows[0][1], rows[0][2]
    for lo, r, s in rows:
        if coverage >= lo:
            rating, spread = r, s
    return {"rating": rating, "spread": spread, "coverage": round(coverage, 2), "table": size, "source": t["source"]}
