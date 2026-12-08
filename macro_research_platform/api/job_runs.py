"""
How each scheduled job last ran: when, for how long, and whether it succeeded, warned or failed.

The scheduler only knew each job's *next* run. Most jobs catch their own errors and log a warning (so one failure never
stops the scheduler), which also made a failing job invisible unless someone read the log. `instrument(scheduler)` wraps
every function given to `add_job`: the run's outcome is "error" when it raises, "warned" when it logged a warning or
error while running (in the job's own thread or task), else "ok". The record is kept in memory and on disk
(data/processed/job_runs.json) so a restart does not forget a job that has been failing; `status()` lists jobs worst
first with their next run.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

STATE = Path(__file__).resolve().parents[1] / "data" / "processed" / "job_runs.json"     # gitignored
SAVE_EVERY_S = 60.0
KEEP_MESSAGES = 3

_current: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar("job_run", default=None)
_runs: Dict[str, Dict[str, Any]] = {}
_lock = threading.Lock()
_saved_at = 0.0
_scheduler = None
_handler_installed = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class _CaptureWarnings(logging.Handler):
    """Collects WARNING+ records logged while a job runs (same thread or task as the job)."""
    def emit(self, record: logging.LogRecord) -> None:
        run = _current.get()
        if run is None or record.levelno < logging.WARNING:
            return
        # yfinance logs every symbol it has no earnings or fundamentals for at ERROR ("possibly delisted") — e.g. small
        # Tallinn listings that trade daily; the platform's own code logs a warning when a fetch it needs fails
        if record.name == "yfinance" or record.name.startswith("yfinance."):
            return
        try:
            msg = record.getMessage()
        except Exception:                                                    # noqa: BLE001
            msg = str(record.msg)
        run["warnings"].append(f"{record.levelname}: {msg}"[:300])


def _load() -> None:
    try:
        saved = json.loads(STATE.read_text())
        if isinstance(saved, dict):
            _runs.update({k: v for k, v in saved.items() if isinstance(v, dict)})
    except Exception:                                                        # noqa: BLE001 — first run / unreadable
        pass


def _save(force: bool = False) -> None:
    global _saved_at
    if not force and time.time() - _saved_at < SAVE_EVERY_S:
        return
    try:
        with _lock:
            body = json.dumps(_runs, default=str)
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(body)
        tmp.replace(STATE)
        _saved_at = time.time()
    except Exception as e:                                                   # noqa: BLE001 — never fail a job for this
        logging.getLogger(__name__).debug("[jobs] run record not saved: %s", e)


def _start(job_id: str) -> Dict[str, Any]:
    return {"job": job_id, "started": time.time(), "warnings": []}


def _finish(run: Dict[str, Any], error: Optional[BaseException]) -> None:
    secs = round(time.time() - run["started"], 2)
    outcome = "error" if error is not None else "warned" if run["warnings"] else "ok"
    with _lock:
        r = _runs.setdefault(run["job"], {"runs": 0, "failures_in_row": 0})
        before = r.get("outcome")
        r.update(runs=r.get("runs", 0) + 1, last_started=datetime.fromtimestamp(run["started"], timezone.utc)
                 .isoformat(timespec="seconds"), last_finished=_now(), seconds=secs, outcome=outcome)
        if outcome == "ok":
            r["last_success"] = r["last_finished"]
            r["failures_in_row"] = 0
            r.pop("messages", None)
        else:
            r["failures_in_row"] = r.get("failures_in_row", 0) + 1
            msgs = ([f"{type(error).__name__}: {error}"[:300]] if error is not None else []) + run["warnings"]
            r["messages"] = msgs[-KEEP_MESSAGES:]
            r["last_problem"] = r["last_finished"]
    _save(force=outcome != before)


def track(job_id: str, func: Callable) -> Callable:
    """`func` wrapped to record each run under `job_id` (sync or async; re-raises, so the scheduler still sees errors)."""
    if getattr(func, "_job_runs_tracked", False):
        return func
    target = func.func if isinstance(func, functools.partial) else func
    if asyncio.iscoroutinefunction(target):
        @functools.wraps(target)
        async def run_async(*a, **k):
            run = _start(job_id)
            token = _current.set(run)
            try:
                out = await func(*a, **k)
            except BaseException as e:
                _finish(run, e)
                raise
            finally:
                _current.reset(token)
            _finish(run, None)
            return out
        run_async._job_runs_tracked = True                                     # type: ignore[attr-defined]
        return run_async

    @functools.wraps(target)
    def run_sync(*a, **k):
        run = _start(job_id)
        token = _current.set(run)
        try:
            out = func(*a, **k)
        except BaseException as e:
            _finish(run, e)
            raise
        finally:
            _current.reset(token)
        _finish(run, None)
        return out
    run_sync._job_runs_tracked = True                                          # type: ignore[attr-defined]
    return run_sync


def instrument(scheduler) -> None:
    """Make every later `scheduler.add_job(func, …, id=…)` record its runs. Call once, before the first add_job."""
    global _scheduler, _handler_installed
    _scheduler = scheduler
    if not _handler_installed:
        logging.getLogger().addHandler(_CaptureWarnings(level=logging.WARNING))
        _handler_installed = True
        _load()
    if getattr(scheduler, "_job_runs_instrumented", False):
        return
    original = scheduler.add_job

    def add_job(*args, **kwargs):
        job_id = kwargs.get("id") or getattr(kwargs.get("func") or (args[0] if args else None), "__name__", "job")
        if "func" in kwargs:
            kwargs["func"] = track(job_id, kwargs["func"])
        elif args and callable(args[0]):
            args = (track(job_id, args[0]),) + tuple(args[1:])
        return original(*args, **kwargs)
    scheduler.add_job = add_job
    scheduler._job_runs_instrumented = True


def status() -> Dict[str, Any]:
    """Every scheduled job with its last run and next run, failing and warning jobs first."""
    nxt: Dict[str, Optional[str]] = {}
    try:
        if _scheduler is not None and _scheduler.running:
            for j in _scheduler.get_jobs():
                nxt[j.id] = j.next_run_time.isoformat(timespec="seconds") if j.next_run_time else None
    except Exception:                                                        # noqa: BLE001
        pass
    with _lock:
        ids = set(_runs) | set(nxt)
        rows: List[Dict[str, Any]] = [{"id": i, "next_run": nxt.get(i), "scheduled": i in nxt, **_runs.get(i, {"runs": 0})}
                                      for i in ids]
    order = {"error": 0, "warned": 1, None: 2, "ok": 3}
    rows.sort(key=lambda r: (order.get(r.get("outcome"), 2), r["id"]))
    summary = {k: sum(1 for r in rows if r.get("outcome") == k) for k in ("ok", "warned", "error")}
    summary["not_run_yet"] = sum(1 for r in rows if not r.get("runs"))
    return {"jobs": rows, "summary": summary, "checked_at": _now()}
