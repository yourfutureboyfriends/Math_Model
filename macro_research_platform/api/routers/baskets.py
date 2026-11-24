"""Custom baskets (BSKT) saved inside the current fund (api/baskets.py), and their index, statistics and attribution
from free daily prices (api/marketdata/basket_index.py). Reads need a signed-in member of the fund; saving needs a
non-read-only role; changing or deleting a basket needs its owner or an administrator."""
import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["baskets"])
READ = {"pm", "quant", "analyst", "risk", "viewer", "trader"}
WRITE = {"pm", "quant", "analyst", "risk", "trader"}
PERIOD = "^(1y|2y|3y|5y|10y)$"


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


class Member(BaseModel):
    """One member: a Yahoo symbol and, for custom weighting (or a short), a weight where 1 = 100%."""
    symbol: str = Field(..., min_length=1, max_length=20)
    weight: Optional[float] = None


class Definition(BaseModel):
    """What the basket holds and how it is run."""
    members: List[Member] = Field(..., min_length=1, max_length=50)
    weighting: str = Field("equal", pattern="^(equal|custom|inverse_vol)$")
    rebalance: str = Field("quarterly", pattern="^(none|monthly|quarterly)$")
    currency: str = Field("usd", pattern="^(usd|local)$")
    benchmark: str = Field("SPY", max_length=20)


class BasketIn(BaseModel):
    """A named basket to save in this fund."""
    name: str = Field(..., min_length=1, max_length=60)
    definition: Definition
    note: str = Field("", max_length=1000)


class PreviewIn(BaseModel):
    """An unsaved definition to run."""
    definition: Definition
    period: str = Field("3y", pattern=PERIOD)


def _defn(d: Definition) -> Dict[str, Any]:
    from api.marketdata.basket_index import clean_definition
    try:
        return clean_definition(d.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


async def _compute(defn: Dict[str, Any], period: str):
    from api.marketdata import basket_index
    from api.routers.marketdata import _run
    try:
        return await _run(basket_index.compute, defn, period, timeout=90)
    except ValueError as e:                     # e.g. a basket that loses all its value
        raise HTTPException(400, str(e))


@router.get("/api/v1/baskets")
async def baskets_list(request: Request):
    """This fund's baskets."""
    from api import baskets
    u = _user(request, False)
    return {"baskets": await _op(baskets.list_all, u["username"])}


@router.post("/api/v1/baskets")
async def baskets_create(body: BasketIn, request: Request):
    """Save a new basket in this fund."""
    from api import baskets
    u = _user(request, True)
    return await _op(baskets.create, u["username"], body.name, _defn(body.definition), body.note)


@router.post("/api/v1/baskets/preview")
async def baskets_preview(body: PreviewIn, request: Request):
    """Run an unsaved basket: index, statistics, attribution."""
    _user(request, False)
    return await _compute(_defn(body.definition), body.period)


@router.get("/api/v1/baskets/{bid}")
async def baskets_get(bid: int, request: Request):
    from api import baskets
    u = _user(request, False)
    return await _op(baskets.get, bid, u["username"])


@router.put("/api/v1/baskets/{bid}")
async def baskets_update(bid: int, body: BasketIn, request: Request):
    """Change a basket (its owner or an administrator); the earlier definition is kept."""
    from api import baskets
    u = _user(request, True)
    return await _op(baskets.update, u["username"], bid, body.name, _defn(body.definition), body.note, u.get("role") == "admin")


@router.delete("/api/v1/baskets/{bid}")
async def baskets_delete(bid: int, request: Request):
    from api import baskets
    u = _user(request, True)
    await _op(baskets.delete, u["username"], bid, u.get("role") == "admin")
    return {"deleted": bid}


@router.get("/api/v1/baskets/{bid}/versions")
async def baskets_versions(bid: int, request: Request):
    """Earlier definitions of a basket, newest first."""
    from api import baskets
    _user(request, False)
    return {"id": bid, "versions": await _op(baskets.versions, bid)}


@router.get("/api/v1/baskets/{bid}/index")
async def baskets_index(bid: int, request: Request, period: str = Query("3y", pattern=PERIOD)):
    """Run a saved basket: index against its benchmark, statistics, member attribution, risk and correlation."""
    from api import baskets
    u = _user(request, False)
    b = await _op(baskets.get, bid, u["username"])
    out = await _compute(b["definition"], period)
    return {**out, "basket": {k: b[k] for k in ("id", "name", "owner", "mine", "updated_at", "note")}}
