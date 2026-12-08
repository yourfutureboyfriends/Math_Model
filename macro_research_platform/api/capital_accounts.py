"""
Investor capital accounts: who the fund's investors (LPs) are, what they put in and took out, and what each one's
account is worth after fees, month by month — the basis of each investor's capital statement. Kept in the fund's own
database (Moriah's and BIFS's are separate). While a fund is in its paper phase the accounts are a rehearsal: the
returns are the paper book's, and nothing here moves money.

  method     partnership-style capital accounts, monthly dealing. Each month every account earns the fund's gross
             monthly return (the flow-adjusted NAV return the factsheet uses), less fees on that account:
               management    annual rate / 12 on the month's opening balance (after that month's subscription)
               performance   accrued on the gain above the account's own high-water mark grown by the hurdle (pro
                             rata over the months it was invested that year); paid (crystallised) at December and,
                             in proportion, on a redemption. An accrual falls back if the gain is lost.
             Each account has its own high-water mark, so a late investor doesn't pay on gains made before it came in
             and an early one isn't diluted (no equalisation needed).
  dealing    a subscription for month M is invested at the start of M (it earns M's return); a redemption for M is
             paid at the end of M, after M's return and fees. A redemption without an amount takes the whole account.
  classes    share classes (founders, A, institutional …): each its own fees and minimum first / later subscription,
             open or closed to new investors. A class's terms can't change once anyone has invested in it (create a
             new class instead), and an investor changes class only before its first approved subscription.
  terms      the fund's terms from the factsheet profile ("1.5%", "20% over a 6% hurdle"), else the class's; an investor can have its own
             (a side letter).
  approval   anyone keeping the register (PM or compliance) records a flow; compliance approves it, never the person
             who recorded it. Only approved flows count.
  issue      compliance issues a month's statements once it has closed: every investor's statement for that month
             is frozen as issued (later NAV corrections don't change it), months are issued in order, and no flow
             can be recorded or approved in an issued month. Not while flows for the month wait for a decision, nor
             while the month-end NAV has open pricing exceptions.
  check      the accounts' total against the fund's NAV at each month-end. In the paper phase the two are unrelated
             (the paper book has no investors), so the gap is shown, not enforced.
"""
from __future__ import annotations

import json
import sqlite3
from api.core.app_db import connect as connect_db
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

MONTH_RE = r"^\d{4}-(0[1-9]|1[0-2])$"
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
                CREATE TABLE IF NOT EXISTS capital_investors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, reference TEXT,
                    management REAL, performance REAL, hurdle REAL,
                    created_by TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS capital_flows (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, investor_id INTEGER NOT NULL, kind TEXT NOT NULL,
                    month TEXT NOT NULL, amount REAL, note TEXT, status TEXT NOT NULL DEFAULT 'pending',
                    recorded_by TEXT NOT NULL, recorded_at TEXT NOT NULL, decided_by TEXT, decided_at TEXT,
                    decision_note TEXT);
                CREATE TABLE IF NOT EXISTS capital_issues (
                    month TEXT PRIMARY KEY, data TEXT NOT NULL, issued_by TEXT NOT NULL, issued_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS capital_classes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, management REAL, performance REAL,
                    hurdle REAL, min_initial REAL, min_additional REAL, open INTEGER NOT NULL DEFAULT 1,
                    created_by TEXT NOT NULL, created_at TEXT NOT NULL);
            """)
            inv_cols = {r[1] for r in c.execute("PRAGMA table_info(capital_investors)")}
            if "class_id" not in inv_cols:
                c.execute("ALTER TABLE capital_investors ADD COLUMN class_id INTEGER")
            if "kyc_status" not in inv_cols:
                c.execute("ALTER TABLE capital_investors ADD COLUMN kyc_status TEXT NOT NULL DEFAULT 'approved'")
            if "kyc_updated_by" not in inv_cols:
                c.execute("ALTER TABLE capital_investors ADD COLUMN kyc_updated_by TEXT")
            if "kyc_updated_at" not in inv_cols:
                c.execute("ALTER TABLE capital_investors ADD COLUMN kyc_updated_at TEXT")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _month_ok(m: str) -> str:
    import re
    if not re.match(MONTH_RE, m or ""):
        raise ValueError("month must be YYYY-MM")
    return m


def _terms_ok(v: Optional[float], hi: float, what: str) -> Optional[float]:
    if v is None:
        return None
    v = float(v)
    if not 0 <= v <= hi:
        raise ValueError(f"{what} must be between 0 and {hi:.0%} (as a fraction, e.g. 0.015 for 1.5%)")
    return v


def issued_months() -> List[Dict[str, Any]]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT month, issued_by, issued_at FROM capital_issues ORDER BY month")]


def last_issued() -> Optional[str]:
    with _conn() as c:
        r = c.execute("SELECT MAX(month) FROM capital_issues").fetchone()
        return r[0] if r else None


def _open_month(month: str) -> None:
    last = last_issued()
    if last and month <= last:
        raise ValueError(f"statements are issued to {last}; deal this in {_next(last)} or later")


# ── register ─────────────────────────────────────────────────────────────
def add_class(name: str, by: str, management: Optional[float] = None, performance: Optional[float] = None,
              hurdle: Optional[float] = None, min_initial: Optional[float] = None, min_additional: Optional[float] = None) -> Dict[str, Any]:
    name = (name or "").strip()
    if len(name) < 1:
        raise ValueError("give the class a name")
    m, p, h = _terms_ok(management, 0.05, "management fee"), _terms_ok(performance, 0.5, "performance fee"), _terms_ok(hurdle, 0.5, "hurdle")
    for v, what in ((min_initial, "minimum first subscription"), (min_additional, "minimum later subscription")):
        if v is not None and not 0 <= float(v) <= 1e12:
            raise ValueError(f"{what} must be a positive amount")
    with _conn() as c:
        if c.execute("SELECT 1 FROM capital_classes WHERE lower(name) = lower(?)", (name,)).fetchone():
            raise ValueError(f"there is already a class called {name}")
        cid = c.execute("INSERT INTO capital_classes (name, management, performance, hurdle, min_initial, min_additional, created_by, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?)", (name[:60], m, p, h, min_initial, min_additional, by, _now())).lastrowid
    return next(k for k in classes() if k["id"] == cid)


def classes() -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM capital_classes ORDER BY id")]
        used = {r[0] for r in c.execute("SELECT DISTINCT i.class_id FROM capital_investors i JOIN capital_flows f ON f.investor_id = i.id "
                                        "WHERE f.status = 'approved' AND i.class_id IS NOT NULL")}
    for k in rows:
        k["open"], k["in_use"] = bool(k["open"]), k["id"] in used
    return rows


def set_class_open(class_id: int, is_open: bool) -> Dict[str, Any]:
    with _conn() as c:
        if not c.execute("UPDATE capital_classes SET open = ? WHERE id = ?", (int(bool(is_open)), class_id)).rowcount:
            raise ValueError("no such class")
    return next(k for k in classes() if k["id"] == class_id)


def update_class_terms(class_id: int, management: Optional[float], performance: Optional[float], hurdle: Optional[float]) -> Dict[str, Any]:
    k = next((x for x in classes() if x["id"] == class_id), None)
    if not k:
        raise ValueError("no such class")
    if k["in_use"]:
        raise ValueError(f"{k['name']} already has invested money: its terms can't change — create a new class")
    m, p, h = _terms_ok(management, 0.05, "management fee"), _terms_ok(performance, 0.5, "performance fee"), _terms_ok(hurdle, 0.5, "hurdle")
    with _conn() as c:
        c.execute("UPDATE capital_classes SET management = ?, performance = ?, hurdle = ? WHERE id = ?", (m, p, h, class_id))
    return next(x for x in classes() if x["id"] == class_id)


def _class_ok(c, class_id: Optional[int]) -> Optional[sqlite3.Row]:
    if class_id is None:
        return None
    k = c.execute("SELECT * FROM capital_classes WHERE id = ?", (class_id,)).fetchone()
    if not k:
        raise ValueError("no such class")
    if not k["open"]:
        raise ValueError(f"{k['name']} is closed to new investors")
    return k


def assign_class(investor_id: int, class_id: Optional[int]) -> Dict[str, Any]:
    with _conn() as c:
        if not c.execute("SELECT 1 FROM capital_investors WHERE id = ?", (investor_id,)).fetchone():
            raise ValueError("no such investor")
        if c.execute("SELECT 1 FROM capital_flows WHERE investor_id = ? AND status = 'approved'", (investor_id,)).fetchone():
            raise ValueError("this investor has already invested: its class can't change (redeem and subscribe to the new class)")
        _class_ok(c, class_id)
        c.execute("UPDATE capital_investors SET class_id = ? WHERE id = ?", (class_id, investor_id))
    return next(i for i in investors() if i["id"] == investor_id)


KYC_STATUSES = ("pending", "approved", "rejected", "expired")


def set_kyc_status(investor_id: int, status: str, by: str) -> Dict[str, Any]:
    """Update an investor's KYC/AML onboarding status (pending | approved | rejected | expired)."""
    st = (status or "").strip().lower()
    if st not in KYC_STATUSES:
        raise ValueError(f"kyc_status must be one of {KYC_STATUSES}")
    with _conn() as c:
        if not c.execute("SELECT 1 FROM capital_investors WHERE id = ?", (investor_id,)).fetchone():
            raise ValueError("no such investor")
        c.execute("UPDATE capital_investors SET kyc_status = ?, kyc_updated_by = ?, kyc_updated_at = ? WHERE id = ?",
                  (st, by, _now(), investor_id))
    return next(i for i in investors() if i["id"] == investor_id)


def add_investor(name: str, by: str, reference: Optional[str] = None, management: Optional[float] = None,
                 performance: Optional[float] = None, hurdle: Optional[float] = None, class_id: Optional[int] = None,
                 kyc_status: str = "approved") -> Dict[str, Any]:
    name = (name or "").strip()
    if len(name) < 2:
        raise ValueError("give the investor's name")
    st = (kyc_status or "approved").strip().lower()
    if st not in KYC_STATUSES:
        raise ValueError(f"kyc_status must be one of {KYC_STATUSES}")
    m, p, h = _terms_ok(management, 0.05, "management fee"), _terms_ok(performance, 0.5, "performance fee"), _terms_ok(hurdle, 0.5, "hurdle")
    with _conn() as c:
        if c.execute("SELECT 1 FROM capital_investors WHERE lower(name) = lower(?)", (name,)).fetchone():
            raise ValueError(f"{name} is already in the register")
        _class_ok(c, class_id)
        iid = c.execute("INSERT INTO capital_investors (name, reference, management, performance, hurdle, class_id, kyc_status, created_by, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?)", (name[:200], (reference or "").strip()[:100] or None, m, p, h, class_id, st, by, _now())).lastrowid
    return next(i for i in investors() if i["id"] == iid)


def investors() -> List[Dict[str, Any]]:
    """The register, each investor's fees resolved: its own (a side letter), else its class's, else None (the fund's).
    The roll-forward applies the fund's terms to whatever is still None."""
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM capital_investors ORDER BY id")]
        ks = {r["id"]: dict(r) for r in c.execute("SELECT * FROM capital_classes")}
    for i in rows:
        k = ks.get(i.get("class_id"))
        i["class_name"] = k["name"] if k else None
        i["side_letter"] = any(i.get(f) is not None for f in ("management", "performance", "hurdle"))
        if k:
            for f in ("management", "performance", "hurdle"):
                if i.get(f) is None:
                    i[f] = k[f]
    return rows


def record_flow(investor_id: int, kind: str, month: str, amount: Optional[float], by: str, note: str = "") -> Dict[str, Any]:
    kind = (kind or "").lower()
    if kind not in ("subscription", "redemption"):
        raise ValueError("kind is subscription or redemption")
    _month_ok(month)
    if amount is not None:
        amount = float(amount)
        if not amount > 0:
            raise ValueError("the amount must be positive")
    elif kind == "subscription":
        raise ValueError("a subscription needs an amount")
    _open_month(month)
    with _conn() as c:
        inv = c.execute("SELECT * FROM capital_investors WHERE id = ?", (investor_id,)).fetchone()
        if not inv:
            raise ValueError("no such investor")
        k = c.execute("SELECT * FROM capital_classes WHERE id = ?", (inv["class_id"],)).fetchone() if inv["class_id"] else None
        if k and kind == "subscription":
            first = not c.execute("SELECT 1 FROM capital_flows WHERE investor_id = ? AND kind = 'subscription' AND status != 'rejected'",
                                  (investor_id,)).fetchone()
            floor, what = (k["min_initial"], "first") if first else (k["min_additional"], "later")
            if floor and amount < floor:
                raise ValueError(f"{k['name']} needs a {what} subscription of at least {floor:,.0f}")
        fid = c.execute("INSERT INTO capital_flows (investor_id, kind, month, amount, note, recorded_by, recorded_at) VALUES (?,?,?,?,?,?,?)",
                        (investor_id, kind, month, amount, (note or "").strip()[:500] or None, by, _now())).lastrowid
        return dict(c.execute("SELECT * FROM capital_flows WHERE id = ?", (fid,)).fetchone())


def decide_flow(flow_id: int, by: str, approve: bool, note: str = "") -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM capital_flows WHERE id = ?", (flow_id,)).fetchone()
        if not r:
            raise ValueError("no such flow")
        if r["status"] != "pending":
            raise ValueError(f"this flow is already {r['status']}")
        if r["recorded_by"] == by:
            raise PermissionError("a flow is approved by someone other than the person who recorded it")
        if approve:
            _open_month(r["month"])
            inv = c.execute("SELECT kyc_status, name FROM capital_investors WHERE id = ?", (r["investor_id"],)).fetchone()
            if inv and (inv["kyc_status"] or "approved").lower() != "approved":
                raise PermissionError(f"KYC/AML gate: investor {inv['name']} has kyc_status='{inv['kyc_status']}' (must be 'approved')")
        c.execute("UPDATE capital_flows SET status = ?, decided_by = ?, decided_at = ?, decision_note = ? WHERE id = ?",
                  ("approved" if approve else "rejected", by, _now(), (note or "").strip()[:500] or None, flow_id))
        return dict(c.execute("SELECT * FROM capital_flows WHERE id = ?", (flow_id,)).fetchone())


def flows(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with _conn() as c:
        q = "SELECT f.*, i.name AS investor FROM capital_flows f JOIN capital_investors i ON i.id = f.investor_id"
        rows = c.execute(q + (" WHERE f.status = ?" if status else "") + " ORDER BY f.month, f.id", (status,) if status else ())
        return [dict(r) for r in rows]


# ── the roll-forward ─────────────────────────────────────────────────────
def _next(m: str) -> str:
    y, mo = int(m[:4]), int(m[5:7])
    return f"{y + (mo == 12)}-{1 if mo == 12 else mo + 1:02d}"


def roll(invs: List[Dict[str, Any]], approved: List[Dict[str, Any]], monthly_gross: Dict[str, float],
         fund_terms: Optional[Dict[str, float]]) -> Dict[str, Any]:
    """Roll every account forward from its first approved flow through the months that have a gross return.

    Returns {accounts: {investor_id: {terms, rows: [...], closing}}, through: last month rolled, stopped: why it
    stopped early (a month without a return), problems: [...]} — rows hold opening, subscription, gross P&L,
    management fee, performance fee (accrual change), crystallised, redemption, closing and the month's net return."""
    base = fund_terms or {"management": 0.0, "performance": 0.0, "hurdle": 0.0}
    by_inv: Dict[int, Dict[str, List[Dict[str, Any]]]] = {}
    for f in approved:
        by_inv.setdefault(f["investor_id"], {}).setdefault(f["month"], []).append(f)
    months = sorted(f["month"] for f in approved)
    out: Dict[str, Any] = {"accounts": {}, "through": None, "stopped": None, "problems": []}
    if not months:
        return out
    st: Dict[int, Dict[str, float]] = {}
    terms: Dict[int, Dict[str, float]] = {}
    for i in invs:
        terms[i["id"]] = {k: (i.get(k) if i.get(k) is not None else base[k]) for k in ("management", "performance", "hurdle")}
        out["accounts"][i["id"]] = {"terms": terms[i["id"]], "rows": [], "closing": 0.0, "name": i["name"]}
    last_data = max(monthly_gross) if monthly_gross else None
    m = months[0]
    while True:
        if m not in monthly_gross:
            if last_data and m <= last_data:
                out["stopped"] = f"no fund return for {m} — accounts rolled to {out['through'] or 'nothing'}"
            elif any(f["month"] >= m for f in approved):
                out["stopped"] = f"{m} isn't complete yet; flows dealt from {m} are waiting for its return"
            break
        r = monthly_gross[m]
        for iid, t in terms.items():
            fl = by_inv.get(iid, {}).get(m, [])
            s = st.get(iid)
            if s is None and not fl:
                continue
            if s is None:
                s = st[iid] = {"nav": 0.0, "accrued": 0.0, "hwm_base": 0.0, "months": 0}
            opening = s["nav"] - s["accrued"]
            sub = sum(f["amount"] for f in fl if f["kind"] == "subscription")
            if opening <= 0 and sub <= 0:
                continue
            s["nav"] += sub
            s["hwm_base"] += sub
            mgmt = s["nav"] * t["management"] / 12
            pnl = s["nav"] * r
            s["nav"] = s["nav"] + pnl - mgmt
            s["months"] += 1
            hurdle_level = s["hwm_base"] * (1 + t["hurdle"] * s["months"] / 12)
            new_acc = max(0.0, s["nav"] - hurdle_level) * t["performance"]
            perf = new_acc - s["accrued"]
            s["accrued"] = new_acc
            cryst = 0.0
            red = 0.0
            for f in (f for f in fl if f["kind"] == "redemption"):
                net = s["nav"] - s["accrued"]
                want = net if f["amount"] is None else f["amount"]
                if want > net + 0.005:
                    out["problems"].append(f"{out['accounts'][iid]['name']}: redemption of {want:,.2f} in {m} is more than the "
                                           f"account ({net:,.2f}); paid {net:,.2f}")
                    want = net
                frac = want / net if net > 0 else 1.0
                cryst += s["accrued"] * frac
                s["nav"] *= (1 - frac)
                s["accrued"] *= (1 - frac)
                s["hwm_base"] *= (1 - frac)
                red += want
            if m.endswith("-12"):                                              # December: this year's fee is paid
                cryst += s["accrued"]
                s["nav"] -= s["accrued"]
                s["accrued"] = 0.0
                s["hwm_base"] = max(s["hwm_base"], s["nav"])
                s["months"] = 0
            closing = s["nav"] - s["accrued"]
            invested = opening + sub
            out["accounts"][iid]["rows"].append({
                "month": m, "opening": round(opening, 2), "subscription": round(sub, 2), "gross_pnl": round(pnl, 2),
                "management_fee": round(mgmt, 2), "performance_fee": round(perf, 2), "crystallised": round(cryst, 2),
                "redemption": round(red, 2), "closing": round(closing, 2),
                "net_return": ((closing + red) / invested - 1) if invested > 0 else None, "gross_return": r})
            out["accounts"][iid]["closing"] = round(closing, 2)
        out["through"] = m
        m = _next(m)
    return out


def _compound(rs: List[Optional[float]]) -> Optional[float]:
    v = 1.0
    for r in rs:
        if r is None:
            return None
        v *= 1 + r
    return v - 1


def monthly_gross(today: Optional[date] = None) -> Dict[str, float]:
    """The fund's gross monthly returns (flow-adjusted NAV), complete months only."""
    from api import fund_store, governance_reports as gr
    today = today or date.today()
    rets = gr._daily_returns(fund_store.nav_history(), gr._flows())
    by: Dict[str, List[float]] = {}
    for x in rets:
        by.setdefault(str(x["date"])[:7], []).append(x["r"])
    this = today.strftime("%Y-%m")
    return {k: _compound(v) for k, v in sorted(by.items()) if k < this}


def overview(today: Optional[date] = None) -> Dict[str, Any]:
    """The register with each account's balance, the pending flows and the check against the fund's NAV."""
    from api import factsheet as fsx, fund_store, governance as gov
    gross = monthly_gross(today)
    terms = fsx.fee_terms(fsx.profile())
    invs = investors()
    res = roll(invs, flows("approved"), gross, terms)
    total = round(sum(a["closing"] for a in res["accounts"].values()), 2)
    nav_at = None
    if res["through"]:
        end = (date(int(res["through"][:4]), int(res["through"][5:7]), 1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        rows = [r for r in fund_store.nav_history() if str(r.get("date")) <= end.isoformat()]
        nav_at = rows[-1]["nav"] if rows else None
    paper = gov.settings().get("stage") not in gov.LIVE_STAGES
    accts = []
    for i in invs:
        a = res["accounts"][i["id"]]
        rows = a["rows"]
        accts.append({**i, "terms": a["terms"], "balance": a["closing"], "since": rows[0]["month"] if rows else None,
                      "itd_net_return": _compound([r["net_return"] for r in rows]) if rows else None,
                      "share": (a["closing"] / total) if total > 0 else None,
                      "pending": [f for f in flows("pending") if f["investor_id"] == i["id"]]})
    done = issued_months()
    last = done[-1]["month"] if done else None
    firsts = [a["rows"][0]["month"] for a in res["accounts"].values() if a["rows"]]
    nxt = _next(last) if last else (min(firsts) if firsts else None)
    ks = classes()
    for k in ks:                                     # each class's investors and money in it
        mine = [a for a in accts if a.get("class_id") == k["id"]]
        k["investors"], k["balance"] = len(mine), round(sum(a["balance"] for a in mine), 2)
    return {"issued": done, "next_to_issue": nxt if nxt and res["through"] and nxt <= res["through"] else None,
            "classes": ks, "investors": accts, "pending": flows("pending"), "recent": flows()[-30:], "through": res["through"],
            "stopped": res["stopped"], "problems": res["problems"], "fund_terms": terms, "total": total,
            "fund_nav": nav_at, "gap": (round(total - nav_at, 2) if nav_at is not None and invs else None), "paper": paper}


def statement(investor_id: int, month: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """An investor's capital statement for `month` (default: the last month rolled): the month, year to date and
    since inception, and every month's row."""
    from api import factsheet as fsx, fund_store, governance as gov
    inv = next((i for i in investors() if i["id"] == investor_id), None)
    if not inv:
        raise ValueError("no such investor")
    if month:
        with _conn() as c:
            r = c.execute("SELECT * FROM capital_issues WHERE month = ?", (_month_ok(month),)).fetchone()
        if r:
            frozen = json.loads(r["data"]).get(str(investor_id))
            if not frozen:
                raise ValueError(f"{inv['name']} had no account in {month}")
            return {**frozen, "status": "issued", "issued_by": r["issued_by"], "issued_at": r["issued_at"]}
    res = roll(investors(), flows("approved"), monthly_gross(today), fsx.fee_terms(fsx.profile()))
    a = res["accounts"][investor_id]
    rows = a["rows"]
    month = _month_ok(month) if month else (rows[-1]["month"] if rows else None)
    if not rows or month is None or month < rows[0]["month"]:
        raise ValueError("no statement yet — the account has no approved subscription in a completed month")
    if month > (res["through"] or ""):
        raise ValueError(f"accounts are rolled to {res['through']}; {month} isn't available")
    upto = [r for r in rows if r["month"] <= month]
    ytd = [r for r in upto if r["month"][:4] == month[:4]]

    def period(rs):
        return {"opening": rs[0]["opening"], "subscriptions": round(sum(r["subscription"] for r in rs), 2),
                "redemptions": round(sum(r["redemption"] for r in rs), 2), "gross_pnl": round(sum(r["gross_pnl"] for r in rs), 2),
                "management_fee": round(sum(r["management_fee"] for r in rs), 2),
                "performance_fee": round(sum(r["performance_fee"] for r in rs), 2), "closing": rs[-1]["closing"],
                "net_return": _compound([r["net_return"] for r in rs])}
    cur = [r for r in upto if r["month"] == month]
    fs = fund_store.get_settings()
    st = gov.settings()
    return {"investor": {"id": inv["id"], "name": inv["name"], "reference": inv["reference"], "class": inv.get("class_name")}, "month": month,
            "terms": a["terms"], "fund": fs.get("fund_name") or st.get("fund_name") or "The Fund",
            "currency": (fs.get("base_currency") or st.get("base_currency") or "USD").upper(),
            "month_figures": period(cur) if cur else None, "ytd": period(ytd) if ytd else None, "itd": period(upto),
            "rows": upto, "label": gov.results_label(st.get("stage")), "generated_at": _now(), "status": "draft"}


def issue(month: str, by: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Compliance issues `month`'s statements: each investor's statement for the month is frozen as issued."""
    from api import factsheet as fsx, pricing_checks
    _month_ok(month)
    last = last_issued()
    if last and month <= last:
        raise ValueError(f"{month} is already issued (statements are issued to {last})")
    waiting = [f for f in flows("pending") if f["month"] <= month]
    if waiting:
        raise ValueError(f"{len(waiting)} flow(s) dealt in or before {month} wait for compliance — decide them first")
    res = roll(investors(), flows("approved"), monthly_gross(today), fsx.fee_terms(fsx.profile()))
    if not res["through"] or month > res["through"]:
        raise ValueError(f"accounts are rolled to {res['through'] or 'no month yet'}; {month} can't be issued yet")
    active = [iid for iid, a in res["accounts"].items() if any(r["month"] == month for r in a["rows"])]
    if not active:
        raise ValueError(f"no account was open in {month}")
    if last and month != _next(last):
        raise ValueError(f"issue months in order: {_next(last)} comes first")
    if not last:
        first = min(r["month"] for a in res["accounts"].values() for r in a["rows"])
        if month != first:
            raise ValueError(f"issue months in order: {first} comes first")
    end = (date(int(month[:4]), int(month[5:7]), 1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    pending = pricing_checks.open_on_or_before(end.isoformat())
    if pending:
        raise ValueError(f"the month-end NAV has {len(pending)} open pricing exception(s) ("
                         + ", ".join(sorted({e['symbol'] for e in pending})) + ") — resolve them first (Risk → Pricing Exceptions)")
    data = {str(iid): statement(iid, month, today) for iid in active}
    now = _now()
    with _conn() as c:
        c.execute("INSERT INTO capital_issues (month, data, issued_by, issued_at) VALUES (?,?,?,?)",
                  (month, json.dumps(data, default=str), by, now))
    return {"month": month, "issued_by": by, "issued_at": now, "statements": len(data)}


def _money(v: Optional[float]) -> str:
    if v is None:
        return "—"
    s = f"{abs(v):,.2f}"
    return f"−{s}" if v < 0 else s


def _pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%".replace("-", "−")


def render_statement(s: Dict[str, Any]) -> str:
    """A printable capital statement (always light: it's for paper and PDF)."""
    from html import escape as e
    lines = [("Opening balance", "opening"), ("Subscriptions", "subscriptions"), ("Redemptions", "redemptions"),
             ("Gross investment result", "gross_pnl"), ("Management fee", "management_fee"),
             ("Performance fee (accrued)", "performance_fee"), ("Closing balance", "closing")]
    cols = [("This month", s["month_figures"]), ("Year to date", s["ytd"]), ("Since inception", s["itd"])]
    neg = {"redemptions", "management_fee", "performance_fee"}

    def cell(p, k):
        if not p:
            return "—"
        v = p[k]
        return _money(-v if k in neg and v else v)
    summary = "".join(f"<tr><td>{e(lbl)}</td>" + "".join(f"<td class=n>{cell(p, k)}</td>" for _, p in cols) + "</tr>" for lbl, k in lines)
    summary += "<tr class=t><td>Net return</td>" + "".join(f"<td class=n>{_pct(p['net_return']) if p else '—'}</td>" for _, p in cols) + "</tr>"
    hist = "".join(f"<tr><td>{r['month']}</td><td class=n>{_money(r['opening'])}</td><td class=n>{_money(r['subscription'])}</td>"
                   f"<td class=n>{_money(r['gross_pnl'])}</td><td class=n>{_money(-r['management_fee'] if r['management_fee'] else 0)}</td>"
                   f"<td class=n>{_money(-r['performance_fee'] if r['performance_fee'] else 0)}</td>"
                   f"<td class=n>{_money(-r['redemption'] if r['redemption'] else 0)}</td><td class=n>{_money(r['closing'])}</td>"
                   f"<td class=n>{_pct(r['net_return'])}</td></tr>" for r in s["rows"][-24:])
    t = s["terms"]
    terms = (f"Management fee {t['management'] * 100:.2f}% a year; performance fee {t['performance'] * 100:.0f}% over a "
             f"{t['hurdle'] * 100:.1f}% hurdle, above this account's high-water mark, paid each December and on redemption.")
    ref = f" · ref. {e(s['investor']['reference'])}" if s["investor"].get("reference") else ""
    ref += f" · {e(s['investor']['class'])} class" if s["investor"].get("class") else ""
    label = f"<p class=w>{e(s['label'])}</p>" if s.get("label") else ""
    label += (f"<p class=s>Issued {e(str(s.get('issued_at'))[:10])} (approved by compliance).</p>" if s.get("status") == "issued"
              else "<p class=w>Draft — not issued; figures can still change.</p>")
    return f"""<!doctype html><html><head><meta charset=utf-8><title>Capital statement — {e(s['investor']['name'])} — {s['month']}</title>
<style>body{{font:12px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#111;background:#fff;max-width:760px;margin:24px auto;padding:0 16px}}
h1{{font-size:18px;margin:0}}h2{{font-size:13px;margin:18px 0 6px;text-transform:uppercase;letter-spacing:.05em;color:#555}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:3px 6px;border-bottom:1px solid #e3e3e3;text-align:left}}th{{font-weight:600;color:#555}}
.n{{text-align:right;font-variant-numeric:tabular-nums}}.t td{{font-weight:600;border-top:1px solid #999}}.s{{color:#555}}.w{{color:#8a5a00}}
@page{{size:A4;margin:14mm}}</style></head><body>
<h1>{e(s['fund'])} — capital statement</h1>
<div class=s>{e(s['investor']['name'])}{ref} · month ending {s['month']} · {e(s['currency'])}</div>{label}
<h2>Account summary</h2><table><tr><th></th><th class=n>This month</th><th class=n>Year to date</th><th class=n>Since inception</th></tr>{summary}</table>
<h2>Monthly history</h2><table><tr><th>Month</th><th class=n>Opening</th><th class=n>Subscribed</th><th class=n>Gross result</th>
<th class=n>Mgmt fee</th><th class=n>Perf. fee</th><th class=n>Redeemed</th><th class=n>Closing</th><th class=n>Net</th></tr>{hist}</table>
<h2>Terms and basis</h2><p>{e(terms)} Subscriptions are invested at the start of their month; redemptions are paid at its end. The
investment result is this account's share of the fund's gross monthly return. Figures are unaudited.</p>
<p class=s>Generated {e(s['generated_at'])}.</p></body></html>"""
