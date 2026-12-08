"""Market data endpoints (rates, FX, commodities, prices)."""
from fastapi import APIRouter, Query, Request
from typing import Dict, Any
import logging

from api.schemas.models import (
    RatesData,
)
from api.utils.cache import ttl_cache

logger = logging.getLogger(__name__)
router = APIRouter(tags=["market"])


@router.get("/api/rates", response_model=RatesData)
@ttl_cache(120, offload=True)
async def get_rates() -> RatesData:
    """Get interest rates data."""
    from api.handlers.market_handler import get_rates_data
    return await get_rates_data()


@router.get("/api/fx")
async def get_fx() -> Dict[str, Any]:
    """Get FX data."""
    from api.handlers.market_handler import get_fx_data
    return await get_fx_data()


@router.get("/api/commodities")
async def get_commodities() -> Dict[str, Any]:
    """Get commodities data with macro signals."""
    from api.handlers.market_handler import get_commodities_data
    return await get_commodities_data()


@router.get("/api/prices")
async def get_prices() -> Dict[str, Any]:
    """Get current prices for key assets."""
    from api.handlers.market_handler import get_prices_data
    return await get_prices_data()


@router.get("/api/market")
@ttl_cache(120, offload=True)
async def get_market_overview() -> Dict[str, Any]:
    """Consolidated market overview: rates, FX, commodities, prices."""
    from api.handlers.market_handler import get_rates_data, get_fx_data, get_commodities_data, get_prices_data
    import asyncio
    rates, fx, commodities, prices = await asyncio.gather(
        get_rates_data(), get_fx_data(), get_commodities_data(), get_prices_data()
    )
    return {"rates": rates, "fx": fx, "commodities": commodities, "prices": prices}


@router.get("/api/v1/market/bars")
async def market_bars(symbol: str, request: Request, interval: str = "1d", period: str = "1y",
                      start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                      warmup: int = Query(0, ge=0, le=400)):
    """OHLCV bars for the interactive chart — interval 5m/15m/1h/1d/1wk/1mo, period 1d…max. "BSKT-<id>" draws a saved
    custom basket of the requester's fund (daily, signed in)."""
    import asyncio as _asyncio
    from fastapi import HTTPException as _HTTPException
    from api import market_bars as mb
    if symbol.strip().upper().startswith("BSKT-"):
        if interval != "1d" or start:
            raise _HTTPException(400, {"message": "A basket is a daily index: use the 1d interval and a preset period.",
                                       "allowed_periods": ["1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"]})
        from api.routers.baskets import basket_history
        h = await basket_history(symbol, period if period in ("1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "max") else "1y", request)
        rows = h["rows"][::-1]
        return {"symbol": h["symbol"], "interval": "1d", "period": period, "intraday": False, "currency": None, "first_visible": 0,
                "timezone": None, "bars": [{"t": r["date"], "o": r["close"], "h": r["close"], "l": r["close"], "c": r["close"], "v": 0} for r in rows],
                "allowed_periods": ["1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"], "adjusted": True,
                "price_basis": f"custom basket index ({h['name']}), base 100", "session": "regular", "source": h["source"]}
    try:
        return await _asyncio.to_thread(mb.bars, symbol, interval, period, start, end, warmup)
    except ValueError as e:
        raise _HTTPException(400, {"message": str(e), "allowed_periods": mb.allowed_periods(interval)})
    except LookupError as e:
        raise _HTTPException(404, str(e))


@router.get("/api/market/summary")
async def market_summary() -> Dict[str, Any]:
    """Breadth across the tracked symbols — advancers, decliners, average move, cache
    freshness — and whether the US cash session is open right now."""
    from api.services.price_service import price_service
    summary = price_service.get_market_summary()
    market_open = price_service.is_market_open_hours()
    if "error" in summary:
        return {"available": False, "reason": summary["error"], "market_open": market_open}
    return {"available": True, **summary, "market_open": market_open}


@router.get("/api/market/{symbol}/analytics")
async def market_symbol_analytics(symbol: str, period: str = "1y") -> Dict[str, Any]:
    """Where the last close sits in its own history: the percentile of the period's range,
    and annualized realized volatility from daily percentage changes.

    The percentile is measured against the price the repository currently tracks, so it is
    null for a symbol outside that tracked set — reported as such rather than guessed from
    the last bar, which would silently mix two price sources."""
    import asyncio as _asyncio
    from fastapi import HTTPException as _HTTPException
    from api import market_bars as mb
    from api.services.price_service import price_service

    try:
        data = await _asyncio.to_thread(mb.bars, symbol, "1d", period, None, None, 0)
    except ValueError as e:
        raise _HTTPException(400, {"message": str(e), "allowed_periods": mb.allowed_periods("1d")})
    except LookupError as e:
        raise _HTTPException(404, str(e))

    closes = [b["c"] for b in data["bars"] if b.get("c") is not None]
    changes = [
        (closes[i] / closes[i - 1] - 1.0) * 100.0
        for i in range(1, len(closes))
        if closes[i - 1]
    ]
    percentile = price_service.calculate_percentile(data["symbol"], closes)
    volatility = price_service.calculate_volatility(changes)
    return {
        "symbol": data["symbol"],
        "period": data["period"],
        "currency": data["currency"],
        "bars": len(closes),
        "last_close": closes[-1] if closes else None,
        "percentile_in_range": round(percentile, 2) if percentile is not None else None,
        "percentile_basis": "tracked_price" if percentile is not None else "symbol not tracked by the price repository",
        "realized_volatility_pct": round(volatility, 2) if volatility is not None else None,
        "annualized": True,
    }
