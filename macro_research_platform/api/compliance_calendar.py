"""
Compliance calendar: every recurring obligation and open compliance item across the fund's registers, in one list —
overdue, due soon, or up to date — each linked to the screen where it is dealt with.

  breaches           awaiting assessment (overdue after 5 business days), reportable and not notified, remediation late
  complaints         to acknowledge (5 business days), awaiting a final response (8 weeks)
  conflicts & gifts  conflicts awaiting assessment, reviews overdue or due within DUE_SOON days, gifts awaiting approval
  trade errors       awaiting review, open more than 30 days, money still owed to the fund
  best execution     the latest finished quarter not signed off (overdue BESTEX_DAYS after the quarter ends)
  liquidity stress   no recorded run, or the last one more than a year old (due within DUE_SOON days of that)
  regulatory return  the latest finished reporting period (annual) not approved — due ANNEX_IV_DAYS after it ends
  capital statements the next month to issue (overdue STATEMENT_DAYS after the month ends)
  code of ethics     reports overdue or due, and filed reports waiting for review
  pricing            open pricing exceptions

Each source is read on its own: one that fails shows as an "error" line rather than hiding the rest.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

DUE_SOON = 30
BESTEX_DAYS = 30
ANNEX_IV_DAYS = 30          # Annex IV reports are due 30 days after the reporting period ends
STATEMENT_DAYS = 20
STRESS_EVERY_DAYS = 365
ORDER = {"overdue": 0, "error": 1, "due": 2, "ok": 3}


def _item(area: str, title: str, status: str, panel: str, detail: str = "", due: Optional[str] = None, count: Optional[int] = None,
          key: Optional[str] = None) -> Dict[str, Any]:
    """One calendar line. `key` names the obligation itself (stable while its counts change) for the reminders."""
    return {"area": area, "title": title, "status": status, "panel": panel, "detail": detail, "due": due, "count": count,
            "key": key or f"{panel}:{title}"}


def _breaches(today: date) -> List[Dict[str, Any]]:
    from api import breaches as br
    o = br.overview(today)
    out = []
    late = [b for b in o["breaches"] if any("not assessed" in f for f in b["flags"])]
    waiting = [b for b in o["breaches"] if b["status"] == "recorded"]
    if waiting:
        out.append(_item("Breaches", f"{len(waiting)} breach(es) awaiting assessment", "overdue" if late else "due", "breaches",
                         "assess within 5 business days of recording", count=len(waiting), key="breaches:assess"))
    notify = [b for b in o["breaches"] if any("notify" in f for f in b["flags"])]
    if notify:
        out.append(_item("Breaches", f"{len(notify)} reportable breach(es) not yet notified to the regulator", "overdue", "breaches",
                         ", ".join(f"#{b['id']} {b['title']}" for b in notify[:3]), count=len(notify), key="breaches:notify"))
    rem = [b for b in o["breaches"] if any("remediation overdue" in f for f in b["flags"])]
    if rem:
        out.append(_item("Breaches", f"{len(rem)} remediation(s) past due", "overdue", "breaches", count=len(rem), key="breaches:remediation"))
    return out or [_item("Breaches", "No breach needs action", "ok", "breaches")]


def _complaints(today: date) -> List[Dict[str, Any]]:
    from api import complaints as cp
    o = cp.overview(today)
    out = []
    waiting = [k for k in o["complaints"] if k["status"] == "received"]
    if waiting:
        late = [k for k in waiting if any("acknowledgement overdue" in f for f in k["flags"])]
        out.append(_item("Complaints", f"{len(waiting)} complaint(s) to acknowledge", "overdue" if late else "due", "complaints",
                         due=min(k["ack_due"] for k in waiting), count=len(waiting), key="complaints:acknowledge"))
    open_ = [k for k in o["complaints"] if k["status"] == "acknowledged"]
    if open_:
        late = [k for k in open_ if any("final response overdue" in f for f in k["flags"])]
        out.append(_item("Complaints", f"{len(open_)} complaint(s) awaiting a final response", "overdue" if late else "due", "complaints",
                         due=min(k["final_due"] for k in open_), count=len(open_), key="complaints:respond"))
    return out or [_item("Complaints", "No complaint open", "ok", "complaints")]


def _conflicts(today: date) -> List[Dict[str, Any]]:
    from api import conflicts as cf
    o = cf.overview(None, today)
    out = []
    if o["summary"]["open"]:
        out.append(_item("Conflicts & gifts", f"{o['summary']['open']} conflict(s) awaiting assessment", "due", "conflicts", count=o["summary"]["open"], key="conflicts:assess"))
    if o["summary"]["overdue"]:
        out.append(_item("Conflicts & gifts", f"{o['summary']['overdue']} conflict review(s) overdue", "overdue", "conflicts", count=o["summary"]["overdue"], key="conflicts:review-overdue"))
    soon = [k for k in o["conflicts"] if k["status"] == "managed" and not k["overdue"] and k["next_review"]
            and date.fromisoformat(k["next_review"]) <= today + timedelta(days=DUE_SOON)]
    if soon:
        nxt = min(k["next_review"] for k in soon)
        out.append(_item("Conflicts & gifts", f"{len(soon)} conflict review(s) due within {DUE_SOON} days", "due", "conflicts", due=nxt, count=len(soon), key=f"conflicts:review:{nxt}"))
    if o["summary"]["gifts_pending"]:
        out.append(_item("Conflicts & gifts", f"{o['summary']['gifts_pending']} gift(s) or hospitality awaiting approval", "due", "conflicts",
                         count=o["summary"]["gifts_pending"], key="gifts:approve"))
    return out or [_item("Conflicts & gifts", "Register up to date", "ok", "conflicts")]


def _trade_errors(today: date) -> List[Dict[str, Any]]:
    from api import trade_errors as te
    s = te.overview(today)["summary"]
    out = []
    if s["awaiting_review"]:
        out.append(_item("Trade errors", f"{s['awaiting_review']} trade error(s) awaiting review", "due", "trade-errors", count=s["awaiting_review"], key="trade-errors:review"))
    if s["overdue"]:
        out.append(_item("Trade errors", f"{s['overdue']} trade error(s) open more than {te.OPEN_DAYS} days", "overdue", "trade-errors", count=s["overdue"], key="trade-errors:open"))
    if s["owed_to_fund"] > 0.005:
        out.append(_item("Trade errors", f"{s['owed_to_fund']:,.2f} still owed to the fund", "due", "trade-errors", key="trade-errors:owed"))
    return out or [_item("Trade errors", "No trade error needs action", "ok", "trade-errors")]


def _best_execution(today: date) -> List[Dict[str, Any]]:
    from api import best_execution as bx
    o = bx.overview(today)
    if not o["due"]:
        return [_item("Best execution", "Latest finished quarter signed off", "ok", "best-execution")]
    start = _fund_start()
    if start is None or bx.period_bounds(o["due"])[1] <= start:
        return [_item("Best execution", "No quarter finished since the fund started", "ok", "best-execution")]
    end = bx.period_bounds(o["due"])[1]
    deadline = end + timedelta(days=BESTEX_DAYS - 1)
    return [_item("Best execution", f"{o['due']} review to prepare and sign off", "overdue" if today > deadline else "due",
                  "best-execution", due=deadline.isoformat(), key=f"best-execution:{o['due']}")]


def _liquidity_stress(today: date) -> List[Dict[str, Any]]:
    from api import liquidity_stress as ls
    h = ls.history(1)
    if not h:
        return [_item("Liquidity stress test", "No run recorded yet", "overdue", "liquidity-stress", "record a run at least once a year", key="liquidity-stress:first")]
    last = date.fromisoformat(h[0]["run_at"][:10])
    nxt = last + timedelta(days=STRESS_EVERY_DAYS)
    status = "overdue" if today > nxt else "due" if today >= nxt - timedelta(days=DUE_SOON) else "ok"
    return [_item("Liquidity stress test", f"Last recorded {last.isoformat()} ({h[0]['overall']})" if status == "ok" else "Yearly run due",
                  status, "liquidity-stress", due=nxt.isoformat(), key=f"liquidity-stress:{nxt.isoformat()}")]


def _fund_start() -> Optional[date]:
    """The first day the fund has a NAV — no return or review is owed for a period before it existed."""
    from api import fund_store
    h = fund_store.nav_history()
    return date.fromisoformat(str(h[0]["date"])[:10]) if h else None


def _annex_iv(today: date) -> List[Dict[str, Any]]:
    from api import annex_iv as ax
    period = str(today.year - 1)                        # annual reporting: the latest finished calendar year
    start = _fund_start()
    if start is None or ax.period_end(period) < start:
        return [_item("Regulatory return", f"No Annex IV return owed yet — the first covers {start.year if start else today.year}",
                      "ok", "regulatory-return", due=(ax.period_end(str(start.year if start else today.year)) + timedelta(days=ANNEX_IV_DAYS)).isoformat())]
    deadline = ax.period_end(period) + timedelta(days=ANNEX_IV_DAYS)
    r = ax.get(period)
    if r and r["status"] == "approved":
        return [_item("Regulatory return", f"Annex IV {period} approved for filing", "ok", "regulatory-return")]
    what = f"Annex IV {period} " + ("prepared — awaiting compliance approval" if r else "to prepare")
    return [_item("Regulatory return", what, "overdue" if today > deadline else "due", "regulatory-return", due=deadline.isoformat(), key=f"regulatory-return:{period}")]


def _statements(today: date) -> List[Dict[str, Any]]:
    from api import capital_accounts as ca
    o = ca.overview(today)
    m = o.get("next_to_issue")
    if not m:
        return [_item("Capital statements", "Statements issued to the latest rolled month" if o["issued"] else "No statement to issue yet",
                      "ok", "capital-accounts")]
    y, mo = int(m[:4]), int(m[5:7])
    end = (date(y, mo, 1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    deadline = end + timedelta(days=STATEMENT_DAYS)
    return [_item("Capital statements", f"{m} statements to issue", "overdue" if today > deadline else "due", "capital-accounts", due=deadline.isoformat(), key=f"capital-accounts:{m}")]


def _ethics(today: date) -> List[Dict[str, Any]]:
    from api import ethics
    o = ethics.overview(today)
    c, out = o["counts"], []
    if c.get("overdue"):
        out.append(_item("Code of ethics", f"{c['overdue']} report(s) overdue", "overdue", "code-of-ethics", count=c["overdue"], key="ethics:overdue"))
    if c.get("due"):
        out.append(_item("Code of ethics", f"{c['due']} report(s) due", "due", "code-of-ethics", count=c["due"], key="ethics:due"))
    if o["to_review"]:
        out.append(_item("Code of ethics", f"{len(o['to_review'])} filed report(s) to review", "due", "code-of-ethics", count=len(o["to_review"]), key="ethics:review"))
    return out or [_item("Code of ethics", "Everyone's reports are up to date", "ok", "code-of-ethics")]


def _pricing(today: date) -> List[Dict[str, Any]]:
    from api import pricing_checks as pc
    open_ = pc.listing(open_only=True)
    if not open_:
        return [_item("Pricing", "No open pricing exception", "ok", "pricing-exceptions")]
    oldest = min(e["date"] for e in open_)
    return [_item("Pricing", f"{len(open_)} open pricing exception(s)", "overdue" if oldest < (today - timedelta(days=5)).isoformat() else "due",
                  "pricing-exceptions", f"oldest {oldest}", count=len(open_), key="pricing:open")]


SOURCES: List[tuple] = [("Breaches", "breaches", _breaches), ("Complaints", "complaints", _complaints), ("Conflicts & gifts", "conflicts", _conflicts),
                        ("Trade errors", "trade-errors", _trade_errors), ("Best execution", "best-execution", _best_execution),
                        ("Liquidity stress test", "liquidity-stress", _liquidity_stress), ("Regulatory return", "regulatory-return", _annex_iv),
                        ("Capital statements", "capital-accounts", _statements), ("Code of ethics", "code-of-ethics", _ethics),
                        ("Pricing", "pricing-exceptions", _pricing)]


def calendar(today: Optional[date] = None, sources: Optional[List[tuple]] = None) -> Dict[str, Any]:
    today = today or date.today()
    items: List[Dict[str, Any]] = []
    for area, panel, fn in (sources or SOURCES):
        try:
            items += fn(today)
        except Exception as e:                                                 # noqa: BLE001 — shown, not hidden
            items.append(_item(area, "Couldn't be checked", "error", panel, f"{type(e).__name__}: {str(e)[:160]}"))
    items.sort(key=lambda i: (ORDER.get(i["status"], 9), i["due"] or "9999", i["area"]))
    try:
        from api import governance as gov
        paper = gov.settings().get("stage") not in gov.LIVE_STAGES
    except Exception:                                                          # noqa: BLE001
        paper = True
    return {"items": items, "as_of": today.isoformat(), "paper": paper,
            "counts": {s: sum(i["status"] == s for i in items) for s in ("overdue", "due", "ok", "error")}}


# ── daily reminders ─────────────────────────────────────────────────────────
REPEAT_OVERDUE_DAYS = 7
RECIPIENT_ROLES = ("risk", "pm")


def _reminder_conn():
    import sqlite3
    from api import funds
    c = connect_db(funds.db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS compliance_reminders (key TEXT NOT NULL, stage TEXT NOT NULL, sent_at TEXT NOT NULL, "
              "PRIMARY KEY (key, stage))")
    return c


def recipients() -> List[str]:
    """The fund's compliance and PM members (team.members() excludes investor logins)."""
    from api import team
    from api.core import accounts
    roles = {u["username"]: u["role"] for u in accounts.list_users()}
    return [u for u in team.members() if roles.get(u) in RECIPIENT_ROLES]


def remind(today: Optional[date] = None, data: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Notices for the calendar's due and overdue items (the daily job): once when an item becomes due, once when it
    becomes overdue, then again every REPEAT_OVERDUE_DAYS while it stays overdue. To compliance and the PM."""
    from api import team
    today = today or date.today()
    cal = data or calendar(today)
    who = recipients()
    if not who:
        return []
    sent = []
    c = _reminder_conn()
    try:
        for i in cal["items"]:
            if i["status"] not in ("due", "overdue"):
                continue
            r = c.execute("SELECT sent_at FROM compliance_reminders WHERE key = ? AND stage = ?", (i["key"], i["status"])).fetchone()
            if r and (i["status"] == "due" or (today - date.fromisoformat(r["sent_at"][:10])).days < REPEAT_OVERDUE_DAYS):
                continue
            with c:
                c.execute("INSERT INTO compliance_reminders (key, stage, sent_at) VALUES (?,?,?) ON CONFLICT(key, stage) DO UPDATE SET "
                          "sent_at = excluded.sent_at", (i["key"], i["status"], today.isoformat()))
            text = (f"{'Overdue' if i['status'] == 'overdue' else 'Due'} — {i['area']}: {i['title']}"
                    + (f" (by {i['due']})" if i["due"] else "") + ". Governance → Compliance Calendar.")
            for u in who:
                sent.append(team.notice(u, "compliance-calendar", text))
    finally:
        c.close()
    return sent


def reminder_status() -> Dict[str, Any]:
    """Who gets the daily reminders and when the last one went out (for the calendar screen)."""
    try:
        c = _reminder_conn()
        try:
            r = c.execute("SELECT MAX(sent_at) FROM compliance_reminders").fetchone()
        finally:
            c.close()
        last = r[0] if r else None
    except Exception:                                                          # noqa: BLE001
        last = None
    try:
        who = recipients()
    except Exception:                                                          # noqa: BLE001
        who = []
    return {"recipients": who, "last_sent": last, "schedule": "weekdays at 22:45 UTC"}
