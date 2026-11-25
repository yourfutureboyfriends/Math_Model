"""The Excel connection: personal API keys (managed in the app, signed in) and read-only data for the Excel add-in's
custom functions (authenticated by the key in the X-MT-Key header). Every data route answers with `values`, a table
(first row = headers) that Excel spills into cells, plus `as_of` and `source`.

  /api/xl/v1/field      fields for symbols (price, change_pct, pe, market_cap … — the data grid's catalogue)   like BDP
  /api/xl/v1/history    daily / weekly / monthly OHLCV between two dates                                       like BDH
  /api/xl/v1/series     a FRED series (macro data) from a date
  /api/xl/v1/positions  the key's fund: positions with value and P&L
  /api/xl/v1/pnl        the key's fund: today's P&L explained by position
  /api/xl/v1/risk       the key's fund: factor risk model, by factor
  /api/xl/v1/basket     a saved custom basket's index levels
"""
import asyncio
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["excel"])


# ── keys (signed in, in the app) ──────────────────────────────────────────
class KeyIn(BaseModel):
    """A name for the key, e.g. 'MacBook Excel'."""
    name: str = Field("Excel", max_length=60)


def _member(request: Request) -> dict:
    from api.core.access import require_roles
    return require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})


@router.get("/api/v1/xl-keys")
async def xl_keys_list(request: Request):
    """Your Excel API keys (fingerprints only)."""
    from api import xl_keys
    u = _member(request)
    return {"keys": await asyncio.to_thread(xl_keys.list_for, u["username"])}


@router.post("/api/v1/xl-keys")
async def xl_keys_create(body: KeyIn, request: Request):
    """A new read-only key for you in the current fund — shown once."""
    from api import funds, xl_keys
    u = _member(request)
    try:
        return await asyncio.to_thread(xl_keys.create, u["username"], funds.current(), body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/v1/xl-keys/{kid}")
async def xl_keys_revoke(kid: int, request: Request):
    from api import xl_keys
    u = _member(request)
    try:
        await asyncio.to_thread(xl_keys.revoke, u["username"], kid)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"revoked": kid}


# ── data for Excel (by key) ───────────────────────────────────────────────
async def _key(key: Optional[str]) -> Dict[str, Any]:
    from api import xl_keys
    try:
        return await asyncio.to_thread(xl_keys.verify, key)
    except PermissionError as e:
        raise HTTPException(401, str(e))
    except OverflowError as e:
        raise HTTPException(429, str(e))


async def _fund_call(who: Dict[str, Any], fn, *a, timeout: float = 240):
    """Run fn inside the key's fund (a thread inherits the context var set around it)."""
    from api import funds
    tok = funds.CURRENT.set(who["fund"])
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *a), timeout=timeout)
    finally:
        funds.CURRENT.reset(tok)


def _out(values: List[List[Any]], source: str) -> Dict[str, Any]:
    return {"values": values, "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": source}


def _symbols(s: str, cap: int) -> List[str]:
    out = [x.strip().upper() for x in (s or "").replace(";", ",").split(",") if x.strip()]
    if not out:
        raise HTTPException(400, "Give at least one symbol.")
    return out[:cap]


@router.get("/api/xl/v1/field")
async def xl_field(symbols: str = Query(..., max_length=2000), fields: str = Query("price", max_length=500),
                   x_mt_key: Optional[str] = Header(None)):
    """Fields for symbols: one row per symbol, one column per field (names as in the data grid: price, change_pct,
    market_cap, pe, forward_pe, div_yield, beta, eps, revenue, op_margin, sector, name …)."""
    from api.marketdata import workbench
    await _key(x_mt_key)
    syms = _symbols(symbols, 100)
    flds = [f.strip() for f in fields.split(",") if f.strip()][:30]
    bad = [f for f in flds if f not in workbench.FIELDS]
    if bad:
        raise HTTPException(400, f"Unknown field(s) {', '.join(bad)}; available: {', '.join(workbench.FIELDS)}")
    g = await asyncio.wait_for(asyncio.to_thread(workbench.data_grid, syms, flds), timeout=120)
    by = {r["symbol"]: r for r in g["rows"]}
    return _out([["symbol"] + flds] + [[s] + [by.get(s, {}).get(f) for f in flds] for s in syms], g.get("source", "Yahoo Finance"))


@router.get("/api/xl/v1/history")
async def xl_history(symbol: str = Query(..., max_length=20), start: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
                     end: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), fields: str = Query("close", max_length=60),
                     interval: str = Query("1d", pattern="^(1d|1wk|1mo)$"), x_mt_key: Optional[str] = Header(None)):
    """Price history between two dates, oldest first: date plus the fields asked (open, high, low, close, volume)."""
    from api import market_bars as mb
    await _key(x_mt_key)
    want = [f.strip().lower() for f in fields.split(",") if f.strip()]
    keymap = {"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"}
    if not want or any(f not in keymap for f in want):
        raise HTTPException(400, "fields: any of open, high, low, close, volume")
    try:
        b = await asyncio.wait_for(asyncio.to_thread(mb.bars, symbol.strip().upper(), interval, "1y", start, end or date.today().isoformat(), 0), timeout=120)
    except (ValueError, LookupError) as e:
        raise HTTPException(404, str(e))
    return _out([["date"] + want] + [[x["t"][:10]] + [x[keymap[f]] for f in want] for x in b["bars"]], b.get("source", "Yahoo Finance"))


@router.get("/api/xl/v1/series")
async def xl_series(id: str = Query(..., pattern=r"^[A-Za-z0-9_]{2,40}$"), start: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                    x_mt_key: Optional[str] = Header(None)):
    """A FRED series (e.g. CPIAUCSL, UNRATE, DGS10) from `start`, oldest first."""
    from api.handlers.macro_inputs import _fetch_fred_history_sync
    await _key(x_mt_key)
    try:
        ds = await asyncio.wait_for(asyncio.to_thread(_fetch_fred_history_sync, id.upper(), 365 * 40), timeout=60)
    except Exception as e:                                                     # noqa: BLE001
        raise HTTPException(404, f"No data for {id}: {str(e)[:120]}")
    rows = [[d[:10], v] for d, v in zip(ds.dates, ds.values) if v is not None and (not start or d[:10] >= start)]
    return _out([["date", id.upper()]] + rows, "FRED (St. Louis Fed)")


@router.get("/api/xl/v1/positions")
async def xl_positions(x_mt_key: Optional[str] = Header(None)):
    """The key's fund: positions with quantity, cost, price, value and unrealised P&L in the base currency."""
    from api import portfolio_store
    from api.routers import book
    who = await _key(x_mt_key)
    from api import funds
    tok = funds.CURRENT.set(who["fund"])
    try:
        raw = await asyncio.to_thread(portfolio_store.list_positions, None)
        e = await book._enrich_positions(raw) if raw else {"positions": [], "currency": None}
    finally:
        funds.CURRENT.reset(tok)
    cols = ["symbol", "book", "asset_class", "quantity", "avg_cost", "current_price", "market_value", "unrealized_pnl", "weight"]
    return _out([cols] + [[p.get(c) for c in cols] for p in e["positions"]], f"This fund's book, valued in {e.get('currency') or 'base currency'}")


@router.get("/api/xl/v1/pnl")
async def xl_pnl(x_mt_key: Optional[str] = Header(None)):
    """The key's fund: today's P&L explained, one row per position."""
    from api import fund_store, pnl_explain, portfolio_store
    from api.routers import book
    from api import funds
    who = await _key(x_mt_key)
    tok = funds.CURRENT.set(who["fund"])
    try:
        raw = await asyncio.to_thread(portfolio_store.list_positions, None)
        e = await book._enrich_positions(raw) if raw else {"positions": []}
        st = await asyncio.to_thread(fund_store.get_settings)
        hist = await asyncio.to_thread(fund_store.nav_history)
        nav = (hist[-1]["nav"] if hist else None) or st.get("capital")
        o = await asyncio.wait_for(asyncio.to_thread(pnl_explain.explain, e.get("positions") or [], (st.get("base_currency") or "USD").upper(), nav), timeout=240)
    finally:
        funds.CURRENT.reset(tok)
    cols = ["symbol", "book", "move", "pnl", "pnl_bps", "market", "sector", "specific", "fx_pnl"]
    return _out([cols] + [[r.get(c) for c in cols] for r in o.get("rows") or []], "Today's P&L explained (live quotes)")


@router.get("/api/xl/v1/risk")
async def xl_risk(x_mt_key: Optional[str] = Header(None)):
    """The key's fund: the factor risk model, one row per factor."""
    from api import factor_risk_model, fund_store, portfolio_store
    from api.routers import book
    from api import funds
    who = await _key(x_mt_key)
    tok = funds.CURRENT.set(who["fund"])
    try:
        raw = await asyncio.to_thread(portfolio_store.list_positions, None)
        e = await book._enrich_positions(raw) if raw else {"positions": []}
        hist = await asyncio.to_thread(fund_store.nav_history)
        st = await asyncio.to_thread(fund_store.get_settings)
        nav = (hist[-1]["nav"] if hist else None) or st.get("capital")
        o = await asyncio.wait_for(asyncio.to_thread(factor_risk_model.run, e.get("positions") or [], nav), timeout=300)
    finally:
        funds.CURRENT.reset(tok)
    if not o.get("available"):
        return _out([["note"], [o.get("reason")]], "Factor risk model")
    cols = ["factor", "label", "exposure", "exposure_pct_nav", "vol_annual", "contribution", "stress_alone", "stress_correlated"]
    return _out([cols] + [[f.get(c) for c in cols] for f in o["factors"]], "Factor risk model")


@router.get("/api/xl/v1/basket")
async def xl_basket(id: int = Query(..., ge=1), period: str = Query("1y", pattern="^(1y|2y|3y|5y|10y)$"), x_mt_key: Optional[str] = Header(None)):
    """A saved basket of the key's fund: its index level (and benchmark) by day."""
    from api import baskets
    from api.marketdata import basket_index
    who = await _key(x_mt_key)
    try:
        b = await _fund_call(who, baskets.get, id, who["username"])
    except LookupError as e:
        raise HTTPException(404, str(e))
    r = await asyncio.wait_for(asyncio.to_thread(basket_index.compute, b["definition"], period), timeout=180)
    return _out([["date", b["name"], r["definition"].get("benchmark") or "benchmark"]] + [[p["date"], p["level"], p["benchmark"]] for p in r["series"]],
                f"Custom basket {b['name']}")
