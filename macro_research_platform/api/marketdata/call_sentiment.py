"""
Earnings-call sentiment (CSNT): how management sounded on each call, and how that changed.

Source: the same open transcripts as TRAN (defeatbeta on Hugging Face, ODC-BY), as speaker turns.

Each call is split three ways:
  prepared   everything before the operator opens the Q&A ("our first question is from …")
  answers    management in the Q&A
  questions  analysts in the Q&A — identified by name from the operator's introductions ("… from Erik Woodring of
             Morgan Stanley"); a Q&A speaker who also spoke in the prepared remarks is management
and scored with a word list built for company language (below), not a general-purpose sentiment model:

  tone         (positive − negative) / (positive + negative), −1…+1
  per 1,000    positive, negative and uncertainty words per 1,000 words
  negation     a positive word with "not / no / never / without …" up to three words before it counts as negative
               (the Loughran–McDonald convention; negative words are not flipped — "not bad" is rare in calls)

The level of a company's tone says little on its own (some managements are always upbeat); what moves is the change, so
every call is also shown against the company's own previous calls (z-score of tone over the earlier calls in the window).

Also: guidance language (raise / lower / reaffirm / withdraw), the sentences that drive the latest call's score, the
words whose use rose most against the previous four calls, and the share price's move after each call against SPY.

The word list is this platform's own (written for this screen, a few hundred common business words); it follows the
idea of finance-specific dictionaries — "liability", "tax", "cost" are not negative here, "growth" alone is not positive —
but it is not the Loughran–McDonald dictionary itself.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from api.marketdata.core import NotFound, _cached

# ── the word list ────────────────────────────────────────────────────────────
# Prefixes end with "*" (match any word starting so); others are whole words.
POSITIVE = """
strong* strength* record robust* excellent exceptional outstanding outperform* beat beats exceed* surpass* accelerat*
improv* momentum favorable favourabl* gain gains gained impressive* pleased delighted thrilled excited exciting
confident confidence optimis* encourag* healthy solid resilien* tailwind* upside benefit* success* successful*
achiev* milestone* breakthrough* innovat* leadership expand* expansion profitab* efficien* attractive* opportunit*
outpac* rebound* recover* boost* enhance* stronger strongest best better upgrad* win wins winning won raised raise
raising higher-than-expected ahead disciplined durable
""".split()
NEGATIVE = """
weak* weaker soft softer softness declin* decreas* deteriorat* headwind* challeng* difficult* disappoint* miss missed
misses shortfall* loss losses impair* writedown* write-down* downturn* slowdown* slow slower slowing pressure* pressured
adverse* unfavorable unfavourabl* concern* risk risks risky problem* issue issues delay* disrupt* shortage* constrain*
volatil* uncertain* turbulen* downgrad* layoff* restructur* litigation lawsuit* investigation* recall* fail* failure*
cut cuts cutting lower lowered lowering below-expectations behind worse worst negative* drag dragged erod* erosion
contraction contract* sluggish tough cautious caution unprofitab* dilut* inventory-correction destock*
""".split()
UNCERTAIN = """
uncertain* uncertainty may might could possibly possible perhaps approximately roughly depend* unclear unpredictab*
fluctuat* volatil* tentative* assum* anticipat* believe* estimate* risk risks variab* contingen* if
""".split()
NEGATORS = {"not", "no", "never", "without", "neither", "nor", "none", "nobody", "isn't", "wasn't", "aren't",
            "weren't", "don't", "doesn't", "didn't", "won't", "can't", "cannot", "couldn't", "shouldn't", "hardly"}
# common words that would be noise in "words used more": function words, numbers, call boilerplate
STOP = set("""
the a an and or of to in on for with at by from as is are was were be been being it its this that these those we our
us you your they their them he she his her i me my not no so but if then than there here which who whom what when
where why how all any each more most other some such only own same too very can will just also into over about up
down out off again further once both few nor do does did doing have has had having would should could may might must
shall quarter year years quarters question questions thank thanks think yeah okay operator call good morning afternoon
evening everyone really well know going see said say get got one two three first second last next like way lot just
percent million billion basis point points versus compared fiscal q1 q2 q3 q4 let make made new now time look
january february march april june july august september october november december entirely longer much many lots
expect expected things thing able continue continued kind sort maybe actually obviously certainly great
under within across around another every still even already yet
""".split())

_WORD = re.compile(r"[a-z][a-z'\-]*")


def _compile(words: List[str]) -> Tuple[set, Tuple[str, ...]]:
    exact = {w for w in words if not w.endswith("*")}
    pref = tuple(w[:-1] for w in words if w.endswith("*"))
    return exact, pref


_POS, _NEG, _UNC = _compile(POSITIVE), _compile(NEGATIVE), _compile(UNCERTAIN)


def _hit(w: str, lst: Tuple[set, Tuple[str, ...]]) -> bool:
    return w in lst[0] or (bool(lst[1]) and w.startswith(lst[1]))


_BOILER = re.compile(r"forward[- ]looking|safe harbor|differ materially|risk factors|form 10-[kq]|non-gaap|"
                     r"reconciliation of|this call is being recorded|replay of (?:this|today)", re.I)


def strip_boilerplate(text: str) -> str:
    """Drop the safe-harbour and housekeeping sentences: their "risks and uncertainties" are legal form, not tone."""
    return " ".join(s for s in re.split(r"(?<=[.!?])\s+", text or "") if not _BOILER.search(s))


def score_text(text: str) -> Dict[str, Any]:
    """Counts for one piece of text. A word can be both negative and uncertain ("volatile"), never both positive and
    negative (negative wins), and a negated positive counts as negative."""
    words = _WORD.findall((text or "").lower())
    pos = neg = unc = 0
    for i, w in enumerate(words):
        is_neg, is_pos = _hit(w, _NEG), _hit(w, _POS)
        if _hit(w, _UNC):
            unc += 1
        if is_neg:
            neg += 1
        elif is_pos:
            if any(x in NEGATORS for x in words[max(0, i - 3):i]):
                neg += 1
            else:
                pos += 1
    return {"words": len(words), "pos": pos, "neg": neg, "unc": unc}


def _summ(c: Dict[str, int]) -> Dict[str, Any]:
    n = c["words"]
    return {"words": n, "tone": (c["pos"] - c["neg"]) / (c["pos"] + c["neg"]) if c["pos"] + c["neg"] else None,
            "positive_per_1k": 1000 * c["pos"] / n if n else None, "negative_per_1k": 1000 * c["neg"] / n if n else None,
            "uncertainty_per_1k": 1000 * c["unc"] / n if n else None}


def _add(a: Dict[str, int], b: Dict[str, int]) -> Dict[str, int]:
    return {k: a.get(k, 0) + b[k] for k in b}


# ── splitting a call ─────────────────────────────────────────────────────────
_QA_START = re.compile(r"\b(first|next|following|our next)\s+question\b|\bquestion (?:comes|is|will come) from\b|"
                       r"\bfrom the line of\b|\bopen (?:the|up the) (?:line|call|floor) (?:for|to) questions\b", re.I)
_INTRO = re.compile(r"(?:question (?:comes |is |will come )?from|from the line of|line of|comes from|go to|is from)\s+"
                    r"([A-Z][\w'.\-]+(?:\s+[A-Z][\w'.\-]+){0,3})")


def _is_operator(sp: str) -> bool:
    return (sp or "").strip().lower() in ("operator", "moderator", "conference operator")


def split_call(paragraphs: List[Dict[str, str]]) -> Dict[str, Any]:
    """Prepared remarks, management answers and analyst questions, plus who the analysts were."""
    start = None
    for i, p in enumerate(paragraphs):
        if i > 0 and _is_operator(p["speaker"]) and _QA_START.search(p["text"]):
            start = i
            break
    prepared = paragraphs[:start] if start is not None else paragraphs
    qa = paragraphs[start:] if start is not None else []
    mgmt = {p["speaker"] for p in prepared if not _is_operator(p["speaker"])}
    introduced = set()
    for p in qa:
        if _is_operator(p["speaker"]):
            for m in _INTRO.finditer(p["text"]):
                introduced.add(m.group(1).split(" of ")[0].strip())
    analysts = set()
    for sp in {p["speaker"] for p in qa if not _is_operator(p["speaker"])}:
        if sp in mgmt:
            continue
        named = any(sp.split()[0] in n.split() and sp.split()[-1] in n.split() for n in introduced if sp.split())
        if named or not introduced:                      # no introductions to go by: anyone new is an analyst
            analysts.add(sp)
    out = {"prepared": [p for p in prepared if not _is_operator(p["speaker"])],
           "answers": [p for p in qa if not _is_operator(p["speaker"]) and p["speaker"] not in analysts],
           "questions": [p for p in qa if p["speaker"] in analysts]}
    return {**out, "has_qa": start is not None, "analysts": sorted(analysts), "management": sorted(mgmt)}


# ── guidance language ────────────────────────────────────────────────────────
_GUIDE = re.compile(r"\b(guidance|outlook|forecast|full[- ]year (?:view|expectations?))\b", re.I)
_GUIDE_DIR = [("raised", re.compile(r"\b(rais(?:e|ed|ing)|increas(?:e|ed|ing)|lift(?:ed|ing)?|boost(?:ed|ing)?|up)\b", re.I)),
              ("lowered", re.compile(r"\b(lower(?:ed|ing)?|reduc(?:e|ed|ing)|cut(?:ting)?|trim(?:med|ming)?|narrow(?:ed|ing)? (?:the )?(?:top|upper))\b", re.I)),
              ("withdrawn", re.compile(r"\b(withdr[ae]w(?:n|ing)?|suspend(?:ed|ing)?|pull(?:ed|ing)?)\b", re.I)),
              ("reaffirmed", re.compile(r"\b(reaffirm(?:ed|ing)?|reiterat(?:e|ed|ing)|maintain(?:ed|ing)?|confirm(?:ed|ing)?|unchanged)\b", re.I))]


def guidance(paragraphs: List[Dict[str, str]]) -> Dict[str, Any]:
    """Sentences by management that talk about guidance, with the direction they use (counts, not a verdict)."""
    counts: Counter = Counter()
    examples: List[Dict[str, str]] = []
    for p in paragraphs:
        for s in re.split(r"(?<=[.!?])\s+", strip_boilerplate(p["text"])):
            g = _GUIDE.search(s)
            if not g:
                continue
            best = None                                  # the direction word nearest the guidance word, within 6 words
            for name, rx in _GUIDE_DIR:
                for m in rx.finditer(s):
                    lo, hi = sorted((m.start(), g.start()))
                    gap = len(s[lo:hi].split()) - 1
                    if gap <= 6 and (best is None or gap < best[1]):
                        best = (name, gap)
            if best:
                counts[best[0]] += 1
                if len(examples) < 4:
                    examples.append({"speaker": p["speaker"], "direction": best[0], "text": s.strip()[:300]})
    return {"counts": dict(counts), "examples": examples}


# ── evidence: the sentences behind the score ────────────────────────────────
def drivers(paragraphs: List[Dict[str, str]], k: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    rows = []
    for p in paragraphs:
        for s in re.split(r"(?<=[.!?])\s+", strip_boilerplate(p["text"])):
            c = score_text(s)
            if c["words"] >= 8 and c["pos"] + c["neg"]:
                rows.append({"speaker": p["speaker"], "text": s.strip()[:320], "pos": c["pos"], "neg": c["neg"], "net": c["pos"] - c["neg"]})
    pos = sorted((r for r in rows if r["net"] > 0), key=lambda r: (-r["net"], -r["pos"]))[:k]
    neg = sorted((r for r in rows if r["net"] < 0), key=lambda r: (r["net"], -r["neg"]))[:k]
    return {"positive": pos, "negative": neg}


def _terms(paragraphs: List[Dict[str, str]], skip: frozenset = frozenset()) -> Counter:
    c: Counter = Counter()
    for p in paragraphs:
        ws = [w.strip("'-") for w in _WORD.findall(strip_boilerplate(p["text"]).lower())]
        ws = [w for w in ws if len(w) > 3 and w not in STOP and w not in skip]
        c.update(ws)
        c.update(f"{a} {b}" for a, b in zip(ws, ws[1:]))
    return c


def rising_terms(latest: List[Dict[str, str]], earlier: List[List[Dict[str, str]]], k: int = 12,
                 names: frozenset = frozenset()) -> List[Dict[str, Any]]:
    """Words and two-word phrases used much more on the latest call than on average on the earlier ones (per 10,000
    words, at least 4 mentions now). People's names (anyone who spoke or was introduced) are left out."""
    if not earlier:
        return []
    now = _terms(latest, names)
    n_now = max(1, sum(len(_WORD.findall(p["text"])) for p in latest))
    base: Counter = Counter()
    n_base = 0
    for e in earlier:
        base.update(_terms(e, names))
        n_base += sum(len(_WORD.findall(p["text"])) for p in e)
    n_base = max(1, n_base)
    out = []
    for t, c in now.items():
        if c < 4:
            continue
        r_now, r_before = 1e4 * c / n_now, 1e4 * base.get(t, 0) / n_base
        out.append({"term": t, "mentions": c, "per_10k": r_now, "per_10k_before": r_before, "lift": (r_now + 0.5) / (r_before + 0.5)})
    out.sort(key=lambda x: -x["lift"])
    picked: List[Dict[str, Any]] = []
    for x in out:                                        # skip a word already covered by a picked phrase, and v.v.
        if any(x["term"] in y["term"].split() or y["term"] in x["term"].split() for y in picked):
            continue
        picked.append(x)
        if len(picked) == k:
            break
    return picked


# ── the company view ─────────────────────────────────────────────────────────
def analyse_calls(calls: List[Dict[str, Any]], max_calls: int = 12) -> Dict[str, Any]:
    """Score up to `max_calls` calls (newest first, as bbgfree._calls returns them)."""
    calls = [c for c in calls if c.get("paragraphs")][:max_calls]
    if not calls:
        raise NotFound("No call text to score.")
    rows = []
    for c in calls:
        sp = split_call(c["paragraphs"])
        parts = {k: {"words": 0, "pos": 0, "neg": 0, "unc": 0} for k in ("prepared", "answers", "questions")}
        for k in parts:
            for p in sp[k]:
                parts[k] = _add(parts[k], score_text(strip_boilerplate(p["text"])))
        mgmt = _add(parts["prepared"], parts["answers"])
        rows.append({"id": c["id"], "date": c["date"], "fiscal_year": c.get("fiscal_year"), "fiscal_quarter": c.get("fiscal_quarter"),
                     "management": _summ(mgmt), "prepared": _summ(parts["prepared"]), "answers": _summ(parts["answers"]),
                     "questions": _summ(parts["questions"]), "has_qa": sp["has_qa"], "analysts": len(sp["analysts"]),
                     "guidance": guidance(sp["prepared"] + sp["answers"])["counts"], "_split": sp})
    # change against the company's own earlier calls (oldest → newest for the running statistics)
    chron = list(reversed(rows))
    for i, r in enumerate(chron):
        prev = [x["management"]["tone"] for x in chron[:i] if x["management"]["tone"] is not None]
        t = r["management"]["tone"]
        r["tone_change"] = t - prev[-1] if prev and t is not None else None
        if len(prev) >= 4 and t is not None:
            m = sum(prev) / len(prev)
            sd = math.sqrt(sum((x - m) ** 2 for x in prev) / (len(prev) - 1))
            r["tone_z"] = (t - m) / sd if sd > 0 else None
        else:
            r["tone_z"] = None
        qa_gap = (r["answers"]["tone"] - r["prepared"]["tone"]) if r["answers"]["tone"] is not None and r["prepared"]["tone"] is not None else None
        r["qa_minus_prepared"] = qa_gap
    latest = rows[0]
    sp = latest.pop("_split")
    for r in rows[1:]:
        r.pop("_split", None)
    earlier_mgmt = [split_call(c["paragraphs"]) for c in calls[1:5]]
    names = frozenset(w for c in calls[:5] for p in c["paragraphs"] for w in _WORD.findall(p["speaker"].lower()))
    names |= frozenset(w for c in calls[:5] for p in c["paragraphs"] if _is_operator(p["speaker"])
                       for m in _INTRO.finditer(p["text"]) for w in _WORD.findall(m.group(1).lower()))
    gaps = []
    for a, b in zip(rows, rows[1:]):                     # newest first: a is later than b
        try:
            from datetime import date as _d
            days = (_d.fromisoformat(str(a["date"])[:10]) - _d.fromisoformat(str(b["date"])[:10])).days
        except ValueError:
            continue
        if days > 130:
            gaps.append({"from": str(b["date"])[:10], "to": str(a["date"])[:10], "days": days})
    return {
        "calls": rows, "gaps": gaps,
        "latest": {**{k: latest[k] for k in latest}, "drivers": drivers(sp["prepared"] + sp["answers"]),
                   "analyst_drivers": drivers(sp["questions"], 3), "guidance_detail": guidance(sp["prepared"] + sp["answers"]),
                   "rising": rising_terms(sp["prepared"] + sp["answers"], [e["prepared"] + e["answers"] for e in earlier_mgmt], names=names),
                   "management_names": sp["management"], "analyst_names": sp["analysts"]},
    }


def _reactions(symbol: str, dates: List[str]) -> Dict[str, Dict[str, Optional[float]]]:
    """Share price move after each call against SPY: the next trading day and the next five, from the close on or
    before the call date (calls are usually after the close, so the next day carries the reaction)."""
    import pandas as pd
    from api.marketdata.basket_index import _closes
    try:
        px = _closes([symbol, "SPY"], "5y")
    except Exception:                                                          # noqa: BLE001
        return {}
    if symbol not in px.columns or "SPY" not in px.columns:
        return {}
    px = px[[symbol, "SPY"]].dropna()
    out = {}
    for d in dates:
        try:
            t = pd.Timestamp(str(d)[:10])
        except Exception:                                                      # noqa: BLE001
            continue
        before = px.index[px.index <= t]
        if not len(before):
            continue
        i = px.index.get_loc(before[-1])

        def rel(h: int) -> Optional[float]:
            if i + h >= len(px):
                return None
            a = px.iloc[i + h] / px.iloc[i] - 1
            return float(a[symbol] - a["SPY"])
        out[str(d)[:10]] = {"day1": rel(1), "day5": rel(5)}
    return out


def company(symbol: str, max_calls: int = 12) -> Dict[str, Any]:
    from api.marketdata import bbgfree
    sym = symbol.strip().upper()

    def build():
        res = analyse_calls(bbgfree._calls(sym), max_calls)
        rx = _reactions(sym, [c["date"] for c in res["calls"]])
        for c in res["calls"]:
            c["reaction"] = rx.get(str(c["date"])[:10])
        res["latest"]["reaction"] = res["calls"][0].get("reaction")
        pairs = [(c["tone_change"], c["reaction"]["day1"]) for c in res["calls"]
                 if c.get("tone_change") is not None and c.get("reaction") and c["reaction"].get("day1") is not None]
        corr = None
        if len(pairs) >= 6:
            xs, ys = zip(*pairs)
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
            sy = math.sqrt(sum((y - my) ** 2 for y in ys))
            corr = sum((x - mx) * (y - my) for x, y in pairs) / (sx * sy) if sx > 0 and sy > 0 else None
        res["tone_vs_reaction"] = {"n": len(pairs), "correlation": corr,
                                   "note": "Correlation of the change in management tone with the next day's move against SPY, over "
                                           f"{len(pairs)} calls — too few to rely on; shown for context, not as a signal."}
        res["symbol"] = sym
        res["method"] = ("Tone = (positive − negative) / (positive + negative) words, from this platform's own business word list "
                         "with negation; z-score against the company's earlier calls in the window. Management = prepared remarks "
                         "and answers; analysts are the people the operator introduces.")
        res["source"] = "Transcripts: defeatbeta/yahoo-finance-data on Hugging Face (ODC-BY). Prices: Yahoo Finance."
        return res
    return _cached(f"csnt:v2:{sym}:{max_calls}", 12 * 3600, build)


def peers(symbols: List[str]) -> Dict[str, Any]:
    """The latest call's management tone and its change for several companies, for a side-by-side."""
    from concurrent.futures import ThreadPoolExecutor
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))[:12]
    if not syms:
        raise NotFound("Give some symbols.")

    def one(s: str) -> Dict[str, Any]:
        try:
            r = company(s)
            c = r["calls"][0]
            return {"symbol": s, "date": c["date"], "quarter": f"FY{c['fiscal_year']} Q{c['fiscal_quarter']}" if c.get("fiscal_year") else None,
                    "tone": c["management"]["tone"], "tone_change": c["tone_change"], "tone_z": c["tone_z"],
                    "uncertainty_per_1k": c["management"]["uncertainty_per_1k"], "qa_minus_prepared": c["qa_minus_prepared"],
                    "analyst_tone": c["questions"]["tone"], "reaction_day1": (c.get("reaction") or {}).get("day1")}
        except Exception as e:                                                 # noqa: BLE001
            return {"symbol": s, "error": str(e)[:160]}
    with ThreadPoolExecutor(max_workers=3) as ex:
        rows = list(ex.map(one, syms))
    return {"rows": rows, "source": "Transcripts: defeatbeta/yahoo-finance-data on Hugging Face (ODC-BY). Prices: Yahoo Finance."}
