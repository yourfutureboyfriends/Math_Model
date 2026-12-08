"""
Annual compliance report: the compliance officer's yearly account to the fund's governing body of how the compliance
arrangements worked — compiled from every register for one calendar year (SEC Rule 206(4)-7 annual review; FCA: the
compliance function's report to the governing body, SYSC 6.1.3 / the senior managers' regime).

  sections   breaches · trade errors · conflicts and gifts · personal trading · code-of-ethics reports · expert calls ·
             restricted list · best execution · liquidity stress tests · regulatory returns · pricing exceptions ·
             items open today (the compliance calendar). Each is read on its own; one that can't be read says so.
  workflow   compliance prepares the year (the figures and its conclusions; re-preparing refreshes a draft); the PM —
             not the preparer — acknowledges it on behalf of the governing body, which freezes it. A printable page.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import html
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional

_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _q(sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
    """Rows from the fund's database; a register never used yet (no table) has no rows."""
    from api import funds
    c = connect_db(funds.db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(sql, args)]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    finally:
        c.close()


def _count(rows: List[Dict[str, Any]], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        out[str(r.get(key))] = out.get(str(r.get(key)), 0) + 1
    return out


def _breaches(y: str) -> Dict[str, Any]:
    rows = _q("SELECT id, title, kind, severity, reportable, notified_on, status FROM breaches WHERE substr(occurred_on,1,4) = ?", (y,))
    return {"count": len(rows), "by_severity": _count(rows, "severity"), "reportable": sum(bool(r["reportable"]) for r in rows),
            "notified": sum(bool(r["notified_on"]) for r in rows), "open": sum(r["status"] != "closed" for r in rows),
            "items": [{k: r[k] for k in ("id", "title", "severity", "status")} | {"reportable": bool(r["reportable"])} for r in rows]}


def _complaints(y: str) -> Dict[str, Any]:
    rows = _q("SELECT category, outcome, redress, status, received_on, acknowledged_on, final_response_on FROM complaints "
              "WHERE substr(received_on,1,4) = ?", (y,))
    from api.complaints import FINAL_DAYS
    from datetime import timedelta
    late = sum(1 for r in rows if r["final_response_on"] and date.fromisoformat(r["final_response_on"]) > date.fromisoformat(r["received_on"]) + timedelta(days=FINAL_DAYS))
    return {"count": len(rows), "by_category": _count(rows, "category"), "by_outcome": _count([r for r in rows if r["outcome"]], "outcome"),
            "redress": round(sum(r["redress"] or 0 for r in rows), 2), "open": sum(r["status"] != "closed" for r in rows), "answered_late": late}


def _trade_errors(y: str) -> Dict[str, Any]:
    rows = _q("SELECT id, kind, cause, cost, confirmed_cost, bearer, reimbursed, status FROM trade_errors WHERE substr(trade_date,1,4) = ?", (y,))
    cost = lambda r: r["confirmed_cost"] if r["confirmed_cost"] is not None else r["cost"]
    return {"count": len(rows), "by_cause": _count(rows, "cause"), "losses": round(sum(max(0.0, cost(r)) for r in rows), 2),
            "gains_kept_by_fund": round(sum(-min(0.0, cost(r)) for r in rows), 2),
            "reimbursed": round(sum(r["reimbursed"] or 0 for r in rows), 2), "open": sum(r["status"] != "closed" for r in rows)}


def _conflicts(y: str) -> Dict[str, Any]:
    ks = _q("SELECT id, title, category, status, next_review FROM conflicts WHERE substr(raised_at,1,4) = ?", (y,))
    every = _q("SELECT status, next_review FROM conflicts")
    gs = _q("SELECT direction, value, status FROM gifts WHERE substr(on_date,1,4) = ?", (y,))
    today = date.today().isoformat()
    return {"raised": len(ks), "by_category": _count(ks, "category"), "managed_now": sum(k["status"] == "managed" for k in every),
            "reviews_overdue_now": sum(k["status"] == "managed" and (k["next_review"] or "9") < today for k in every),
            "gifts": {"logged": len(gs), "by_status": _count(gs, "status"),
                      # a declined gift was returned or refused: it isn't counted as received or given
                      "value_received": round(sum(g["value"] for g in gs if g["direction"] == "received" and g["status"] != "declined"), 2),
                      "value_given": round(sum(g["value"] for g in gs if g["direction"] == "given" and g["status"] != "declined"), 2)}}


def _personal_trading(y: str) -> Dict[str, Any]:
    rows = _q("SELECT status, executed_on, late FROM personal_trades WHERE substr(requested_at,1,4) = ?", (y,))
    return {"requests": len(rows), "by_status": _count(rows, "status"), "executed": sum(bool(r["executed_on"]) for r in rows),
            "reported_late": sum(bool(r["late"]) for r in rows)}


def _ethics(y: str) -> Dict[str, Any]:
    rows = _q("SELECT kind, reviewed_at FROM ethics_reports WHERE substr(filed_at,1,4) = ?", (y,))
    try:
        from api import ethics
        now = ethics.overview()["counts"]
    except Exception:                                                          # noqa: BLE001
        now = {}
    return {"filed": len(rows), "by_kind": _count(rows, "kind"), "reviewed": sum(bool(r["reviewed_at"]) for r in rows),
            "overdue_now": now.get("overdue", 0)}


def _expert_calls(y: str) -> Dict[str, Any]:
    rows = _q("SELECT mnpi, reviewed_at FROM expert_calls WHERE substr(held_on,1,4) = ?", (y,))
    return {"calls": len(rows), "mnpi": _count(rows, "mnpi"), "reviewed": sum(bool(r["reviewed_at"]) for r in rows)}


def _restricted(y: str) -> Dict[str, Any]:
    ev = _q("SELECT action FROM restricted_events WHERE substr(at,1,4) = ?", (y,))
    hits = _q("SELECT reviewed_at FROM watch_hits WHERE substr(at,1,4) = ?", (y,))
    return {"changes": _count(ev, "action"), "watch_hits": len(hits), "watch_hits_reviewed": sum(bool(h["reviewed_at"]) for h in hits)}


def _best_execution(y: str) -> Dict[str, Any]:
    rows = _q("SELECT period, status FROM bestex_reviews WHERE substr(period,1,4) = ? ORDER BY period", (y,))
    return {"reviews": [{"period": r["period"], "status": r["status"]} for r in rows]}


def _stress(y: str) -> Dict[str, Any]:
    rows = _q("SELECT run_at, overall, recorded_by FROM liquidity_stress_runs WHERE substr(run_at,1,4) = ? ORDER BY run_at", (y,))
    return {"runs": [{"date": r["run_at"][:10], "overall": r["overall"], "by": r["recorded_by"]} for r in rows]}


def _returns(y: str) -> Dict[str, Any]:
    rows = _q("SELECT period, status FROM annex_iv_returns WHERE substr(period,1,4) = ? ORDER BY period", (y,))
    return {"returns": [{"period": r["period"], "status": r["status"]} for r in rows]}


def _pricing(y: str) -> Dict[str, Any]:
    rows = _q("SELECT status FROM pricing_exceptions WHERE substr(date,1,4) = ?", (y,))
    return {"exceptions": len(rows), "by_status": _count(rows, "status")}


def _open_now(y: str) -> Dict[str, Any]:
    from api import compliance_calendar as cc
    cal = cc.calendar()
    return {"items": [{k: i[k] for k in ("area", "title", "status", "due")} for i in cal["items"] if i["status"] in ("overdue", "due", "error")]}


SECTIONS: List[tuple] = [("breaches", "Breaches", _breaches), ("complaints", "Investor complaints", _complaints), ("trade_errors", "Trade errors", _trade_errors),
                         ("conflicts", "Conflicts and gifts", _conflicts), ("personal_trading", "Personal trading", _personal_trading),
                         ("ethics", "Code-of-ethics reports", _ethics), ("expert_calls", "Expert calls", _expert_calls),
                         ("restricted_list", "Restricted list", _restricted), ("best_execution", "Best execution", _best_execution),
                         ("liquidity_stress", "Liquidity stress tests", _stress), ("regulatory_returns", "Regulatory returns", _returns),
                         ("pricing", "Pricing exceptions", _pricing), ("open_now", "Open items today", _open_now)]


def compile_year(year: int) -> Dict[str, Any]:
    if not 2000 <= int(year) <= date.today().year:
        raise ValueError("year must be a past or the current year")
    y = str(year)
    out: Dict[str, Any] = {"year": int(year), "compiled_at": _now(), "partial": int(year) == date.today().year, "sections": {}}
    for key, label, fn in SECTIONS:
        try:
            out["sections"][key] = {"label": label, **fn(y)}
        except Exception as e:                                                 # noqa: BLE001 — said, not hidden
            out["sections"][key] = {"label": label, "unavailable": f"{type(e).__name__}: {str(e)[:160]}"}
    return out


# ── workflow ────────────────────────────────────────────────────────────────
@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("CREATE TABLE IF NOT EXISTS compliance_reports (year INTEGER PRIMARY KEY, data TEXT NOT NULL, conclusions TEXT NOT NULL, "
                      "status TEXT NOT NULL DEFAULT 'draft', prepared_by TEXT NOT NULL, prepared_at TEXT NOT NULL, "
                      "acknowledged_by TEXT, acknowledged_at TEXT, acknowledgement TEXT)")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def get(year: int) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM compliance_reports WHERE year = ?", (int(year),)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["data"] = json.loads(d["data"])
    return d


def prepare(year: int, by: str, conclusions: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not (conclusions or "").strip():
        raise ValueError("write the conclusions: how the compliance arrangements worked and what should change")
    old = get(year)
    if old and old["status"] == "acknowledged":
        raise ValueError(f"the {year} report is already acknowledged")
    d = data or compile_year(year)
    with _conn() as c:
        c.execute("INSERT INTO compliance_reports (year, data, conclusions, prepared_by, prepared_at) VALUES (?,?,?,?,?) ON CONFLICT(year) DO UPDATE SET "
                  "data = excluded.data, conclusions = excluded.conclusions, prepared_by = excluded.prepared_by, prepared_at = excluded.prepared_at",
                  (int(year), json.dumps(d), conclusions.strip(), by, _now()))
    return get(year)


def acknowledge(year: int, by: str, note: str) -> Dict[str, Any]:
    r = get(year)
    if not r:
        raise ValueError(f"no report prepared for {year}")
    if r["status"] == "acknowledged":
        raise ValueError("already acknowledged")
    if by == r["prepared_by"]:
        raise PermissionError("the person who prepared the report can't acknowledge it")
    if r["data"].get("partial"):
        raise ValueError(f"{year} hasn't ended: acknowledge the report after the year")
    with _conn() as c:
        c.execute("UPDATE compliance_reports SET status = 'acknowledged', acknowledged_by = ?, acknowledged_at = ?, acknowledgement = ? WHERE year = ?",
                  (by, _now(), (note or "").strip()[:2000] or None, int(year)))
    return get(year)


def listing() -> List[Dict[str, Any]]:
    with _conn() as c:
        return [{k: r[k] for k in ("year", "status", "prepared_by", "prepared_at", "acknowledged_by", "acknowledged_at")}
                for r in c.execute("SELECT * FROM compliance_reports ORDER BY year DESC")]


def render(r: Dict[str, Any], fund: str = "The Fund") -> str:
    """The printable report."""
    e = lambda v: html.escape(str(v))
    d, s = r["data"], r["data"]["sections"]

    def kv(m: Dict[str, Any]) -> str:
        return ", ".join(f"{e(k)} {e(v)}" for k, v in m.items()) or "none"
    lines = []
    for key, sec in s.items():
        if "unavailable" in sec:
            body = f"<p class=w>Couldn't be read: {e(sec['unavailable'])}</p>"
        elif key == "breaches":
            body = (f"<p>{sec['count']} breach(es); by severity {kv(sec['by_severity'])}; {sec['reportable']} reportable, {sec['notified']} notified; "
                    f"{sec['open']} still open.</p>" + "".join(f"<div class=i>#{i['id']} {e(i['title'])} — {e(i['severity'] or 'not assessed')}"
                    f"{' · reportable' if i['reportable'] else ''} · {e(i['status'])}</div>" for i in sec["items"]))
        elif key == "complaints":
            body = (f"<p>{sec['count']} complaint(s) (by category {kv(sec['by_category'])}); outcomes {kv(sec['by_outcome'])}; redress "
                    f"{sec['redress']:,.2f}; {sec['answered_late']} answered after eight weeks; {sec['open']} open.</p>")
        elif key == "trade_errors":
            body = (f"<p>{sec['count']} error(s); by cause {kv(sec['by_cause'])}; losses {sec['losses']:,.2f}, gains kept by the fund "
                    f"{sec['gains_kept_by_fund']:,.2f}, reimbursed {sec['reimbursed']:,.2f}; {sec['open']} open.</p>")
        elif key == "conflicts":
            g = sec["gifts"]
            body = (f"<p>{sec['raised']} conflict(s) raised (by category {kv(sec['by_category'])}); {sec['managed_now']} managed today, "
                    f"{sec['reviews_overdue_now']} review(s) overdue. Gifts and hospitality: {g['logged']} logged ({kv(g['by_status'])}); "
                    f"received {g['value_received']:,.2f}, given {g['value_given']:,.2f}.</p>")
        elif key == "personal_trading":
            body = f"<p>{sec['requests']} pre-clearance request(s) ({kv(sec['by_status'])}); {sec['executed']} executed, {sec['reported_late']} reported late.</p>"
        elif key == "ethics":
            body = f"<p>{sec['filed']} report(s) filed ({kv(sec['by_kind'])}), {sec['reviewed']} reviewed; {sec['overdue_now']} overdue today.</p>"
        elif key == "expert_calls":
            body = f"<p>{sec['calls']} call(s) (MNPI: {kv(sec['mnpi'])}), {sec['reviewed']} reviewed.</p>"
        elif key == "restricted_list":
            body = f"<p>Changes: {kv(sec['changes'])}; {sec['watch_hits']} watch-list hit(s), {sec['watch_hits_reviewed']} reviewed.</p>"
        elif key == "best_execution":
            body = "<p>" + (", ".join(f"{e(x['period'])} {e(x['status'])}" for x in sec["reviews"]) or "no quarterly review") + ".</p>"
        elif key == "liquidity_stress":
            body = "<p>" + (", ".join(f"{e(x['date'])} {e(x['overall'])}" for x in sec["runs"]) or "no run recorded") + ".</p>"
        elif key == "regulatory_returns":
            body = "<p>" + (", ".join(f"{e(x['period'])} {e(x['status'])}" for x in sec["returns"]) or "no return prepared") + ".</p>"
        elif key == "pricing":
            body = f"<p>{sec['exceptions']} exception(s) ({kv(sec['by_status'])}).</p>"
        elif key == "open_now":
            body = ("".join(f"<div class=i>{e(i['status'])}: {e(i['area'])} — {e(i['title'])}{' (by ' + e(i['due']) + ')' if i['due'] else ''}</div>"
                            for i in sec["items"]) or "<p>Nothing overdue or due.</p>")
        else:
            body = ""
        lines.append(f"<h2>{e(sec['label'])}</h2>{body}")
    status = (f"Acknowledged by {e(r['acknowledged_by'])} on {e(str(r['acknowledged_at'])[:10])}" + (f": {e(r['acknowledgement'])}" if r.get("acknowledgement") else "")
              if r["status"] == "acknowledged" else "Draft — not yet acknowledged")
    return f"""<!doctype html><html><head><meta charset=utf-8><title>Annual compliance report {d['year']} — {e(fund)}</title>
<style>body{{font:12px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#111;background:#fff;max-width:780px;margin:24px auto;padding:0 16px}}
h1{{font-size:18px;margin:0}}h2{{font-size:13px;margin:16px 0 4px;text-transform:uppercase;letter-spacing:.05em;color:#555}}
.s{{color:#555}}.w{{color:#8a5a00}}.i{{padding-left:12px}}@page{{size:A4;margin:14mm}}</style></head><body>
<h1>{e(fund)} — annual compliance report {d['year']}</h1>
<div class=s>Prepared by {e(r['prepared_by'])} on {e(str(r['prepared_at'])[:10])} · {status}</div>
{'<p class=w>The year had not ended when this was compiled: figures are to date.</p>' if d.get('partial') else ''}
<h2>Conclusions</h2><p>{e(r['conclusions'])}</p>
{''.join(lines)}
<p class=s>Compiled {e(d['compiled_at'])} from the fund's compliance registers.</p></body></html>"""
