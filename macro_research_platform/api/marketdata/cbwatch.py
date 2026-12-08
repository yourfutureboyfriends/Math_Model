"""
World central-bank watch: what the Fed, ECB, Bank of England, Bank of Japan, Bank of Canada and RBA have said
recently, how hawkish or dovish it reads, and how that tone has moved.

Sources are each bank's own public RSS feeds and pages (free, no key). Speeches, policy decisions and minutes are
kept; research papers, statistics releases and videos are not. PDFs (most BoJ items, some ECB speeches) are read with
pdfplumber.

Tone is a transparent phrase count, not a model: (hawkish − dovish policy phrases) per 1,000 words. Phrases are
matched longest first without overlap ("quantitative tightening" is one hawkish hit, not two), and a phrase preceded
by "no", "not", "without" or "nor" within three words is set aside as negated rather than counted. Every match is
returned so the score can be checked. One phrase list serves every bank, so levels are comparable across banks;
the Fed screen (FOMC) keeps its own list, so its scores differ.

Each scored item is also kept on disk, so the 30-day and prior-60-day averages grow past what a feed currently
holds.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from api.marketdata.core import Upstream, _cached

logger = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (macro research terminal; contact via repository)"}
STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "cbwatch"
PER_BANK = 15            # newest eligible items read per bank per build
_hist_lock = threading.Lock()

# Policy-direction phrases only: words every central bank uses in every text ("price stability", "robust") would
# tilt the score by house style rather than by stance.
HAWKISH = [
    "inflation remains elevated", "inflation remains too high", "inflation is too high", "elevated inflation",
    "upside risks to inflation", "upside risk to inflation", "inflationary pressures", "price pressures",
    "second-round effects", "inflation persistence", "persistent inflation", "further tightening",
    "additional policy firming", "policy firming", "tighten policy", "tightening", "quantitative tightening",
    "raise interest rates", "raise rates", "rate increase", "rate increases", "rate hike", "rate hikes",
    "increase bank rate", "raise bank rate", "raise the policy rate", "raise the target range",
    "remain restrictive", "sufficiently restrictive", "restrictive for longer", "higher for longer",
    "tight labour market", "tight labor market", "overheating", "strong wage growth", "wage growth remains strong",
    "not yet confident", "premature", "vigilant", "unacceptably high", "reduce its holdings", "balance sheet runoff",
    "de-anchoring", "de-anchor",
]
DOVISH = [
    "lower interest rates", "lower rates", "cut rates", "cut interest rates", "rate cut", "rate cuts",
    "reduce bank rate", "lower bank rate", "reduce the policy rate", "lower the policy rate",
    "lower the target range", "reduce the target range", "further easing", "easing", "monetary easing",
    "accommodative", "accommodation", "downside risks", "downside risk", "softening", "labour market has loosened",
    "labor market has softened", "labour market is cooling", "labor market is cooling", "cooling", "spare capacity",
    "slack", "weak demand", "weaker demand", "disinflation", "disinflationary", "inflation has fallen",
    "inflation has come down", "returning to target", "return to target", "greater confidence", "less restrictive",
    "end the reduction", "conclude the reduction", "support the economy", "patient",
    "financial conditions have tightened",
]
_LEX = {p: "hawkish" for p in HAWKISH} | {p: "dovish" for p in DOVISH}
_RX = re.compile(r"(?<![a-z\-])(" + "|".join(re.escape(p) for p in sorted(_LEX, key=len, reverse=True)) + r")(?![a-z])")
_NEG = re.compile(r"\b(no|not|without|nor)\b(\s+\S+){0,2}\s*$")


def tone(text: str) -> Dict[str, Any]:
    """(hawkish − dovish) phrases per 1,000 words, with every counted and negated match."""
    t = re.sub(r"\s+", " ", (text or "").lower().replace("’", "'"))
    words = max(1, len(t.split()))
    hits: Dict[str, Dict[str, int]] = {"hawkish": {}, "dovish": {}}
    negated: Dict[str, int] = {}
    for m in _RX.finditer(t):
        p = m.group(1)
        if _NEG.search(re.split(r"[.;:!?,]", t[max(0, m.start() - 40):m.start()])[-1]):   # same clause only
            negated[p] = negated.get(p, 0) + 1
            continue
        side = hits[_LEX[p]]
        side[p] = side.get(p, 0) + 1
    hs, ds = sum(hits["hawkish"].values()), sum(hits["dovish"].values())
    return {"score": round((hs - ds) / words * 1000, 2), "hawkish": hits["hawkish"], "dovish": hits["dovish"],
            "negated": negated, "words": words,
            "label": "hawkish" if hs > ds * 1.25 else "dovish" if ds > hs * 1.25 else "balanced"}


def action(title: str, text: str = "") -> Optional[str]:
    """hike / hold / cut: from the decision sentence in the text ("decided to raise / lower / maintain …"), else from
    the title. Loose verb patterns are applied to titles only: a page body mentions raising and lowering rates in
    every context."""
    m = re.search(r"decided to (raise|increase|lower|reduce|cut|maintain|keep|leave)\b", text.lower())
    if m:
        return {"raise": "hike", "increase": "hike", "lower": "cut", "reduce": "cut", "cut": "cut"}.get(m.group(1), "hold")
    s = title.lower()
    if re.search(r"\b(increased|raises?|raised|hikes?|lift(s|ed)?)\b.{0,40}\b(rate|target range|rates)\b"
                 r"|\brates? (increased|raised|hiked)\b", s):
        return "hike"
    if re.search(r"\b(reduced|reduces|lowers?|lowered|cuts?)\b.{0,40}\b(rate|target range|rates)\b"
                 r"|\brates? (reduced|lowered|cut)\b", s):
        return "cut"
    if re.search(r"\b(maintain(s|ed)?|holds?|held|keeps?|kept|unchanged|leaves?)\b.{0,40}\b(rate|target range|rates)\b"
                 r"|\brates? (maintained|held|unchanged)\b", s):
        return "hold"
    return None


# ── feeds ────────────────────────────────────────────────────────────────────

def _get(url: str) -> bytes:
    import requests
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return r.content


def _date(s: str) -> Optional[str]:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def parse_feed(xml: str) -> List[Dict[str, Optional[str]]]:
    out = []
    for it in re.findall(r"<item[^>]*>(.*?)</item>", xml, re.S):
        def g(tag: str) -> str:
            m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S)
            return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))).strip() if m else ""
        link = re.sub(r"(?<!:)//+", "/", g("link"))
        out.append({"title": re.sub(r"\s+", " ", g("title")), "link": link,
                    "date": _date(g("pubDate")) or _date(g("dc:date")), "creator": g("dc:creator") or None})
    return out


def _sep_speaker(title: str, pat: str) -> Optional[str]:
    m = re.search(pat, title, re.I)
    return m.group(1).strip(" .") if m else None


# Per bank: feeds, and for each item its kind (speech / decision / minutes, or None to skip) and speaker.
def _fed_kind(it):
    t = it["title"]
    if "/speech/" in it["link"]:
        return "speech"
    if t == "Federal Reserve issues FOMC statement" or "FOMC statement" in t:
        return "decision"
    if t.startswith("Minutes of the Federal Open Market Committee"):
        return "minutes"
    return None


def _ecb_kind(it):
    t, link = it["title"], it["link"]
    if "/press/key/" in link:
        return "speech"
    if t.lower().startswith("monetary policy decisions") or "/press/press_conference/" in link:
        return "decision"
    if t.lower().startswith("account of the monetary policy meeting"):
        return "minutes"
    return None


def _boe_kind(it):
    t = it["title"]
    if "/speech/" in it["link"]:
        return "speech"
    if re.search(r"Monetary Policy Summary", t, re.I) and re.search(r"Bank Rate", t, re.I):
        return "decision"
    return None


def _boj_kind(it):
    t = it["title"]
    if re.match(r"(Speech|Remarks)\b", t):
        return "speech"
    if t.startswith("Statement on Monetary Policy"):
        return "decision"
    if t.startswith(("Summary of Opinions at the Monetary Policy Meeting", "Minutes of the Monetary Policy Meeting")):
        return "minutes"
    return None


def _boc_kind(it):
    t, link = it["title"], it["link"]
    if "/multimedia/" in link or t.startswith("Media Availability"):
        return None                                       # video pages and media notices carry no text to score
    if it.get("feed") == 1:                               # press releases: policy-rate decisions only
        return "decision" if re.search(r"policy rate", t, re.I) and not re.search(r"schedule", t, re.I) else None
    return "speech"


def _rba_kind(it):
    t = it["title"]
    if "/speeches/" in it["link"]:
        return "speech"
    if re.search(r"Monetary Policy Decision|Statement by the Reserve Bank Board", t, re.I):
        return "decision"
    return None


BANKS: List[Dict[str, Any]] = [
    {"id": "fed", "name": "Federal Reserve", "currency": "USD",
     "feeds": ["https://www.federalreserve.gov/feeds/speeches.xml", "https://www.federalreserve.gov/feeds/press_monetary.xml"],
     "kind": _fed_kind, "speaker": lambda it: it["title"].split(",")[0].strip() if "/speech/" in it["link"] else None},
    {"id": "ecb", "name": "European Central Bank", "currency": "EUR",
     "feeds": ["https://www.ecb.europa.eu/rss/press.html"],
     "kind": _ecb_kind, "speaker": lambda it: it["title"].split(":")[0].strip() if "/press/key/" in it["link"] and ":" in it["title"] else None},
    {"id": "boe", "name": "Bank of England", "currency": "GBP",
     "feeds": ["https://www.bankofengland.co.uk/rss/speeches", "https://www.bankofengland.co.uk/rss/news"],
     "kind": _boe_kind, "speaker": lambda it: _sep_speaker(it["title"], r"[-–−]\s*(?:speech|remarks|panel|article|lecture)\s+by\s+(.+)$")},
    {"id": "boj", "name": "Bank of Japan", "currency": "JPY",
     "feeds": ["https://www.boj.or.jp/en/rss/whatsnew.xml"],
     "kind": _boj_kind, "speaker": lambda it: _sep_speaker(it["title"], r"(?:Speech|Remarks) by (?:Governor|Deputy Governor|Board Member)\s+([A-Z][A-Za-z\-]+)")},
    {"id": "boc", "name": "Bank of Canada", "currency": "CAD",
     "feeds": ["https://www.bankofcanada.ca/content_type/speeches/feed/", "https://www.bankofcanada.ca/content_type/press-releases/feed/"],
     "kind": _boc_kind, "speaker": lambda it: it.get("creator")},
    {"id": "rba", "name": "Reserve Bank of Australia", "currency": "AUD",
     "feeds": ["https://www.rba.gov.au/rss/rss-cb-speeches.xml", "https://www.rba.gov.au/rss/rss-cb-media-releases.xml"],
     "kind": _rba_kind, "speaker": lambda it: it.get("creator")},
]


# ── document text ────────────────────────────────────────────────────────────

def _html_text(page: str) -> str:
    page = re.sub(r"<(script|style|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    paras = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p))).strip()
             for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S | re.I)]
    # body paragraphs only: menus, captions and cookie banners are short or say so
    return "\n\n".join(p for p in paras if len(p) >= 60 and "cookie" not in p.lower())


def _pdf_text(raw: bytes, max_pages: int = 40) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        return "\n\n".join((pg.extract_text() or "") for pg in pdf.pages[:max_pages])


def doc_text(url: str, fetch: Callable[[str], bytes] = None) -> str:
    """Body text of a speech or release, cached on disk (published texts do not change)."""
    fetch = fetch or _get
    STORE.mkdir(parents=True, exist_ok=True)
    path = STORE / ("doc_" + hashlib.sha1(url.encode()).hexdigest()[:20] + ".txt")
    if path.exists():
        return path.read_text()
    raw = fetch(url)
    if url.lower().endswith(".pdf") or raw[:5] == b"%PDF-":
        text = _pdf_text(raw)
    elif "federalreserve.gov" in url:
        from api.marketdata import fedwatch                 # the article body only, not the site's .gov banner
        text = fedwatch._page_text(url)
        mins = re.search(r'href="(/monetarypolicy/fomcminutes\d+\.htm)"', raw.decode("utf-8", errors="replace"))
        if "released the minutes" in text and mins:        # the release only announces them: read the minutes
            text = fedwatch._page_text("https://www.federalreserve.gov" + mins.group(1))
        elif "/pressreleases/monetary" in url and "FOMC" in text[:2000]:
            text = fedwatch._statement_core(text) or text
    else:
        page = raw.decode("utf-8", errors="replace")
        text = _html_text(page)
        pdf = re.search(r'href="([^"]+\.pdf)"', page)
        if len(text.split()) < 300 and pdf:                 # a cover page for the speech PDF (BoJ, some BoE)
            from urllib.parse import urljoin
            try:
                text = _pdf_text(fetch(urljoin(url, pdf.group(1))))
            except Exception as e:                              # noqa: BLE001 — keep the page text
                logger.info("[cbwatch] pdf behind %s: %s", url, e)
    if len(text.split()) >= 80:                             # don't pin an error page or an empty shell
        path.write_text(text)
    return text


# ── history and summary ──────────────────────────────────────────────────────

def _load_history() -> Dict[str, Dict[str, Any]]:
    try:
        return json.loads((STORE / "history.json").read_text())
    except Exception:
        return {}


def _save_history(h: Dict[str, Dict[str, Any]]) -> None:
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = STORE / "history.tmp"
    tmp.write_text(json.dumps(h))
    tmp.replace(STORE / "history.json")


def summarise(rows: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Mean tone over the last 30 days vs days 31–90, equal weight per scored speech, decision or minutes."""
    def mean(lo: int, hi: int):
        xs = [r["score"] for r in rows if r.get("score") is not None and r.get("date")
              and lo <= (today - date.fromisoformat(r["date"])).days <= hi]
        return (round(sum(xs) / len(xs), 2), len(xs)) if xs else (None, 0)
    now, n_now = mean(0, 30)
    before, n_before = mean(31, 90)
    lab = None if now is None else "hawkish" if now > 0.5 else "dovish" if now < -0.5 else "balanced"
    return {"mean_30d": now, "n_30d": n_now, "mean_prior_60d": before, "n_prior_60d": n_before,
            "change": round(now - before, 2) if now is not None and before is not None else None, "label": lab}


# ── build ────────────────────────────────────────────────────────────────────

def _bank(b: Dict[str, Any], fetch: Callable[[str], bytes], pool: ThreadPoolExecutor) -> Dict[str, Any]:
    items, feed_errors = [], []
    for fi, f in enumerate(b["feeds"]):
        try:
            items += [dict(it, feed=fi) for it in parse_feed(fetch(f).decode("utf-8", errors="replace"))]
        except Exception as e:                                           # noqa: BLE001 — reported per feed
            feed_errors.append(f"{f.split('/')[2]}: {e}")
    seen, rows = set(), []
    for it in sorted(items, key=lambda x: x["date"] or "", reverse=True):
        kind = b["kind"](it)
        if not kind or it["link"] in seen:
            continue
        seen.add(it["link"])
        rows.append({"date": it["date"], "kind": kind, "speaker": b["speaker"](it), "title": it["title"], "link": it["link"]})
        if len(rows) >= PER_BANK:
            break

    def score(r):
        try:
            text = doc_text(r["link"], fetch)
            if len(text.split()) < 80:
                return {**r, "score": None, "error": "no readable text at the link"}
            t = tone(text)
            out = {**r, "score": t["score"], "label": t["label"], "words": t["words"], "hawkish": t["hawkish"],
                   "dovish": t["dovish"], "negated": t["negated"]}
            if r["kind"] == "decision":
                out["action"] = action(r["title"], text)
            return out
        except Exception as e:                                           # noqa: BLE001 — listed without a score
            return {**r, "score": None, "error": str(e)[:160]}
    rows = list(pool.map(score, rows))
    status = "unavailable" if not items else "degraded" if feed_errors else "ok"
    return {"id": b["id"], "name": b["name"], "currency": b["currency"], "status": status,
            "reasons": feed_errors, "items": rows}


def build(fetch: Callable[[str], bytes] = None, today: Optional[date] = None) -> Dict[str, Any]:
    fetch = fetch or _get
    today = today or date.today()
    with ThreadPoolExecutor(max_workers=6) as pool:
        banks = [_bank(b, fetch, pool) for b in BANKS]
    if all(b["status"] == "unavailable" for b in banks):
        raise Upstream("No central-bank feed answered: " + "; ".join(r for b in banks for r in b["reasons"])[:400])
    with _hist_lock:
        hist = _load_history()
        for b in banks:
            for r in b["items"]:
                if r.get("score") is not None:
                    hist[r["link"]] = {"bank": b["id"], **{k: r.get(k) for k in ("date", "kind", "speaker", "title", "score", "label", "action")}}
        cutoff = (today - timedelta(days=730)).isoformat()
        hist = {k: v for k, v in hist.items() if (v.get("date") or "") >= cutoff}
        _save_history(hist)
    for b in banks:
        mine = [dict(v, link=k) for k, v in hist.items() if v["bank"] == b["id"]]
        b["summary"] = summarise(mine, today)
        b["history_items"] = len(mine)
        dec = sorted((r for r in mine if r.get("kind") == "decision"), key=lambda r: r.get("date") or "")
        b["latest_decision"] = ({k: dec[-1].get(k) for k in ("date", "title", "link", "action", "score", "label")}
                                if dec else None)
    return {"as_of": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "banks": banks,
            "method": "Tone = (hawkish − dovish policy phrases) per 1,000 words, one fixed phrase list for every bank, "
                      "longest phrase first, no overlaps; a phrase after \"no\", \"not\", \"without\" or \"nor\" "
                      "(within three words) is listed as negated, not counted. 30-day and prior-60-day means weight "
                      "each speech, decision and minutes equally. A reading aid: context, irony and forward guidance "
                      "nuance are not parsed, and speakers differ in style.",
            "source": "Each bank's public RSS feeds and pages: federalreserve.gov, ecb.europa.eu, bankofengland.co.uk, "
                      "boj.or.jp, bankofcanada.ca, rba.gov.au"}


def cbwatch() -> Dict[str, Any]:
    return _cached("cbwatch:v1", 3 * 3600, build)
