"""
Post-mortems: when a pitch closes, the analyst writes down what happened against the thesis, and someone else signs it
off. Kept in the fund's own database (funds.db_path()), one per closed pitch.

  the facts        frozen when the post-mortem is written, from the scorecard's measure of the pitch
                   (pitch_scorecard.score_one): direction, return and the benchmark's from the decision to the close,
                   signed excess (positive = the call worked), days held, the first day the base / best case was
                   reached or the worst case broken, the scenario the closing price is nearest to, and the Brier score of
                   the scenario probabilities. The fund's earnings calls on the name while the pitch was open are listed
  the review       a verdict on two questions — was the call right (the signed excess), and did it work for the reasons
                   given (the thesis)? So: right for the right reasons, right for the wrong reasons (luck), wrong for
                   the right reasons (sound process, bad outcome), or wrong. The verdict must agree with the measured
                   result where there is one. Then: each catalyst in the pitch (happened / late / didn't / still
                   pending), each kill criterion (did it trigger, did we act), the kinds of error, what went right and
                   wrong, and the lessons
  workflow         draft → submitted → signed off. The author (the pitch's analyst, or a PM / admin) writes and submits;
                   a PM or admin who is not the author signs it off (four-eyes) or sends it back with a note. Signed-off
                   post-mortems are locked and their lessons go to the fund's lessons library
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

VERDICTS = {"right_right": "Right, for the right reasons", "right_wrong": "Right, for the wrong reasons (luck)",
            "wrong_right": "Wrong, for the right reasons (sound process, bad outcome)", "wrong_wrong": "Wrong (the thesis failed)"}
THESIS = ("held", "partly", "failed")
CATALYST = ("happened", "late", "did_not", "pending")
ERRORS = ("thesis", "valuation", "timing", "catalyst", "sizing", "risk_control", "process", "external_shock", "none")
STATES = ("draft", "submitted", "signed_off")
OVERDUE_DAYS = 30            # a post-mortem not signed off this long after the close is overdue
MAX_TEXT = 4000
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
            CREATE TABLE IF NOT EXISTS post_mortem_reminders (
                pitch_id INTEGER NOT NULL, kind TEXT NOT NULL, sent_at TEXT NOT NULL, PRIMARY KEY (pitch_id, kind));
            CREATE TABLE IF NOT EXISTS post_mortems (
                id INTEGER PRIMARY KEY AUTOINCREMENT, pitch_id INTEGER NOT NULL UNIQUE, symbol TEXT NOT NULL,
                author TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, status TEXT NOT NULL,
                verdict TEXT NOT NULL, thesis TEXT NOT NULL, catalysts TEXT NOT NULL, kills TEXT NOT NULL,
                errors TEXT NOT NULL, went_right TEXT NOT NULL, went_wrong TEXT NOT NULL, lessons TEXT NOT NULL,
                facts TEXT NOT NULL, submitted_at TEXT, reviewer TEXT, reviewed_at TEXT, review_note TEXT);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _clean(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    for k in ("catalysts", "kills", "errors", "lessons", "facts"):
        d[k] = json.loads(d[k] or "null")
    d["verdict_label"] = VERDICTS.get(d["verdict"], d["verdict"])
    return d


# ── facts (pure) ──────────────────────────────────────────────────────────
FACT_KEYS = ("direction", "price_then", "expected_value", "return", "benchmark_return", "excess", "signed_excess", "hit",
             "days", "reached_base", "reached_best", "broke_worst", "outcome", "brier", "probabilities", "decided_at", "end",
             "fund_benchmark", "base_currency", "measurable", "reason")


def facts_from(score: Dict[str, Any], pitch: Dict[str, Any], calls: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The measured record frozen into a post-mortem: the scorecard row, the pitch's close, and the fund's earnings calls
    on the name between the decision and the close."""
    f = {k: score.get(k) for k in FACT_KEYS if k in score}
    f["closed_at"] = pitch.get("closed_at")
    f["closed_price"] = pitch.get("closed_price")
    f["closed_by"] = pitch.get("closed_by")
    start, end = str(pitch.get("decided_at") or "")[:10], str(pitch.get("closed_at") or "9999")[:10]
    f["earnings_calls"] = [{k: c.get(k) for k in ("report_date", "view", "outcome", "call_right", "surprise_pct", "reaction", "author")}
                           for c in calls or [] if start <= c["report_date"] <= end]
    f["frozen_at"] = _now()
    return f


def template(pitch: Dict[str, Any]) -> Dict[str, Any]:
    """The rows to fill in, from the pitch's final version: each catalyst and each kill criterion."""
    cur = pitch.get("current") or {}
    return {"catalysts": [{"event": c.get("event") or "", "expected_date": c.get("expected_date"), "status": "pending", "note": ""}
                          for c in cur.get("catalysts") or [] if c.get("event")],
            "kills": [{"description": k.get("description") or k.get("type"), "type": k.get("type"), "triggered": False, "acted": False,
                       "note": ""} for k in cur.get("kill_criteria") or []],
            "thesis_text": (cur.get("thesis") or "")[:1500]}


def check_verdict(verdict: str, facts: Dict[str, Any]) -> None:
    """The first half of the verdict (right / wrong) must agree with the measured result where there is one."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
    hit = facts.get("hit")
    if hit is None:
        return
    if hit and verdict.startswith("wrong"):
        raise ValueError(f"the call worked (signed excess {facts['signed_excess'] * 100:+.1f}% against the benchmark): "
                         "the verdict can't be 'wrong'")
    if not hit and verdict.startswith("right"):
        raise ValueError(f"the call lost against the benchmark (signed excess {facts['signed_excess'] * 100:+.1f}%): "
                         "the verdict can't be 'right'")


def _rows(items: List[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
    out = []
    for x in (items or [])[:20]:
        if kind == "catalysts":
            st = x.get("status") or "pending"
            if st not in CATALYST:
                raise ValueError(f"catalysts: status must be one of {', '.join(CATALYST)}")
            out.append({"event": str(x.get("event") or "")[:300], "expected_date": x.get("expected_date"), "status": st,
                        "note": str(x.get("note") or "")[:500]})
        else:
            out.append({"description": str(x.get("description") or "")[:500], "type": x.get("type"), "triggered": bool(x.get("triggered")),
                        "acted": bool(x.get("acted")), "note": str(x.get("note") or "")[:500]})
    return out


# ── workflow ─────────────────────────────────────────────────────────────
def get(mid: int) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM post_mortems WHERE id = ?", (mid,)).fetchone()
    if not r:
        raise LookupError("post-mortem not found")
    return _clean(r)


def for_pitch(pitch_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM post_mortems WHERE pitch_id = ?", (pitch_id,)).fetchone()
    return _clean(r) if r else None


def listing(status: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM post_mortems", ()
    if status:
        q, a = q + " WHERE status = ?", (status,)
    with _conn() as c:
        return [_clean(r) for r in c.execute(q + " ORDER BY updated_at DESC", a)]


def save(pitch: Dict[str, Any], user: str, role: str, body: Dict[str, Any], facts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Write or revise the post-mortem of a closed pitch (while it is a draft). `facts` are frozen on the first save."""
    if pitch["status"] != "closed":
        raise ValueError("a post-mortem is written once the pitch is closed")
    if user != pitch["analyst"] and role not in ("pm", "admin"):
        raise PermissionError("the pitch's analyst, a PM or an administrator writes the post-mortem")
    old = for_pitch(pitch["id"])
    if old and old["status"] != "draft":
        raise PermissionError(f"the post-mortem is {old['status'].replace('_', ' ')}: it can't be changed")
    f = old["facts"] if old else facts
    if f is None:
        raise ValueError("no facts to freeze")
    verdict = body.get("verdict") or ""
    check_verdict(verdict, f)
    thesis = body.get("thesis") or ""
    if thesis not in THESIS:
        raise ValueError(f"thesis must be one of {', '.join(THESIS)}")
    errors = [e for e in body.get("errors") or [] if e]
    if any(e not in ERRORS for e in errors):
        raise ValueError(f"errors are from: {', '.join(ERRORS)}")
    if verdict != "right_right" and not [e for e in errors if e != "none"]:
        raise ValueError("name at least one kind of error (or 'external_shock') unless the call was right for the right reasons")
    lessons = [str(x).strip()[:500] for x in body.get("lessons") or [] if str(x).strip()][:10]
    if not lessons:
        raise ValueError("write at least one lesson")
    vals = (verdict, thesis, json.dumps(_rows(body.get("catalysts"), "catalysts")), json.dumps(_rows(body.get("kills"), "kills")),
            json.dumps(sorted(set(errors))), str(body.get("went_right") or "").strip()[:MAX_TEXT],
            str(body.get("went_wrong") or "").strip()[:MAX_TEXT], json.dumps(lessons))
    now = _now()
    with _conn() as c:
        if old:
            c.execute("""UPDATE post_mortems SET verdict = ?, thesis = ?, catalysts = ?, kills = ?, errors = ?, went_right = ?,
                         went_wrong = ?, lessons = ?, updated_at = ? WHERE id = ?""", vals + (now, old["id"]))
            mid = old["id"]
        else:
            mid = c.execute("""INSERT INTO post_mortems (pitch_id, symbol, author, created_at, updated_at, status, verdict, thesis,
                               catalysts, kills, errors, went_right, went_wrong, lessons, facts)
                               VALUES (?,?,?,?,?, 'draft', ?,?,?,?,?,?,?,?,?)""",
                            (pitch["id"], pitch["symbol"], user, now, now) + vals + (json.dumps(f),)).lastrowid
    return get(mid)


def submit(mid: int, user: str, role: str) -> Dict[str, Any]:
    m = get(mid)
    if m["status"] != "draft":
        raise ValueError(f"a {m['status'].replace('_', ' ')} post-mortem can't be submitted")
    if user != m["author"] and role not in ("pm", "admin"):
        raise PermissionError("the author submits the post-mortem")
    with _conn() as c:
        c.execute("UPDATE post_mortems SET status = 'submitted', submitted_at = ?, updated_at = ?, review_note = NULL WHERE id = ?",
                  (_now(), _now(), mid))
    return get(mid)


def review(mid: int, user: str, approve: bool, note: str = "") -> Dict[str, Any]:
    """Sign off (four-eyes: never the author) or send back to draft with a note."""
    m = get(mid)
    if m["status"] != "submitted":
        raise ValueError("only a submitted post-mortem can be reviewed")
    if user == m["author"]:
        raise PermissionError("four-eyes: the author can't sign off their own post-mortem")
    note = (note or "").strip()[:MAX_TEXT]
    if not approve and not note:
        raise ValueError("say what to change when sending it back")
    with _conn() as c:
        c.execute("UPDATE post_mortems SET status = ?, reviewer = ?, reviewed_at = ?, review_note = ?, updated_at = ? WHERE id = ?",
                  ("signed_off" if approve else "draft", user, _now(), note, _now(), mid))
    return get(mid)


def due(closed: List[Dict[str, Any]], today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Closed pitches whose post-mortem isn't signed off, with the days since the close."""
    today = today or date.today()
    have = {m["pitch_id"]: m for m in listing()}
    out = []
    for p in closed:
        m = have.get(p["id"])
        if m and m["status"] == "signed_off":
            continue
        ca = str(p.get("closed_at") or "")[:10]
        days = (today - date.fromisoformat(ca)).days if ca else None
        out.append({"pitch_id": p["id"], "symbol": p["symbol"], "title": p.get("title"), "analyst": p["analyst"], "closed_at": ca or None,
                    "days_since_close": days, "overdue": days is not None and days > OVERDUE_DAYS,
                    "post_mortem": {"id": m["id"], "status": m["status"]} if m else None})
    return sorted(out, key=lambda r: r["closed_at"] or "")


def library(rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Signed-off post-mortems: every lesson with its context, and counts by verdict and kind of error."""
    rows = [r for r in (rows if rows is not None else listing("signed_off")) if r["status"] == "signed_off"]
    verdicts = {k: 0 for k in VERDICTS}
    errors: Dict[str, int] = {}
    lessons = []
    for r in rows:
        verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
        for e in r["errors"]:
            errors[e] = errors.get(e, 0) + 1
        for text in r["lessons"]:
            lessons.append({"lesson": text, "symbol": r["symbol"], "pitch_id": r["pitch_id"], "verdict": r["verdict"],
                            "errors": r["errors"], "author": r["author"], "signed_off": (r["reviewed_at"] or "")[:10]})
    n = len(rows)
    luck = verdicts["right_wrong"]
    right = verdicts["right_right"] + luck
    return {"post_mortems": n, "verdicts": verdicts, "errors": dict(sorted(errors.items(), key=lambda kv: -kv[1])),
            "lessons": lessons,
            "luck_share": round(luck / right, 3) if right else None,
            "reading": "Luck share: of the calls that worked, the part that worked for reasons other than the thesis. A high "
                       "share means the record flatters the process."}


def _remind_once(pitch_id: int, kind: str) -> bool:
    """Record a reminder; False when it was already sent (one of each kind per pitch)."""
    with _conn() as c:
        try:
            c.execute("INSERT INTO post_mortem_reminders (pitch_id, kind, sent_at) VALUES (?,?,?)", (pitch_id, kind, _now()))
            return True
        except sqlite3.IntegrityError:
            return False


def notify_closed(pitch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Tell the pitch's analyst their post-mortem is now due (once)."""
    from api import team
    if not _remind_once(pitch["id"], "closed"):
        return None
    return team.notice(pitch["analyst"], f"pitch:{pitch['id']}",
                       f"Pitch #{pitch['id']} ({pitch['symbol']}) is closed. Its post-mortem is due within {OVERDUE_DAYS} days "
                       "(Trading → Decide → Post-Mortems).")


def remind_overdue(closed: List[Dict[str, Any]], today: Optional[date] = None) -> List[Dict[str, Any]]:
    """For each closed pitch whose post-mortem is overdue, remind its analyst once (a draft still owed counts)."""
    from api import team
    sent = []
    for d in due(closed, today):
        if d["overdue"] and _remind_once(d["pitch_id"], "overdue"):
            state = d["post_mortem"]["status"].replace("_", " ") if d["post_mortem"] else "not started"
            sent.append(team.notice(d["analyst"], f"pitch:{d['pitch_id']}",
                                    f"The post-mortem of pitch #{d['pitch_id']} ({d['symbol']}) is overdue: closed "
                                    f"{d['days_since_close']} days ago, {state}."))
    return sent


def lessons_for(symbol: str) -> Dict[str, Any]:
    """Signed-off lessons on the same issuer (its other share classes and listings count), newest first, with each
    post-mortem's verdict — shown to an analyst pitching the name again."""
    from api import restricted_list as rl
    want = rl.keys(symbol)
    rows = [r for r in listing("signed_off") if rl.keys(r["symbol"]) & want]
    rows.sort(key=lambda r: r.get("reviewed_at") or "", reverse=True)
    return {"symbol": symbol.strip().upper(), "post_mortems": [
        {"pitch_id": r["pitch_id"], "symbol": r["symbol"], "verdict": r["verdict"], "verdict_label": r["verdict_label"],
         "errors": r["errors"], "lessons": r["lessons"], "author": r["author"], "signed_off": (r["reviewed_at"] or "")[:10],
         "signed_excess": (r["facts"] or {}).get("signed_excess")} for r in rows]}
