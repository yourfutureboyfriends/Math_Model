"""
Company announcements outside the US (EVNT, worldwide): what listed companies told their exchange, from the exchanges'
own free disclosure services, for the stocks in the platform's global universe.

  tdnet    Japan            TDnet (Japan Exchange Group), the timely-disclosure list for every listed company
  hkex     Hong Kong        HKEXnews title search (includes Chinese companies listed in Hong Kong)
  cninfo   China A-shares   CNINFO (the CSRC-designated disclosure site for Shanghai and Shenzhen)
  asx      Australia        ASX market announcements, with ASX's price-sensitive flag
  rns      United Kingdom   RNS and other regulatory news services, as listed by Investegate
  nordic   Nordics/Baltics  Nasdaq Nordic company news (Stockholm, Copenhagen, Helsinki, Iceland, Baltics)
  oslo     Norway           Oslo Børs NewsWeb
  kind     Korea            KIND (Korea Exchange disclosure)

Each announcement is put into one event type (results, guidance, M&A, capital raising, buyback, director dealings,
major holdings, dividend, board changes, risk, contracts, meetings, routine) by keyword rules on the exchange's own
category and the headline, in English, Japanese, Chinese or Korean. Headlines are kept in the original language.
Notable announcements (price-sensitive, or a type that tends to move prices) get the share price's reaction against
the home index, as for earnings reports (world_events.reaction).

India, Singapore, Euronext, Canada, Taiwan and the rest block automated access or have no free feed: not covered.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import html
import json
import logging
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "events"
DB = STORE / "world_announcements.sqlite"
WINDOW_DAYS = 30                  # calendar days kept and back-filled
REACTION_DAYS = 15                # notable announcements in the last N days get a price reaction
MIN_INTERVAL = 0.5                # seconds between requests to the same exchange
TIMEOUT = 30
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

SOURCES: Dict[str, Dict[str, Any]] = {
    "tdnet": {"label": "TDnet (Japan Exchange Group)", "markets": "Japan", "suffixes": (".T",), "tz": "Asia/Tokyo", "lang": "ja"},
    "hkex": {"label": "HKEXnews", "markets": "Hong Kong", "suffixes": (".HK",), "tz": "Asia/Hong_Kong", "lang": "en"},
    "cninfo": {"label": "CNINFO", "markets": "China (Shanghai, Shenzhen)", "suffixes": (".SS", ".SZ"), "tz": "Asia/Shanghai", "lang": "zh"},
    "asx": {"label": "ASX announcements", "markets": "Australia", "suffixes": (".AX",), "tz": "Australia/Sydney", "lang": "en"},
    "rns": {"label": "RNS and other UK regulatory news (via Investegate)", "markets": "United Kingdom", "suffixes": (".L",),
            "tz": "Europe/London", "lang": "en"},
    "nordic": {"label": "Nasdaq Nordic company news", "markets": "Sweden, Denmark, Finland, Iceland, Baltics",
               "suffixes": (".ST", ".CO", ".HE", ".IC", ".TL", ".VS", ".RG"), "tz": "Europe/Stockholm", "lang": "en"},
    "oslo": {"label": "Oslo Børs NewsWeb", "markets": "Norway", "suffixes": (".OL",), "tz": "Europe/Oslo", "lang": "en"},
    "kind": {"label": "KIND (Korea Exchange)", "markets": "Korea", "suffixes": (".KS", ".KQ"), "tz": "Asia/Seoul", "lang": "ko"},
}
NOT_COVERED = "India, Singapore, Euronext (France, Netherlands, Belgium, Portugal, Ireland), Germany, Switzerland, Canada, Taiwan and the rest"

KINDS: Dict[str, str] = {
    "guidance": "Guidance / profit warning", "m_and_a": "M&A / takeover", "capital": "Capital raising",
    "risk": "Risk / legal / halt", "insider": "Director dealings", "management": "Board & management",
    "results": "Results", "contract": "Orders & contracts", "holdings": "Major holdings", "buyback": "Buyback",
    "dividend": "Dividend", "meeting": "Shareholder meetings", "routine": "Routine filings", "other": "Other",
}
NOTABLE = {"guidance", "m_and_a", "capital", "risk", "insider", "management", "contract", "results"}
# Director dealings count as notable only when the headline says buy or sell: Korea's officer-holding reports and the
# UK's PDMR notices are filed for every grant and plan purchase, and would swamp the list.
_NOTABLE_SQL = ("(a.sensitive = 1 OR a.kind IN (" + ",".join(f"'{k}'" for k in sorted(NOTABLE - {"insider"})) + ") "
                "OR (a.kind = 'insider' AND a.direction IS NOT NULL))")

# (kind, pattern) in priority order: the first match wins. English is matched lower-cased; Japanese, Chinese and
# Korean need no case. Japanese and Chinese share characters, so each phrase is the form that language writes.
_RULES: List[Tuple[str, str]] = [
    ("routine", r"monthly return|next day disclosure|total voting rights|voting rights and capital|total number of voting rights|net asset value|"
                r"net tangible asset|weekly nta|block listing|exchange traded fund|trading information of exchange|"
                r"debt and structured products|overseas regulatory announcement|share scheme|restricted share units?|"
                r"documents on display|date of board meeting|list of directors and their roles|notification letter|company secretary|appendix 3[bghx]|appendix 2a|"
                r"cessation of securities|quotation of securities|unquoted securities|standard and poor|index rebalance|"
                r"adjustment of interest rate|interest adjustment|rentefastsettelse|ny rente|end of day|\bnav\b|"
                r"株式報酬|月次|月度|月間|概況|irレポート|上場投資信託|港股公告|h股公告|翌日披露|提示性公告|法律意见书|核查意见|独立董事|"
                r"监事会决议|기업설명회|자회사의 주요경영사항|기타시장안내|증권발행실적|가격제한폭|투자설명서|증권신고서|일괄신고"),
    ("holdings", r"dealing disclosures|rule 22 of the takeovers code|form 8\.3|form 8 ?\(opd\)|form 38\.5|rule 38\.5|holding\(s\) in company|holdings? in company|"
                 r"substantial (share)?hold|major shareholder|major holdings|disclosure of interests|"
                 r"主要株主|大株主|筆頭株主|权益变动|持股5%|控股股东|实际控制人|대량보유|최대주주등소유주식"),
    ("insider", r"pdmr|managers.? transactions?|primary insider|notification of trade|director.?s.? interest|"
                r"appendix 3y|director dealing|dealing by (a )?director|director shareholding|增持|减持|임원ㆍ주요주주|임원·주요주주"),
    ("risk", r"suspension|trading halt|halt lifted|resumption of trading|investigation|litigation|lawsuit|legal proceeding|"
             r"arbitration|\bfined\b|penalt|breach|cyber|security incident|fraud|impairment|going concern|restatement|"
             r"\bdefault|delist|winding.up|"
             r"不正|訴訟|損害賠償|減損|特別損失|不適切|漏洩|上場廃止|監理銘柄|調査委員会|行政処分|課徴金|不具合|"
             r"诉讼|仲裁|处罚|立案|风险提示|退市|减值|违规|警示函|问询函|冻结|"
             r"소송|횡령|배임|거래정지|불성실공시|상장폐지|감사의견|관리종목|투자주의|투자경고|공매도 과열|조회공시"),
    ("guidance", r"profit warning|profit alert|guidance|outlook|forecast|trading update|trading statement|pre-close|"
                 r"financial targets|業績予想|業績見通し|通期予想|上方修正|下方修正|业绩预告|业绩预增|业绩预减|预亏|预盈|"
                 r"영업실적등에대한전망|전망"),
    ("buyback", r"own shares|buy-?back|repurchase|treasury|自己株式|自社株|回购|자기주식|자사주|주식 ?소각|신탁계약에의한 취득"),
    ("m_and_a", r"acquisition|acquire|merger|takeover|offer for|tender offer|scheme of arrangement|disposal|"
                r"completes? (the )?sale|sale of (its |the )?\w+ (business|stake|unit|division)|rule 2\.[47]|"
                r"possible offer|joint venture|合弁|major transaction|very substantial|discloseable transaction|privati[sz]ation|"
                r"公開買付|株式取得|株式譲渡|子会社化|合併|買収|事業譲渡|株式交換|株式移転|会社分割|資本業務提携|"
                r"重大资产重组|资产重组|收购|吸收合并|出售资产|要约|购买资产|股权转让|"
                r"합병|인수|영업양수|영업양도|공개매수|타법인주식|회사분할|주식교환|최대주주변경"),
    ("capital", r"placing|placement|rights issue|issue of equity|issuance of equity|new shares|share issue|issue of shares|"
                r"convertible|bond issue|issue of notes|senior notes|subscription agreement|capital increase|capital raising|"
                r"新株予約権|第三者割当|公募|新株式発行|転換社債|社債|募集株式|株式の売出し|売出価格|"
                r"非公开发行|定向增发|向特定对象发行|可转换公司债券|可转债|配股|发行股份|公司债券|债券发行|中期票据|资本债券|"
                r"永续债|유상증자|전환사채|신주인수권부사채|교환사채"),
    ("meeting", r"general meeting|\bagm\b|\begm\b|proxy|notice of meeting|annual meeting|株主総会|股东会|股东大会|주주총회"),
    ("results", r"results|annual report|interim report|half-?year|quarterly report|quarterly activities|financial report|"
                r"\bq[1-4]\b|full.year|earnings release|appendix 4[de]|financial statements|annual financial|"
                r"決算|四半期|年度报告|半年度报告|季度报告|业绩快报|年报|季报|半年报|실적|결산|사업보고서|분기보고서|반기보고서|"
                r"매출액또는손익구조"),
    ("dividend", r"dividend|distribution|return of capital|配当|剰余金|分红|权益分派|利润分配|派息|배당"),
    ("management", r"director|chief executive|chief financial officer|chief operating|\bceo\b|\bcfo\b|\bchair|board change|directorate|appointment|resignation|"
                   r"changes in board|management change|management update|executive committee|"
                   r"代表取締役|役員|人事|社長|辞职|聘任|董事长|总经理|高级管理人员|대표이사"),
    ("contract", r"\bcontract|awarded|award of|order intake|orders? (worth|valued|from)|to build|受注|契約締結|中标|重大合同|"
                 r"단일판매|공급계약|수주"),
]
_COMPILED = [(k, re.compile(p, re.I)) for k, p in _RULES]
_BUY = re.compile(r"增持|\bpurchase|\bbuy|acquisition of shares", re.I)
_SELL = re.compile(r"减持|\bsale\b|\bsell|disposal of shares", re.I)
_SENSITIVE = re.compile(r"inside information|price.sensitive|内幕", re.I)


def classify(text: str) -> Tuple[str, Optional[str]]:
    """(event type, direction) for one announcement's category + headline. Direction is for director dealings only."""
    t = html.unescape(text or "")
    for kind, rx in _COMPILED:
        if rx.search(t):
            d = None
            if kind == "insider":
                d = "buy" if _BUY.search(t) and not _SELL.search(t) else "sell" if _SELL.search(t) and not _BUY.search(t) else None
            return kind, d
    return "other", None


# ── storage ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _conn(path: Optional[Path] = None) -> sqlite3.Connection:
    p = Path(path) if path else DB
    p.parent.mkdir(parents=True, exist_ok=True)
    c = connect_db(p, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS ann (source TEXT, id TEXT, symbol TEXT, day TEXT, ts TEXT, title TEXT, category TEXT,
            kind TEXT, direction TEXT, sensitive INTEGER, url TEXT, PRIMARY KEY (source, id, symbol));
        CREATE INDEX IF NOT EXISTS ann_day ON ann(day);
        CREATE INDEX IF NOT EXISTS ann_sym ON ann(symbol, day);
        CREATE TABLE IF NOT EXISTS pulls (source TEXT, key TEXT, at TEXT, complete INTEGER, n INTEGER, PRIMARY KEY (source, key));
        CREATE TABLE IF NOT EXISTS reactions (source TEXT, id TEXT, symbol TEXT, benchmark TEXT, reaction_day TEXT,
            window_complete INTEGER, excess_return REAL, drift_since REAL, at TEXT, PRIMARY KEY (source, id, symbol));
        CREATE TABLE IF NOT EXISTS runs (at TEXT PRIMARY KEY, report TEXT);
    """)
    return c


def _save(c: sqlite3.Connection, source: str, rows: Iterable[Dict[str, Any]]) -> int:
    n = 0
    for r in rows:
        kind, direction = classify(f"{r.get('category') or ''} | {r.get('title') or ''}")
        sens = 1 if r.get("sensitive") or _SENSITIVE.search(r.get("category") or "") else 0
        c.execute("INSERT OR REPLACE INTO ann VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (source, str(r["id"]), r["symbol"], r["day"], r.get("ts"), (r.get("title") or "").strip()[:500],
                   (r.get("category") or "")[:300], kind, direction, sens, r.get("url")))
        n += 1
    return n


def reclassify(db=None) -> int:
    """Re-apply the rules to every stored announcement (the rules improve; the store keeps the raw category and title)."""
    c = _conn(db)
    n = 0
    try:
        with c:
            for r in c.execute("SELECT source, id, symbol, category, title, kind, direction FROM ann").fetchall():
                kind, direction = classify(f"{r['category'] or ''} | {r['title'] or ''}")
                if (kind, direction) != (r["kind"], r["direction"]):
                    c.execute("UPDATE ann SET kind=?, direction=? WHERE source=? AND id=? AND symbol=?",
                              (kind, direction, r["source"], r["id"], r["symbol"]))
                    n += 1
    finally:
        c.close()
    return n


def _pulled(c: sqlite3.Connection, source: str, key: str) -> Optional[sqlite3.Row]:
    return c.execute("SELECT * FROM pulls WHERE source=? AND key=?", (source, key)).fetchone()


def _mark(c: sqlite3.Connection, source: str, key: str, complete: bool, n: int) -> None:
    c.execute("INSERT OR REPLACE INTO pulls VALUES (?,?,?,?,?)",
              (source, key, datetime.now(timezone.utc).isoformat(timespec="seconds"), int(complete), n))


# ── the universe ────────────────────────────────────────────────────────────────────────────────────────────────────
def universe(db=None) -> List[Dict[str, Any]]:
    """The global universe's stocks (symbol, name, country, region, sector) from the consensus snapshot."""
    from api.marketdata import consensus_snapshots as cs
    c = cs._conn(db)
    try:
        return [dict(r) for r in c.execute("SELECT symbol, name, country, region, sector FROM stocks")]
    finally:
        c.close()


def source_of(symbol: str) -> Optional[str]:
    s = symbol.upper()
    for k, v in SOURCES.items():
        if s.endswith(v["suffixes"]):
            return k
    return None


class _Http:
    """One requests session per exchange, paced to one request per MIN_INTERVAL."""

    def __init__(self, referer: Optional[str] = None):
        import requests
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8"} | ({"Referer": referer} if referer else {}))
        self.last = 0.0
        self.requests = 0

    def __call__(self, method: str, url: str, **kw):
        wait = MIN_INTERVAL - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.time()
        self.requests += 1
        r = self.s.request(method, url, timeout=TIMEOUT, **kw)
        return r


def _days(today: date) -> List[date]:
    """Weekdays in the window, newest first."""
    return [d for d in (today - timedelta(days=i) for i in range(WINDOW_DAYS + 1)) if d.weekday() < 5]


def _day_sources_todo(c, source: str, today: date) -> List[date]:
    return [d for d in _days(today) if not ((p := _pulled(c, source, d.isoformat())) and p["complete"])]


def _complete(d: date, tz: str) -> bool:
    """A day's list is final once the next local day is well under way (late filings land in the evening)."""
    now = datetime.now(ZoneInfo(tz))
    return now.date() > d + timedelta(days=1) or (now.date() == d + timedelta(days=1) and now.hour >= 6)


# ── per-exchange readers: each yields {id, symbol, day, ts, title, category, sensitive, url} for universe stocks ──────
def _tdnet_symbol(code: str) -> Optional[str]:
    code = code.strip()
    return f"{code[:4]}.T" if len(code) == 5 and code.endswith("0") else None


def parse_tdnet(page: str, d: date) -> List[Dict[str, Any]]:
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
        cell = lambda cls: (m.group(1) if (m := re.search(rf'class="[^"]*{cls}"[^>]*>(.*?)</td>', row, re.S)) else "")
        code, t = re.sub(r"<[^>]+>", "", cell("kjCode")).strip(), re.sub(r"<[^>]+>", "", cell("kjTime")).strip()
        link = re.search(r'href="([^"]+)"[^>]*>(.*?)</a>', cell("kjTitle"), re.S)
        sym = _tdnet_symbol(code)
        if not (sym and link):
            continue
        out.append({"id": link.group(1).split(".")[0], "symbol": sym, "day": d.isoformat(), "ts": f"{d.isoformat()} {t} JST",
                    "title": html.unescape(re.sub(r"<[^>]+>", "", link.group(2))).strip(), "category": "",
                    "url": f"https://www.release.tdnet.info/inbs/{link.group(1)}"})
    return out


def read_tdnet(http: _Http, d: date) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for n in range(1, 40):
        r = http("GET", f"https://www.release.tdnet.info/inbs/I_list_{n:03d}_{d:%Y%m%d}.html")
        if r.status_code == 404:
            break
        r.raise_for_status()
        r.encoding = "utf-8"
        rows += parse_tdnet(r.text, d)
        if f"I_list_{n + 1:03d}_{d:%Y%m%d}.html" not in r.text:
            break
    return rows


def parse_hkex(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for x in json.loads(payload.get("result") or "[]"):
        cat = html.unescape(re.sub(r"<[^>]+>", " ", x.get("LONG_TEXT") or "")).strip()
        title = html.unescape(x.get("TITLE") or "").strip()
        if title.lower().startswith("an announcement has just been published by the issuer in the chinese section"):
            title = "(Chinese only) " + (re.sub(r".*\[(.*)\].*", r"\1", cat) if "[" in cat else cat)
        when = datetime.strptime(x["DATE_TIME"], "%d/%m/%Y %H:%M")
        for code in re.split(r"<br\s*/?>", x.get("STOCK_CODE") or ""):
            if code.strip().isdigit():
                out.append({"id": x["NEWS_ID"], "symbol": f"{int(code):04d}.HK", "day": when.date().isoformat(),
                            "ts": f"{when:%Y-%m-%d %H:%M} HKT", "title": title, "category": cat,
                            "url": "https://www1.hkexnews.hk" + (x.get("FILE_LINK") or "")})
    return out


def read_hkex(http: _Http, d: date) -> List[Dict[str, Any]]:
    r = http("GET", "https://www1.hkexnews.hk/search/titleSearchServlet.do", params={
        "sortDir": 0, "sortByOptions": "DateTime", "category": 0, "market": "SEHK", "stockId": -1, "documentType": -1,
        "fromDate": f"{d:%Y%m%d}", "toDate": f"{d:%Y%m%d}", "title": "", "searchType": 0, "t1code": -2, "t2Gcode": -2,
        "t2code": -2, "rowRange": 5000, "lang": "E"})
    r.raise_for_status()
    return parse_hkex(r.json())


def parse_investegate(page: str, d: date) -> List[Dict[str, Any]]:
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
        m_t = re.search(r"<td>\s*(\d{2} \w{3} \d{4} \d{2}:\d{2} [AP]M)\s*</td>", row)
        m_c = re.search(r'/company/([A-Z0-9.]+)"', row)
        m_a = re.search(r'class="announcement-link" href="([^"]+)">(.*?)</a>', row, re.S)
        m_s = re.search(r'source-(\w+)"', row)
        if not (m_t and m_c and m_a):
            continue
        when = datetime.strptime(m_t.group(1), "%d %b %Y %I:%M %p")
        out.append({"id": m_a.group(1).rstrip("/").rsplit("/", 1)[-1], "symbol": m_c.group(1).replace(".", "-") + ".L",
                    "day": when.date().isoformat(), "ts": f"{when:%Y-%m-%d %H:%M} UK",
                    "title": html.unescape(re.sub(r"<[^>]+>", "", m_a.group(2))).strip(),
                    "category": m_s.group(1) if m_s else "", "url": m_a.group(1)})
    return out


def read_rns(http: _Http, d: date) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for n in range(1, 40):
        r = http("GET", f"https://www.investegate.co.uk/today-announcements/{d:%Y-%m-%d}" + (f"?page={n}" if n > 1 else ""))
        r.raise_for_status()
        got = parse_investegate(r.text, d)
        rows += got
        if not got or f"?page={n + 1}" not in r.text:
            break
    return rows


def parse_kind(page: str, d: date, by_prefix: Dict[str, str]) -> List[Dict[str, Any]]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        m_c = re.search(r"companysummary_open\('(\w+)'\)", row)
        m_v = re.search(r"openDisclsViewer\('(\d+)'[^>]*title='([^']*)'", row)
        m_t = re.search(r'<td class="first txc">(\d{2}:\d{2})</td>', row)
        if not (m_c and m_v):
            continue
        sym = by_prefix.get(m_c.group(1))
        if not sym:
            continue
        out.append({"id": m_v.group(1), "symbol": sym, "day": d.isoformat(),
                    "ts": f"{d.isoformat()} {m_t.group(1) if m_t else ''} KST".replace("  ", " "),
                    "title": html.unescape(m_v.group(2)).strip(), "category": "",
                    "url": f"https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno={m_v.group(1)}"})
    return out


def read_kind(http: _Http, d: date, by_prefix: Dict[str, str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for n in range(1, 40):
        r = http("POST", "https://kind.krx.co.kr/disclosure/todaydisclosure.do", data={
            "method": "searchTodayDisclosureSub", "currentPageSize": 100, "pageIndex": n, "orderMode": 0, "orderStat": "D",
            "forward": "todaydisclosure_sub", "chose": "S", "todayFlag": "N", "selDate": d.isoformat()})
        r.raise_for_status()
        ids = re.findall(r"openDisclsViewer\('(\d+)'", r.text)
        if not ids or set(ids) <= seen_ids:
            break
        seen_ids |= set(ids)
        rows += parse_kind(r.text, d, by_prefix)
        total = re.search(r"전체\s*<em>\s*([\d,]+)", r.text)
        if len(ids) < 100 or (total and len(seen_ids) >= int(total.group(1).replace(",", ""))):
            break
    return rows


def kind_prefixes(symbols: Iterable[str]) -> Dict[str, str]:
    """KIND's company id is the first five characters of the six-character code; the common share ends in 0."""
    out: Dict[str, str] = {}
    for s in symbols:
        code = s.split(".")[0]
        if len(code) == 6 and code.endswith("0"):
            out[code[:5]] = s
    return out


def parse_oslo(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for m in (payload.get("data") or {}).get("messages") or []:
        sign = (m.get("issuerSign") or "").strip()
        if not sign or not m.get("publishedTime"):
            continue
        when = datetime.fromisoformat(m["publishedTime"].replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Oslo"))
        cats = "; ".join((c.get("category_en") or "") for c in m.get("category") or [])
        out.append({"id": m.get("messageId") or m.get("id"), "symbol": f"{sign}.OL", "day": when.date().isoformat(),
                    "ts": f"{when:%Y-%m-%d %H:%M} CET", "title": m.get("title") or "", "category": cats,
                    "url": f"https://newsweb.oslobors.no/message/{m.get('messageId') or m.get('id')}"})
    return out


def read_oslo(http: _Http, d: date) -> List[Dict[str, Any]]:
    r = http("POST", "https://api3.oslo.oslobors.no/v1/newsreader/list", params={
        "category": "", "issuer": "", "fromDate": d.isoformat(), "toDate": d.isoformat(), "market": "", "messageTitle": ""})
    r.raise_for_status()
    return parse_oslo(r.json())


def parse_nordic(items: List[Dict[str, Any]], by_name: Dict[str, str]) -> List[Dict[str, Any]]:
    from api.global_universe import name_key
    out = []
    for x in items:
        sym = by_name.get(name_key(x.get("company") or ""))
        if not sym or not x.get("releaseTime"):
            continue
        when = datetime.strptime(x["releaseTime"], "%Y-%m-%d %H:%M:%S")
        out.append({"id": x["disclosureId"], "symbol": sym, "day": when.date().isoformat(), "ts": f"{when:%Y-%m-%d %H:%M} CET",
                    "title": x.get("headline") or "", "category": x.get("cnsCategory") or "", "url": x.get("messageUrl")})
    return out


def read_nordic(http: _Http, since: date, by_name: Dict[str, str]) -> List[Dict[str, Any]]:
    """The news list ignores date filters: page back from the newest until past `since`."""
    rows: List[Dict[str, Any]] = []
    for page in range(60):
        r = http("GET", "https://api.news.eu.nasdaq.com/news/query.action", params={
            "type": "json", "showAttachments": "false", "showCnsSpecific": "true", "showCompany": "true", "countResults": "false",
            "freeText": "", "market": "", "cnscategory": "", "company": "", "globalGroup": "exchangeNotice",
            "globalName": "NordicAllMarkets", "displayLanguage": "en", "language": "en", "timeZone": "CET",
            "dateMask": "yyyy-MM-dd HH:mm:ss", "limit": 200, "start": page * 200, "dir": "DESC"})
        r.raise_for_status()
        items = ((r.json().get("results") or {}).get("item")) or []
        rows += parse_nordic(items, by_name)
        if not items or items[-1].get("releaseTime", "")[:10] < since.isoformat():
            break
    return rows


def nordic_names(stocks: List[Dict[str, Any]]) -> Dict[str, str]:
    """name key → symbol for the Nordic/Baltic stocks; a company with two share classes maps to the first listed."""
    from api.global_universe import name_key
    out: Dict[str, str] = {}
    for s in stocks:
        if source_of(s["symbol"]) == "nordic" and s.get("name"):
            out.setdefault(name_key(s["name"]), s["symbol"])
    return out


def parse_asx(items: List[Dict[str, Any]], ours: set) -> List[Dict[str, Any]]:
    out = []
    tz = ZoneInfo("Australia/Sydney")
    for x in items:
        code = (x.get("symbol") or "").upper()
        sym = f"{code}.AX"
        if sym not in ours or not x.get("date"):
            continue
        when = datetime.fromisoformat(x["date"].replace("Z", "+00:00")).astimezone(tz)
        types = x.get("announcementTypes") or ([x["announcementType"]] if x.get("announcementType") else [])
        out.append({"id": x.get("documentKey"), "symbol": sym, "day": when.date().isoformat(), "ts": f"{when:%Y-%m-%d %H:%M} AEST",
                    "title": x.get("headline") or "", "category": "; ".join(t.title() for t in types),
                    "sensitive": bool(x.get("isPriceSensitive")),
                    "url": f"https://www.asx.com.au/markets/trade-our-cash-market/announcements.{code.lower()}"})
    return out


def read_asx(http: _Http, since: date, ours: set) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for page in range(15):
        r = http("GET", "https://asx.api.markitdigital.com/asx-research/1.0/markets/announcements",
                 params={"page": page, "itemsPerPage": 1000})
        r.raise_for_status()
        items = (r.json().get("data") or {}).get("items") or []
        rows += parse_asx(items, ours)
        if not items or items[-1].get("date", "")[:10] < since.isoformat():
            break
    return rows


def parse_cninfo(payload: Dict[str, Any], symbol: str) -> List[Dict[str, Any]]:
    out = []
    tz = ZoneInfo("Asia/Shanghai")
    for a in payload.get("announcements") or []:
        when = datetime.fromtimestamp(a["announcementTime"] / 1000, tz)
        title = re.sub(r"<[^>]+>", "", a.get("announcementTitle") or "")
        out.append({"id": a["announcementId"], "symbol": symbol, "day": when.date().isoformat(), "ts": f"{when:%Y-%m-%d} CST",
                    "title": title, "category": "", "url": f"http://static.cninfo.com.cn/{a.get('adjunctUrl')}"})
    return out


def cninfo_orgs(http: _Http) -> Dict[str, str]:
    r = http("GET", "http://www.cninfo.com.cn/new/data/szse_stock.json")
    r.raise_for_status()
    return {s["code"]: s["orgId"] for s in r.json().get("stockList") or []}


def read_cninfo(http: _Http, symbol: str, org: str, since: date, today: date) -> List[Dict[str, Any]]:
    code = symbol.split(".")[0]
    rows: List[Dict[str, Any]] = []
    for page in range(1, 10):
        r = http("POST", "http://www.cninfo.com.cn/new/hisAnnouncement/query", data={
            "pageNum": page, "pageSize": 30, "column": "sse" if symbol.endswith(".SS") else "szse", "tabName": "fulltext",
            "plate": "", "stock": f"{code},{org}", "searchkey": "", "secid": "", "category": "", "trade": "",
            "seDate": f"{since.isoformat()}~{today.isoformat()}", "sortName": "", "sortType": "", "isHLtitle": "true"})
        r.raise_for_status()
        p = r.json()
        got = parse_cninfo(p, symbol)
        rows += got
        if len(got) < 30 or not p.get("hasMore", True):
            break
    return rows


# ── the run ─────────────────────────────────────────────────────────────────────────────────────────────────────────
_lock = threading.Lock()
_status: Dict[str, Any] = {"state": "idle"}


def _run_day_source(source: str, reader: Callable[[date], List[Dict[str, Any]]], ours: set, today: date, db) -> Dict[str, Any]:
    tz = SOURCES[source]["tz"]
    c = _conn(db)
    rep = {"days": 0, "saved": 0, "errors": 0}
    try:
        for d in _day_sources_todo(c, source, today):
            try:
                rows = [r for r in reader(d) if r["symbol"] in ours]
            except Exception as e:                               # noqa: BLE001 — one bad day is retried next run
                rep["errors"] += 1
                rep["last_error"] = f"{d}: {type(e).__name__}: {e}"[:300]
                logger.warning("[wann] %s %s: %s", source, d, e)
                if rep["errors"] >= 3:
                    break
                continue
            with c:
                rep["saved"] += _save(c, source, rows)
                _mark(c, source, d.isoformat(), _complete(d, tz), len(rows))
            rep["days"] += 1
    finally:
        c.close()
    return rep


def _run_window_source(source: str, reader: Callable[[date], List[Dict[str, Any]]], today: date, db) -> Dict[str, Any]:
    """Sources that list newest first without a usable date filter: read back to the last run (or the window)."""
    c = _conn(db)
    try:
        last = _pulled(c, source, "window")
        since = today - timedelta(days=WINDOW_DAYS)
        if last:
            since = max(since, date.fromisoformat(last["at"][:10]) - timedelta(days=2))
        rows = reader(since)
        with c:
            n = _save(c, source, rows)
            _mark(c, source, "window", True, n)
        return {"since": since.isoformat(), "saved": n, "errors": 0}
    finally:
        c.close()


def _run_cninfo(stocks: List[str], today: date, db) -> Dict[str, Any]:
    http = _Http(referer="http://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search")
    orgs = cninfo_orgs(http)
    c = _conn(db)
    rep = {"stocks": 0, "saved": 0, "errors": 0, "no_org": 0}
    try:
        for sym in stocks:
            org = orgs.get(sym.split(".")[0])
            if not org:
                rep["no_org"] += 1
                continue
            p = _pulled(c, "cninfo", f"sym:{sym}")
            since = today - timedelta(days=WINDOW_DAYS)
            if p:
                since = max(since, date.fromisoformat(p["at"][:10]) - timedelta(days=2))
            try:
                rows = read_cninfo(http, sym, org, since, today)
            except Exception as e:                               # noqa: BLE001
                rep["errors"] += 1
                rep["last_error"] = f"{sym}: {type(e).__name__}: {e}"[:300]
                if rep["errors"] >= 5:
                    break
                continue
            with c:
                rep["saved"] += _save(c, "cninfo", rows)
                _mark(c, "cninfo", f"sym:{sym}", True, len(rows))
            rep["stocks"] += 1
    finally:
        c.close()
    rep["requests"] = http.requests
    return rep


def run(today: Optional[date] = None, db=None, sources: Optional[List[str]] = None, cons_db=None) -> Dict[str, Any]:
    """Read every exchange's new announcements (each exchange in its own thread, paced), then the price reactions."""
    t0 = today or date.today()
    stocks = universe(cons_db)
    ours = {s["symbol"] for s in stocks}
    by_src: Dict[str, List[str]] = {}
    for s in stocks:
        if (k := source_of(s["symbol"])):
            by_src.setdefault(k, []).append(s["symbol"])
    names, prefixes = nordic_names(stocks), kind_prefixes(by_src.get("kind", []))
    jobs: Dict[str, Callable[[], Dict[str, Any]]] = {}
    h: Dict[str, _Http] = {}

    def http(k):
        return h.setdefault(k, _Http())
    jobs["tdnet"] = lambda: _run_day_source("tdnet", lambda d: read_tdnet(http("tdnet"), d), ours, t0, db)
    jobs["hkex"] = lambda: _run_day_source("hkex", lambda d: read_hkex(http("hkex"), d), ours, t0, db)
    jobs["rns"] = lambda: _run_day_source("rns", lambda d: read_rns(http("rns"), d), ours, t0, db)
    jobs["oslo"] = lambda: _run_day_source("oslo", lambda d: read_oslo(http("oslo"), d), ours, t0, db)
    jobs["kind"] = lambda: _run_day_source("kind", lambda d: read_kind(http("kind"), d, prefixes), ours, t0, db)
    jobs["nordic"] = lambda: _run_window_source("nordic", lambda since: read_nordic(http("nordic"), since, names), t0, db)
    jobs["asx"] = lambda: _run_window_source("asx", lambda since: read_asx(http("asx"), since, ours), t0, db)
    jobs["cninfo"] = lambda: _run_cninfo(sorted(by_src.get("cninfo", [])), t0, db)
    jobs = {k: v for k, v in jobs.items() if not sources or k in sources}
    report: Dict[str, Any] = {"reclassified": reclassify(db)}

    def one(k):
        t = time.time()
        try:
            rep = jobs[k]()
        except Exception as e:                                   # noqa: BLE001 — one exchange never stops the others
            logger.warning("[wann] %s failed: %s", k, e)
            rep = {"errors": 1, "last_error": f"{type(e).__name__}: {e}"[:300]}
        rep["seconds"] = round(time.time() - t, 1)
        with _lock:
            _status.setdefault("sources", {})[k] = rep
        return k, rep
    with ThreadPoolExecutor(max_workers=len(jobs) or 1) as ex:
        for k, rep in ex.map(one, list(jobs)):
            report[k] = rep
    c = _conn(db)
    try:
        cutoff = (t0 - timedelta(days=WINDOW_DAYS + 5)).isoformat()
        with c:
            c.execute("DELETE FROM ann WHERE day < ?", (cutoff,))
            c.execute("DELETE FROM reactions WHERE reaction_day < ?", (cutoff,))
    finally:
        c.close()
    try:
        report["reactions"] = compute_reactions(today=t0, db=db)
    except Exception as e:                                       # noqa: BLE001 — reactions are filled next run
        logger.warning("[wann] reactions failed: %s", e)
        report["reactions"] = {"error": f"{type(e).__name__}: {e}"[:300]}
    c = _conn(db)
    try:
        with c:
            c.execute("INSERT OR REPLACE INTO runs VALUES (?,?)", (datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                                   json.dumps(report, default=str)))
    finally:
        c.close()
    return report


def compute_reactions(today: Optional[date] = None, db=None, prices=None) -> Dict[str, Any]:
    """Excess return around each notable announcement of the last REACTION_DAYS days whose reaction window hadn't closed
    when last computed. One batched price download for every symbol and home index involved."""
    from api.marketdata import security
    from api.marketdata import world_events as we
    t0 = today or date.today()
    since = (t0 - timedelta(days=REACTION_DAYS)).isoformat()
    c = _conn(db)
    try:
        rows = [dict(r) for r in c.execute(
            f"SELECT a.source, a.id, a.symbol, a.day FROM ann a LEFT JOIN reactions x USING (source, id, symbol) "
            f"WHERE a.day >= ? AND a.day < ? AND {_NOTABLE_SQL} "
            f"AND (x.window_complete IS NULL OR x.window_complete = 0 OR x.drift_since IS NULL OR x.at < ?)",
            (since, t0.isoformat(), t0.isoformat()))]
    finally:
        c.close()
    if not rows:
        return {"computed": 0}
    bench = {r["symbol"]: security.home_benchmark(r["symbol"]) for r in rows}
    if prices is None:
        prices = we._closes(sorted(set(bench) | set(bench.values())))
    n = 0
    c = _conn(db)
    try:
        with c:
            for r in rows:
                rx = we.reaction(prices.get(r["symbol"]) or [], prices.get(bench[r["symbol"]]) or [], r["day"])
                if not rx:
                    continue
                c.execute("INSERT OR REPLACE INTO reactions VALUES (?,?,?,?,?,?,?,?,?)",
                          (r["source"], r["id"], r["symbol"], bench[r["symbol"]], rx["reaction_day"], int(rx["window_complete"]),
                           rx["excess_return"], rx["drift_since"], t0.isoformat()))
                n += 1
    finally:
        c.close()
    return {"computed": n, "candidates": len(rows)}


def start_run() -> bool:
    """Run in a background thread; False if one is already running."""
    with _lock:
        if _status.get("state") == "running":
            return False
        _status.clear()
        _status.update(state="running", started=time.time())

    def go():
        try:
            rep = run()
            with _lock:
                _status.update(state="ready", finished=time.time(), report=rep)
        except Exception as e:                                   # noqa: BLE001
            logger.exception("[wann] run failed")
            with _lock:
                _status.update(state="error", finished=time.time(), error=f"{type(e).__name__}: {e}")
    threading.Thread(target=go, name="world-announcements", daemon=True).start()
    return True


def status() -> Dict[str, Any]:
    with _lock:
        return json.loads(json.dumps(_status, default=str))


def last_run(db=None) -> Optional[str]:
    if not (Path(db) if db else DB).exists():
        return None
    c = _conn(db)
    try:
        r = c.execute("SELECT MAX(at) AS at FROM runs").fetchone()
        return r["at"] if r else None
    finally:
        c.close()


# ── reading ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def feed(kind: Optional[str] = None, region: Optional[str] = None, country: Optional[str] = None, days: int = 14,
         notable: bool = True, symbol: Optional[str] = None, limit: int = 200, today: Optional[date] = None, db=None,
         cons_db=None) -> Dict[str, Any]:
    """Announcements newest first, with the company, its market and the price reaction where measured."""
    if not (Path(db) if db else DB).exists():
        raise LookupError("No announcements read yet — the daily run reads them from each exchange.")
    if kind and kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    t0 = today or date.today()
    info = {s["symbol"]: s for s in universe(cons_db)}
    where, args = ["a.day >= ?"], [(t0 - timedelta(days=days)).isoformat()]
    if kind:
        where.append("a.kind = ?")
        args.append(kind)
    elif notable and not symbol:
        where.append(_NOTABLE_SQL)
    if symbol:
        where.append("a.symbol = ?")
        args.append(symbol.upper())
    c = _conn(db)
    try:
        rows = [dict(r) for r in c.execute(
            "SELECT a.*, x.excess_return, x.reaction_day, x.window_complete, x.benchmark, x.drift_since FROM ann a "
            "LEFT JOIN reactions x USING (source, id, symbol) WHERE " + " AND ".join(where) + " ORDER BY a.ts DESC, a.id DESC",
            args)]
        counts = {r["kind"]: r["n"] for r in c.execute(
            "SELECT kind, COUNT(*) AS n FROM ann WHERE day >= ? GROUP BY kind", ((t0 - timedelta(days=days)).isoformat(),))}
    finally:
        c.close()
    out = []
    for r in rows:
        s = info.get(r["symbol"]) or {}
        if (region and s.get("region") != region) or (country and s.get("country") != country):
            continue
        out.append({**{k: r[k] for k in ("source", "id", "symbol", "day", "ts", "title", "category", "kind", "direction", "url")},
                    "sensitive": bool(r["sensitive"]), "kind_label": KINDS.get(r["kind"], r["kind"]), "name": s.get("name"),
                    "country": s.get("country"), "region": s.get("region"), "sector": s.get("sector"),
                    "lang": SOURCES[r["source"]]["lang"],
                    "reaction": None if r["excess_return"] is None else {
                        "excess_return": r["excess_return"], "reaction_day": r["reaction_day"], "benchmark": r["benchmark"],
                        "window_complete": bool(r["window_complete"]), "drift_since": r["drift_since"]}})
    by_market: Dict[str, int] = {}
    for r in out:
        by_market[r["country"] or "?"] = by_market.get(r["country"] or "?", 0) + 1
    moved: List[Dict[str, Any]] = []
    seen = set()
    rank = {k: i for i, k in enumerate(KINDS)}                  # one row per stock and reaction day: the weightiest type
    for r in sorted([r for r in out if r["reaction"] and r["reaction"]["window_complete"]],
                    key=lambda r: (-abs(r["reaction"]["excess_return"]), not r["sensitive"], rank.get(r["kind"], 99))):
        k = (r["symbol"], r["reaction"]["reaction_day"])
        if k not in seen:
            seen.add(k)
            moved.append(r)
    return {"count": len(out), "rows": out[:limit], "days": days, "kinds": KINDS, "kind_counts": counts,
            "by_market": sorted(by_market.items(), key=lambda kv: -kv[1]),
            "biggest_moves": moved[:20], "coverage": coverage(db=db, cons_db=cons_db), "last_run": last_run(db),
            "source": "Exchange disclosure services: " + "; ".join(v["label"] for v in SOURCES.values()),
            "note": ("Announcements companies filed with their exchange, for the stocks in the global universe. Event types "
                     "come from keyword rules on the exchange's category and the headline; Japanese, Chinese and Korean "
                     "headlines are shown as filed. Reaction: close before the announcement day to the close after it, "
                     f"minus the home index. Not covered: {NOT_COVERED}.")}


def coverage(db=None, cons_db=None) -> List[Dict[str, Any]]:
    """Per exchange: stocks in the universe it covers, announcements kept, the newest one and the last read."""
    stocks = universe(cons_db)
    n_stocks: Dict[str, int] = {}
    for s in stocks:
        if (k := source_of(s["symbol"])):
            n_stocks[k] = n_stocks.get(k, 0) + 1
    stats: Dict[str, Dict[str, Any]] = {}
    if (Path(db) if db else DB).exists():
        c = _conn(db)
        try:
            for r in c.execute("SELECT source, COUNT(*) AS n, COUNT(DISTINCT symbol) AS companies, MAX(day) AS newest "
                               "FROM ann GROUP BY source"):
                stats[r["source"]] = dict(r)
            for r in c.execute("SELECT source, MAX(at) AS at FROM pulls GROUP BY source"):
                stats.setdefault(r["source"], {})["read_at"] = r["at"]
        finally:
            c.close()
    return [{"source": k, "label": v["label"], "markets": v["markets"], "stocks": n_stocks.get(k, 0),
             "announcements": stats.get(k, {}).get("n", 0), "companies": stats.get(k, {}).get("companies", 0),
             "newest": stats.get(k, {}).get("newest"), "read_at": stats.get(k, {}).get("read_at")} for k, v in SOURCES.items()]


def build(**kw) -> Dict[str, Any]:
    """feed(), cached until the store changes."""
    from api.marketdata.core import _cached
    stamp = int(DB.stat().st_mtime) if DB.exists() else 0
    key = f"wann:{sorted(kw.items())}:{stamp}:{date.today()}"
    return _cached(key, 3600, lambda: feed(**kw))
