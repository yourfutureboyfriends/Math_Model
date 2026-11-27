"""Post-mortems of closed pitches (api/post_mortems.py).

  GET  /api/v1/post-mortems                 the closed pitches still owed a post-mortem, every post-mortem, and the
                                            lessons library (signed-off ones)
  GET  /api/v1/post-mortems/pitch/{pid}     one closed pitch: its post-mortem, or the template and the measured facts
  POST /api/v1/post-mortems/pitch/{pid}     write or revise the draft (the facts are frozen on the first save)
  POST /api/v1/post-mortems/{mid}/submit    send it for sign-off
  POST /api/v1/post-mortems/{mid}/review    sign it off or send it back (a PM or admin who is not the author)
"""
import asyncio
from typing import List

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["post-mortems"])
READERS = {"pm", "quant", "analyst", "risk", "viewer", "trader"}
WRITERS = {"pm", "quant", "analyst", "risk"}


def _user(request: Request, roles=READERS) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles)


class CatalystRow(BaseModel):
    event: str = Field("", max_length=300)
    expected_date: str = Field(None, max_length=10)
    status: str = Field("pending", pattern="^(happened|late|did_not|pending)$")
    note: str = Field("", max_length=500)


class KillRow(BaseModel):
    description: str = Field("", max_length=500)
    type: str = Field(None, max_length=40)
    triggered: bool = False
    acted: bool = False
    note: str = Field("", max_length=500)


class PostMortemIn(BaseModel):
    verdict: str = Field(..., pattern="^(right_right|right_wrong|wrong_right|wrong_wrong)$")
    thesis: str = Field(..., pattern="^(held|partly|failed)$")
    catalysts: List[CatalystRow] = Field(default_factory=lambda: [], max_length=20)
    kills: List[KillRow] = Field(default_factory=lambda: [], max_length=20)
    errors: List[str] = Field(default_factory=lambda: [], max_length=9)
    went_right: str = Field("", max_length=4000)
    went_wrong: str = Field("", max_length=4000)
    lessons: List[str] = Field(default_factory=lambda: [], max_length=10)


class ReviewIn(BaseModel):
    approve: bool
    note: str = Field("", max_length=4000)


async def _audit(user: str, action: str, text: str, target: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target=target, after_state=after))


async def _pitch(pid: int) -> dict:
    from api import pitches
    try:
        return await asyncio.to_thread(pitches.get, pid)
    except LookupError:
        raise HTTPException(404, "pitch not found")


async def _facts(p: dict) -> dict:
    from api import earnings_preview, pitch_scorecard
    from api import post_mortems as pm
    try:
        score = await asyncio.wait_for(asyncio.to_thread(pitch_scorecard.score_one, p), timeout=120)
    except Exception as e:                                                     # noqa: BLE001 — written without prices
        score = {"measurable": False, "reason": f"prices unavailable: {str(e)[:120]}"}
    calls = await asyncio.to_thread(earnings_preview.for_symbol, p["symbol"])
    return pm.facts_from(score, p, calls)


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    if isinstance(e, LookupError):
        raise HTTPException(404, str(e))
    raise HTTPException(400, str(e))


@router.get("/api/v1/post-mortems")
async def overview(request: Request):
    """Closed pitches still owed a post-mortem, all post-mortems, and the lessons library."""
    from api import pitches
    from api import post_mortems as pm
    _user(request)
    closed = await asyncio.to_thread(pitches.list_pitches, "closed")
    items = await asyncio.to_thread(pm.listing)
    return {"due": await asyncio.to_thread(pm.due, closed), "items": items, "library": pm.library(items)}


@router.get("/api/v1/post-mortems/lessons")
async def lessons(request: Request, symbol: str):
    """Signed-off lessons on a name (any share class), for an analyst pitching it again."""
    from api import post_mortems as pm
    from api import restricted_list as rl
    _user(request)
    try:
        s = rl.clean_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await asyncio.to_thread(pm.lessons_for, s)


@router.get("/api/v1/post-mortems/pitch/{pid}")
async def for_pitch(pid: int, request: Request):
    """A closed pitch's post-mortem, or the template to write it from and the facts that would be frozen."""
    from api import post_mortems as pm
    _user(request)
    p = await _pitch(pid)
    if p["status"] != "closed":
        raise HTTPException(409, f"pitch #{pid} is {p['status']}: a post-mortem is written once it is closed")
    m = await asyncio.to_thread(pm.for_pitch, pid)
    out = {"pitch": {k: p.get(k) for k in ("id", "symbol", "title", "analyst", "decided_at", "decided_by", "closed_at", "closed_price",
                                            "approved_price")},
           "template": pm.template(p), "post_mortem": m, "verdicts": pm.VERDICTS, "errors": list(pm.ERRORS)}
    out["facts"] = m["facts"] if m else await _facts(p)
    return out


@router.post("/api/v1/post-mortems/pitch/{pid}")
async def save(pid: int, body: PostMortemIn, request: Request):
    """Write or revise the draft. The measured facts are frozen on the first save."""
    from api import post_mortems as pm
    u = _user(request, WRITERS)
    p = await _pitch(pid)
    existing = await asyncio.to_thread(pm.for_pitch, pid)
    facts = None if existing else await _facts(p)
    try:
        m = await asyncio.to_thread(pm.save, p, u["username"], u["role"], body.model_dump(), facts)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "post_mortem_saved", f"Post-mortem of pitch #{pid} ({p['symbol']}): {m['verdict_label']}",
                 f"pitch:{pid}", {"id": m["id"], "verdict": m["verdict"], "errors": m["errors"]})
    return m


@router.post("/api/v1/post-mortems/{mid}/submit")
async def submit(mid: int, request: Request):
    from api import post_mortems as pm
    u = _user(request, WRITERS)
    try:
        m = await asyncio.to_thread(pm.submit, mid, u["username"], u["role"])
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "post_mortem_submitted", f"Post-mortem #{mid} ({m['symbol']}) submitted for sign-off",
                 f"pitch:{m['pitch_id']}")
    return m


@router.post("/api/v1/post-mortems/{mid}/review")
async def review(mid: int, body: ReviewIn, request: Request):
    """Sign off, or send back to the author with a note. A PM or admin who is not the author."""
    from api import post_mortems as pm
    u = _user(request, {"pm"})
    try:
        m = await asyncio.to_thread(pm.review, mid, u["username"], body.approve, body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "post_mortem_signed_off" if body.approve else "post_mortem_sent_back",
                 f"Post-mortem #{mid} ({m['symbol']}) {'signed off' if body.approve else 'sent back'}", f"pitch:{m['pitch_id']}",
                 {"note": body.note[:300]})
    return m
