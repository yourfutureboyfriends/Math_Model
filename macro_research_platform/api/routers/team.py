"""Team discussion inside the current fund (api/team.py): threads on any instrument, screen, panel or idea; @mentions;
an inbox; edits with history; resolve. Reads need a signed-in member of the fund; writes need a non-read-only role."""
import asyncio
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["team"])
READ = {"pm", "quant", "analyst", "risk", "viewer", "trader"}
WRITE = {"pm", "quant", "analyst", "risk", "trader"}


def _user(request: Request, write: bool) -> dict:
    from api.core.access import require_roles
    return require_roles(request, WRITE if write else READ)


async def _op(fn, *a):
    try:
        return await asyncio.to_thread(fn, *a)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class NotePost(BaseModel):
    """A note or a reply on a target."""
    target: str = Field(..., min_length=1, max_length=60)
    text: str = Field(..., min_length=1, max_length=2000)
    parent_id: Optional[int] = None


class NoteEdit(BaseModel):
    """New text for one of your notes."""
    text: str = Field(..., min_length=1, max_length=2000)


class Resolve(BaseModel):
    """Resolve or reopen a thread."""
    resolved: bool = True


class ReadIn(BaseModel):
    """Inbox items to mark read; all when empty."""
    ids: List[int] = []


@router.get("/api/v1/team/notes")
async def team_notes(request: Request, target: str = Query(..., min_length=1, max_length=60)):
    """Threads on a target in this fund, newest first, with replies."""
    from api import team
    u = _user(request, False)
    return {"target": target, "threads": await _op(team.thread_list, target, u["username"])}


@router.post("/api/v1/team/notes")
async def team_post(body: NotePost, request: Request):
    """Post a note or a reply; mentioned fund members (and the thread's author) get an inbox item."""
    from api import team
    return await _op(team.post, _user(request, True)["username"], body.target, body.text, body.parent_id)


@router.put("/api/v1/team/notes/{nid}")
async def team_edit(nid: int, body: NoteEdit, request: Request):
    """Edit one of your notes; the earlier text is kept."""
    from api import team
    return await _op(team.edit, _user(request, True)["username"], nid, body.text)


@router.get("/api/v1/team/notes/{nid}/history")
async def team_history(nid: int, request: Request):
    """Earlier versions of an edited note."""
    from api import team
    _user(request, False)
    return {"id": nid, "edits": await _op(team.history, nid)}


@router.delete("/api/v1/team/notes/{nid}")
async def team_delete(nid: int, request: Request):
    """Delete a note (its author or an administrator); the record of who and when stays."""
    from api import team
    u = _user(request, True)
    await _op(team.delete, u["username"], nid, u.get("role") == "admin")
    return {"deleted": nid}


@router.post("/api/v1/team/notes/{nid}/resolve")
async def team_resolve(nid: int, body: Resolve, request: Request):
    """Mark a thread resolved, or reopen it."""
    from api import team
    return await _op(team.resolve, _user(request, True)["username"], nid, body.resolved)


@router.get("/api/v1/team/inbox")
async def team_inbox(request: Request):
    """Your mentions and replies to your notes in this fund, with the unread count."""
    from api import team
    return await _op(team.inbox, _user(request, False)["username"])


@router.post("/api/v1/team/inbox/read")
async def team_read(body: ReadIn, request: Request):
    """Mark inbox items read (all when no ids are given)."""
    from api import team
    return {"marked": await _op(team.mark_read, _user(request, False)["username"], body.ids or None)}


@router.get("/api/v1/team/feed")
async def team_feed(request: Request, limit: int = Query(60, ge=1, le=200)):
    """Recent discussion across every target in this fund."""
    from api import team
    u = _user(request, False)
    return {"notes": await _op(team.feed, limit, u["username"])}


@router.get("/api/v1/team/members")
async def team_members(request: Request):
    """Who can be @mentioned in this fund."""
    from api import team
    _user(request, False)
    return {"members": await _op(team.members)}
