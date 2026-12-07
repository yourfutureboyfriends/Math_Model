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


# ── Hong Kong (Census and Statistics Department web table API) ────────────────
CENSTATD = "https://www.censtatd.gov.hk/api/get.php"


def parse_censtatd(rows: List[dict], sv: str, desc: str, freq: str = "M", **dims: str) -> Dict[str, float]:
    """{YYYY-MM or YYYY-Qn: figure} for one series of a C&SD table (`dims` pins extra dimensions, e.g. SEX="")."""
    out = {}
    for r in rows:
        if r.get("freq") != freq or r.get("sv") != sv or r.get("svDesc") != desc or r.get("figure") in (None, ""):
            continue
        if any(r.get(k, "") != v for k, v in dims.items()):
            continue
        p = str(r["period"])
        key = f"{p[:4]}-Q{int(p[4:6]) // 3}" if freq == "Q" else f"{p[:4]}-{p[4:6]}"
        out[key] = float(r["figure"])
    return out


def hong_kong() -> Dict[str, Dict[str, float]]:
    """Composite CPI and underlying composite CPI (y/y), seasonally adjusted unemployment (3-month moving), real GDP."""
    def table(tid):
        return _get(CENSTATD, {"id": tid, "lang": "en", "full_series": 1}).json().get("dataSet") or []
    cpi, under, lab, gdp = table("510-60001"), table("510-60002"), table("210-06101"), table("310-31001")
    out = {"cpi": parse_censtatd(cpi, "CC_CM_1920", "Year-on-year % change"),
           "core": parse_censtatd(under, "UCC_CM_1920", "Year-on-year % change"),
           "unemployment": parse_censtatd(lab, "SAUR", "(%)", freq="M3M", SEX=""),
           "gdp": parse_censtatd(gdp, "CON", "Year-on-year % change", freq="Q"),
           "gdp_qoq": parse_censtatd(gdp, "SA1", "Quarter-to-quarter % change", freq="Q")}
    if not out["cpi"]:
        raise ValueError("C&SD: no composite CPI rows")
    return out


# ── Singapore (SingStat Table Builder API) ────────────────────────────────────
SINGSTAT = "https://tablebuilder.singstat.gov.sg/api/table/tabledata/"
_MON = {m[:3]: i for m, i in MONTHS.items()}


def singstat_period(key: str) -> Optional[str]:
    """'2026 Oct' → '2026-10'; '2026 3Q' → '2026-Q3'."""
    m = re.fullmatch(r"(\d{4}) (\w{3})", key.strip())
    if m and m.group(2) in _MON:
        return f"{m.group(1)}-{_MON[m.group(2)]:02d}"
    q = re.fullmatch(r"(\d{4}) ([1-4])Q", key.strip())
    return f"{q.group(1)}-Q{q.group(2)}" if q else None


def parse_singstat(data: dict, row_text: str, after: Optional[str] = None) -> Dict[str, float]:
    """{period: value} of the row named `row_text` (the first one after a row named `after`, for repeated labels)."""
    rows, seen = data.get("row") or [], after is None
    for r in rows:
        if not seen:
            seen = r.get("rowText") == after
            continue
        if r.get("rowText") == row_text:
            return {p: float(c["value"]) for c in r.get("columns", [])
                    if (p := singstat_period(c.get("key", ""))) and c.get("value") not in (None, "", "na", "-")}
    return {}


def singapore() -> Dict[str, Dict[str, float]]:
    """Headline CPI and MAS core inflation (y/y), overall unemployment (SA, quarterly), real GDP (y/y, q/q SA)."""
    def table(tid):
        return _get(SINGSTAT + tid).json()["Data"]
    cpi, extra, unemp, gdp = table("M213781"), table("M213891"), table("M182342"), table("M015661")
    levels = parse_singstat(gdp, "GDP In Chained (2015) Dollars")
    gdp_yy = {}
    for p, v in levels.items():
        prior = f"{int(p[:4]) - 1}{p[4:]}"
        if levels.get(prior):
            gdp_yy[p] = round((v / levels[prior] - 1) * 100, 2)
    out = {"cpi": parse_singstat(cpi, "All Items"),
           "core": parse_singstat(extra, "Percent Change Over Corresponding Period Of Previous Year", after="MAS Core Inflation Measure"),
           "unemployment": parse_singstat(unemp, "Total Unemployment Rate, (SA)"),
           "gdp": gdp_yy}
    if not out["cpi"]:
        raise ValueError("SingStat: no CPI rows")
    return out


# ── Wage growth ───────────────────────────────────────────────────────────────
def uk_regular_pay() -> Dict[str, float]:
    """ONS KAI9: average weekly earnings, regular pay, whole economy, 3-month average y/y (SA), {YYYY-MM: %}."""
    j = _get("https://www.ons.gov.uk/employmentandlabourmarket/peopleinwork/earningsandworkinghours/timeseries/kai9/lms/data").json()
    return {f"{m['year']}-{MONTHS[m['month']]:02d}": float(m["value"]) for m in j.get("months", [])
            if m.get("month") in MONTHS and m.get("value") not in (None, "")}


def canada_hourly_wages() -> Dict[str, float]:
    """StatCan LFS average hourly wage, all employees 15+ (table 14-10-0063, vector 2132579), y/y %, {YYYY-MM: %}."""
    import requests
    r = requests.post("https://www150.statcan.gc.ca/t1/wds/rest/getDataFromVectorsAndLatestNPeriods",
                      json=[{"vectorId": 2132579, "latestN": 40}], headers=UA, timeout=60)
    r.raise_for_status()
    pts = r.json()[0]["object"]["vectorDataPoint"]
    return yoy({p["refPer"][:7]: float(p["value"]) for p in pts if p.get("value") is not None})


def parse_abs_csv(text: str) -> Dict[str, float]:
    """ABS SDMX csvfilewithlabels → {YYYY-Qn: OBS_VALUE}."""
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        p, v = r.get("TIME_PERIOD", ""), r.get("OBS_VALUE")
        if re.fullmatch(r"\d{4}-Q[1-4]", p) and v not in (None, ""):
            out[p] = float(v)
    return out


def australia_wpi() -> Dict[str, float]:
    """ABS Wage Price Index, total hourly rates excluding bonuses, all sectors and industries, SA, y/y %."""
    from datetime import date
    text = _get("https://data.api.abs.gov.au/rest/data/ABS,WPI,1.2.0/3.THRPEB.7.TOT.20.AUS.Q",
                {"startPeriod": f"{date.today().year - 3}-Q1", "format": "csvfilewithlabels"}).text
    return parse_abs_csv(text)


def ecb_wage_tracker() -> Dict[str, float]:
    """ECB wage tracker (negotiated wages incl. smoothed one-offs), y/y %, {YYYY-Qn: %} — includes forward quarters
    from agreements already signed."""
    text = _get("https://data-api.ecb.europa.eu/service/data/EWT/Q.U2.N.WT.INWS._T.4F0.GY",
                {"format": "csvdata", "lastNObservations": 12}, timeout=90).text
    return {r["TIME_PERIOD"]: float(r["OBS_VALUE"]) for r in csv.DictReader(io.StringIO(text))
            if r.get("OBS_VALUE") not in (None, "")}


# ── Business-cycle indicators for markets the OECD does not publish ───────────
def parse_ndc_csv(text: str) -> Dict[str, float]:
    """NDC '景氣指標與燈號.csv' → {YYYY-MM: leading index excluding trend (100 = trend)}."""
    rows = list(csv.reader(io.StringIO(text)))
    header = rows[0]
    col = header.index("領先指標不含趨勢指數")
    return {f"{r[0][:4]}-{r[0][4:6]}": float(r[col]) for r in rows[1:]
            if r and re.fullmatch(r"\d{6}", r[0].strip()) and col < len(r) and r[col].strip()}


def taiwan_leading() -> Dict[str, float]:
    """Taiwan NDC leading index, trend removed (data.gov.tw dataset 6099 zip), {YYYY-MM: index}."""
    import zipfile
    meta = _get("https://data.gov.tw/api/v2/rest/dataset/6099").json()["result"]
    url = next(d.get("resourceDownloadUrl") or d.get("resourceAccessURL") for d in meta["distribution"])
    z = zipfile.ZipFile(io.BytesIO(_get(url).content))
    name = next(n for n in z.namelist() if n.endswith("景氣指標與燈號.csv") and not n.startswith("schema"))
    return parse_ndc_csv(z.read(name).decode("utf-8-sig"))


def malaysia_leading() -> Dict[str, Dict[str, float]]:
    """DOSM composite indices (OpenDOSM API): {"leading_yoy": {YYYY-MM: %}, "leading_diffusion": {YYYY-MM: %}}."""
    rows = _get("https://api.data.gov.my/data-catalogue", {"id": "economic_indicators", "sort": "-date", "limit": 40}).json()
    lead = {r["date"][:7]: float(r["leading"]) for r in rows if r.get("leading") is not None}
    diff = {r["date"][:7]: float(r["leading_diffusion"]) for r in rows if r.get("leading_diffusion") is not None}
    return {"leading_yoy": yoy(lead), "leading_diffusion": diff}


def singapore_business_expectations() -> Dict[str, Dict[str, float]]:
    """SingStat quarterly business expectations (net weighted balance, next 6 months): manufacturing and services."""
    man = _get(SINGSTAT + "M250141").json()["Data"]
    srv = _get(SINGSTAT + "M250431").json()["Data"]
    return {"manufacturing": parse_singstat(man, "General Business Expectations (Forecast For Next 6 Months)"),
            "services": parse_singstat(srv, "Total Services Sector")}
