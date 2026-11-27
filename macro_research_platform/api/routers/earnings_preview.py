"""Earnings previews (api/earnings_preview.py): what the market expects from a company's next report, the fund's call
on it, and how those calls have scored.

  GET  /api/v1/earnings-preview/book      the fund's holdings that report in the next `days`, the money at stake and
                                          whether a preview has been written
  GET  /api/v1/earnings-preview/calls     the fund's previews (newest first) and the record of calls, by author
  GET  /api/v1/earnings-preview/{symbol}  the preview for one company, with the fund's saved calls on it
  POST /api/v1/earnings-preview           write or change the fund's call (until the report date)
  POST /api/v1/earnings-preview/{id}/score  score a call once the company has reported
"""
import asyncio
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["earnings-preview"])
READERS = {"pm", "quant", "analyst", "risk", "viewer", "trader"}
WRITERS = {"pm", "quant", "analyst", "risk"}


def _user(request: Request, roles=READERS) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles)


def _name(u: dict) -> str:
    return str(u.get("username") or "unknown")


class PreviewIn(BaseModel):
    symbol: str = Field(..., max_length=20)
    report_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    view: str = Field(..., pattern="^(above|inline|below)$")
    plan: str = Field(..., pattern="^(hold|add|trim|exit|hedge|no_position)$")
    our_eps: Optional[float] = None
    our_revenue: Optional[float] = Field(None, ge=0)
    watch: List[str] = Field(default_factory=lambda: [], max_length=10)
    plan_note: str = Field("", max_length=2000)


class ScoreIn(BaseModel):
    note: str = Field("", max_length=2000)


async def _earnings(symbol: str) -> dict:
    from api.marketdata import security
    from api.marketdata.core import NotFound, Upstream
    try:
        return await asyncio.wait_for(asyncio.to_thread(security.earnings, symbol), timeout=60)
    except NotFound as e:
        raise HTTPException(404, str(e))
    except (Upstream, asyncio.TimeoutError) as e:
        raise HTTPException(502, f"Earnings data unavailable just now: {str(e)[:160]}")


async def _prices(symbol: str) -> list:
    from api.marketdata import security
    try:
        return (await asyncio.wait_for(asyncio.to_thread(security.history, symbol, "5y", "1d"), timeout=60)).get("rows") or []
    except Exception:                                                          # noqa: BLE001 — reactions just go blank
        return []


async def _nav() -> Optional[float]:
    from api import fund_store
    hist = await asyncio.to_thread(fund_store.nav_history)
    settings = await asyncio.to_thread(fund_store.get_settings)
    return (hist[-1]["nav"] if hist else None) or settings.get("capital")


async def _position(symbol: str) -> Optional[dict]:
    from api import portfolio_store
    from api import restricted_list as rl
    from api.routers import book as book_router
    want = rl.keys(symbol)
    raw = [p for p in await asyncio.to_thread(portfolio_store.list_positions, None) or []
           if rl.keys(str(p.get("symbol") or "")) & want and float(p.get("quantity") or 0)]
    if not raw:
        return None
    rows = (await book_router._enrich_positions(raw)).get("positions") or []
    mvs = [p.get("market_value") for p in rows]          # in the fund's base currency
    mv = sum(float(x) for x in mvs if isinstance(x, (int, float))) if any(isinstance(x, (int, float)) for x in mvs) else None
    nav = await _nav()
    return {"quantity": sum(float(p.get("quantity") or 0) for p in raw), "market_value": mv,
            "weight": mv / nav if mv is not None and nav else None, "books": sorted({p.get("book") or "Macro" for p in raw})}


@router.get("/api/v1/earnings-preview/book")
async def book(request: Request, days: int = Query(30, ge=7, le=90)):
    """The fund's holdings that report in the next `days`: date, implied move, money at stake, and the preview status."""
    from api import earnings_preview as ep
    from api import fund_store, holdings_calendar, portfolio_store
    from api.routers import book as book_router
    _user(request)
    raw = await asyncio.to_thread(portfolio_store.list_positions, None)
    enriched = await book_router._enrich_positions(raw) if raw else {"positions": []}
    nav = await _nav()
    cal = await asyncio.wait_for(asyncio.to_thread(holdings_calendar.build, enriched.get("positions") or [], nav, days, None, []),
                                 timeout=300)
    saved = {(r["symbol"], r["report_date"]): r for r in await asyncio.to_thread(ep.listing)}
    rows = []
    for e in cal.get("events") or []:
        if e.get("kind") != "earnings":
            continue
        sym = e["position"]["symbol"]
        pv = saved.get((sym, e["date"])) or next((r for (s, d), r in saved.items()       # a date moved by a few days
                                                   if s == sym and abs((_d(d) - _d(e["date"])).days) <= 5), None)
        rows.append({"symbol": sym, "date": e["date"], "detail": e.get("detail"), "implied_move": e.get("implied_move"),
                     "move_basis": e.get("move_basis"), "at_stake": e.get("at_stake"), "position": e["position"],
                     "preview": {"id": pv["id"], "view": pv["view"], "plan": pv["plan"], "author": pv["author"]} if pv else None})
    rows.sort(key=lambda r: r["date"])
    settings = await asyncio.to_thread(fund_store.get_settings)
    return {"days": days, "rows": rows, "no_date": cal.get("no_earnings_date") or [], "nav": nav,
            "base_currency": (settings.get("base_currency") or "USD").upper(),
            "missing": sum(1 for r in rows if not r["preview"])}


def _d(s: str):
    from datetime import date
    return date.fromisoformat(s[:10])


@router.get("/api/v1/earnings-preview/calls")
async def calls(request: Request, limit: int = Query(100, ge=1, le=500)):
    """The fund's previews, newest first, and how the calls have scored (overall and by author)."""
    from api import earnings_preview as ep
    _user(request)
    rows = await asyncio.to_thread(ep.listing, False, limit)
    return {"previews": rows, "record": ep.record(rows), "due": sum(1 for r in rows if r["locked"] and not r["scored_at"])}


@router.get("/api/v1/earnings-preview/{symbol}")
async def preview(request: Request, symbol: str):
    """The preview for one company: the bar, the track record, options vs history, the fund's position and pitch, and
    the fund's saved calls on the name."""
    from api import earnings_preview as ep
    from api import holdings_calendar, pitches
    from api import restricted_list as rl
    _user(request)
    try:
        s = rl.clean_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e))
    earn = await _earnings(s)
    up = (earn.get("upcoming") or [None])[0]
    prices_t = asyncio.create_task(_prices(s))
    move_t = asyncio.create_task(asyncio.wait_for(asyncio.to_thread(holdings_calendar.earnings_move, s, up["date"]), timeout=90)) if up else None
    pos = await _position(s)
    pitch = await asyncio.to_thread(pitches.latest_for, s)
    restricted = bool((await asyncio.to_thread(rl.check, s)).get("restricted"))
    prices = await prices_t
    try:
        move = await move_t if move_t else {"move": None, "basis": "no report date"}
    except Exception as e:                                                     # noqa: BLE001
        move = {"move": None, "basis": f"options unavailable: {str(e)[:80]}"}
    out = ep.build(s, earn, prices, move, pos, pitch, restricted)
    out["previews"] = await asyncio.to_thread(ep.for_symbol, s)
    return out


@router.post("/api/v1/earnings-preview")
async def save(request: Request, body: PreviewIn):
    """Write or change the fund's call on a report. The consensus is frozen as it stands now; locked from the report date."""
    from api import audit_store
    from api import earnings_preview as ep
    u = _user(request, WRITERS)
    earn = await _earnings(body.symbol)
    cons = ep.consensus(earn.get("estimates") or {})
    up = next((x for x in earn.get("upcoming") or [] if x["date"] == body.report_date), None)
    if cons["eps"] is None and up:
        cons["eps"] = up.get("eps_estimate")
    cons["as_of"] = earn.get("retrieved_at")
    try:
        row = await asyncio.to_thread(lambda: ep.save(body.symbol, body.report_date, _name(u), body.view, body.plan, cons,
                                                      body.our_eps, body.our_revenue, body.watch, body.plan_note))
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    await asyncio.to_thread(lambda: audit_store.add_decision(
        "earnings_preview", f"{row['symbol']} {row['report_date']}: expects {row['view']} consensus, plan {row['plan']}",
        user=_name(u), target=row["symbol"], after_state={"id": row["id"], "view": row["view"], "our_eps": row["our_eps"],
                                                           "consensus_eps": cons.get("eps"), "plan": row["plan"]}))
    return row


@router.post("/api/v1/earnings-preview/{pid}/score")
async def score(request: Request, pid: int, body: ScoreIn):
    """Score a call once the company has reported: reported EPS against the frozen consensus, and the price reaction."""
    from api import audit_store
    from api import earnings_preview as ep
    u = _user(request, WRITERS)
    try:
        p = await asyncio.to_thread(ep.get, pid)
    except LookupError as e:
        raise HTTPException(404, str(e))
    if not p["locked"]:
        raise HTTPException(409, f"{p['symbol']} reports on {p['report_date']}: score it after the report")
    from api.marketdata import security
    await asyncio.to_thread(security._expire_soon, f"ern:{p['symbol']}")        # the report may be newer than the cache
    earn = await _earnings(p["symbol"])
    prices = await _prices(p["symbol"])
    try:
        row = await asyncio.to_thread(ep.score, pid, earn.get("history") or [], prices, body.note)
    except LookupError as e:
        raise HTTPException(409, str(e))
    await asyncio.to_thread(lambda: audit_store.add_decision(
        "earnings_preview_scored", f"{row['symbol']} {row['report_date']}: reported {row['outcome']} consensus, "
        f"call {'right' if row['call_right'] else 'wrong'}", user=_name(u), target=row["symbol"],
        after_state={"id": pid, "surprise_pct": row["surprise_pct"], "reaction": row["reaction"]}))
    return row
