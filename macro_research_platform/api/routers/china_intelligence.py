"""China intelligence shares the verified workflow account/fund scope."""
from typing import Literal
from fastapi import APIRouter, Request, Query, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, ConfigDict
from api.routers.workflows import scope, call
from api.workflows import china_intelligence as I
from api.marketdata import china_transport as C, china_context as X
from api.routers.marketdata import _run

router=APIRouter(prefix='/api/v1/mkt/tracking/china',tags=['china-intelligence'])


@router.get('/intelligence')
async def intelligence(request:Request):
    fund,owner=scope(request);result=await call(I.state,fund,owner)
    try:
        from api.routers.book import portfolio_positions_v1
        book=await portfolio_positions_v1();positions={r['symbol'].upper():r for r in book.get('positions',[])}
        for row in result['exposures']:
            symbol=row['payload']['symbol'];p=positions.get(symbol)
            row['held']=p is not None;row['known_invested_weight']=(p or {}).get('weight_pct')
        result['portfolio_note']='Holdings matched by exact instrument symbol; invested weights are not NAV weights. Disclosure estimates are not portfolio risk attribution.'
    except Exception:
        result['portfolio_note']='Current holdings unavailable; portfolio relevance remains unknown.'
    return result


@router.post('/capture')
async def capture(request:Request):
    fund,owner=scope(request);data=await _run(C.dashboard,timeout=120)
    return await call(I.capture,fund,owner,{**data,'_terms_registry':X.registry()})


class Exposure(BaseModel):
    model_config=ConfigDict(extra='forbid')
    symbol:str=Field(min_length=1,max_length=64,pattern=r'^[A-Za-z0-9.^=_-]+$')
    entity:str=Field(min_length=2,max_length=120)
    effective_date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    basis:Literal['qualitative','revenue_share','supply_share']='qualitative'
    share:float|None=Field(None,gt=0,le=1,allow_inf_nan=False)
    source_url:str=Field(min_length=8,max_length=2000)
    reasoning:str=Field(min_length=10,max_length=5000)
    case_id:str|None=Field(None,max_length=128)
    release_id:str|None=Field(None,max_length=128)


@router.post('/exposures')
async def exposure(body:Exposure,request:Request):
    fund,owner=scope(request)
    return await call(I.exposure,fund,owner,body.model_dump())


@router.get('/attachment')
async def attachment(request:Request,record_id:str=Query(...,max_length=128),version:int|None=Query(None,ge=1)):
    fund,owner=scope(request)
    from api.workflows import workbench
    row=await call(workbench.record_at_version,fund,owner,record_id,version)
    if row['payload'].get('kind')!='china_release':raise HTTPException(422,'Not a captured China release')
    from api.marketdata import china_archive
    raw=await call(china_archive.read,row['payload']['payload'].get('sha256'))
    pdf=raw.startswith(b'%PDF');suffix='pdf' if pdf else 'xlsx'
    return Response(raw,media_type='application/pdf' if pdf else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':f'attachment; filename="china-source.{suffix}"','X-Content-Type-Options':'nosniff'})


@router.get('/pmi')
async def pmi(request:Request):
    scope(request);return await _run(X.pmi,timeout=55)


@router.get('/news')
async def news(request:Request,language:Literal['english','chinese']='english'):
    scope(request);return await _run(X.news,language,timeout=35)


@router.get('/registry')
async def registry(request:Request):
    scope(request);return X.registry()


@router.get('/holiday')
async def holiday(request:Request):
    scope(request)
    from api.marketdata.china_holiday import activity
    return await _run(activity,timeout=55)
