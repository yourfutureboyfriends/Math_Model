"""
Catalyst calendar for the book: everything dated that could move a holding, with how much money is at stake.

  earnings        each holding's next report (Yahoo's calendar, with the EPS estimate). Money at stake = the position's
                  value × the move the options market prices for the report itself: the extra variance between the
                  last expiry before the report and the first one after it, σ²_event = σ₂²T₂ − σ₁²T₁. When no expiry
                  falls before the report, the move to the first expiry after it is used and labelled as such
  ex-dividend     the next ex-date and the last dividend per share; a short position pays it
  pitch catalyst  the dated catalysts written into approved and submitted pitches (scheduled or estimated, as entered)
  macro           this week's medium- and high-impact US releases (the economic calendar) and the FOMC decision days in
                  the window (the Fed's own schedule); they affect the whole book

Dates come from the companies' and the Fed's calendars as Yahoo and the Fed publish them; earnings dates move, so a
date marked "estimated" by its source should be checked against the company's investor-relations page.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Dict, List, Optional


def event_move(iv_before: Optional[float], days_before: Optional[float], iv_after: Optional[float],
               days_after: Optional[float]) -> Dict[str, Any]:
    """Implied move for an event between two expiries (fractions of the price, one standard deviation)."""
    if iv_after is None or not days_after:
        return {"move": None, "basis": "no option expiry after the event"}
    t2 = days_after / 365
    if iv_before is not None and days_before and days_before < days_after:
        t1 = days_before / 365
        var = iv_after ** 2 * t2 - iv_before ** 2 * t1
        if var > 0:
            return {"move": math.sqrt(var), "basis": "event only (expiries either side)"}
    return {"move": iv_after * math.sqrt(t2), "basis": "to the first expiry after the event (includes ordinary days)"}


def _chain(symbol: str, expiry: Optional[str] = None) -> Dict[str, Any]:
    from api.marketdata import security
    return security.options(symbol, expiry)


def earnings_move(symbol: str, event: str) -> Dict[str, Any]:
    """The options-implied move for an earnings report on `event` (YYYY-MM-DD)."""
    try:
        exps = _chain(symbol).get("expirations") or []
    except Exception as e:                                                     # noqa: BLE001
        return {"move": None, "basis": f"no options: {str(e)[:80]}"}
    before = [e for e in exps if e < event and e >= date.today().isoformat()]
    after = [e for e in exps if e > event]
    if not after:
        return {"move": None, "basis": "no option expiry after the report"}

    def iv(e):
        try:
            c = _chain(symbol, e)
            return c.get("atm_iv"), c.get("days")
        except Exception:                                                      # noqa: BLE001
            return None, None
    iv2, d2 = iv(after[0])
    iv1, d1 = iv(before[-1]) if before else (None, None)
    out = event_move(iv1, d1, iv2, d2)
    return out | {"expiries": [x for x in ((before[-1] if before else None), after[0]) if x]}


def build(positions: List[Dict[str, Any]], nav: Optional[float], days: int = 45, today: Optional[date] = None,
          pitch_rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    from api.marketdata import corporate
    today = today or date.today()
    end = (today + timedelta(days=days)).isoformat()
    t0 = today.isoformat()
    held: Dict[str, Dict[str, Any]] = {}
    for p in positions:
        s = str(p.get("symbol") or "").upper()
        if not s or not float(p.get("quantity") or 0):
            continue
        h = held.setdefault(s, {"symbol": s, "quantity": 0.0, "market_value": 0.0, "books": set()})
        h["quantity"] += float(p.get("quantity") or 0)
        if isinstance(p.get("market_value"), (int, float)):
            h["market_value"] += float(p["market_value"])
        h["books"].add(p.get("book") or "Macro")

    def company(sym):
        try:
            return sym, corporate.actions(sym)
        except Exception as e:                                                 # noqa: BLE001
            return sym, {"error": str(e)[:120]}
    with ThreadPoolExecutor(max_workers=4) as ex:
        acts = dict(ex.map(company, list(held)))
    events: List[Dict[str, Any]] = []
    no_date: List[str] = []
    for sym, h in held.items():
        a = acts.get(sym) or {}
        pos = {"symbol": sym, "market_value": h["market_value"], "weight": h["market_value"] / nav if nav else None,
               "books": sorted(h["books"]), "quantity": h["quantity"]}
        ups = [u for u in a.get("upcoming") or [] if u.get("date") and t0 <= u["date"] <= end]
        if not any(u["event"] == "Earnings" for u in a.get("upcoming") or [] if u.get("date") and u["date"] >= t0):
            no_date.append(sym)
        last_div = (a.get("dividends") or [{}])[0].get("amount")
        for u in ups:
            ev = {"date": u["date"], "kind": {"Earnings": "earnings", "Ex-dividend": "ex_dividend", "Dividend paid": "dividend_paid"}.get(u["event"], "other"),
                  "title": f"{sym} {u['event'].lower()}", "detail": u.get("detail"), "position": pos, "source": "company calendar (Yahoo)"}
            if ev["kind"] == "ex_dividend" and last_div:
                ev["detail"] = f"last dividend {last_div:g} per share"
                ev["cash"] = last_div * h["quantity"]              # in the listing's currency; negative = a short pays it
                ev["cash_currency"] = a.get("currency")
            events.append(ev)
    earn = [e for e in events if e["kind"] == "earnings"]
    with ThreadPoolExecutor(max_workers=3) as ex:
        moves = list(ex.map(lambda e: earnings_move(e["position"]["symbol"], e["date"]), earn))
    for e, m in zip(earn, moves):
        e["implied_move"] = m.get("move")
        e["move_basis"] = m.get("basis")
        e["at_stake"] = abs(e["position"]["market_value"]) * m["move"] if m.get("move") is not None else None
    for p in pitch_rows or []:
        for c in (p.get("current") or {}).get("catalysts") or []:
            d = c.get("expected_date")
            if d and t0 <= d <= end:
                hpos = held.get(p["symbol"])
                events.append({"date": d, "kind": "pitch_catalyst", "title": f"{p['symbol']}: {c.get('event') or 'catalyst'}",
                               "detail": f"pitch #{p['id']} ({p['status']}) · {c.get('date_confidence')}", "pitch_id": p["id"],
                               "position": {"symbol": p["symbol"], "market_value": hpos["market_value"], "weight": hpos["market_value"] / nav if nav else None,
                                            "books": sorted(hpos["books"])} if hpos else {"symbol": p["symbol"], "market_value": None, "weight": None, "books": []},
                               "source": c.get("source") or "the pitch"})
    events += macro_events(today, end)
    events.sort(key=lambda e: (e["date"], {"macro": 0, "earnings": 1}.get(e["kind"], 2)))
    gross = sum(abs(h["market_value"]) for h in held.values())
    stake = [e for e in events if e.get("at_stake")]
    return {"from": t0, "to": end, "days": days, "nav": nav, "events": events, "holdings": len(held), "gross": gross,
            "no_earnings_date": sorted(no_date), "at_stake_total": sum(e["at_stake"] for e in stake),
            "biggest": sorted(stake, key=lambda e: -e["at_stake"])[:5],
            "note": "Money at stake = position value × the one-standard-deviation move options price for the report; about "
                    "a third of the time the actual move is larger. Earnings dates move: check the company's investor-relations "
                    "page for confirmed dates."}


def macro_events(today: date, end: str) -> List[Dict[str, Any]]:
    from api.marketdata import econ, extras
    out = []
    try:
        for e in econ.calendar(days_back=0, countries=["USD"], min_impact="Medium").get("events") or []:
            d = str(e.get("date"))[:10]
            if today.isoformat() <= d <= end:
                out.append({"date": d, "time": str(e.get("date"))[11:16] or None, "kind": "macro", "title": f"US {e.get('title')}",
                            "detail": f"impact {e.get('impact')}" + (f" · forecast {e['forecast']}" if e.get("forecast") else "")
                                      + (f" · previous {e['previous']}" if e.get("previous") else ""),
                            "impact": e.get("impact"), "position": None, "source": "economic calendar (this week)"})
    except Exception:                                                          # noqa: BLE001
        pass
    try:
        for d in extras._fomc_meetings():
            if today.isoformat() <= str(d) <= end:
                out.append({"date": str(d), "time": "14:00", "kind": "macro", "title": "FOMC decision", "detail": "statement and rate decision",
                            "impact": "High", "position": None, "source": "Federal Reserve meeting calendar"})
    except Exception:                                                          # noqa: BLE001
        pass
    return out
