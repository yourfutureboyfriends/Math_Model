"""Quant Lab (build/backtest your own systematic strategies), the Quant Trader (paper-trades
deployed strategies) and the Macro Trader (paper-trades the macro model) — api/quant,
api/macro_trader."""
import asyncio
import logging
import math
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from api.core import web

logger = logging.getLogger(__name__)

router = APIRouter(tags=["quant"])
_results: "OrderedDict[tuple, tuple]" = OrderedDict()
_RESULT_TTL = 1800
_sem = asyncio.Semaphore(2)               # at most two heavy jobs at once (backtests, trader books, library runs)
_sem_fast = asyncio.Semaphore(4)          # interactive Code Lab requests: never queued behind the heavy ones


class SpecIn(BaseModel):
    """A strategy specification for the visual builder."""
    spec: Dict[str, Any]
    strategy_id: Optional[int] = None


class SweepIn(BaseModel):
    """A parameter sweep: the specification and the grid."""
    spec: Dict[str, Any]
    params: Dict[str, List[float]]
    strategy_id: Optional[int] = None


class CombineIn(BaseModel):
    """Strategies to combine into one portfolio, with weights or a method."""
    members: List[Dict[str, Any]]          # [{"strategy_id": 3} | {"template": "id"} | {"spec": {...}}]
    method: str = "erc"


class SaveIn(BaseModel):
    """A strategy to save."""
    spec: Dict[str, Any]
    template: Optional[str] = None


class DeployIn(BaseModel):
    """A paper deployment: specification or saved strategy, capital, book and (in a governed fund) the model."""
    spec: Optional[Dict[str, Any]] = None
    strategy_id: Optional[int] = None
    template: Optional[str] = None
    capital: float = 1_000_000.0
    book: Optional[str] = None          # macro | fundamental | technical — checked against what the strategy trades
    model_id: Optional[int] = None      # governed fund: the model (G2+) this paper deployment shadow-trades
    result_id: Optional[int] = None     # the stored Code Lab result the decision to deploy was based on (protected)


class ExprIn(BaseModel):
    """An expression to check."""
    formula: str


def _user(request: Request, roles=("pm", "quant", "analyst", "risk")) -> Dict[str, Any]:
    from api.core.access import require_roles
    return require_roles(request, set(roles))


def _spec_error(e: Exception):
    raise HTTPException(400, str(e))


async def _bt(fn, *a, _timeout: float = 240, _fast: bool = False, **k):
    async with (_sem_fast if _fast else _sem):
        return await asyncio.wait_for(asyncio.to_thread(fn, *a, **k), timeout=_timeout)


# ── Quant Lab ────────────────────────────────────────────────────────────────
@router.get("/api/v1/quant/meta")
async def quant_meta():
    """What the strategy builder offers: signals, universes, filters, weighting methods."""
    from api.quant import data, engine, expr, templates, trader
    return {"functions": expr.catalogue(),
            "universes": [{"id": k, "label": v["label"], "symbols": v["symbols"], "note": v["note"],
                           "survivorship": bool(v.get("survivorship"))} for k, v in data.PRESETS.items()],
            "templates": [{**{k: t[k] for k in ("id", "name", "family", "description", "evidence", "citation", "spec")},
                           "book": trader.classify(t["spec"])} for t in templates.TEMPLATES],
            "research": templates.RESEARCH_NOTES,
            "options": {"selection": engine.SELECTION_MODES, "weighting": engine.WEIGHTINGS,
                        "rebalance": engine.REBALANCE, "execution": engine.EXECUTION},
            "limits": {"max_symbols": data.MAX_SYMBOLS, "max_sweep": 36}}


@router.post("/api/v1/quant/validate")
async def quant_validate(body: ExprIn):
    """Check a strategy specification without running it."""
    from api.quant import expr
    try:
        expr.parse(body.formula)
        return {"ok": True}
    except expr.ExprError as e:
        return {"ok": False, "error": str(e)}


@router.post("/api/v1/quant/backtest")
async def quant_backtest(body: SpecIn, request: Request):
    """Backtest a strategy specification (net of costs)."""
    from api.quant import backtest, engine, store
    user = _user(request)["username"]
    try:
        spec = engine.normalize(body.spec)
    except engine.SpecError as e:
        _spec_error(e)
    h = engine.spec_hash(spec)
    n, sharpes = await asyncio.to_thread(store.trials, user, body.strategy_id, h)
    key = (h, n, spec["name"])
    hit = _results.get(key)
    if hit and time.time() - hit[0] < _RESULT_TTL:
        return hit[1]
    try:
        res = await _bt(backtest.run, spec, n, sharpes)
    except engine.SpecError as e:
        _spec_error(e)
    except asyncio.TimeoutError:
        raise HTTPException(504, "The backtest took too long — try fewer symbols or a later start date.")
    res["trials_note"] = (f"This is variant #{n} you have tested{' for this strategy' if body.strategy_id else ''}; "
                          "the Deflated Sharpe corrects for all of them.")
    await asyncio.to_thread(store.record_run, user, body.strategy_id, h, res["metrics"].get("sharpe"))
    _results[key] = (time.time(), res)
    while len(_results) > 24:
        _results.popitem(last=False)
    return res


@router.post("/api/v1/quant/sweep")
async def quant_sweep(body: SweepIn, request: Request):
    """Backtest a strategy over a parameter grid, with the trial count recorded for the deflated Sharpe."""
    from api.quant import backtest, engine, store
    user = _user(request)["username"]
    try:
        n_prior, _ = await asyncio.to_thread(store.trials, user, body.strategy_id, "sweep")
        res = await _bt(backtest.sweep, body.spec, body.params, max(0, n_prior - 1))
    except engine.SpecError as e:
        _spec_error(e)
    except asyncio.TimeoutError:
        raise HTTPException(504, "The sweep took too long — use fewer combinations.")
    for i, row in enumerate(res["rows"]):
        await asyncio.to_thread(store.record_run, user, body.strategy_id, f"sweep:{body.params}:{i}", row["sharpe"])
    return res


def _member_spec(m: Dict[str, Any]) -> Dict[str, Any]:
    from api.quant import store, templates
    if m.get("strategy_id"):
        s = store.get_strategy(int(m["strategy_id"]))
        if not s:
            raise HTTPException(404, f"strategy {m['strategy_id']} not found")
        return s["spec"]
    if m.get("template"):
        try:
            return templates.get(m["template"])
        except KeyError:
            raise HTTPException(404, f"template {m['template']} not found")
    if m.get("spec"):
        return m["spec"]
    raise HTTPException(400, "each member needs strategy_id, template or spec")


@router.post("/api/v1/quant/combine")
async def quant_combine(body: CombineIn, request: Request):
    """Combine strategies into a portfolio and backtest it."""
    from api.quant import backtest, engine
    _user(request)
    if body.method not in ("erc", "equal", "inverse_vol"):
        raise HTTPException(400, "method must be erc, equal or inverse_vol")
    specs = [_member_spec(m) for m in body.members]
    try:
        return await _bt(backtest.combine, specs, body.method)
    except engine.SpecError as e:
        _spec_error(e)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Combining took too long — use fewer strategies.")


def _saved_spec(spec_in: Dict[str, Any]) -> Dict[str, Any]:
    """Code strategies are checked statically (never run); formula specs are normalised as before."""
    from api.quant import engine, sandbox
    if (spec_in or {}).get("kind") == "code":
        try:
            sandbox.check(spec_in.get("code") or "")
        except sandbox.SandboxError as e:
            _spec_error(e)
        return {"kind": "code", "name": str(spec_in.get("name") or "Untitled strategy")[:80],
                "description": str(spec_in.get("description") or "")[:1000], "code": spec_in["code"]}
    try:
        return engine.normalize(spec_in)
    except engine.SpecError as e:
        _spec_error(e)


@router.get("/api/v1/quant/strategies")
async def quant_strategies(request: Request):
    """Your saved strategies."""
    from api.quant import store
    _user(request)
    return {"strategies": await asyncio.to_thread(store.list_strategies)}


@router.post("/api/v1/quant/strategies")
async def quant_save(body: SaveIn, request: Request):
    """Save a strategy."""
    from api.quant import store
    user = _user(request, ("pm", "quant", "analyst"))["username"]
    spec = _saved_spec(body.spec)
    return await asyncio.to_thread(store.save_strategy, user, spec, None, body.template)


@router.put("/api/v1/quant/strategies/{sid}")
async def quant_update(sid: int, body: SaveIn, request: Request):
    """Update a saved strategy."""
    from api.quant import store
    u = _user(request, ("pm", "quant", "analyst"))
    cur = await asyncio.to_thread(store.get_strategy, sid)
    if not cur:
        raise HTTPException(404, "strategy not found")
    if cur["owner"] != u["username"] and u["role"] != "admin":
        raise HTTPException(403, "only the owner can edit this strategy")
    spec = _saved_spec(body.spec)
    return await asyncio.to_thread(store.save_strategy, cur["owner"], spec, sid)


@router.delete("/api/v1/quant/strategies/{sid}")
async def quant_delete(sid: int, request: Request):
    """Delete a saved strategy."""
    from api.quant import store
    u = _user(request, ("pm", "quant", "analyst"))
    cur = await asyncio.to_thread(store.get_strategy, sid)
    if not cur:
        raise HTTPException(404, "strategy not found")
    if cur["owner"] != u["username"] and u["role"] != "admin":
        raise HTTPException(403, "only the owner can delete this strategy")
    await asyncio.to_thread(store.delete_strategy, sid)
    return {"deleted": sid}


# ── Code Lab ─────────────────────────────────────────────────────────────────
class AnalyzeIn(BaseModel):
    """A result to analyse in depth."""
    dates: List[str]
    returns: List[float]
    benchmark: Optional[List[float]] = None
    label: str = "Strategy"
    benchmark_label: str = "SPY"
    mc_years: float = 10.0
    mc_paths: int = 2000
    max_leverage: float = 2.0
    dd_limit: float = 0.5
    provenance: Optional[Dict[str, Any]] = None     # from the engine; registers the run as a trial


class CodeCheckIn(BaseModel):
    """Code to check against the sandbox rules."""
    code: str


@router.get("/api/v1/quant/code/engine")
async def code_engine(request: Request, module: str = Query("codelab", pattern="^(codelab|qcalgo)$")):
    """The backtest engine's source (and the QuantConnect-style API beside it) — loaded by the browser so tests run the
    exact server code."""
    from fastapi.responses import PlainTextResponse
    from api.quant import sandbox
    _user(request)
    f = sandbox.QCALGO if module == "qcalgo" else sandbox.ENGINE
    return PlainTextResponse(f.read_text(), headers={"Cache-Control": "private, max-age=300"})


@router.get("/api/v1/quant/code/data")
async def code_data(request: Request, universe: str = Query(..., max_length=1200), start: str = "2005-01-01",
                    benchmark: str = "SPY", account: str = Query("USD", max_length=3),
                    options: Optional[str] = Query(None, max_length=4000),
                    fundamentals: Optional[str] = Query(None, max_length=600),
                    custom: Optional[str] = Query(None, max_length=600)):
    """Prices (in the account currency), its cash rate and VIX for a strategy's UNIVERSE (float32, base64) for the
    browser."""
    from api.quant import codeserver
    _user(request)
    try:
        import json as _json
        opts = _json.loads(options) if options else None
        return await _bt(codeserver.data_payload, [u for u in universe.split(",") if u.strip()], start[:10], benchmark.upper(),
                         account.upper(), opts, [f for f in (fundamentals or "").split(",") if f.strip()] or None,
                         [c.strip().lower() for c in (custom or "").split(",") if c.strip()] or None, _fast=True)
    except ValueError as e:                    # includes malformed OPTIONS JSON (json.JSONDecodeError)
        _spec_error(e)


class CustomDataIn(BaseModel):
    """A custom dataset: name and data."""
    name: str
    csv: str


@router.get("/api/v1/quant/custom-data")
async def custom_data_list(request: Request):
    """Uploaded custom datasets usable as CUSTOM_DATA = [...] or self.add_data(…, "name")."""
    from api.quant import customdata
    _user(request)
    return {"datasets": await asyncio.to_thread(customdata.catalog)}


@router.post("/api/v1/quant/custom-data")
async def custom_data_upload(body: CustomDataIn, request: Request):
    """Upload (or replace) a CSV: a date column and numeric columns, up to 5 MB."""
    from api.quant import customdata
    u = _user(request)
    try:
        return await asyncio.to_thread(customdata.save, body.name, body.csv, u["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/v1/quant/custom-data/{name}")
async def custom_data_delete(name: str, request: Request):
    """Delete one of your custom datasets."""
    from api.quant import customdata
    u = _user(request)
    try:
        return {"deleted": await asyncio.to_thread(customdata.delete, name, u["username"], u["role"] == "admin")}
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))


class JobIn(BaseModel):
    """A Code Lab / LEAN job: code and settings. `idempotency_key` (client-generated, per submission) makes a
    retried request return the job it already started instead of starting a second one."""
    code: str
    costs: Optional[Dict[str, float]] = None
    idempotency_key: Optional[str] = None


def _submit(u: Dict[str, Any], kind: str, fn, request: Dict[str, Any], key: Optional[str], resubmitted_from: Optional[str] = None):
    """Accept a job durably or explain why not: 429 at the per-user limit, 503 when it could not be recorded."""
    from api.quant import jobs
    try:
        j = jobs.submit(u["username"], kind, fn, request=request, idempotency_key=key, resubmitted_from=resubmitted_from)
    except jobs.JobStorageError as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        raise HTTPException(429, str(e))
    return j.view(False)


def _code_job_fn(code: str, costs: Optional[Dict[str, float]]):
    from api.quant import sandbox
    return lambda job: sandbox.run(code, costs, job)


def _lean_job_fn(code: str, strict_resolution: bool = False):
    from api.quant import leanrun
    return lambda job: leanrun.run(code, job, strict_resolution=strict_resolution)


def _lean_opt_fn(code: str, grid: Dict[str, List[Any]], split: Optional[str], objective: str, max_loss: Optional[float] = None, strict_resolution: bool = False):
    from api.quant import leanrun
    return lambda job: leanrun.optimize(code, grid, split, objective, job, max_loss=max_loss, strict_resolution=strict_resolution)


@router.post("/api/v1/quant/code/jobs")
async def code_job_submit(body: JobIn, request: Request):
    """Run a strategy that needs the server (TRADABLE_UNIVERSE: hundreds of tickers) as a background job in the
    sandbox. Poll GET …/jobs/{id}; DELETE cancels."""
    from api.quant import sandbox
    u = _user(request)
    try:
        head = sandbox.check(body.code)
    except sandbox.SandboxError as e:
        _spec_error(e)
    from api.quant.codelab import UNIVERSE_LIMIT
    if not head.get("tradable") and len(head["universe"]) <= UNIVERSE_LIMIT and head.get("mode") != "event":
        raise HTTPException(400, f"Only TRADABLE_UNIVERSE strategies, UNIVERSE lists over {UNIVERSE_LIMIT} tickers or "
                                 "event-driven strategies run as server jobs — others run in your browser.")
    return await asyncio.to_thread(_submit, u, "code_run", _code_job_fn(body.code, body.costs),
                                   {"code": body.code, "costs": body.costs}, body.idempotency_key)


@router.get("/api/v1/quant/lean/status")
async def lean_status(request: Request):
    """Whether algorithms can run on QuantConnect's real LEAN engine here (Docker + the quantconnect/lean image)."""
    from api.quant import leanrun
    _user(request)
    return await asyncio.to_thread(leanrun.status, True)


class LeanJobIn(JobIn):
    strict_resolution: bool = False


@router.post("/api/v1/quant/lean/jobs")
async def lean_job_submit(body: LeanJobIn, request: Request):
    """Backtest a QuantConnect algorithm on real LEAN (unmodified engine, platform daily data) as a background job;
    poll GET /api/v1/quant/code/jobs/{id}."""
    from api.quant import sandbox
    u = _user(request)
    try:
        await asyncio.to_thread(sandbox.check, body.code, False)     # custom data comes from the algorithm's get_source
    except sandbox.SandboxError as e:
        _spec_error(e)
    return await asyncio.to_thread(_submit, u, "lean_run", _lean_job_fn(body.code, body.strict_resolution), {"code": body.code, "strict_resolution": body.strict_resolution}, body.idempotency_key)


class LeanParamsIn(BaseModel):
    """Code whose parameters LEAN should read."""
    code: str


class LeanOptimizeIn(BaseModel):
    """A LEAN optimisation: code, parameter ranges and the hold-out split."""
    code: str
    grid: Dict[str, List[Union[float, int, str]]]
    split: Optional[str] = None                 # hold-out start (YYYY-MM-DD): in-sample before it, best re-run after
    objective: str = "sharpe"
    strict_resolution: bool = False
    max_loss: Optional[float] = Field(default=None, ge=0, le=1)
    idempotency_key: Optional[str] = None


@router.post("/api/v1/quant/lean/parameters")
async def lean_parameters(body: LeanParamsIn, request: Request):
    """The get_parameter names a QuantConnect algorithm reads (and their defaults), for the optimiser."""
    from api.quant import leanrun
    _user(request)
    return {"parameters": leanrun.parameters_in(body.code), "objectives": list(leanrun.OBJECTIVES),
            "max_combinations": leanrun.MAX_COMBOS}


@router.post("/api/v1/quant/lean/optimize")
async def lean_optimize_submit(body: LeanOptimizeIn, request: Request):
    """Grid-search a QuantConnect algorithm's parameters on real LEAN (in-sample to `split`, then the best on the
    hold-out) as a background job; poll GET /api/v1/quant/code/jobs/{id}."""
    import re as _re
    from api.quant import jobs, leanrun, sandbox
    u = _user(request)
    if body.split and not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", body.split):
        raise HTTPException(400, "split must be a date (YYYY-MM-DD)")
    grid = {key: list(dict.fromkeys(values)) for key, values in body.grid.items()}
    if not grid or any(not values for values in grid.values()):
        raise HTTPException(400, "Each parameter needs at least one value.")
    if any(len(values) > 20 for values in grid.values()):
        raise HTTPException(400, "Use at most 20 distinct values per parameter.")
    if math.prod(map(len, grid.values())) > leanrun.MAX_COMBOS:
        raise HTTPException(400, f"Use at most {leanrun.MAX_COMBOS} parameter combinations.")
    try:
        await asyncio.to_thread(sandbox.check, body.code, False)
    except sandbox.SandboxError as e:
        _spec_error(e)
    return await asyncio.to_thread(_submit, u, "lean_optimize", _lean_opt_fn(body.code, grid, body.split, body.objective, body.max_loss, body.strict_resolution),
                                   {"code": body.code, "grid": grid, "split": body.split, "objective": body.objective, "max_loss": body.max_loss, "strict_resolution": body.strict_resolution},
                                   body.idempotency_key)


@router.get("/api/v1/quant/code/jobs")
async def code_jobs_list(request: Request, limit: int = Query(30, ge=1, le=100)):
    """The run queue: your recent background jobs (state, progress, elapsed time, recovery) without result bodies."""
    from api.quant import jobs
    u = _user(request)
    try:
        rows = await asyncio.to_thread(jobs.list_jobs, u["username"], u["role"] == "admin", limit)
    except jobs.JobStorageError as e:
        raise HTTPException(503, str(e))
    return {"jobs": rows, "worker_model": jobs.health()}


@router.get("/api/v1/quant/code/jobs/{job_id}")
async def code_job_status(job_id: str, request: Request):
    """A Code Lab job's status and result."""
    from api.quant import jobs
    u = _user(request)
    try:
        j = await asyncio.to_thread(jobs.get, job_id, u["username"], u["role"] == "admin")
    except jobs.JobStorageError as e:
        raise HTTPException(503, str(e))
    if not j:
        raise HTTPException(404, f"Unknown job (finished jobs are kept for {jobs.KEEP_DAYS} days).")
    return j.view()


@router.delete("/api/v1/quant/code/jobs/{job_id}")
async def code_job_cancel(job_id: str, request: Request):
    """Request cancellation; the answer says whether it was accepted and acknowledged by the worker."""
    from api.quant import jobs
    u = _user(request)
    try:
        out = await asyncio.to_thread(jobs.cancel, job_id, u["username"], u["role"] == "admin")
    except jobs.JobStorageError as e:
        raise HTTPException(503, str(e))
    return {**out, "cancelled": out["accepted"]}


_RESUBMIT = {"code_run": lambda q: _code_job_fn(q["code"], q.get("costs")),
             "lean_run": lambda q: _lean_job_fn(q["code"], q.get("strict_resolution", False)),
             "lean_optimize": lambda q: _lean_opt_fn(q["code"], q["grid"], q.get("split"), q.get("objective") or "sharpe", q.get("max_loss"), q.get("strict_resolution", False))}


class ResubmitIn(BaseModel):
    """An explicit resubmission of a stopped job."""
    idempotency_key: Optional[str] = None


@router.post("/api/v1/quant/code/jobs/{job_id}/resubmit")
async def code_job_resubmit(job_id: str, body: ResubmitIn, request: Request):
    """Run an interrupted, failed or cancelled job again from its stored request — only on an explicit request
    (jobs are never re-run automatically). The new job records which job it replaces."""
    from api.quant import jobs, sandbox
    u = _user(request)
    try:
        st = await asyncio.to_thread(jobs.stored_request, job_id, u["username"], u["role"] == "admin")
    except jobs.JobStorageError as e:
        raise HTTPException(503, str(e))
    if not st:
        raise HTTPException(404, "No stored request for this job (unknown, not yours, or too large to keep).")
    if st["state"] not in ("failed", "cancelled", "interrupted"):
        raise HTTPException(409, f"The job is {st['state']}; only failed, cancelled or interrupted jobs are resubmitted.")
    if st["kind"] not in _RESUBMIT:
        raise HTTPException(400, f"{st['kind']} jobs are resubmitted from their own page.")
    q = st["request"]
    try:
        await asyncio.to_thread(sandbox.check, q["code"], st["kind"] == "code_run")
    except sandbox.SandboxError as e:
        _spec_error(e)
    return await asyncio.to_thread(_submit, u, st["kind"], _RESUBMIT[st["kind"]](q), q,
                                   body.idempotency_key or f"resubmit:{job_id}", job_id)


class RunIn(BaseModel):
    """A Code Lab result to save."""
    label: str
    result: Dict[str, Any]
    analysis: Optional[Dict[str, Any]] = None
    code: Optional[str] = None


@router.post("/api/v1/quant/code/runs")
async def code_run_save(body: RunIn, request: Request):
    """Store a Code Lab result for reopening and comparison (see the retention policy: pinned and protected results
    are never pruned)."""
    from api.quant import store
    u = _user(request)
    try:
        return await asyncio.to_thread(store.save_result, u["username"], body.label, body.result, body.analysis, body.code)
    except ValueError as e:
        raise HTTPException(413, str(e))


@router.get("/api/v1/quant/code/runs")
async def code_runs_list(request: Request):
    """Your saved Code Lab results, with pin / protection state and the retention policy."""
    from api.quant import store
    u = _user(request)
    return {"runs": await asyncio.to_thread(store.list_results, u["username"]), "retention": store.retention_policy()}


@router.get("/api/v1/quant/code/runs/{rid}")
async def code_run_get(rid: int, request: Request):
    """One saved Code Lab result, with its capability card."""
    from api.quant import capabilities, store
    u = _user(request)
    r = await asyncio.to_thread(store.get_result, u["username"], rid)
    if not r:
        raise HTTPException(404, "Unknown run.")
    return {**r, "capabilities": capabilities.for_result(r.get("result"))}


class PinIn(BaseModel):
    """Pin or unpin a stored result."""
    pinned: bool = True


@router.put("/api/v1/quant/code/runs/{rid}/pin")
async def code_run_pin(rid: int, body: PinIn, request: Request):
    """Pin a result (never pruned) or unpin it."""
    from api.quant import store
    u = _user(request)
    if not await asyncio.to_thread(store.pin_result, u["username"], rid, body.pinned):
        raise HTTPException(404, "Unknown run.")
    return {"id": rid, "pinned": body.pinned}


@router.get("/api/v1/quant/code/runs/{rid}/bundle")
async def code_run_bundle(rid: int, request: Request):
    """The research bundle: code, configuration, hashes, engine, metrics, assumptions and data references."""
    from api.quant import bundle
    u = _user(request)
    b = await asyncio.to_thread(bundle.bundle, u["username"], rid)
    if not b:
        raise HTTPException(404, "Unknown run.")
    return b


@router.post("/api/v1/quant/code/runs/{rid}/reproduce-check")
async def code_run_reproduce_check(rid: int, request: Request):
    """Re-load the result's data request and compare input hashes (no code is run): identical inputs, inputs changed,
    or cannot verify."""
    from api.quant import bundle
    u = _user(request)
    try:
        out = await _bt(bundle.reproduce_check, u["username"], rid, _timeout=300)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Re-loading the data took too long — try again shortly.")
    if not out:
        raise HTTPException(404, "Unknown run.")
    return out


@router.delete("/api/v1/quant/code/runs/{rid}")
async def code_run_delete(rid: int, request: Request):
    """Delete a saved Code Lab result (its trial-registry row is kept). Pinned or protected results are refused (409)."""
    from api.quant import store
    u = _user(request)
    try:
        return {"deleted": await asyncio.to_thread(store.delete_result, u["username"], rid)}
    except PermissionError as e:
        raise HTTPException(409, str(e))


@router.get("/api/v1/quant/capabilities")
async def quant_capabilities(request: Request):
    """What each engine and data path supports here (tied to implementing modules; real LEAN's live availability)."""
    from api.quant import capabilities, leanrun
    _user(request)
    try:
        lean = await asyncio.wait_for(asyncio.to_thread(leanrun.status, False), timeout=20)
    except Exception as e:                                       # noqa: BLE001 — reported as unavailable
        lean = {"available": False, "reason": f"status check failed: {str(e)[:120]}"}
    return capabilities.matrix(lean)


@router.get("/api/v1/quant/code/universes")
async def code_universes(request: Request):
    """What TRADABLE_UNIVERSE and ACCOUNT_CURRENCY accept: named universes, listing countries with counts and
    currencies, and each account currency's cash-rate source."""
    from api.quant import codeserver
    _user(request)
    return await _bt(codeserver.tradable_catalog, _fast=True)


class NotebookIn(BaseModel):
    """Research-notebook cells (QuantBook), run in order from the top up to `upto` (all when omitted)."""
    cells: List[str]
    upto: Optional[int] = None


class NotebookSaveIn(BaseModel):
    """A research notebook to save: its name and cells."""
    name: str = ""
    cells: List[str]


def _own_notebook(nid: int, user: Dict[str, Any]) -> Dict[str, Any]:
    from api.quant import store
    nb = store.get_notebook(nid)
    if not nb or nb["owner"] != user["username"]:        # private: another user's notebook is simply not found
        raise HTTPException(404, "notebook not found")
    return nb


@router.get("/api/v1/quant/notebooks")
async def notebooks_list(request: Request):
    """Your saved research notebooks (names and sizes, newest first)."""
    from api.quant import store
    u = _user(request)
    return {"notebooks": await asyncio.to_thread(store.list_notebooks, u["username"]),
            "limit": store.NOTEBOOKS_PER_USER}


@router.get("/api/v1/quant/notebooks/{nid}")
async def notebooks_get(nid: int, request: Request):
    """One of your notebooks with its cells."""
    u = _user(request)
    return await asyncio.to_thread(_own_notebook, nid, u)


@router.post("/api/v1/quant/notebooks")
async def notebooks_create(body: NotebookSaveIn, request: Request):
    """Save a new notebook."""
    from api.quant import store
    u = _user(request)
    try:
        return await asyncio.to_thread(store.save_notebook, u["username"], body.name, body.cells)
    except store.NotebookLimit as e:
        raise HTTPException(400, str(e))


@router.put("/api/v1/quant/notebooks/{nid}")
async def notebooks_update(nid: int, body: NotebookSaveIn, request: Request):
    """Replace one of your notebooks (name and cells)."""
    from api.quant import store
    u = _user(request)
    await asyncio.to_thread(_own_notebook, nid, u)
    try:
        return await asyncio.to_thread(store.save_notebook, u["username"], body.name, body.cells, nid)
    except store.NotebookLimit as e:
        raise HTTPException(400, str(e))


@router.delete("/api/v1/quant/notebooks/{nid}")
async def notebooks_delete(nid: int, request: Request):
    """Delete one of your notebooks."""
    from api.quant import store
    u = _user(request)
    await asyncio.to_thread(_own_notebook, nid, u)
    await asyncio.to_thread(store.delete_notebook, nid)
    return {"deleted": nid}


@router.post("/api/v1/quant/notebook/run")
async def notebook_run(body: NotebookIn, request: Request):
    """Run research-notebook cells in the strategy sandbox (same rules and lockdown): each cell's output, last value,
    charts and error. The securities the cells add (literal tickers) are loaded first — daily from 2010, or the last ~2
    years of hourly bars when a cell asks for Resolution.HOUR."""
    from api.quant import sandbox
    _user(request)
    try:
        return await _bt(sandbox.notebook_run, body.cells, body.upto, _timeout=sandbox.NOTEBOOK_TIMEOUT_S + 90)
    except sandbox.SandboxError as e:
        raise HTTPException(400, str(e))
    except ValueError as e:                                  # data loading: tickers, hourly scope
        raise HTTPException(400, str(e))
    except asyncio.TimeoutError:
        raise HTTPException(504, "The notebook took too long.")


@router.post("/api/v1/quant/code/check")
async def code_check(body: CodeCheckIn, request: Request):
    """Static check against the deploy sandbox's rules (does not run the code)."""
    from api.quant import qcalgo, sandbox
    _user(request)
    try:
        return {"ok": True, **sandbox.check(body.code)}
    except sandbox.SandboxError as e:
        out = {"ok": False, "error": str(e)}
        if "QCAlgorithm" in body.code:                   # a QuantConnect-style algorithm: the line-by-line report too
            try:
                out["qc"] = qcalgo.static_header(body.code)
                if "there is no module" in str(e):           # values read by running initialize() wait on that file
                    for r in out["qc"]["report"]:
                        if r.get("discover"):
                            r["message"] = "read by running initialize() once the missing project file is added"
            except Exception as e2:                       # noqa: BLE001 — the header itself is unreadable
                out["qc"] = {"report": [], "error": str(e2)}
        return out


@router.get("/api/v1/quant/code/api")
async def code_api(request: Request):
    """The QuantConnect-compatible algorithm API: what is supported, approximated (daily data) and unavailable."""
    from api.quant import qcalgo
    _user(request)
    return {"version": qcalgo.API_VERSION, "supported": sorted(qcalgo.SUPPORTED), "approximated": qcalgo.APPROXIMATED,
            "unsupported": qcalgo.UNSUPPORTED, "names": sorted(qcalgo.NAMES)}


@router.post("/api/v1/quant/code/analyze")
async def code_analyze(body: AnalyzeIn, request: Request):
    """Deep analysis + Monte Carlo (bootstrap, leverage/Kelly) of a daily return series — numbers only."""
    from api.quant import codeserver
    u = _user(request)
    if not 1 <= body.mc_years <= 30 or not 200 <= body.mc_paths <= 5000 or not 1 <= body.max_leverage <= 4 or not 0.1 <= body.dd_limit <= 0.9:
        raise HTTPException(400, "Monte Carlo: 1–30 years, 200–5000 paths, max leverage 1–4×, drawdown limit 10–90%.")
    try:
        return await _bt(codeserver.analyze, body.dates, body.returns, body.benchmark, body.label, body.benchmark_label,
                         body.mc_years, body.mc_paths, body.max_leverage, body.dd_limit, u["username"], body.provenance,
                         _fast=True)
    except ValueError as e:
        _spec_error(e)


@router.get("/api/v1/quant/library")
async def strategy_library(request: Request):
    """The strategy library: published strategies as code, each walk-forward tested net of costs."""
    from api.quant import library
    _user(request)
    return {"strategies": await asyncio.to_thread(library.summaries), "notes": library.__doc__}


@router.get("/api/v1/quant/proof")
async def what_works(request: Request):
    """What actually works: every tested strategy and signal scored on alpha (not return), deflated Sharpe and
    overfitting evidence, with a plain verdict."""
    from api.quant import proof
    _user(request)
    return await asyncio.to_thread(proof.scorecard)


@router.get("/api/v1/quant/decay")
async def signal_decay(request: Request):
    """Signal health: is each signal's information coefficient holding up, fading or gone, with a retirement flag."""
    from api.quant import decay
    _user(request)
    return await asyncio.to_thread(decay.signal_health)


@router.get("/api/v1/quant/alphalab")
async def stock_signal_lab(request: Request, refresh: bool = False, universe: str = "sp500"):
    """Stock Signal Lab: which stock-level signals predicted S&P 500 returns, an out-of-sample composite, and today's
    ranked long and short ideas with sizes and borrow costs."""
    from api.quant import alphalab
    _user(request)
    try:
        return await asyncio.to_thread(alphalab.status_or_result, refresh, universe)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/v1/quant/smartmoney/latest")
async def smartmoney_latest(request: Request):
    """Latest 13F top holdings of the tracked institutions (built from cached SEC filings)."""
    from api.quant import smartmoney
    _user(request)
    try:
        return await _bt(smartmoney.latest_view)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Reading the 13F filings took too long — try again shortly.")


@router.get("/api/v1/quant/library/{sid}")
async def strategy_library_result(sid: str, request: Request, refresh: bool = False):
    """A library strategy's full result."""
    from api.quant import library
    _user(request)
    try:
        library.get(sid)
    except KeyError:
        raise HTTPException(404, "Unknown strategy")
    try:
        return await _bt(library.result, sid, refresh)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Evaluating this strategy took too long — try again shortly.")


# ── Quant Trader ─────────────────────────────────────────────────────────────
@router.get("/api/v1/quant/trader")
async def quant_trader(request: Request, refresh: bool = False, book: str = Query("macro", pattern="^(macro|fundamental|technical)$")):
    """One trader's book — macro (asset classes), fundamental (stocks on company data) or technical (stocks on
    price/volume).
    """
    from api.quant import trader
    _user(request)
    try:
        return await _bt(trader.book, refresh, book, _timeout=900)     # large-universe code strategies run in the sandbox
    except asyncio.TimeoutError:
        raise HTTPException(504, "Updating the Quant Trader took too long — try again shortly.")


@router.post("/api/v1/quant/trader/deploy")
async def quant_deploy(body: DeployIn, request: Request):
    """Deploy a strategy to a paper trader (capability quant_deploy; in a governed fund the model must be at G2+ and
    the deployment becomes its shadow-trading record).
    """
    from api.quant import engine, trader
    u = _user(request, ("pm", "quant"))
    web.require(request, "quant_deploy")
    from api import funds, governance as gov
    _, refusal = await asyncio.to_thread(gov.model_for_deployment, body.model_id)
    if refusal:
        raise HTTPException(409, refusal)
    spec = body.spec or _member_spec({"strategy_id": body.strategy_id, "template": body.template})
    if body.result_id is not None:
        from api.quant import store as _st
        if not await asyncio.to_thread(_st.get_result, u["username"], int(body.result_id)):
            raise HTTPException(404, f"Result #{body.result_id} not found among your stored runs.")
    try:
        d = await _bt(trader.deploy, u["username"], spec, body.capital, body.strategy_id, body.book, _timeout=900)
    except engine.SpecError as e:
        _spec_error(e)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Deploying took longer than 15 minutes (a first download of hundreds of tickers?) — "
                                 "try again; the data is cached now.")
    await asyncio.to_thread(_audit, u["username"], "quant_deploy",
                            f"Deployed '{d['name']}' to the {trader.BOOK_LABEL.get(d.get('book'), 'Macro')} Quant Trader with ${body.capital:,.0f} (live from {d['deployed_at']})")
    from api.quant import store as _store
    await asyncio.to_thread(_store.link_deployment, d["id"], funds.current(), body.model_id)
    if body.model_id is not None:
        await asyncio.to_thread(gov.record_deployment, body.model_id, d["id"], u["username"])
    handoff = await asyncio.to_thread(_handoff_record, u["username"], d, body, funds.current())
    await asyncio.to_thread(_store.set_handoff, d["id"], handoff, (handoff.get("result") or {}).get("id"))
    return {**d, "fund": funds.current(), "model_id": body.model_id, "handoff": handoff}


def _handoff_record(owner: str, d: Dict[str, Any], body: "DeployIn", fund: Optional[str]) -> Dict[str, Any]:
    """The frozen research → paper hand-off: strategy version, instrument identity, account and mode, the evidence
    the decision rested on and the approval. Paper simulation only — nothing here can reach a broker."""
    from api.quant import capabilities, evidence, store
    spec = d.get("spec") or {}
    res = None
    if body.result_id is not None:
        r = store.get_result(owner, int(body.result_id))
        res = (r or {}).get("result")
    prov = (res or {}).get("provenance") or {}
    inst = ((res or {}).get("instruments") or {})
    universe = prov.get("universe") or []
    return {"mode": "paper_simulation", "live_execution": "disabled", "broker_orders": "none",
            "strategy": {"deployment_id": d["id"], "version": d.get("version"), "supersedes": d.get("supersedes"),
                         "spec_hash": d.get("spec_hash"), "engine_version": d.get("engine_version"),
                         "code_hash": prov.get("code_hash"), "strategy_id": d.get("strategy_id"), "name": d.get("name")},
            "account": {"owner": owner, "fund": fund, "currency": prov.get("account_currency") or (d.get("backtest") or {}).get("currency"),
                        "book": d.get("book"), "capital": d.get("capital")},
            "instruments": [{"symbol": t, **{k: (inst.get(t) or {}).get(k) for k in ("currency", "country", "market_class")}}
                            for t in universe[:500]],
            "instrument_count": len(universe),
            "result": ({"id": int(body.result_id), "evidence": evidence.of_backtest(prov), "data_hash": prov.get("data_hash"),
                        "period": [prov.get("data_first"), prov.get("data_last")],
                        "sharpe": ((res or {}).get("metrics") or {}).get("sharpe"),
                        "observations": len((res or {}).get("dates") or [])} if res else None),
            "capabilities": capabilities.for_result(res) if res else None,
            "approval": {"model_id": body.model_id, "governed": body.model_id is not None},
            "frozen_at": d.get("created_at"), "live_from": d.get("deployed_at"),
            "oms": {"available": True, "route": "staged trade ideas (four-eyes approval), never direct orders",
                    "plan": f"/api/v1/quant/trader/deployments/{d['id']}/oms-plan",
                    "stage": f"/api/v1/quant/trader/deployments/{d['id']}/oms-intents",
                    "reason": "each recorded decision can be staged as one 'Proposed' trade idea per instrument "
                              "(docs/QUANT_OMS_HANDOFF_CONTRACT.md); the Quant paper ledger is never imported"}}


async def _oms_plan(did: int, mode: Optional[str] = None) -> tuple:
    """(deployment, decision, plan) for the latest recorded decision of deployment `did`."""
    from api import fund_store, portfolio_store
    from api.oms import modes
    from api.quant import oms_handoff, store, trader
    from api.routers import fund as fund_router
    from api.handlers.market_handler import _fetch_closes_literal
    d = await asyncio.to_thread(store.get_deployment, did)
    if not d:
        raise HTTPException(404, "deployment not found")
    decs = await asyncio.to_thread(store.decisions, did)
    dec = decs[max(decs)] if decs else None
    mode = mode or modes.configured_mode()
    book = trader.BOOK_LABEL.get(d.get("book") or "macro", "Macro")
    pos_rows = await asyncio.to_thread(portfolio_store.list_positions, book)
    positions: Dict[str, float] = {}
    for r in pos_rows:
        s = str(r["symbol"]).upper()
        positions[s] = positions.get(s, 0.0) + float(r.get("quantity") or 0.0)
    syms = sorted({str(k).upper() for k in ((dec or {}).get("weights") or {})} | set(positions))

    async def _last(sym: str):
        try:
            c = await _fetch_closes_literal(sym)
            return sym, (float(c[-1]) if c else None)
        except Exception:                                          # noqa: BLE001 — a missing price blocks the intent
            return sym, None
    prices = dict(await asyncio.gather(*(_last(s) for s in syms))) if syms else {}
    nav = None
    try:
        settings = await asyncio.to_thread(fund_store.get_settings)
        raw = await asyncio.to_thread(portfolio_store.list_positions, None)
        nav = (await fund_router._book_state(raw, settings, include_liquidity=False, include_factors=False)).get("nav")
    except Exception as e:                                         # noqa: BLE001 — reported as a refusal
        logger.warning(f"[quant→oms] account NAV unavailable: {e}")
    p = oms_handoff.plan(d, dec, nav, prices, positions, mode)
    p["book"] = book
    return d, dec, p


@router.get("/api/v1/quant/trader/deployments/{did}/oms-plan")
async def quant_oms_plan(did: int, request: Request, mode: Optional[str] = Query(None)):
    """What staging the latest recorded decision would create (read-only): one intent per instrument, the sizing basis,
    and every reason the hand-off is refused."""
    _user(request)
    _, _, p = await _oms_plan(did, mode)
    return p


class StageIntentsIn(BaseModel):
    """Stage the latest recorded decision; `weights_hash` must match the plan the user reviewed."""
    weights_hash: str
    mode: Optional[str] = None


@router.post("/api/v1/quant/trader/deployments/{did}/oms-intents")
async def quant_oms_stage(did: int, body: StageIntentsIn, request: Request):
    """Stage the decision as 'Proposed' trade ideas (one per instrument), each through the pre-trade check. Idempotent:
    an intent that was already staged returns its existing idea. Nothing is executed or sent to a broker."""
    from api import audit_store, blotter_store, portfolio_store
    from api.quant import oms_handoff
    from api.routers import fund as fund_router
    u = _user(request, ("pm", "quant"))
    web.require(request, "propose_orders")
    d, dec, p = await _oms_plan(did, body.mode)
    if (dec or {}).get("weights_hash") != body.weights_hash:
        raise HTTPException(409, "the recorded decision changed since this plan was shown — review the new plan")
    if not p["available"]:
        raise HTTPException(409, {"message": "hand-off refused", "reasons": p["reasons"]})
    note = oms_handoff.evidence_summary(d, dec)
    out = []
    async with _stage_lock:
        for it in p["intents"]:
            if not it.get("quantity"):
                continue
            existing = await asyncio.to_thread(blotter_store.idea_by_intent, it["intent_id"])
            if existing:
                out.append({"intent_id": it["intent_id"], "idea_id": existing["id"], "state": existing["state"],
                            "created": False})
                continue
            signed = it["quantity"] if it["side"] == "BUY" else -it["quantity"]
            check = await fund_router._run_pretrade(it["symbol"], signed, p["book"])
            idea = await asyncio.to_thread(lambda it=it: portfolio_store.add_trade_idea({
                "symbol": it["symbol"], "direction": "LONG" if it["side"] == "BUY" else "SHORT",
                "thesis": f"{it['side']} {it['quantity']:g} {it['symbol']} → target weight {it['target_weight']:.2%} "
                          f"({it['intent_id']})",
                "conviction": "MEDIUM", "rationale": note, "suggested_size": it["quantity"], "book": p["book"],
                "allow_duplicate": True}, u["username"]))
            await asyncio.to_thread(lambda i=idea, it=it: blotter_store.set_order_fields(
                i["id"], side=it["side"], quantity=it["quantity"], order_type="market", tif="day",
                session="regular", intent_id=it["intent_id"], model_id=d.get("model_id")))
            await asyncio.to_thread(lambda i=idea, it=it, c=check: audit_store.add_decision(
                "order_created", f"{it['side']} {it['quantity']:g} {it['symbol']} ({p['book']}) from {it['intent_id']} "
                                 f"— pre-trade {c['decision']}",
                user=u["username"], target=f"order:{i['id']}",
                after_state={"pretrade": c["decision"], "intent_id": it["intent_id"], "decision_id": dec.get("id")}))
            out.append({"intent_id": it["intent_id"], "idea_id": idea["id"], "state": "Proposed", "created": True,
                        "pretrade": check["decision"], "reasons": check.get("reasons") or []})
    await asyncio.to_thread(_audit, u["username"], "quant_oms_stage",
                            f"Staged {sum(1 for o in out if o['created'])} trade ideas from deployment #{did} decision "
                            f"{dec.get('inputs_asof')} ({len(out) - sum(1 for o in out if o['created'])} already staged)")
    return {"deployment_id": did, "inputs_asof": dec.get("inputs_asof"), "book": p["book"], "ideas": out,
            "execution": "none — ideas await four-eyes approval in Trading"}


_stage_lock = asyncio.Lock()


@router.get("/api/v1/quant/trader/live")
async def quant_trader_live(request: Request, book: str = Query("all")):
    """Intraday (provisional) P&L of deployed algos from 5-minute prices — book = macro / fundamental / technical /
    all.
    """
    from api.quant import trader
    _user(request)
    if book not in ("all",) + trader.BOOKS:
        raise HTTPException(400, "book must be macro, fundamental, technical or all")
    try:
        return await _bt(trader.live, book, _timeout=90, _fast=True)
    except Exception as e:                                      # noqa: BLE001 — live prices are best-effort
        raise HTTPException(503, f"Live prices unavailable: {str(e)[:200]}")


@router.delete("/api/v1/quant/trader/deployments/{did}")
async def quant_undeploy(did: int, request: Request):
    """Stop a paper deployment (its locked daily record is kept)."""
    from api.quant import store, trader
    u = _user(request, ("pm", "quant"))
    d = await asyncio.to_thread(store.get_deployment, did)
    if not d:
        raise HTTPException(404, "deployment not found")
    if d["owner"] != u["username"] and u["role"] != "admin":
        raise HTTPException(403, "only the owner (or an administrator) can stop this deployment")
    await asyncio.to_thread(store.stop_deployment, did)
    trader.forget(did)                                    # its cached result; the locked daily record stays
    trader.invalidate()
    await asyncio.to_thread(_audit, u["username"], "quant_stop", f"Stopped '{d['name']}' in the Quant Trader")
    return {"stopped": did}


class CaptureIn(BaseModel):
    """Scheduled decision capture settings for one paper deployment."""
    enabled: Optional[bool] = None
    paused: Optional[bool] = None
    convention: Optional[str] = None


@router.get("/api/v1/quant/trader/deployments/{did}/paper")
async def quant_paper(did: int, request: Request):
    """A deployment's decision capture status and decision ledger (read-only: never records a decision or stores
    ledger rows; final rows are stored by the scheduler)."""
    from api.quant import paper_ledger, paper_schedule, store
    _user(request)
    d = await asyncio.to_thread(store.get_deployment, did)
    if not d:
        raise HTTPException(404, "deployment not found")
    cap = await asyncio.to_thread(paper_schedule.status, did)
    try:
        led = await _bt(paper_schedule.build_ledger, d, _timeout=120, _fast=True)
        view = await asyncio.to_thread(paper_ledger.view, did, led)
    except Exception as e:                                      # noqa: BLE001 — prices unavailable: say so
        view = {"rows": [], "status": "unavailable", "pending_reason": f"market data unavailable: {str(e)[:200]}"}
    return {"deployment_id": did, "name": d["name"], "capture": cap, "ledger": view,
            "decisions": list((await asyncio.to_thread(store.decisions, did)).values())}


@router.put("/api/v1/quant/trader/deployments/{did}/capture")
async def quant_capture(did: int, body: CaptureIn, request: Request):
    """Opt a paper deployment in / out of scheduled decision capture, pause / resume it (owner or admin)."""
    from api.quant import paper_schedule, store
    u = _user(request, ("pm", "quant"))
    d = await asyncio.to_thread(store.get_deployment, did)
    if not d:
        raise HTTPException(404, "deployment not found")
    if d["owner"] != u["username"] and u["role"] != "admin":
        raise HTTPException(403, "only the owner (or an administrator) can change decision capture")
    try:
        out = await asyncio.to_thread(paper_schedule.set_capture, did, u["username"], body.enabled, body.paused, body.convention)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await asyncio.to_thread(_audit, u["username"], "quant_capture",
                            f"Decision capture for '{d['name']}': enabled={out['enabled']} paused={out['paused']} {out['convention']}")
    return out


# ── Macro Trader ─────────────────────────────────────────────────────────────
class MacroSettingsIn(BaseModel):
    """Macro trader settings."""
    enabled: Optional[bool] = None
    portfolio: Optional[str] = None
    drift_threshold: Optional[float] = None
    cost_bps: Optional[float] = None


class MacroResetIn(BaseModel):
    """Reset the macro trader, with confirmation."""
    capital: Optional[float] = None


class DeepIn(BaseModel):
    """An in-depth analysis request."""
    spec: Optional[Dict[str, Any]] = None
    strategy_id: Optional[int] = None
    template: Optional[str] = None
    deployment_id: Optional[int] = None


@router.post("/api/v1/quant/deep")
async def quant_deep(body: DeepIn, request: Request):
    """In-depth analysis of a Quant Lab strategy or a live deployment (any of the three traders)."""
    from api.quant import backtest, deep, engine, store, trader
    _user(request)
    dep = None
    if body.deployment_id:
        dep = await asyncio.to_thread(store.get_deployment, body.deployment_id)
        if not dep:
            raise HTTPException(404, "deployment not found")
        spec = dep["spec"]
    else:
        spec = body.spec or _member_spec({"strategy_id": body.strategy_id, "template": body.template})

    def build():
        if dep is not None:                                    # the trader's cached result: no re-run
            raw, _ = trader.deployment_result(dep)
            res = {"daily_dates": raw["daily_dates"], "daily_returns": raw["daily_returns"],
                   "daily_benchmark": raw.get("daily_benchmark"), "spec": {"name": spec.get("name"), "benchmark": "SPY", **spec}}
        elif (spec or {}).get("kind") in ("code", "library"):
            cres = trader.eval_code_spec(spec)
            res = {"daily_dates": cres["dates"], "daily_returns": cres["returns"], "daily_benchmark": cres.get("benchmark"),
                   "spec": {"name": spec.get("name"), "benchmark": "SPY", **spec}}
        else:
            res = backtest.run(spec, light=True)
        rep = deep.report(res["daily_dates"], res["daily_returns"], 252, res.get("daily_benchmark"),
                          label=res["spec"].get("name") or "Strategy", benchmark_label=res["spec"].get("benchmark") or "Benchmark")
        rep["book"] = trader.classify(res["spec"])
        if dep:
            rep["deployed_at"] = dep["deployed_at"]
            live = [r for d, r in zip(res["daily_dates"], res["daily_returns"]) if d > dep["deployed_at"]]
            rep["live_days"] = len(live)
        return rep
    try:
        return await _bt(build)
    except engine.SpecError as e:
        _spec_error(e)


# ── Relative value & market making ─────────────────────────────────────────
@router.get("/api/v1/quant/pairs/scan")
async def pairs_scan(request: Request, preset: Optional[str] = None, symbols: Optional[str] = None,
                     years: float = Query(2.0, ge=0.5, le=10), min_corr: float = Query(0.4, ge=0, le=0.99)):
    """Engle–Granger cointegration scan of every pair in a universe."""
    from api.quant import data, pairs
    _user(request)
    try:
        syms = data.resolve_universe({"preset": preset} if preset else {"symbols": (symbols or "").split(",")})[0]
        return await _bt(pairs.scan, syms, years, 25, min_corr)
    except (ValueError, pairs.PairsError) as e:
        _spec_error(e)
    except asyncio.TimeoutError:
        raise HTTPException(504, "The pairs scan took too long — try fewer tickers.")


@router.get("/api/v1/quant/pairs/backtest")
async def pairs_backtest(request: Request, a: str, b: str, lookback: int = 252, entry: float = 2.0, exit: float = 0.5,
                         stop: float = 4.0, max_hold: int = 60, bps: float = 3.0, start: Optional[str] = None):
    """Rolling-window (no look-ahead) z-score backtest of one pair."""
    from api.quant import pairs
    _user(request)
    try:
        return await _bt(pairs.backtest, a, b, lookback, entry, exit, stop, max_hold, bps, start)
    except pairs.PairsError as e:
        _spec_error(e)


@router.get("/api/v1/quant/mm")
async def market_making(request: Request, symbol: str = "SPY", interval: str = Query("1m", pattern="^(1m|2m|5m)$"),
                        half_spread_bps: float = 1.0, aversion: float = 1.0, max_inventory: int = 10,
                        lot: int = 100, rebate_per_share: float = 0.0):
    """Avellaneda–Stoikov market-making simulation on intraday bars vs symmetric quoting."""
    from api.marketdata import core
    from api.quant import mm
    _user(request)
    try:
        return await _bt(mm.simulate, symbol, interval, half_spread_bps, aversion, max_inventory, lot, rebate_per_share)
    except ValueError as e:
        _spec_error(e)
    except core.NotFound as e:
        raise HTTPException(404, str(e))
    except core.Upstream as e:
        raise HTTPException(503, str(e))


@router.get("/api/v1/macro-trader/deep")
async def macro_trader_deep(request: Request, series: str = Query("tactical", pattern="^(tactical|strategic|all_weather)$")):
    """In-depth analysis of the Macro Quant Trader's model books (walk-forward backtests)."""
    from api.quant import deep
    _user(request)
    if series == "all_weather":
        from api.marketdata import bridgewater
        aw = await asyncio.to_thread(bridgewater.all_weather, 0.10, 2.0)
        rows = aw["curves"]
        dates = [r["date"] for r in rows]
        s_ = [rows[i]["aw"] / rows[i - 1]["aw"] - 1 if i else 0.0 for i in range(len(rows))]
        b_ = [rows[i]["6040"] / rows[i - 1]["6040"] - 1 if i else 0.0 for i in range(len(rows))]
        return await asyncio.to_thread(deep.report, dates[1:], s_[1:], 52, b_[1:], None, "All Weather (unlevered)", "60/40")
    from api.model.engine import run_model
    res = await run_model(None, user="system")
    bt = (res or {}).get("backtest") or {}
    curve = bt.get("equity_curve") or []
    if not curve:
        raise HTTPException(503, "The macro model backtest isn't available yet.")
    key = "model" if series == "tactical" else "strategic"
    # the book's full history; the 60/40 benchmark is blank (NaN) before both of its legs exist
    rows = [c for c in curve if c.get(key) is not None]
    dates = [pd_month_end(c["month"]) for c in rows]
    # the curve is growth of $1 *after* each month, so the first point is (1 + first month's return)
    s_ = [rows[0][key] - 1] + [rows[i][key] / rows[i - 1][key] - 1 for i in range(1, len(rows))]
    nan = float("nan")
    b_ = [nan] + [rows[i]["sixty_forty"] / rows[i - 1]["sixty_forty"] - 1 if rows[i].get("sixty_forty") is not None
                  and rows[i - 1].get("sixty_forty") is not None else nan for i in range(1, len(rows))]
    label = "Tactical model book (net of costs)" if series == "tactical" else "Strategic model book (net of costs)"
    rep = await asyncio.to_thread(deep.report, dates, s_, 12, b_, None, label, "60/40")
    if bt.get("returns_are"):
        rep["notes"].insert(0, f"The model book's returns are {bt['returns_are']} — add the T-bill rate for total returns. "
                               "The 60/40 benchmark is measured the same way.")
    return rep


def pd_month_end(m: str) -> str:
    """The last calendar day of month `m` ("YYYY-MM") as "YYYY-MM-DD"."""
    import calendar
    y, mo = int(m[:4]), int(m[5:7])
    return f"{y}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}"


@router.get("/api/v1/macro-trader")
async def macro_trader_status(request: Request):
    """The macro trader (paper): positions, equity and trades."""
    from api import macro_trader
    _user(request)
    return await macro_trader.status()


@router.post("/api/v1/macro-trader/run")
async def macro_trader_run(request: Request):
    """Run the macro trader's cycle now."""
    from api import macro_trader
    u = _user(request, ("pm",))
    res = await macro_trader.run(force=True)
    await asyncio.to_thread(_audit, u["username"], "macro_run",
                            f"Macro trader run: {res.get('filled', 0)} filled, {res.get('orders', 0)} new orders"
                            + (" (rebalanced)" if res.get("rebalanced") else ""))
    return res


@router.put("/api/v1/macro-trader/settings")
async def macro_trader_settings(body: MacroSettingsIn, request: Request):
    """Change the macro trader's settings."""
    from api import macro_trader
    u = _user(request, ("pm",))
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        s = await asyncio.to_thread(macro_trader.update_settings, changes)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await asyncio.to_thread(_audit, u["username"], "macro_settings",
                            "Macro trader settings: " + ", ".join(f"{k} → {v}" for k, v in changes.items()))
    return s


@router.post("/api/v1/macro-trader/reset")
async def macro_trader_reset(body: MacroResetIn, request: Request):
    """Reset the macro trader."""
    from api import macro_trader
    u = _user(request, ())                                   # admin only
    try:
        await asyncio.to_thread(macro_trader.reset, body.capital)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await asyncio.to_thread(_audit, u["username"], "macro_reset", "Macro trader reset")
    return await macro_trader.status()


def _audit(user: str, action: str, text: str) -> None:
    try:
        from api import audit_store
        audit_store.add_decision(action, text, user=user, target="trader")
    except Exception:
        pass


try:                                   # the options decision engine (work in progress, not yet in version control)
    from api.routers.options_engine import router as options_engine_router
    router.include_router(options_engine_router)
except ImportError:                    # pragma: no cover — absent in a clean checkout
    pass
