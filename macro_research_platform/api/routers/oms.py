"""Order management endpoints (api/oms): execution-mode status, the ticket's instrument + quote record, orders with
their state history and executions, cancel requests, reconciliation, busts, and the separated emergency controls
(halt submissions / request cancels / stage flattening orders for approval)."""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.core import web

router = APIRouter(tags=["oms"])


async def _t(fn, *a):
    return await asyncio.to_thread(fn, *a)


def _user(request: Request, roles: set, cap: Optional[str] = None) -> str:
    from api.core.access import require_roles
    u = require_roles(request, roles)["username"]
    if cap:
        web.require(request, cap)
    return u


@router.get("/api/v1/oms/status")
async def oms_status(request: Request, verify: bool = False):
    """Execution modes and what each adapter can do; `verify=true` runs the broker-paper account check."""
    from api.oms import modes, service
    web.require(request, "view_book")
    st = await _t(modes.status, verify)
    await _t(service.init_db)
    st["counts"] = {v: len(await _t(service.list_orders, v)) for v in ("working", "unsettled", "rejected")}
    return st


@router.get("/api/v1/oms/instrument/{symbol}")
async def oms_instrument(symbol: str, request: Request, mode: Optional[str] = None):
    """The ticket's instrument record: contract identity, execution support per mode, and the quote with its status
    (bid / ask only when a provider supplied them)."""
    from api.oms import instruments, modes, quotes
    web.require(request, "view_book")
    rec = await _t(instruments.identify, symbol)
    q = await _t(quotes.live_quote, symbol)
    m = mode or modes.configured_mode()
    try:
        rules = await _t(modes.adapter_for(m).asset_rules, rec) if m in modes.available_modes() else {"available": False, "reason": "mode refused"}
    except Exception as e:                                                     # noqa: BLE001 — reported, not guessed
        rules = {"available": False, "reason": f"{type(e).__name__}: {e}"}
    if rules.get("available") and q.get("last"):
        rules["tick_at_last"] = instruments.tick_for(rules, float(q["last"]))
    return {"instrument": rec, "quote": q, "rules": rules,
            "execution_support": {k: instruments.execution_support(rec, k) or "supported" for k in modes.available_modes()},
            "mode": m}


@router.get("/api/v1/oms/orders")
async def oms_orders(request: Request, view: Optional[str] = Query(None, pattern="^(working|unsettled|executions|rejected|terminal)$"),
                     limit: int = 200):
    """Order intents (newest first): working, unsettled (submitting / submission_unknown), with executions, rejected,
    terminal, or all."""
    from api.oms import service
    web.require(request, "view_book")
    return {"orders": await _t(lambda: service.list_orders(view, None, limit))}


@router.get("/api/v1/oms/orders/{oms_id}")
async def oms_order(oms_id: int, request: Request):
    """One intent with its full state history and executions."""
    from api.oms import service
    web.require(request, "view_book")
    o = await _t(service.get, oms_id)
    if not o:
        raise HTTPException(404, "order not found")
    return {"order": o, "events": await _t(service.events, oms_id), "executions": await _t(service.executions, oms_id)}


@router.get("/api/v1/oms/executions")
async def oms_executions(request: Request, limit: int = Query(300, ge=1, le=5000),
                         symbol: Optional[str] = Query(None, max_length=64),
                         side: Optional[str] = Query(None, pattern="^(BUY|SELL)$"),
                         before: Optional[int] = Query(None, gt=0), start: Optional[date] = None, end: Optional[date] = None):
    """Every execution (fills, busts, corrections), newest first."""
    from api.oms import service
    web.require(request, "view_book")
    if start and end and start > end:
        raise HTTPException(422, "Start date must be on or before the end date.")
    rows = await _t(lambda: service.executions(None, limit + 1, symbol=symbol.strip().upper() if symbol else None,
                                              side=side, before=before, start=start, end=end))
    return {"executions": rows[:limit], "next_before": rows[limit - 1]["id"] if len(rows) > limit else None}


@router.post("/api/v1/oms/orders/{oms_id}/cancel")
async def oms_cancel(oms_id: int, request: Request):
    """Request cancellation. The answer is the order's state: `cancel_pending` until the adapter confirms."""
    from api import audit_store
    from api.oms import adapters, modes, service
    user = _user(request, {"pm"}, "execute_orders")
    o = await _t(service.get, oms_id)
    if not o:
        raise HTTPException(404, "order not found")
    try:
        r = await _t(lambda: service.request_cancel(oms_id, modes.adapter_for(o["execution_mode"]), user))
    except (ValueError, adapters.Unavailable) as e:
        raise HTTPException(409, str(e))
    await _t(lambda: audit_store.add_decision("order_cancel_requested", f"Cancel requested for OMS order {oms_id} "
                                              f"({o['client_order_id']}): now {r['state']}", user=user,
                                              target=f"oms:{oms_id}"))
    return {"order": r, "confirmed": r["state"] == "cancelled"}


@router.post("/api/v1/oms/reconcile")
async def oms_reconcile(request: Request, oms_id: Optional[int] = None):
    """Reconcile one order (or every unsettled / working order) with its adapter."""
    from api.oms import adapters, modes, service
    user = _user(request, {"pm", "risk"})
    if oms_id is not None:
        o = await _t(service.get, oms_id)
        if not o:
            raise HTTPException(404, "order not found")
        try:
            return {"order": await _t(lambda: service.reconcile(oms_id, modes.adapter_for(o["execution_mode"]), user))}
        except adapters.Unavailable as e:
            raise HTTPException(503, str(e))
    return await _t(lambda: service.reconcile_all(modes.adapter_for, user))


class BustIn(BaseModel):
    """A broker bust or price correction of one execution."""
    exec_id: str
    reason: str = Field(..., min_length=3)
    corrected_price: Optional[float] = None


@router.post("/api/v1/oms/orders/{oms_id}/bust")
async def oms_bust(oms_id: int, body: BustIn, request: Request):
    """Record a broker bust / correction as explicit reversing (and re-booking) entries."""
    from api import audit_store
    from api.oms import service
    user = _user(request, {"risk", "pm"}, "reconcile")
    try:
        r = await _t(lambda: service.bust(oms_id, body.exec_id, user, body.reason, body.corrected_price))
    except ValueError as e:
        raise HTTPException(409, str(e))
    await _t(lambda: audit_store.add_decision("execution_busted", f"OMS order {oms_id} execution {body.exec_id} busted"
                                              + (f", corrected to {body.corrected_price:g}" if body.corrected_price else "")
                                              + f": {body.reason}", user=user, target=f"oms:{oms_id}"))
    return {"order": r}


@router.post("/api/v1/oms/cancel-all")
async def oms_cancel_all(request: Request):
    """Request cancellation of every working order. Requests only — each order reports cancel_pending until confirmed.
    Positions are untouched (flattening is a separate, approved action)."""
    from api.oms import service
    return await _t(service.cancel_all, _user(request, {"pm", "risk"}))


class FlattenIn(BaseModel):
    """Stage closing orders for a book (they go through approval like any order)."""
    book: str = Field(..., max_length=60)
    note: Optional[str] = None


@router.post("/api/v1/oms/flatten/stage")
async def oms_flatten_stage(body: FlattenIn, request: Request):
    """Stage one closing market order per position in `book` as Proposed orders. Nothing is executed: each needs
    four-eyes approval and an explicit execute. Working orders in the book are reported, not cancelled."""
    from api import audit_store, blotter_store, portfolio_store
    from api.oms import service
    user = _user(request, {"pm", "risk"}, "propose_orders")
    pos = await _t(portfolio_store.list_positions, body.book)
    net: Dict[str, float] = {}
    for p in pos:
        net[str(p["symbol"]).upper()] = net.get(str(p["symbol"]).upper(), 0.0) + float(p["quantity"] or 0)
    staged = []
    for sym, q in sorted(net.items()):
        if abs(q) < 1e-9:
            continue
        side = "SELL" if q > 0 else "BUY"
        idea = await _t(lambda: portfolio_store.add_trade_idea({
            "symbol": sym, "direction": "SHORT" if q > 0 else "LONG", "thesis": f"Flatten {body.book}: {side} {abs(q):g} {sym}",
            "conviction": "HIGH", "rationale": body.note or "Flatten (staged)", "suggested_size": abs(q), "book": body.book,
            "allow_duplicate": True}, user))
        await _t(lambda: blotter_store.set_order_fields(idea["id"], side=side, quantity=abs(q), order_type="market",
                                                        tif="day", session="regular"))
        staged.append({"order_id": idea["id"], "symbol": sym, "side": side, "quantity": abs(q)})
    working = [o for o in await _t(service.list_orders, "working") if o["book"] == body.book]
    await _t(lambda: audit_store.add_decision("flatten_staged", f"Flatten staged for {body.book}: {len(staged)} order(s) "
                                              "awaiting approval", user=user, target=f"book:{body.book}", after_state=staged))
    return {"staged": staged, "working_orders_in_book": [{"id": o["id"], "symbol": o["symbol"], "state": o["state"]}
                                                         for o in working],
            "note": "Staged for approval only — nothing was executed or cancelled."}


# ── historical replay (separate simulated account; api/oms/replay.py) ────────
class ReplayIn(BaseModel):
    """A replay session: the bars, where the clock starts and the explicit cost model."""
    symbol: str
    interval: str = Field("1d", pattern="^(1d|1wk|1h|15m|5m)$")
    period: str = "2y"
    start_index: Optional[int] = None    # default: one third into the bars
    cash: float = Field(100_000.0, gt=0)
    half_spread_bps: float = Field(2.0, ge=0)
    slippage_bps: float = Field(1.0, ge=0)
    fee_bps: float = Field(0.5, ge=0)
    fee_per_order: float = Field(0.0, ge=0)


class ReplayActIn(BaseModel):
    """One replay action: step n bars, place an order, or cancel one."""
    a: str = Field(..., pattern="^(step|place|cancel)$")
    n: Optional[int] = Field(None, ge=1, le=500)
    side: Optional[str] = None
    quantity: Optional[float] = None
    type: Optional[str] = None
    limit: Optional[float] = None
    stop: Optional[float] = None
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    id: Optional[int] = None


@router.post("/api/v1/replay")
async def replay_create(body: ReplayIn, request: Request):
    """Start a replay session on historical bars. Its account is simulated and separate from the fund's books."""
    from api.market_bars import bars
    from api.oms import replay
    user = _user(request, {"pm", "quant", "analyst", "risk"})
    try:
        b = await _t(lambda: bars(body.symbol, body.interval, body.period))
    except (ValueError, LookupError) as e:
        raise HTTPException(400, str(e))
    rows = [{k: x[k] for k in ("t", "o", "h", "l", "c", "v")} for x in b["bars"]]
    start = body.start_index if body.start_index is not None else len(rows) // 3
    try:
        return await _t(lambda: replay.create(user, b["symbol"], rows, body.interval, bool(b.get("adjusted")), start,
                                              replay.Params(body.cash, body.half_spread_bps, body.slippage_bps,
                                                            body.fee_bps, body.fee_per_order)))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/v1/replay/{sid}")
async def replay_get(sid: int, request: Request):
    """A replay session rebuilt from its action log (bars up to the cursor only)."""
    from api.oms import replay
    _user(request, {"pm", "quant", "analyst", "risk"})
    try:
        row, r = await _t(replay.load, sid)
    except KeyError:
        raise HTTPException(404, "replay session not found")
    return replay.view(sid, r, row)


@router.post("/api/v1/replay/{sid}/act")
async def replay_act(sid: int, body: ReplayActIn, request: Request):
    """Step the replay clock, or place / cancel a replay order (never a real or broker order)."""
    from api.oms import replay
    _user(request, {"pm", "quant", "analyst", "risk"})
    try:
        return await _t(lambda: replay.act(sid, body.model_dump(exclude_none=True)))
    except KeyError:
        raise HTTPException(404, "replay session not found")
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


# ── test fixture broker controls (only with OMS_FIXTURE_BROKER=1; api/oms/fixture.py) ─────────────────────────────────
class FixtureIn(BaseModel):
    """Fixture control: fill a quantity at a price, set a raw status, or arm 'lose the next response' / 'refuse next'."""
    quantity: Optional[float] = Field(None, gt=0)
    price: Optional[float] = Field(None, gt=0)
    status: Optional[str] = Field(None, pattern="^(new|accepted|partially_filled|filled|pending_cancel|canceled|expired|rejected)$")
    lose_next_response: Optional[bool] = None
    refuse_next: Optional[bool] = None


def _fixture_on():
    from api.oms import fixture
    if not fixture.enabled():
        raise HTTPException(404, "the test fixture broker is not enabled on this server")
    return fixture


@router.get("/api/v1/oms/fixture")
async def fixture_state(request: Request):
    """The fixture broker's own book and armed controls (TEST FIXTURE)."""
    fx = _fixture_on()
    web.require(request, "view_book")
    return {"orders": await _t(fx.orders), "lose_next_response": await _t(fx.control, "lose_next_response") == "1",
            "refuse_next": await _t(fx.control, "refuse_next") == "1", "label": "TEST FIXTURE BROKER"}


@router.post("/api/v1/oms/fixture/control")
async def fixture_control(body: FixtureIn, request: Request):
    fx = _fixture_on()
    _user(request, {"pm", "risk"})
    if body.lose_next_response is not None:
        await _t(fx.control, "lose_next_response", "1" if body.lose_next_response else "0")
    if body.refuse_next is not None:
        await _t(fx.control, "refuse_next", "1" if body.refuse_next else "0")
    return await fixture_state(request)


@router.post("/api/v1/oms/fixture/orders/{coid}")
async def fixture_order(coid: str, body: FixtureIn, request: Request):
    """Drive one fixture order: a fill (quantity + price) and/or a raw status (e.g. canceled to confirm a cancel)."""
    fx = _fixture_on()
    _user(request, {"pm", "risk"})
    try:
        if body.quantity:
            if not body.price:
                raise HTTPException(400, "a fill needs a price")
            await _t(fx.fill, coid, body.quantity, body.price)
        if body.status:
            await _t(fx.set_status, coid, body.status)
    except KeyError as e:
        raise HTTPException(404, str(e))
    return await fixture_state(request)


# ── Multi-Asset EMS Controls (Algo Validation, Short-Locate, Block Allocation, Intraday TCA) ──
@router.post("/api/v1/oms/algo-validate")
async def oms_algo_validate(payload: Dict[str, Any], request: Request):
    """Validate parameterized execution algo (TWAP, VWAP, POV, IS) and return FIX-style tags."""
    from api.oms.multi_asset_ems import AlgoSpec
    _user(request, {"admin", "pm", "risk"})
    spec = AlgoSpec(
        algorithm=str(payload.get("algorithm") or ""),
        start_time=payload.get("start_time"),
        end_time=payload.get("end_time"),
        max_participation=payload.get("max_participation"),
        urgency=str(payload.get("urgency") or "neutral"),
        limit_price=payload.get("limit_price"),
    )
    errs = spec.validate()
    if errs:
        return {"valid": False, "errors": errs}
    return {"valid": True, "errors": [], "fix_tags": spec.to_fix_tags()}


@router.post("/api/v1/oms/short-locate")
async def oms_short_locate(payload: Dict[str, Any], request: Request):
    """Run Reg SHO / PB fail-closed short-sale locate verification for an equity/ETF sell order."""
    from api.oms.multi_asset_ems import verify_short_locate
    _user(request, {"admin", "pm", "risk"})
    try:
        return verify_short_locate(
            symbol=str(payload["symbol"]),
            side=str(payload.get("side") or "SELL"),
            quantity=float(payload["quantity"]),
            current_qty=float(payload.get("current_qty") or 0.0),
            asset_class=str(payload.get("asset_class") or "equity"),
            account=str(payload.get("account") or "default"),
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/oms/block-allocate")
async def oms_block_allocate(payload: Dict[str, Any], request: Request):
    """Allocate a block fill across multiple books/sleeves conserving exact quantity and average fill price."""
    from api.oms.multi_asset_ems import allocate_block_fill
    _user(request, {"admin", "pm", "risk"})
    try:
        return allocate_block_fill(
            filled_qty=float(payload["filled_qty"]),
            avg_fill_price=float(payload["avg_fill_price"]),
            book_targets=payload["book_targets"],
            lot_size=float(payload.get("lot_size") or 1.0),
            method=str(payload.get("method") or "pro_rata"),
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/oms/tca-analyze")
async def oms_tca_analyze(payload: Dict[str, Any], request: Request):
    """Compute intraday implementation shortfall, arrival/VWAP/TWAP slippage, and post-trade markouts."""
    from api.oms.multi_asset_ems import intraday_tca
    _user(request, {"admin", "pm", "risk"})
    try:
        return intraday_tca(
            side=str(payload["side"]),
            fill_price=float(payload["fill_price"]),
            quantity=float(payload["quantity"]),
            arrival_price=float(payload["arrival_price"]),
            interval_vwap=payload.get("interval_vwap"),
            interval_twap=payload.get("interval_twap"),
            markout_prices=payload.get("markout_prices"),
            explicit_fees=float(payload.get("explicit_fees") or 0.0),
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
