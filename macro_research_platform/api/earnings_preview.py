"""
Earnings preview: what the market expects from a company's next report, and the fund's own call on it.

  the bar          consensus EPS and revenue for the quarter being reported (mean, range, number of analysts), the
                   year-on-year growth it implies, how the EPS consensus has moved over 7/30/90 days and how many
                   analysts revised up or down in the last 30 days. A high bar is a consensus that has been revised up
                   into the print and a long beat streak: the stock then needs more than a beat
  track record     the company's last reported quarters against their consensus: beat rate, average and median
                   surprise, and the share-price reaction to each report
  options          the move the options market prices for the report (the event's variance between the expiries
                   either side of it, holdings_calendar.earnings_move) against the stock's typical reaction to past
                   reports. Above 1× the options price a bigger move than usual
  the fund         the position (quantity, value, weight, the money at stake = value × implied move), the latest pitch
                   on the name (status, thesis, catalysts) and whether the name is on the restricted list

The fund's call — a preview — is kept in the fund's own database (funds.db_path()): the analyst's view against
consensus (above / in line / below), their own EPS and revenue numbers, what to watch, and the plan for the position.
Saving freezes the consensus as it stood, because the provider's consensus is a live snapshot, not a point-in-time
archive. A preview can be changed until the report date and is locked from then on, so a call can't be rewritten after
the fact. After the report it is scored: the reported EPS against the frozen consensus, whether the call was right, and
the share-price reaction over two days (the last close before the report date to the first close after it, which covers
a report before the open or after the close).

Reactions are measured on prices as traded. Sources: Yahoo Finance (consensus, reported EPS, prices, options).
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Callable, Dict, Iterator, List, Optional

VIEWS = ("above", "inline", "below")
PLANS = ("hold", "add", "trim", "exit", "hedge", "no_position")
INLINE_BAND = 2.0          # a surprise within ±2% of consensus counts as "in line"
MAX_TEXT = 2000
_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS earnings_previews (
                id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, report_date TEXT NOT NULL,
                author TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                view TEXT NOT NULL, our_eps REAL, our_revenue REAL, watch TEXT NOT NULL, plan TEXT NOT NULL,
                plan_note TEXT NOT NULL, consensus TEXT NOT NULL,
                reported_eps REAL, surprise_pct REAL, outcome TEXT, call_right INTEGER, reaction REAL,
                scored_at TEXT, outcome_note TEXT, UNIQUE(symbol, report_date));
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


# ── analysis (pure) ───────────────────────────────────────────────────────
def _num(x: Any) -> Optional[float]:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def _row(rows: List[Dict[str, Any]], period: str = "0q") -> Dict[str, Any]:
    return next((r for r in rows or [] if r.get("period") == period), {})


def consensus(estimates: Dict[str, Any]) -> Dict[str, Any]:
    """The bar for the quarter being reported, from the provider's estimate tables (period '0q')."""
    eps, rev = _row(estimates.get("eps")), _row(estimates.get("revenue"))
    trend, revs = _row(estimates.get("eps_trend")), _row(estimates.get("eps_revisions"))
    avg = _num(eps.get("avg"))
    lo, hi = _num(eps.get("low")), _num(eps.get("high"))
    cur = _num(trend.get("current")) or avg

    def drift(key):
        old = _num(trend.get(key))
        return round(cur / old - 1, 4) if cur is not None and old else None
    up, down = _num(revs.get("upLast30days")), _num(revs.get("downLast30days"))
    return {
        "eps": avg, "eps_low": lo, "eps_high": hi, "eps_analysts": _num(eps.get("numberOfAnalysts")),
        "eps_year_ago": _num(eps.get("yearAgoEps")), "eps_growth": _num(eps.get("growth")),
        "eps_dispersion": round((hi - lo) / abs(avg), 4) if avg and lo is not None and hi is not None else None,
        "revenue": _num(rev.get("avg")), "revenue_low": _num(rev.get("low")), "revenue_high": _num(rev.get("high")),
        "revenue_analysts": _num(rev.get("numberOfAnalysts")), "revenue_growth": _num(rev.get("growth")),
        "drift_7d": drift("7daysAgo"), "drift_30d": drift("30daysAgo"), "drift_90d": drift("90daysAgo"),
        "revisions_up_30d": up, "revisions_down_30d": down,
        "currency": eps.get("currency") or rev.get("currency"),
    }


def _closes(price_rows: List[Dict[str, Any]]) -> List[tuple]:
    return sorted((r["date"], float(r["close"])) for r in price_rows or [] if r.get("close"))


def reaction(closes: List[tuple], report_date: str) -> Optional[float]:
    """Share-price move from the last close before the report date to the first close after it."""
    before = [c for d, c in closes if d < report_date]
    after = [c for d, c in closes if d > report_date]
    if not before or not after:
        return None
    return round(after[0] / before[-1] - 1, 4)


def track_record(history: List[Dict[str, Any]], closes: List[tuple], n: int = 12) -> Dict[str, Any]:
    """Past quarters: surprise against consensus and the share-price reaction to each report (newest first)."""
    rows = []
    for h in sorted(history or [], key=lambda x: x["date"], reverse=True)[:n]:
        rows.append({**h, "reaction": reaction(closes, h["date"])})
    s = [r["surprise_pct"] for r in rows if r.get("surprise_pct") is not None]
    moves = [abs(r["reaction"]) for r in rows if r["reaction"] is not None]
    streak = 0
    for r in rows:
        if r.get("surprise_pct") is None or r["surprise_pct"] <= 0:
            break
        streak += 1
    # how the stock took a beat: reactions on the quarters it beat
    beat_moves = [r["reaction"] for r in rows if (r.get("surprise_pct") or 0) > 0 and r["reaction"] is not None]
    return {
        "quarters": rows, "sample": len(s),
        "beat_rate": round(sum(1 for x in s if x > 0) / len(s), 3) if s else None,
        "avg_surprise_pct": round(sum(s) / len(s), 2) if s else None,
        "median_surprise_pct": round(median(s), 2) if s else None,
        "beat_streak": streak,
        "avg_abs_reaction": round(sum(moves) / len(moves), 4) if moves else None,
        "reaction_sample": len(moves),
        "fell_on_beat": sum(1 for m in beat_moves if m < 0), "beats_with_reaction": len(beat_moves),
    }


def bar_level(c: Dict[str, Any], t: Dict[str, Any]) -> Dict[str, Any]:
    """How demanding the consensus is going into the print, with the facts that make it so."""
    score, why = 0, []
    d30 = c.get("drift_30d")
    if d30 is not None and d30 >= 0.01:
        score += 1
        why.append(f"EPS consensus raised {d30 * 100:.1f}% in 30 days")
    elif d30 is not None and d30 <= -0.01:
        score -= 1
        why.append(f"EPS consensus cut {abs(d30) * 100:.1f}% in 30 days")
    up, dn = c.get("revisions_up_30d"), c.get("revisions_down_30d")
    if up is not None and dn is not None and up + dn >= 3:
        if up >= 2 * max(dn, 1):
            score += 1
            why.append(f"{up:.0f} analysts revised up, {dn:.0f} down")
        elif dn >= 2 * max(up, 1):
            score -= 1
            why.append(f"{dn:.0f} analysts revised down, {up:.0f} up")
    if (t.get("beat_streak") or 0) >= 6:
        score += 1
        why.append(f"beat {t['beat_streak']} quarters in a row — a beat is expected")
    br = t.get("beat_rate")
    if br is not None and t.get("sample", 0) >= 4 and br <= 0.5:
        score -= 1
        why.append(f"beat only {br * 100:.0f}% of the time")
    if t.get("beats_with_reaction", 0) >= 4 and t["fell_on_beat"] / t["beats_with_reaction"] >= 0.5:
        why.append(f"the stock fell after {t['fell_on_beat']} of its last {t['beats_with_reaction']} beats")
    level = "high" if score >= 2 else "low" if score <= -1 else "normal"
    return {"level": level, "score": score, "why": why}


def options_vs_history(move: Dict[str, Any], t: Dict[str, Any]) -> Dict[str, Any]:
    implied, typical = move.get("move"), t.get("avg_abs_reaction")
    exps = move.get("expiries") or []
    gap = (date.fromisoformat(exps[1]) - date.fromisoformat(exps[0])).days if len(exps) == 2 else None
    rough = None
    if implied is not None and (gap is None or gap > 14):
        rough = ("only one expiry after the report: the move includes ordinary days" if gap is None else
                 f"the expiries either side are {gap} days apart, so the estimate mixes in the volatility curve; it "
                 "sharpens when weekly options list close to the report")
    return {"implied_move": round(implied, 4) if implied is not None else None, "basis": move.get("basis"),
            "expiries": exps, "expiry_gap_days": gap, "rough": rough, "typical_move": typical,
            "ratio": round(implied / typical, 2) if implied and typical else None}


def build(symbol: str, earn: Dict[str, Any], price_rows: List[Dict[str, Any]], move: Dict[str, Any],
          position: Optional[Dict[str, Any]] = None, pitch: Optional[Dict[str, Any]] = None,
          restricted: bool = False) -> Dict[str, Any]:
    """The preview for `symbol` from the provider's earnings data (security.earnings), daily prices, the options-implied
    move (holdings_calendar.earnings_move) and the fund's position and pitch."""
    up = (earn.get("upcoming") or [None])[0]
    c = consensus(earn.get("estimates") or {})
    if c["eps"] is None and up and up.get("eps_estimate") is not None:
        c["eps"] = up["eps_estimate"]
    closes = _closes(price_rows)
    t = track_record(earn.get("history") or [], closes)
    opt = options_vs_history(move or {}, t)
    pos = None
    if position and position.get("quantity"):
        mv = position.get("market_value")
        pos = {**position, "at_stake": abs(mv) * opt["implied_move"] if mv is not None and opt["implied_move"] else None}
    p = None
    if pitch:
        cur = pitch.get("current") or {}
        p = {"id": pitch["id"], "status": pitch["status"], "title": pitch.get("title"), "thesis": (cur.get("thesis") or "")[:600],
             "catalysts": [x for x in cur.get("catalysts") or [] if x.get("event")][:5]}
    return {"symbol": symbol, "report_date": up["date"] if up else None,
            "days_to_report": (date.fromisoformat(up["date"]) - date.today()).days if up else None,
            "consensus": c, "track_record": t, "bar": bar_level(c, t), "options": opt, "position": pos, "pitch": p,
            "restricted": restricted, "currency": earn.get("currency") or c.get("currency"),
            "last_close": closes[-1][1] if closes else None,
            "source": earn.get("source") or "Yahoo Finance", "retrieved_at": earn.get("retrieved_at"),
            "coverage_note": "Consensus is the provider's live snapshot; a saved preview freezes it as of the save."}


# ── the fund's call ───────────────────────────────────────────────────────
def _clean(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["watch"] = json.loads(d["watch"] or "[]")
    d["consensus"] = json.loads(d["consensus"] or "{}")
    d["call_right"] = None if d["call_right"] is None else bool(d["call_right"])
    d["locked"] = d["report_date"] <= date.today().isoformat()
    return d


def save(symbol: str, report_date: str, author: str, view: str, plan: str, consensus_now: Dict[str, Any],
         our_eps: Optional[float] = None, our_revenue: Optional[float] = None, watch: Optional[List[str]] = None,
         plan_note: str = "", today: Optional[date] = None) -> Dict[str, Any]:
    """Create or update the fund's preview for one report. Locked from the report date on."""
    from api import restricted_list as rl
    s = rl.clean_symbol(symbol)
    today = today or date.today()
    try:
        rd = date.fromisoformat(report_date)
    except (TypeError, ValueError):
        raise ValueError("report_date must be YYYY-MM-DD")
    if rd <= today:
        raise PermissionError("the report date has come: the preview is locked and can only be scored now")
    if view not in VIEWS:
        raise ValueError(f"view must be one of {', '.join(VIEWS)}")
    if plan not in PLANS:
        raise ValueError(f"plan must be one of {', '.join(PLANS)}")
    items = [str(w).strip()[:200] for w in watch or [] if str(w).strip()][:10]
    note = (plan_note or "").strip()[:MAX_TEXT]
    if view != "inline" and our_eps is None:
        raise ValueError("give your EPS number when you expect a beat or a miss")
    cons = json.dumps(consensus_now or {})
    with _conn() as c:
        old = c.execute("SELECT id FROM earnings_previews WHERE symbol = ? AND report_date = ?", (s, rd.isoformat())).fetchone()
        now = _now()
        if old:
            c.execute("""UPDATE earnings_previews SET author = ?, updated_at = ?, view = ?, our_eps = ?, our_revenue = ?,
                         watch = ?, plan = ?, plan_note = ?, consensus = ? WHERE id = ?""",
                      (author, now, view, our_eps, our_revenue, json.dumps(items), plan, note, cons, old["id"]))
            pid = old["id"]
        else:
            pid = c.execute("""INSERT INTO earnings_previews (symbol, report_date, author, created_at, updated_at, view,
                               our_eps, our_revenue, watch, plan, plan_note, consensus) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (s, rd.isoformat(), author, now, now, view, our_eps, our_revenue, json.dumps(items), plan, note,
                             cons)).lastrowid
        return _clean(c.execute("SELECT * FROM earnings_previews WHERE id = ?", (pid,)).fetchone())


def get(pid: int) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM earnings_previews WHERE id = ?", (pid,)).fetchone()
    if not r:
        raise LookupError("preview not found")
    return _clean(r)


def for_symbol(symbol: str) -> List[Dict[str, Any]]:
    with _conn() as c:
        return [_clean(r) for r in c.execute("SELECT * FROM earnings_previews WHERE symbol = ? ORDER BY report_date DESC",
                                             (symbol.strip().upper(),))]


def listing(due_only: bool = False, limit: int = 200) -> List[Dict[str, Any]]:
    q = "SELECT * FROM earnings_previews"
    if due_only:
        q += " WHERE scored_at IS NULL AND report_date < ?"
        args: tuple = (date.today().isoformat(),)
    else:
        args = ()
    with _conn() as c:
        return [_clean(r) for r in c.execute(q + " ORDER BY report_date DESC LIMIT ?", args + (limit,))]


def outcome_of(reported: Optional[float], frozen_eps: Optional[float]) -> Dict[str, Any]:
    if reported is None or not frozen_eps:
        return {"surprise_pct": None, "outcome": None}
    s = (reported / frozen_eps - 1) * 100 if frozen_eps > 0 else (reported - frozen_eps) / abs(frozen_eps) * 100
    return {"surprise_pct": round(s, 2), "outcome": "above" if s > INLINE_BAND else "below" if s < -INLINE_BAND else "inline"}


def score(pid: int, history: List[Dict[str, Any]], price_rows: List[Dict[str, Any]], note: str = "") -> Dict[str, Any]:
    """Score a preview once the company has reported: the reported EPS (the provider's quarter within 5 days of the
    preview's date) against the consensus frozen at the save, and the two-day share-price reaction."""
    p = get(pid)
    rd = date.fromisoformat(p["report_date"])
    match = None
    for h in history or []:
        if h.get("eps_reported") is None:
            continue
        if abs((date.fromisoformat(h["date"]) - rd).days) <= 5:
            match = h
            break
    if not match:
        raise LookupError(f"{p['symbol']} has no reported EPS near {p['report_date']} yet")
    frozen = (p["consensus"] or {}).get("eps")
    o = outcome_of(match["eps_reported"], frozen)
    if o["outcome"] is None:
        raise LookupError("no frozen consensus EPS to score against")
    move = reaction(_closes(price_rows), match["date"])
    with _conn() as c:
        c.execute("""UPDATE earnings_previews SET reported_eps = ?, surprise_pct = ?, outcome = ?, call_right = ?,
                     reaction = ?, scored_at = ?, outcome_note = ? WHERE id = ?""",
                  (match["eps_reported"], o["surprise_pct"], o["outcome"], int(o["outcome"] == p["view"]), move, _now(),
                   (note or "").strip()[:MAX_TEXT], pid))
    return get(pid)


def record(rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """How the fund's calls have done, overall and by author."""
    rows = [r for r in (rows if rows is not None else listing()) if r.get("scored_at")]
    by: Dict[str, Dict[str, int]] = {}
    for r in rows:
        b = by.setdefault(r["author"], {"calls": 0, "right": 0})
        b["calls"] += 1
        b["right"] += int(bool(r["call_right"]))
    tot = len(rows)
    right = sum(int(bool(r["call_right"])) for r in rows)
    return {"calls": tot, "right": right, "hit_rate": round(right / tot, 3) if tot else None,
            "by_author": [{"author": a, **v, "hit_rate": round(v["right"] / v["calls"], 3)} for a, v in sorted(by.items())]}


def upcoming_window(days: int, today: Optional[date] = None) -> tuple:
    t = today or date.today()
    return t.isoformat(), (t + timedelta(days=days)).isoformat()


def auto_score(earn_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
               prices_fn: Optional[Callable[[str], List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """Score every locked, unscored call whose company has reported (the daily job; the Score button does the same for
    one). A company that hasn't reported yet is left for the next run. Each scored call's author gets a notice."""
    from api import team
    if earn_fn is None or prices_fn is None:
        from api.marketdata import security

        def earn_fn(sym):                                                      # noqa: F811
            security._expire_soon(f"ern:{sym}")                                # the report may be newer than the cache
            return security.earnings(sym)

        def prices_fn(sym):                                                    # noqa: F811
            return (security.history(sym, "1y", "1d") or {}).get("rows") or []
    scored, waiting, failed = [], [], []
    for p in listing(due_only=True):
        try:
            earn = earn_fn(p["symbol"])
            row = score(p["id"], earn.get("history") or [], prices_fn(p["symbol"]), "scored automatically")
        except LookupError:
            waiting.append(p["symbol"])
            continue
        except Exception as e:                                                 # noqa: BLE001 — one name's gap only
            failed.append({"symbol": p["symbol"], "error": str(e)[:120]})
            continue
        scored.append(row)
        try:
            verdict = "right" if row["call_right"] else "wrong"
            team.notice(row["author"], row["symbol"],
                        f"Your earnings call on {row['symbol']} ({row['report_date']}) is scored: you said {row['view']}, it "
                        f"reported {row['outcome']} consensus ({row['surprise_pct']:+.1f}%) — {verdict}.")
        except Exception:                                                      # noqa: BLE001
            pass
    return {"scored": len(scored), "waiting": waiting, "failed": failed}
