"""
Checks an assistant answer against the tool results it cites — deterministic, no second model call.

For every sentence (or bullet) that carries a figure and a citation [n]:
  * the citation must point at a tool call that ran and succeeded;
  * each figure in the sentence must appear in one of the cited results, allowing for display rounding (12.3 matches
    12.34), percent form (12.3% matches 0.123) and scale words (4.2 billion matches 4,200,000,000 or 4200 million).

Figures with no citation at all are counted separately. Years (1900–2100 without a unit), ordinals and the citation
numbers themselves are not treated as figures. This catches invented or mis-copied numbers; it cannot judge whether a
correctly copied number supports the claim made with it.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Set

_CITE = re.compile(r"\[(\d{1,2})\]")
_ALT_CITE = re.compile(r"【(\d{1,2})(?:†[^】]*)?】")      # some models' own citation style, e.g. 【1†L1-L4】 or 【1】
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


def normalise(reply: str) -> str:
    """Rewrite other citation styles to [n] so they are checked and shown the same way."""
    return _ALT_CITE.sub(lambda m: f"[{m.group(1)}]", reply or "")
_NUM = re.compile(r"(?<![\w.])([-−+]?\$?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-−+]?\$?\d+(?:\.\d+)?)\s*(%|percent|pp|bp|bps|basis points|x|×)?\s*"
                  r"(trillion|billion|million|thousand|tn|bn|mn|m|k|b)?(?![\w])", re.I)
_SCALE = {"trillion": 1e12, "tn": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6,
          "thousand": 1e3, "k": 1e3}


def _source_numbers(text: str) -> Set[float]:
    """Every number in a tool result (JSON or text), as floats."""
    out: Set[float] = set()
    for m in re.finditer(r"-?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?", text):
        try:
            out.add(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def _figures(sentence: str) -> List[Dict[str, Any]]:
    """Figures stated in a sentence, with their unit and decimals (citation markers removed first)."""
    s = _CITE.sub(" ", sentence)
    figs = []
    for m in _NUM.finditer(s):
        raw, unit, scale = m.group(1), (m.group(2) or "").lower(), (m.group(3) or "").lower()
        num = raw.replace("$", "").replace(",", "").replace("−", "-").lstrip("+")
        try:
            v = float(num)
        except ValueError:
            continue
        if not unit and not scale and "$" not in raw:
            if v.is_integer() and 1900 <= v <= 2100:             # a year
                continue
            if v.is_integer() and abs(v) < 10:                    # "3 risks", "Q2" — counts, not data
                continue
            nxt = s[m.end():m.end() + 3].lower()
            if nxt.startswith(("st", "nd", "rd", "th")):
                continue
            if re.match(r"[-‑–]?(k|q|f)\b", s[m.end():m.end() + 2], re.I):      # 10-K, 10-Q, 20-F, 8-K
                continue
            before, after = s[max(0, m.start() - 10):m.start()].lower(), s[m.end():m.end() + 10].lower()
            if v.is_integer() and v <= 31 and (re.search(_MONTH + r"\s*$", before) or re.match(r"\s*" + _MONTH, after)):
                continue                                                  # a day of the month
        dec = len(num.split(".")[1]) if "." in num else 0
        figs.append({"text": m.group(0).strip(), "value": v, "unit": unit, "scale": scale, "decimals": dec})
    return figs


def _supported(fig: Dict[str, Any], nums: Set[float]) -> bool:
    v, d = fig["value"], fig["decimals"]
    cands = {v}
    if fig["unit"] in ("%", "percent", "pp"):
        cands |= {v / 100}
    if fig["unit"] in ("bp", "bps", "basis points"):
        cands |= {v / 100, v / 10000}
    if fig["scale"] in _SCALE:
        k = _SCALE[fig["scale"]]
        cands |= {v * k, v * k / 1e3, v * k / 1e6, v * k / 1e9}         # as stated, or in $000 / $m / $bn columns
    tol = 0.5 * 10 ** (-d)
    for c in cands:
        t = tol * (abs(c / v) if v else 1)
        for n in nums:
            if abs(n - c) <= t + 1e-9 or abs(abs(n) - abs(c)) <= t + 1e-9:
                return True
    return False


def _sentences(reply: str) -> List[str]:
    parts = []
    for line in reply.split("\n"):
        parts += re.split(r"(?<=[.!?])\s+(?=[A-Z*•\-(])", line.strip())
    return [p for p in parts if p.strip()]


def check(reply: str, outputs: Dict[int, str], ok: Dict[int, bool]) -> Dict[str, Any]:
    """Grounding report for one answer. `outputs` / `ok` are keyed by citation number."""
    reply = normalise(reply)
    nums = {n: _source_numbers(o) for n, o in outputs.items()}
    checked = supported = uncited = 0
    problems: List[Dict[str, Any]] = []
    bad_refs: Set[int] = set()
    for sent in _sentences(reply):
        refs = [int(x) for x in _CITE.findall(sent)]
        for r in refs:
            if r not in outputs or not ok.get(r, False):
                bad_refs.add(r)
        figs = _figures(sent)
        if not figs:
            continue
        good = [r for r in refs if r in outputs and ok.get(r, False)]
        if not refs:
            uncited += len(figs)
            continue
        pool: Set[float] = set().union(*(nums[r] for r in good)) if good else set()
        for f in figs:
            checked += 1
            if pool and _supported(f, pool):
                supported += 1
            else:
                problems.append({"figure": f["text"], "cited": refs, "sentence": re.sub(r"\s+", " ", sent)[:220]})
    return {"figures_checked": checked, "figures_supported": supported, "figures_uncited": uncited,
            "unsupported": problems[:12], "bad_citations": sorted(bad_refs),
            "method": "Each figure in a cited sentence is looked for in the cited tool results (allowing display "
                      "rounding, % and scale words). Says whether a number was copied correctly, not whether it "
                      "supports the claim."}


def links(result: Any, limit: int = 8) -> List[Dict[str, str]]:
    """Source documents named in a tool result (passages with a URL), for clickable citations."""
    try:
        obj = json.loads(result) if isinstance(result, str) else result
    except Exception:
        return []
    out: List[Dict[str, str]] = []
    seen: Set[str] = set()

    def walk(o: Any) -> None:
        if len(out) >= limit:
            return
        if isinstance(o, dict):
            u = o.get("url")
            if isinstance(u, str) and u.startswith("http") and u not in seen:
                seen.add(u)
                label = " · ".join(str(o[k]) for k in ("company", "bank", "filing", "speaker", "title", "date") if o.get(k))
                out.append({"url": u, "label": (label or u)[:140]})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return out

