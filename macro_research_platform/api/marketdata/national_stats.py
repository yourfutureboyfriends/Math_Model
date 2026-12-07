"""
National statistics for economies the OECD / Eurostat feeds leave blank, from each country's own free source (no keys):

  japan_core_cpi()      Statistics Bureau of Japan 2025-base CPI time series (e-Stat file download, CSV): y/y of
                        "all items less fresh food" (BoJ core) and "less fresh food and energy" (core-core)
  brazil_core_cpi()     Banco Central do Brasil SGS series 4466 (IPCA-MS, trimmed-mean core, smoothed), monthly %
                        compounded over 12 months
  china_releases()      National Bureau of Statistics English press releases: CPI excluding food and energy (y/y) from
                        the monthly CPI release, urban surveyed unemployment from the monthly National Economy release
  india_unemployment()  MoSPI PLFS monthly unemployment rate (current weekly status, 15+, rural + urban, all persons)

Each returns {YYYY-MM: value}. Parsers are pure functions (tested on fixtures); a page that does not parse raises rather
than returning a guess. Callers cache (api.global_macro._cached keeps the last good copy when a refresh fails).
"""
from __future__ import annotations

import csv
import html as _html
import io
import re
from typing import Dict, List, Optional, Tuple

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], start=1)}


def _get(url: str, params: Optional[dict] = None, timeout: float = 60):
    import requests
    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    return r


def yoy(index: Dict[str, float]) -> Dict[str, float]:
    """{YYYY-MM: % change on the same month a year earlier} from an index; months without a base are skipped."""
    out = {}
    for p, v in index.items():
        base = index.get(f"{int(p[:4]) - 1}{p[4:]}")
        if base:
            out[p] = round((v / base - 1) * 100, 2)
    return out


def compound_12m(monthly_pct: Dict[str, float]) -> Dict[str, float]:
    """12-month % change from monthly % changes (needs the 12 consecutive months ending at each period)."""
    keys = sorted(monthly_pct)
    idx = {k: i for i, k in enumerate(keys)}
    out = {}
    for k in keys:
        i = idx[k]
        if i < 11:
            continue
        window = keys[i - 11:i + 1]
        y0, m0 = int(window[0][:4]), int(window[0][5:7])
        y1, m1 = int(k[:4]), int(k[5:7])
        if (y1 - y0) * 12 + (m1 - m0) != 11:                  # a gap in the series: not 12 consecutive months
            continue
        acc = 1.0
        for w in window:
            acc *= 1 + monthly_pct[w] / 100
        out[k] = round((acc - 1) * 100, 2)
    return out


# ── Japan ─────────────────────────────────────────────────────────────────────
ESTAT_LIST = ("https://www.e-stat.go.jp/en/stat-search/files?page=1&layout=datalist&toukei=00200573&tstat=000001243876"
              "&cycle=0&tclass1=000001243880&tclass2=000001243881&tclass3=000001243883&tclass4=000001243886&tclass5val=0")
ESTAT_FILE = "https://www.e-stat.go.jp/en/stat-search/file-download"
JP_SERIES = {"core": "All items, less fresh food", "core_core": "All items, less fresh food and energy"}


def parse_japan_cpi(text: str) -> Dict[str, Dict[str, float]]:
    """{"core": {YYYY-MM: index}, "core_core": {...}} from the e-Stat CPI time-series CSV (English header row)."""
    rows = list(csv.reader(io.StringIO(text)))
    header = next((r for r in rows if r and r[0].strip().startswith("Group/Item")), None)
    if not header:
        raise ValueError("e-Stat CPI file: no Group/Item header row")
    cols = {k: header.index(name) for k, name in JP_SERIES.items() if name in header}
    if len(cols) != len(JP_SERIES):
        raise ValueError(f"e-Stat CPI file: columns missing ({set(JP_SERIES) - set(cols)})")
    out: Dict[str, Dict[str, float]] = {k: {} for k in JP_SERIES}
    for r in rows:
        if r and re.fullmatch(r"\d{6}", r[0].strip()):
            p = f"{r[0][:4]}-{r[0][4:6]}"
            for k, c in cols.items():
                if c < len(r) and r[c].strip() not in ("", "-", "…"):
                    out[k][p] = float(r[c])
    return out


def japan_core_cpi() -> Dict[str, Dict[str, float]]:
    """{"core": {YYYY-MM: y/y}, "core_core": {...}} — the newest monthly time-series file listed on e-Stat."""
    listing = _get(ESTAT_LIST).text
    ids = re.findall(r"statInfId=(\d+)&(?:amp;)?fileKind=1", listing)
    if not ids:
        raise ValueError("e-Stat listing: no CSV file found")
    raw = _get(ESTAT_FILE, {"statInfId": ids[0], "fileKind": 1}).content
    text = raw.decode("utf-8-sig", errors="replace")
    return {k: yoy(v) for k, v in parse_japan_cpi(text).items()}


# ── Brazil ────────────────────────────────────────────────────────────────────
def parse_bcb(rows: List[dict]) -> Dict[str, float]:
    """BCB SGS JSON [{"data": "dd/mm/yyyy", "valor": "0.27"}] → {YYYY-MM: value}."""
    out = {}
    for r in rows:
        d, v = r.get("data", ""), r.get("valor")
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", d) and v not in (None, ""):
            out[f"{d[6:]}-{d[3:5]}"] = float(v)
    return out


def brazil_core_cpi() -> Dict[str, float]:
    """IPCA-MS (BCB SGS 4466) 12-month % change, {YYYY-MM: value}."""
    from datetime import date
    start = f"01/01/{date.today().year - 3}"
    rows = _get("https://api.bcb.gov.br/dados/serie/bcdata.sgs.4466/dados", {"formato": "json", "dataInicial": start}).json()
    return compound_12m(parse_bcb(rows))


# ── China ─────────────────────────────────────────────────────────────────────
NBS = "https://www.stats.gov.cn/english/PressRelease/"


def _text(page: str) -> str:
    page = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", page)))


def nbs_links(listing_html: str) -> List[Tuple[str, str, str]]:
    """[(release yyyymm, absolute url, title)] from an NBS English press-release listing page."""
    out = []
    for href, title in re.findall(r'href="\./(\d{6}/t\d+_\d+\.html)"[^>]*>([^<]+)', listing_html):
        out.append((href[:6], NBS + href, _html.unescape(title).strip()))
    return out


def parse_nbs_core_cpi(title: str, page: str) -> Optional[Tuple[str, float]]:
    """("YYYY-MM", y/y %) of CPI excluding food and energy from an NBS monthly CPI release."""
    m = re.search(r"Consumer Price Index in (\w+) (\d{4})", title)
    if not m or m.group(1) not in MONTHS:
        return None
    t = _text(page)
    row = re.search(r"Excluding food and energy\s+(-?\d+\.\d)\s+(-?\d+\.\d)", t)
    if not row:
        raise ValueError(f"NBS CPI release {title!r}: no 'Excluding food and energy' row")
    return f"{m.group(2)}-{MONTHS[m.group(1)]:02d}", float(row.group(2))      # columns: m/m, y/y, year to date


def parse_nbs_unemployment(release_yyyymm: str, page: str) -> Optional[Tuple[str, float]]:
    """("YYYY-MM", %) of the urban surveyed unemployment rate from an NBS monthly National Economy release."""
    m = re.search(r"In (\w+), the (?:national )?urban surveyed unemployment rate (?:was|stood at) (\d+(?:\.\d)?) ?(?:percent|%)",
                  _text(page))
    if not m or m.group(1) not in MONTHS:
        return None
    month, year = MONTHS[m.group(1)], int(release_yyyymm[:4])
    if month > int(release_yyyymm[4:]):                       # December data released in January
        year -= 1
    return f"{year}-{month:02d}", float(m.group(2))


def china_releases(pages: int = 3) -> Dict[str, Dict[str, float]]:
    """{"core_cpi": {YYYY-MM: y/y}, "unemployment": {YYYY-MM: %}} from the newest NBS English releases."""
    links: List[Tuple[str, str, str]] = []
    for i in range(pages):
        links += nbs_links(_get(NBS + ("index.html" if i == 0 else f"index_{i}.html")).text)
    core, unemp = {}, {}
    for ym, url, title in links:
        if title.split(".", 1)[-1].strip().startswith("Consumer Price Index in"):
            got = parse_nbs_core_cpi(title.split(".", 1)[-1].strip(), _get(url).text)
            if got:
                core[got[0]] = got[1]
        elif "National Economy" in title:
            got = parse_nbs_unemployment(ym, _get(url).text)
            if got:
                unemp[got[0]] = got[1]
    if not core and not unemp:
        raise ValueError("NBS: no CPI or National Economy release parsed")
    return {"core_cpi": core, "unemployment": unemp}


# ── India ─────────────────────────────────────────────────────────────────────
def parse_plfs(rows: List[dict]) -> Dict[str, float]:
    """MoSPI PLFS monthly rows → {YYYY-MM: unemployment rate} (15+, rural + urban, all persons only)."""
    out = {}
    for r in rows:
        if (r.get("gender") == "person" and r.get("sector") == "rural + urban" and r.get("AgeGroup") == "15 years and above"
                and r.get("month") in MONTHS and r.get("value") not in (None, "")):
            out[f"{r['year']}-{MONTHS[r['month']]:02d}"] = float(r["value"])
    return out


def india_unemployment(years: Optional[List[int]] = None) -> Dict[str, float]:
    """PLFS monthly unemployment rate (CWS, 15+), {YYYY-MM: %}, for this year and last."""
    from datetime import date
    y = date.today().year
    out: Dict[str, float] = {}
    for yr in years or [y - 1, y]:
        j = _get("https://api.mospi.gov.in/api/plfs/getData",
                 {"indicator_code": 3, "frequency_code": 3, "year": yr, "state_code": 99, "gender_code": 3,
                  "sector_code": 3, "age_code": 1}).json()
        out.update(parse_plfs(j.get("data") or []))
    if not out:
        raise ValueError("MoSPI PLFS: no monthly unemployment rows")
    return out
