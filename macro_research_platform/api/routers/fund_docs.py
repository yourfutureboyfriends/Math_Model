"""The current fund's own documents for the research assistant (api/fund_docs.py): upload, list, search, delete.
Reads need a signed-in member of the fund; uploading needs a non-read-only role; deleting needs the uploader or an
administrator. Documents never leave their fund."""
import asyncio
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile

router = APIRouter(tags=["fund-docs"])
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
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/v1/fund-docs")
async def docs_list(request: Request):
    """This fund's uploaded documents, newest first."""
    from api import fund_docs
    _user(request, False)
    return {"documents": await _op(fund_docs.list_docs), "max_mb": fund_docs.MAX_BYTES // (1024 * 1024),
            "types": sorted(fund_docs.KINDS)}


@router.post("/api/v1/fund-docs")
async def docs_upload(request: Request, file: UploadFile = File(...), note: str = Form("")):
    """Upload a document to this fund (PDF, .docx, text, Markdown, CSV, HTML; up to 15 MB)."""
    from api import fund_docs
    u = _user(request, True)
    data = await file.read(fund_docs.MAX_BYTES + 1)
    return await _op(fund_docs.upload, u["username"], file.filename or "document", data, note)


@router.get("/api/v1/fund-docs/search")
async def docs_search(request: Request, q: str = Query(..., min_length=2, max_length=200), limit: int = Query(8, ge=1, le=20),
                      doc: Optional[int] = None):
    """Passages of this fund's documents that match the words."""
    from api import fund_docs
    _user(request, False)
    return await _op(fund_docs.search, q, limit, doc)


@router.delete("/api/v1/fund-docs/{did}")
async def docs_delete(did: int, request: Request):
    """Delete a document (its uploader or an administrator): its text is removed; who and when stays."""
    from api import fund_docs
    u = _user(request, True)
    await _op(fund_docs.delete, u["username"], did, u.get("role") == "admin")
    return {"deleted": did}
