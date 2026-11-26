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
