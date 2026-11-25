"""
ESG from free, checkable sources (ESG): what can be measured without a paid ratings feed, each part labelled with its
source and its limits. There is no single "ESG score" here on purpose: free data supports evidence, not a rating.

  governance     ISS Governance QualityScore via Yahoo: audit, board, compensation and shareholder-rights risk, deciles
                 1 (lower risk) … 10 (higher risk) against peers, with the score date
  involvement    product-involvement flags from the company's industry (tobacco, alcohol, gambling, weapons and defence,
                 fossil fuels, thermal coal), each with its reason. Industry-based only: a retailer selling tobacco or a
                 conglomerate with a small defence unit is not caught
  emissions      the EPA Greenhouse Gas Reporting Program (GHGRP): US facilities emitting ≥ 25,000 t CO2e a year report
                 direct (Scope 1) emissions. A facility's emissions are attributed to the company by its ownership share
                 as reported to the EPA. Emissions of fuels a company SUPPLIES (burned by its customers) are reported
                 separately and never added to its own. Biogenic CO2 is excluded. Not covered: non-US operations,
                 small sites, Scope 2 and Scope 3
  disclosure     how much the last three annual reports (10-K) talk about climate, the workforce and cybersecurity
                 (mentions per 10,000 words) — the depth of disclosure, not performance
  controversies  recent headlines naming the company with environmental, social or governance trigger words

portfolio()      the same evidence across the current fund's equity positions: weighted governance risk, value in
                 flagged industries, and financed emissions (position value ÷ market value × the company's attributed
                 emissions)
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

import requests

from api.marketdata.core import NotFound, _cached

UA = {"User-Agent": "Mozilla/5.0 (macro research terminal)"}
EPA = "https://data.epa.gov/efservice"
SUFFIXES = {"CORP", "CORPORATION", "INC", "INCORPORATED", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "LLC", "LP", "L.P.", "THE",
            "HOLDINGS", "HOLDING", "GROUP", "SA", "NV", "AG", "SE", "CLASS", "A", "B", "&", "AND"}

# Yahoo industry → involvement flag, with the plain reason shown on screen
INVOLVEMENT: List[Tuple[str, str, str]] = [
    ("tobacco", r"^tobacco", "Tobacco"),
    ("alcohol", r"wineries|distillers|brewers", "Alcoholic beverages"),
    ("gambling", r"gambling|casinos", "Gambling"),
    ("weapons", r"aerospace & defense", "Aerospace and defence (may include weapons)"),
    ("fossil_fuels", r"^oil & gas|^coal|thermal coal|coking coal", "Oil, gas or coal"),
    ("thermal_coal", r"thermal coal", "Thermal coal"),
    ("fossil_power", r"utilities - regulated electric|utilities - independent power|utilities - diversified", "Power generation (fuel mix not checked)"),
]
CONTROVERSY = {
    "E": ["spill", "leak", "emissions", "pollution", "contamination", "epa ", "toxic", "deforestation", "flaring", "wildfire"],
    "S": ["lawsuit", "recall", "strike", "layoff", "discrimination", "harassment", "injur", "death", "safety", "labor", "union",
          "child labor", "data breach", "privacy"],
    "G": ["fraud", "probe", "investigation", "sec charges", "bribery", "antitrust", "fine", "settlement", "accounting",
          "restatement", "whistleblower", "ceo ousted", "proxy fight"],
}
DISCLOSURE = {"climate": ["climate", "greenhouse", "emission", "carbon", "net zero", "net-zero", "scope 1", "scope 2", "scope 3"],
              "workforce": ["human capital", "employee", "turnover", "diversity", "inclusion", "workplace safety", "training"],
              "cybersecurity": ["cybersecurity", "cyber", "data breach", "information security"]}


def _core(name: str) -> str:
    """A company name without punctuation, spaces or corporate suffixes: 'Exxon Mobil Corp' → 'EXXONMOBIL'."""
    toks = re.findall(r"[A-Z0-9]+", (name or "").upper().replace("&", " AND "))
    return "".join(t for t in toks if t not in SUFFIXES)


def parse_parents(s: str) -> List[Tuple[str, float]]:
    """EPA's parent-company field: 'EXXON MOBIL CORP (36.4%); CONOCOPHILLIPS (36.1%)' → [(name, 0.364), …]. A single
    parent without a share owns 100%."""
    out = []
    for part in (s or "").split(";"):
        m = re.match(r"\s*(.+?)\s*\((\d+(?:\.\d+)?)%\)\s*$", part)
        if m:
            out.append((m.group(1).strip(), float(m.group(2)) / 100))
        elif part.strip():
            out.append((part.strip(), 1.0))
    return out


def matches(parent: str, company: str) -> bool:
    """Same company once punctuation, spacing and corporate suffixes are removed ('EXXON MOBIL CORP' = 'ExxonMobil
    Holdings Corporation'). Prefixes are not enough: 'APPLETON PROPERTY VENTURES' is not Apple."""
    a, b = _core(parent), _core(company)
    return bool(a) and a == b


def _epa(path: str) -> List[Dict[str, Any]]:
    r = requests.get(f"{EPA}/{path}/JSON", headers=UA, timeout=120)
    r.raise_for_status()
    j = r.json()
    if isinstance(j, dict) and j.get("error"):
        raise ValueError(j["error"][:160])
    return j


def _sector_types() -> Dict[int, Tuple[str, str]]:
    return _cached("esg:epa:sectors", 30 * 86400,
                   lambda: {int(x["sector_id"]): (x["sector_name"], x["sector_type"]) for x in _epa("pub_dim_sector")})


def attribute(rows: List[Dict[str, Any]], company: str, sectors: Dict[int, Tuple[str, str]]) -> Dict[str, Any]:
    """Sum one year's facility × sector × gas rows into the company's share: direct (emitter sectors) and supplied
    (supplier sectors), biogenic CO2 excluded. Returns totals, the matched parent names and facilities."""
    direct = supplied = 0.0
    parents: Dict[str, int] = {}
    fac: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        v = r.get("co2e_emission")
        if v is None or r.get("gas_id") == 8:                                 # 8 = biogenic CO2
            continue
        share = 0.0
        for name, pct in parse_parents(r.get("parent_company") or ""):
            if matches(name, company):
                share += pct
                parents[name] = parents.get(name, 0) + 1
        if share <= 0:
            continue
        kind = sectors.get(int(r.get("sector_id") or 0), ("?", "E"))[1]
        amt = float(v) * min(share, 1.0)
        if kind == "S":
            supplied += amt
            continue
        if kind != "E":
            continue
        direct += amt
        f = fac.setdefault(int(r["facility_id"]), {"facility": r.get("facility_name"), "state": r.get("state"), "share": min(share, 1.0),
                                                   "sector": sectors.get(int(r.get("sector_id") or 0), ("?",))[0], "t_co2e": 0.0})
        f["t_co2e"] += amt
    return {"direct_t": direct, "supplied_t": supplied, "parents": sorted(parents, key=lambda k: -parents[k]),
            "facilities": sorted(fac.values(), key=lambda x: -x["t_co2e"])}


def _search_terms(name: str) -> List[str]:
    toks = [t for t in re.findall(r"[A-Z0-9]+", (name or "").upper()) if t not in SUFFIXES]
    if not toks:
        return []
    first = toks[0]
    out = [first] if len(first) >= 3 else []
    if len(first) > 6:
        out.append(first[:5])                                               # 'EXXONMOBIL' → 'EXXON' (EPA spells it apart)
    return out


def emissions(name: str, years: int = 5) -> Dict[str, Any]:
    """The company's attributed GHGRP emissions for the last `years` published years. `name` may be the EPA parent
    name itself when it is spelled differently from the listing (the screen's override)."""
    def build():
        sectors = _sector_types()
        terms = _search_terms(name)
        if not terms:
            raise NotFound("No company name to match against the EPA's parent companies.")
        latest = date.today().year - 1
        cand = list(range(latest, latest - years - 3, -1))

        def year(y):
            for t in terms:
                try:
                    rows = _epa(f"pub_dim_facility/parent_company/CONTAINING/{t}/year/=/{y}/pub_facts_sector_ghg_emission")
                except Exception:                                            # noqa: BLE001
                    rows = []
                if rows:
                    a = attribute(rows, name, sectors)
                    if a["parents"]:
                        return y, a
            return y, None
        with ThreadPoolExecutor(max_workers=4) as ex:
            got = [x for x in ex.map(year, cand) if x[1] is not None]
        got.sort(key=lambda x: -x[0])
        got = got[:years]
        if not got:
            return {"covered": False, "reason": "No EPA-reported US facility lists this company as a parent (no US site "
                                                "emits ≥ 25,000 t CO2e a year, or it reports under another name)."}
        y0, a0 = got[0]
        return {"covered": True, "latest_year": y0, "direct_t": a0["direct_t"], "supplied_t": a0["supplied_t"],
                "parents": a0["parents"], "facilities": a0["facilities"][:10], "facility_count": len(a0["facilities"]),
                "history": [{"year": y, "direct_t": a["direct_t"], "supplied_t": a["supplied_t"]} for y, a in sorted(got)]}
    return _cached(f"esg:ghg:v2:{_core(name)}", 7 * 86400, build)


def involvement(industry: Optional[str], sector: Optional[str]) -> List[Dict[str, str]]:
    ind = (industry or "").lower()
    return [{"flag": k, "label": lab, "reason": f"Industry: {industry}"} for k, rx, lab in INVOLVEMENT if re.search(rx, ind)]


def governance(info: Dict[str, Any]) -> Dict[str, Any]:
    keys = {"auditRisk": "Audit", "boardRisk": "Board", "compensationRisk": "Compensation", "shareHolderRightsRisk": "Shareholder rights",
            "overallRisk": "Overall"}
    rows = [{"key": k, "label": lab, "decile": info.get(k)} for k, lab in keys.items() if isinstance(info.get(k), (int, float))]
    ts = info.get("governanceEpochDate")
    return {"available": bool(rows), "rows": rows, "as_of": date.fromtimestamp(ts).isoformat() if isinstance(ts, (int, float)) else None,
            "reading": "ISS Governance QualityScore deciles against peers: 1 = lower governance risk, 10 = higher."}


def classify_headline(title: str) -> Optional[str]:
    """E, S or G when a trigger word starts a word in the headline ('fine' but not 'refined'), else None."""
    t = (title or "").lower()
    for pillar, words in CONTROVERSY.items():
        if any(re.search(r"\b" + re.escape(w.strip()), t) for w in words):
            return pillar
    return None


def controversies(name: str, symbol: str, limit: int = 8) -> List[Dict[str, Any]]:
    """The company's own news feed (the DES screen's), keeping headlines with an E, S or G trigger word."""
    from api.marketdata import core
    out = []
    for n in (core.news(symbol).get("news") or []):
        p = classify_headline(n.get("title") or "")
        if p:
            out.append({"pillar": p, "title": n.get("title"), "source": n.get("publisher") or n.get("source"), "url": n.get("url"),
                        "time": n.get("time")})
    return out[:limit]


def count_mentions(text: str) -> Dict[str, Any]:
    low = (text or "").lower()
    words = max(1, len(low.split()))
    return {"words": words, **{k: round(1e4 * sum(low.count(t) for t in terms) / words, 2) for k, terms in DISCLOSURE.items()}}


def disclosure(symbol: str) -> Dict[str, Any]:
    def build():
        from api.marketdata.bbgplus import _recent_documents
        from api.marketdata.research import filing_text
        docs = _recent_documents(symbol, ["10-K", "20-F", "40-F"], {"10-K": 3, "20-F": 3, "40-F": 3})
        if not docs:
            return {"available": False, "reason": "No annual report (10-K, 20-F or 40-F) in EDGAR's recent filings for this symbol."}

        def one(d):
            try:
                return {"form": d["form"], "filed": d["filed"], "url": d["url"], **count_mentions(filing_text(d["url"], max_chars=2_000_000)["text"])}
            except Exception as e:                                             # noqa: BLE001
                return {"form": d["form"], "filed": d["filed"], "error": str(e)[:120]}
        with ThreadPoolExecutor(max_workers=3) as ex:
            rows = list(ex.map(one, docs))
        return {"available": True, "filings": sorted(rows, key=lambda r: r["filed"]),
                "reading": "Mentions per 10,000 words of each annual report — how much it discusses each topic, not how well "
                           "the company performs on it."}
    return _cached(f"esg:disc:v1:{symbol}", 7 * 86400, build)


def company(symbol: str, epa_parent: Optional[str] = None) -> Dict[str, Any]:
    from api.marketdata.core import _info
    sym = symbol.strip().upper()
    override = (epa_parent or "").strip()[:80]

    def build():
        i = _info(sym)
        name = i.get("longName") or i.get("shortName") or sym
        rev = i.get("totalRevenue")
        out: Dict[str, Any] = {"symbol": sym, "name": name, "sector": i.get("sector"), "industry": i.get("industry"),
                               "employees": i.get("fullTimeEmployees"), "revenue": rev, "market_cap": i.get("marketCap"),
                               "governance": governance(i), "involvement": involvement(i.get("industry"), i.get("sector")), "errors": {}}
        with ThreadPoolExecutor(max_workers=3) as ex:
            fe, fd, fc = ex.submit(emissions, override or name), ex.submit(disclosure, sym), ex.submit(controversies, name, sym)
            for key, f in (("emissions", fe), ("disclosure", fd), ("controversies", fc)):
                try:
                    out[key] = f.result()
                except Exception as e:                                         # noqa: BLE001
                    out[key] = None
                    out["errors"][key] = str(e)[:160]
        em = out.get("emissions") or {}
        if em.get("covered") and isinstance(rev, (int, float)) and rev > 0:
            em["intensity_t_per_musd"] = em["direct_t"] / (rev / 1e6)
        out["source"] = ("Governance: ISS QualityScore via Yahoo Finance. Involvement: Yahoo industry. Emissions: US EPA GHGRP "
                         "(Envirofacts). Disclosure: SEC EDGAR annual reports. Headlines: the platform's news feed.")
        out["computed"] = date.today().isoformat()
        out["epa_parent_override"] = override or None
        return out
    return _cached(f"esg:co:v2:{sym}:{_core(override)}", 86400, build)


def portfolio(positions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The fund's equity positions (symbol, market_value): weighted governance risk, value in flagged industries and
    financed direct emissions. Each name's evidence comes from company()."""
    held: Dict[str, float] = {}
    for p in positions:
        mv = p.get("market_value")
        if isinstance(mv, (int, float)) and mv and p.get("symbol"):
            held[str(p["symbol"]).upper()] = held.get(str(p["symbol"]).upper(), 0.0) + float(mv)
    if not held:
        return {"positions": 0, "rows": [], "note": "No positions with a market value in this fund."}
    gross = sum(abs(v) for v in held.values())

    def one(sym):
        try:
            return sym, company(sym)
        except Exception as e:                                                 # noqa: BLE001
            return sym, {"error": str(e)[:120]}
    with ThreadPoolExecutor(max_workers=4) as ex:
        got = dict(ex.map(one, list(held)))
    rows, flagged, financed, gov_w, gov_n, covered = [], {}, 0.0, 0.0, 0.0, 0.0
    for sym, mv in sorted(held.items(), key=lambda kv: -abs(kv[1])):
        c = got.get(sym) or {}
        w = abs(mv) / gross
        overall = next((g["decile"] for g in (c.get("governance") or {}).get("rows", []) if g["key"] == "overallRisk"), None)
        if overall is not None:
            gov_w += overall * w
            gov_n += w
        for f in c.get("involvement") or []:
            flagged[f["label"]] = flagged.get(f["label"], 0.0) + w
        em = c.get("emissions") or {}
        fin = None
        if em.get("covered") and c.get("market_cap"):
            fin = abs(mv) / c["market_cap"] * em["direct_t"]
            financed += fin
            covered += w
        rows.append({"symbol": sym, "name": c.get("name"), "weight": w, "market_value": mv, "governance_overall": overall,
                     "flags": [f["label"] for f in c.get("involvement") or []], "financed_t": fin,
                     "error": c.get("error")})
    return {"positions": len(held), "gross": gross, "rows": rows, "governance_overall_weighted": gov_w / gov_n if gov_n else None,
            "governance_coverage": gov_n, "flagged": [{"label": k, "weight": v} for k, v in sorted(flagged.items(), key=lambda kv: -kv[1])],
            "financed_direct_t": financed, "emissions_coverage": covered,
            "reading": "Weights are shares of gross market value. Financed emissions = your share of each company's market "
                       "value × its EPA-reported US direct emissions; names with no EPA-reported US site count as zero, so "
                       "the total is a floor."}
