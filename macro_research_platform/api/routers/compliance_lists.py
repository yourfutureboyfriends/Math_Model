"""The fund's restricted list and watch list (api/restricted_list.py).

Every member sees the restricted names (without reasons) and can check a symbol before writing a ticket. Compliance
(the risk role) and administrators keep both lists, see the reasons, the change log and the watch-list trades to
review.
"""
import asyncio
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["compliance"])
MEMBERS = {"pm", "quant", "analyst", "risk", "viewer", "trader"}


def _member(request: Request) -> dict:
    from api.core.access import require_roles
    return require_roles(request, MEMBERS)


def _compliance(request: Request) -> dict:
    from api.core.access import require_roles
    return require_roles(request, {"risk"})                 # compliance is the risk role here (admin always passes)


def _is_compliance(u: dict) -> bool:
    return u.get("role") in ("risk", "admin")


async def _audit(user: str, action: str, text: str, target: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target=target, after_state=after))


class EntryIn(BaseModel):
    list: str = Field(..., pattern="^(restricted|watch)$")
    symbol: str = Field(..., max_length=20)
    reason: str = Field(..., max_length=1000)
    aliases: List[str] = Field(default_factory=lambda: [], max_length=10)   # `list` is a field name here
    expires_on: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class NoteIn(BaseModel):
    note: str = Field(..., max_length=1000)


@router.get("/api/v1/compliance/lists")
async def lists(request: Request, include_removed: bool = False):
    """Members: the restricted names and the list version. Compliance: both lists with reasons."""
    from api import restricted_list as rl
    u = _member(request)
    if not _is_compliance(u):
        return {**await asyncio.to_thread(rl.public_view), "compliance": False}
    es = await asyncio.to_thread(rl.entries, include_removed)
    for e in es:
        if e["active"] and e["list"] == "restricted":
            e["held"] = await asyncio.to_thread(rl.held, e["symbol"])
    return {"version": await asyncio.to_thread(rl.version), "entries": es, "compliance": True,
            "open_watch_reviews": len(await asyncio.to_thread(rl.watch_hits, True))}


@router.get("/api/v1/compliance/check")
async def check(request: Request, symbol: str = Query(..., max_length=40)):
    """Is a name restricted? (The watch list is not revealed here.)"""
    from api import restricted_list as rl
    u = _member(request)
    c = await asyncio.to_thread(rl.check, symbol)
    out = {"symbol": c["symbol"], "version": c["version"], "restricted": bool(c["restricted"])}
    if _is_compliance(u):
        out["watch"] = bool(c["watch"])
    return out


@router.post("/api/v1/compliance/lists")
async def add(body: EntryIn, request: Request):
    from api import restricted_list as rl
    u = _compliance(request)
    try:
        e = await asyncio.to_thread(rl.add, body.list, body.symbol, body.reason, u["username"], body.aliases, body.expires_on)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    if e["list"] == "restricted":
        e["held"] = await asyncio.to_thread(rl.held, e["symbol"])
    await _audit(u["username"], f"{e['list']}_list_added", f"{e['symbol']} added to the {e['list']} list (version {e['version']})",
                 f"{e['list']}_list:{e['id']}", {"version": e["version"], "expires_on": e["expires_on"]})
    return e


@router.post("/api/v1/compliance/lists/{entry_id}/remove")
async def remove(entry_id: int, body: NoteIn, request: Request):
    from api import restricted_list as rl
    u = _compliance(request)
    try:
        e = await asyncio.to_thread(rl.remove, entry_id, body.note, u["username"])
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    except LookupError as ex:
        raise HTTPException(404, str(ex))
    await _audit(u["username"], f"{e['list']}_list_removed", f"{e['symbol']} removed from the {e['list']} list (version {e['version']})",
                 f"{e['list']}_list:{e['id']}", {"version": e["version"]})
    return e


@router.get("/api/v1/compliance/lists/history")
async def history(request: Request, limit: int = Query(200, ge=1, le=1000)):
    from api import restricted_list as rl
    _compliance(request)
    return {"events": await asyncio.to_thread(rl.history, limit)}


@router.get("/api/v1/compliance/watch-reviews")
async def watch_reviews(request: Request, open_only: bool = True):
    from api import restricted_list as rl
    _compliance(request)
    return {"items": await asyncio.to_thread(rl.watch_hits, open_only)}


@router.post("/api/v1/compliance/watch-reviews/{hit_id}")
async def review(hit_id: int, body: NoteIn, request: Request):
    from api import restricted_list as rl
    u = _compliance(request)
    try:
        r = await asyncio.to_thread(rl.review, hit_id, body.note, u["username"])
    except PermissionError as ex:
        raise HTTPException(403, str(ex))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    except LookupError as ex:
        raise HTTPException(404, str(ex))
    await _audit(u["username"], "watch_list_reviewed", f"Watch-list trade #{hit_id} ({r['symbol']}, order {r['order_id']}) reviewed",
                 f"watch_review:{hit_id}")
    return r


# ── sanctions screening (api/sanctions.py) ────────────────────────────────
class ClearIn(BaseModel):
    symbol: str = Field(..., max_length=20)
    entity: str = Field(..., max_length=40)
    note: str = Field(..., max_length=1000)


@router.get("/api/v1/compliance/sanctions")
async def sanctions_status(request: Request):
    """Which OFAC list is loaded (publication date, entities); compliance also sees the active clearances."""
    from api import sanctions
    u = _member(request)
    from api import compliapi
    out = await asyncio.to_thread(sanctions.status)
    out["extra"] = await asyncio.to_thread(compliapi.usage)
    if _is_compliance(u):
        out["clearances"] = await asyncio.to_thread(sanctions.clearances)
    return out


@router.get("/api/v1/compliance/sanctions/check")
async def sanctions_check(request: Request, symbol: str = Query(..., max_length=20), side: str = Query("BUY", pattern="^(BUY|SELL)$")):
    """Screen a symbol (its ticker, and its company name from Yahoo) against OFAC's lists."""
    from api import restricted_list as rl
    from api.routers.fund import _sanctions_check
    _member(request)
    try:
        s = rl.clean_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await _sanctions_check(s, 1 if side == "BUY" else -1)


@router.post("/api/v1/compliance/sanctions/refresh")
async def sanctions_refresh(request: Request):
    """Download OFAC's current lists now (compliance); the daily job does this too."""
    from api import sanctions
    u = _compliance(request)
    try:
        meta = await asyncio.wait_for(asyncio.to_thread(sanctions.refresh), timeout=300)
    except Exception as e:                                                     # noqa: BLE001 — the old lists stay
        raise HTTPException(503, f"OFAC lists not refreshed (the previous ones are kept): {str(e)[:200]}")
    await _audit(u["username"], "sanctions_lists_refreshed", f"OFAC lists refreshed (published {meta.get('published')}, "
                 f"{meta.get('entities')} entities)", "sanctions", meta)
    return meta


@router.post("/api/v1/compliance/sanctions/clear")
async def sanctions_clear(request: Request, body: ClearIn):
    """Clear a NAME match as a different company, for this fund, for 90 days (a ticker match can't be cleared)."""
    from api import sanctions
    from api import restricted_list as rl
    u = _compliance(request)
    try:
        s = rl.clean_symbol(body.symbol)
        sc = await asyncio.to_thread(sanctions.screen, s, "BUY", None)
        if any(m["entity"] == body.entity and m["kind"] == "ticker" for m in sc["matches"]):
            raise ValueError("a ticker match is certain and can't be cleared")
        c = await asyncio.to_thread(sanctions.clear, s, body.entity, body.note, u["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    await _audit(u["username"], "sanctions_match_cleared", f"{s}: possible sanctions match {body.entity} cleared as a "
                 f"different company until {c['expires_on']}", s, c)
    return c


# ── personal-trading pre-clearance (api/personal_trading.py) ─────────────
STAFF = {"pm", "quant", "analyst", "risk", "trader"}


class PersonalIn(BaseModel):
    symbol: str = Field(..., max_length=20)
    side: str = Field(..., pattern="^(BUY|SELL)$")
    quantity: float = Field(..., gt=0)
    account: str = Field("", max_length=100)
    reason: str = Field("", max_length=500)


class DecideIn(BaseModel):
    approve: bool
    note: str = Field("", max_length=1000)


class ReportIn(BaseModel):
    quantity: float = Field(..., gt=0)
    price: float = Field(..., gt=0)
    executed_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")


async def _fund_activity():
    from api import blotter_store, portfolio_store
    from api.oms import service as oms
    trades = await asyncio.to_thread(lambda: blotter_store.list_trades(500))
    positions = await asyncio.to_thread(portfolio_store.list_positions, None)
    working = await asyncio.to_thread(lambda: oms.list_orders("working"))
    tickets = [t for t in await asyncio.to_thread(portfolio_store.list_trade_ideas)
               if t.get("state") in ("Proposed", "Under Review", "Approved")]
    return trades, positions, list(working) + tickets


@router.post("/api/v1/compliance/personal")
async def personal_request(request: Request, body: PersonalIn):
    """Ask to trade a security personally. Restricted or sanctioned: denied at once; otherwise pending compliance."""
    from api import personal_trading as pt
    from api import restricted_list as rl
    from api.routers.fund import _sanctions_check
    u = _member(request)
    if u.get("role") not in STAFF | {"admin"}:
        raise HTTPException(403, "only staff ask for pre-clearance")
    try:
        s = rl.clean_symbol(body.symbol)
    except ValueError as e:
        raise HTTPException(400, str(e))
    trades, positions, working = await _fund_activity()
    sc = await _sanctions_check(s, 1 if body.side == "BUY" else -1)
    ck = await asyncio.to_thread(lambda: pt.assess(u["username"], s, body.side, fund_trades=trades, positions=positions,
                                                   working=working, sanctions_result=sc))
    try:
        r = await asyncio.to_thread(pt.request, u["username"], s, body.side, body.quantity, body.account, body.reason, ck)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await _audit(u["username"], "personal_trade_requested", f"Personal {body.side} {body.quantity:g} {s}: {r['status']}", s,
                 {"id": r["id"], "status": r["status"], "flags": r["flags"]})
    return r


@router.get("/api/v1/compliance/personal/mine")
async def personal_mine(request: Request):
    from api import personal_trading as pt
    u = _member(request)
    return {"requests": await asyncio.to_thread(pt.mine, u["username"]), "blackout_days": pt.BLACKOUT_DAYS,
            "holding_days": pt.HOLDING_DAYS}


@router.get("/api/v1/compliance/personal/queue")
async def personal_queue(request: Request, status: Optional[str] = Query(None, pattern="^(pending|approved|denied)$")):
    """Compliance: every request, with the flags (watch list included)."""
    from api import personal_trading as pt
    _compliance(request)
    return {"requests": await asyncio.to_thread(pt.queue, status)}


@router.post("/api/v1/compliance/personal/{pid}/decide")
async def personal_decide(request: Request, pid: int, body: DecideIn):
    from api import personal_trading as pt
    u = _compliance(request)
    try:
        r = await asyncio.to_thread(pt.decide, pid, body.approve, body.note, u["username"])
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    await _audit(u["username"], "personal_trade_decided", f"Personal trade #{pid} ({r['symbol']}) {r['status']}", r["symbol"],
                 {"id": pid, "status": r["status"], "note": body.note[:200]})
    return r


@router.post("/api/v1/compliance/personal/{pid}/report")
async def personal_report(request: Request, pid: int, body: ReportIn):
    from api import personal_trading as pt
    u = _member(request)
    try:
        r = await asyncio.to_thread(pt.report, pid, u["username"], body.quantity, body.price, body.executed_on)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    await _audit(u["username"], "personal_trade_reported", f"Personal trade #{pid} reported{' (late)' if r['late'] else ''}",
                 r["symbol"], {"id": pid, "late": r["late"]})
    return r
