"""
Macro Terminal API — application entry point.

Run (from macro_research_platform/):  uvicorn api.main:socket_app --port 8000      (socket_app = FastAPI + Socket.IO)

What lives here
    This module ASSEMBLES the application; endpoint logic lives in api/routers/ (one module per topic). It holds:
      1. App construction       FastAPI app, NaN-safe JSON responses (api/core/json_safe), global exception handler
      2. Middleware             GZip; CORS (FRONTEND_ORIGINS); authentication → fund selection → position, in that
                                order (api/core/access.auth_middleware)
      3. Router registration    every api/routers/* module (see the include_router block)
      4. Startup / shutdown     `lifespan`: the scheduler and its jobs, cache warm-up, background monitors
      5. Remaining endpoints    health and methodology, data freshness and the data pipeline, /api/ask, /api/regime,
                                the FOMC blackout calendar, the price WebSocket

Scheduled jobs (UTC; APScheduler, started in `lifespan`)
    06:00 daily        daily_pipeline_06utc        rebuild the processed macro dataset
    06:05 daily        apply_splits                stock splits on held positions, every fund (api/corporate_actions)
    06:30 weekdays     governance_reconcile        positions vs fills ledger, funds with governance on
    every 60 s         consolidated_price_refresh  prices for live tiles
    every 15 min       consolidated_macro_refresh  macro series
    every 5 min        mkt_price_alerts            user price alerts
    21:15 weekdays     post_close_refresh          after the US close
    21:30 weekdays     daily_nav_snapshot          NAV, positions and model P&L of every fund (+ catch-up at start)
    21:45 weekdays     stock_ideas_post_close      stock idea screen
    07:15 tue-sat      fscreen_build               fundamental screener table (new filings only), saved-screen alerts
    08:30 tue-sat      event_feeds_build           event feeds: the previous day's Form 4s, 8-Ks and 13Ds; watchlist alerts
    09:15 / 19:15      world_announcements         company announcements from 8 non-US exchanges (after the Asian / European close)
    23:00 mon-fri      consensus_snapshot          analyst consensus for the global universe (49 markets), kept daily
    22:20 / 22:35      auto_book_run / macro_trader_run   the paper traders
    on start           catch-up pipeline, NAV catch-up, split check, if a scheduled run was missed while offline

Where to find things
    docs/CODEBASE_MAP.md lists every module with what it does; shared router helpers are in api/core/web.py.
    Data and regime state: api/regime_data.py · macro calendar: api/macro_calendar.py · the book and its risk:
    api/routers/book.py · research views: api/routers/research.py · sign-in: api/routers/auth.py.

Model stack (academic sources)
    Regime: growth × inflation classifier · Recession: logistic + Estrella–Mishkin probit (1998) + Sahm rule (2019)
    LEI composite: Conference Board method · Credit impulse: Biggs, Mayer & Pick (2010) · Risk parity: Qian (2005)
    Financial conditions: Adrian, Boyarchenko & Giannone (2019)
"""

import sys
import os
import re
import logging
import threading
import time
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional, Any

# MUST be before any project imports
_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(_ROOT))

# FIXED: Tier 1A - Load environment variables from .env file
from dotenv import load_dotenv
load_dotenv()

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from api.core.json_safe import SafeJSONResponse as JSONResponse  # NaN-safe

# FIXED: R-01 - APScheduler for automated data pipeline
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

# FIXED: Phase 1 - Canonical Price Cache

# R-01: the real data pipeline (fetch FRED + Yahoo, write this month's CSV row, clear
# cache). A logging-only stub stood in for it, so the scheduler and the manual refresh
# endpoint did nothing and the CSV went stale.
from api.data_pipeline import run_daily_pipeline

# FIXED: Socket.IO for real-time updates
import socketio

# FIXED: Dynamic CORS origins from environment
FRONTEND_ORIGINS = os.environ.get(
    'ALLOWED_ORIGINS',
    'http://localhost:5173,http://localhost:3000,http://localhost:3002'
).split(',')

_VITE_ORIGIN = re.compile(r"^http://(localhost|127\.0\.0\.1):51(7[3-9]|[89]\d)$")


def _socket_origin_allowed(origin, environ=None) -> bool:
    """The configured origins, plus the Vite dev server on this machine at any port it may move to (5173–5199): when
    5173 is taken Vite serves on 5174, and the live socket was refused there — every real-time push silently stopped."""
    return bool(origin) and (origin in FRONTEND_ORIGINS or bool(_VITE_ORIGIN.match(origin)))


sio = socketio.AsyncServer(
    cors_allowed_origins=_socket_origin_allowed,
    async_mode="asgi",
    logger=False,
    engineio_logger=False,
)

# FIXED (BUG 5 PERMANENT): Regime classification configuration
RISK_OFF_REGIMES = {"Stagflation", "Slowdown", "Recession"}
RISK_ON_REGIMES = {"Goldilocks", "Reflation"}
REGIME_BASE_SCORES = {
    "Goldilocks": +0.60,
    "Reflation": +0.40,
    "Stagflation": -0.40,
    "Slowdown": -0.60,
}

# FIXED (Fix 9): Single canonical inception date constant
PORTFOLIO_INCEPTION_DATE = "2024-01-01"

# CANONICAL PRICE CACHE (Fix 8) — Single source of truth for market prices

_price_cache: Dict[str, Dict[str, Any]] = {}
_price_cache_timestamp: Optional[datetime] = None
_price_cache_ttl = 60  # 60 seconds




# DYNAMIC PORT CONFIGURATION — Never hardcode ports

import socket



def find_free_port(preferred: int = 8000, fallbacks=None) -> int:
    """Return the first available port from the preferred list."""
    if fallbacks is None:
        fallbacks = [8001, 8002, 8080, 9000]
    candidates = [preferred] + fallbacks

    for port in candidates:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("", port))
                return port
        except OSError:
            continue

    # Last resort: let OS assign any free port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def write_port_file(port: int, path: str = ".api_port") -> None:
    """Write the active port to a shared file for frontend to read."""
    # Write to project root (one level up from api/)
    port_path = _ROOT / path
    try:
        with open(port_path, "w") as f:
            f.write(str(port))
        logger.info(f"[MACRO OS] API running on port {port}")
        logger.info(f"[MACRO OS] Port written to {port_path}")
    except Exception as e:
        logger.warning(f"[MACRO OS] Could not write port file: {e}")


def read_port_file(path: str = ".api_port") -> int | None:
    """Read the port from the shared file."""
    port_path = _ROOT / path
    try:
        with open(port_path, "r") as f:
            content = f.read().strip()
            port = int(content)
            return port
    except (FileNotFoundError, ValueError):
        return None




from api.macro_calendar import lru_cache_with_ttl, _fetch_fomc_meetings, _fomc_blackout_start


# FIXED: Import data validation layer (new architecture)

# FIXED: Phase 7 - New consolidated data architecture (safe migration)
from api.services.refresh_coordinator import refresh_coordinator
from api.diagnostics import router as health_router, diagnostics_router

# ═══════════════════════════════════════════════════════════════════════════════
# MODEL VALIDATION - Forecast Tracking Integration (Phase 1-10)
# ═══════════════════════════════════════════════════════════════════════════════

# FIXED: Phase 3 - Import Pydantic models from schemas module
from api.schemas.models import AskResponse, AskRequest

try:
    from src.models.recession_risk.recession_model import (
        get_current_recession_probability,  # noqa: F401 — availability probe
        get_sahm_rule_signal,  # noqa: F401 — availability probe
    )
    _RECESSION_OK = True
except Exception as _e:
    logging.warning(f"recession_model import failed: {_e}")
    _RECESSION_OK = False

try:
    from src.models.leading_indicators.lei_composite import LEICompositeModel  # noqa: F401 — availability probe
    _LEI_OK = True
except Exception as _e:
    logging.warning(f"lei_composite import failed: {_e}")
    _LEI_OK = False

try:
    from src.models.credit.credit_impulse_model import CreditImpulseModel  # noqa: F401 — availability probe
    _CREDIT_OK = True
except Exception as _e:
    logging.warning(f"credit_impulse_model import failed: {_e}")
    _CREDIT_OK = False

try:
    from src.models.portfolio_construction.risk_parity import RiskParityAllocator  # noqa: F401 — availability probe
    _RISKPARITY_OK = True
except Exception as _e:
    logging.warning(f"risk_parity import failed: {_e}")
    _RISKPARITY_OK = False

# Optional research models (src/): whether each module is present, without importing it. These flags only feed
# the health report — an empty `try` used to set them True unconditionally.
import importlib.util as _ilu


def _module_present(name: str) -> bool:
    try:
        return _ilu.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


# NOTE: this is a file-existence check, not a wiring check. Nothing in the running app imports
# financial_conditions_model (only the dead pipeline.py did), so /api/health reports
# "fin_conditions": true for a model no code path calls, and the UI renders that as a green
# tick. Seven sibling flags computed here were never read by anything and have been removed;
# this one survives only because SystemStatusBadge.tsx and SystemHealthSection.tsx consume it.
_FC_OK = _module_present("src.models.macro_regime.financial_conditions_model")

try:
    from src.models.macro_regime.classifier import classify_regime  # noqa: F401 — availability probe
    _CLASSIFIER_OK = True
except Exception as _e:
    logging.warning(f"classifier import failed: {_e}")
    _CLASSIFIER_OK = False

try:
    from src.models.macro_regime.regime_model import compute_group_scores  # noqa: F401 — availability probe
    _REGIME_MODEL_OK = True
except Exception as _e:
    logging.warning(f"regime_model import failed: {_e}")
    _REGIME_MODEL_OK = False

try:
    from src.features.macro_features import compute_all_transforms as compute_all_features  # noqa: F401 — availability probe
    _FEATURES_OK = True
except Exception as _e:
    logging.warning(f"macro_features import failed: {_e}")
    _FEATURES_OK = False

logger = logging.getLogger(__name__)

# GLOBAL UTILITY FUNCTIONS



# FIXED (BUG 2): Single cached DXY helper for consistency
_DXY_CACHE: Optional[Dict[str, Any]] = None
_DXY_CACHE_TIMESTAMP: Optional[datetime] = None
_DXY_CACHE_TTL = 60  # 60 seconds





# FIXED (BUG 1+2 PERMANENT): Dynamic FX sanity bounds from historical data ±4σ
def _build_fx_sanity_bounds(symbol: str, lookback: str = "2y") -> tuple[float, float]:
    """Derive sanity bounds from 2Y history ± 4σ."""
    try:
        import yfinance as yf
        hist = yf.Ticker(symbol).history(period=lookback)
        if len(hist) < 30:
            return (0.0001, 9999.0)  # no bound if no history
        prices = hist["Close"].dropna()
        mean = prices.mean()
        std = prices.std()
        lo = max(0.0001, mean - 4 * std)
        hi = mean + 4 * std
        logger.debug(f"FX bounds {symbol}: {lo:.4f}–{hi:.4f} (mean={mean:.4f}, σ={std:.4f})")
        return (lo, hi)
    except Exception as e:
        logger.warning(f"FX bounds failed for {symbol}: {e}")
        return (0.0001, 9999.0)




# Cache bounds for 24 hours — recalculate daily
@lru_cache_with_ttl(ttl_seconds=86400)
def _get_all_fx_bounds() -> dict:
    """Get dynamic sanity bounds for all FX pairs."""
    tickers = {
        "EUR/USD": "EURUSD=X",
        "GBP/USD": "GBPUSD=X",
        "USD/JPY": "JPY=X",
        "AUD/USD": "AUDUSD=X",
        "USD/CAD": "CAD=X",
        "USD/CHF": "CHF=X",
        "NZD/USD": "NZDUSD=X",
        "USD/SEK": "SEK=X",
        "USD/CNH": "CNH=X",
        "USD/MXN": "MXN=X",
        "USD/BRL": "BRL=X",
        "USD/ZAR": "ZAR=X",
        "USD/INR": "INR=X",
    }
    return {pair: _build_fx_sanity_bounds(ticker) for pair, ticker in tickers.items()}


# The dashboard response cache lives in the handler (mode -> (timestamp, data), 60s TTL with
# stale-while-revalidate). This module only needs to invalidate it and report its age, so it goes
# through the accessor instead of holding a second dict of the same name. That second dict was what
# the daily pipeline invalidated while every reader read the handler's, so cache_cleared was always
# true and nothing was cleared, and cacheAgeSeconds was time.time() minus a timestamp only ever 0.0.
def _served_dashboard_cache() -> Dict[str, Any]:
    from api.handlers.dashboard_handler import served_cache
    return served_cache()


# Reusable async response cache (P1 perf) — see api/utils/cache.py.
# Endpoints that re-fetch live FRED/market data every call (health, cot, calendar, ...) run
# 3-8s and saturate the event loop on dashboard mount; a short per-endpoint TTL makes repeat
# calls instant without changing the data's meaning.
from api.utils.cache import ttl_cache
_DASHBOARD_CACHE_LOCK = threading.Lock()

# FIXED: R-01 - APScheduler for automated data pipeline
# A job that misses its time by up to 10 minutes (slow start-up, a sleeping laptop) still runs, once (coalesce). The
# 1-second default silently skipped the run-now start-up jobs whenever start-up took longer.
# A daily job whose time passes while the Mac sleeps is run on waking only within its grace window; the default (10
# minutes) skipped most of them for the day — the machine wakes for a moment every 15–18 minutes overnight. Morning
# data jobs may run up to 12 hours late; post-close jobs until 23:55 UTC (still the same trading day's close, never
# tomorrow's date); monthly jobs up to 3 days (docs/UPGRADE_ROUND_2026-11-23.md §83).
MORNING_GRACE = 12 * 3600
MONTHLY_GRACE = 3 * 24 * 3600


def _grace_to_midnight(hour: int, minute: int) -> int:
    """Seconds from a job's scheduled UTC time to 23:55 UTC the same day."""
    return max(600, (23 * 3600 + 55 * 60) - (hour * 3600 + minute * 60))


_scheduler = AsyncIOScheduler(timezone="UTC", job_defaults={"misfire_grace_time": 600, "coalesce": True})
# every job added from here on records how its runs went (api/job_runs.py; System health → Scheduled jobs)
from api import job_runs as _job_runs
_job_runs.instrument(_scheduler)
# Strong references to long-running startup tasks (asyncio keeps only weak ones, so an
# unreferenced warm loop can be garbage-collected and silently stop).
_BACKGROUND_TASKS: set = set()

from api.regime_data import PROJECT_ROOT, _fetch_fresh_fred_value, load_processed_data







# MODULE 4: VALUATION FILTER



# MODULE 5: CROSS-ASSET MOMENTUM VETO



# MODULE 6: CORRELATION REGIME ADJUSTMENT



# MODULE 7: SIGNAL HIERARCHY & OVERRIDE LOGIC



def start_scheduled_jobs():
    # FIXED: R-01 - Start APScheduler with data pipeline jobs
    logger.info("[STARTUP] Initializing APScheduler for automated data pipeline")
    try:
        _scheduler.start()
        if os.getenv("AUDIT_WORM_BUCKET"):
            from api import audit_store, funds
            def archive_funds():
                for _ in funds.for_each():
                    audit_store.archive_verified_entries()
            _scheduler.add_job(archive_funds,
                               trigger="interval", minutes=1, id="audit_worm_archive")

        # Daily at 06:00 UTC - full data refresh
        _scheduler.add_job(
            func=lambda: run_daily_pipeline(_served_dashboard_cache(), _DASHBOARD_CACHE_LOCK),
            trigger=CronTrigger(hour=6, minute=0),
            id="daily_pipeline_06utc",
            replace_existing=True, misfire_grace_time=MORNING_GRACE)
        logger.info("[STARTUP] Scheduled daily_pipeline_06utc at 06:00 UTC")

        # Once after the US close. The CSV is monthly, so re-running the ~36-request
        # pipeline every 15 minutes only burned FRED's rate limit.
        _scheduler.add_job(
            func=lambda: run_daily_pipeline(_served_dashboard_cache(), _DASHBOARD_CACHE_LOCK),
            trigger=CronTrigger(day_of_week="mon-fri", hour=21, minute=15),
            id="post_close_refresh",
            replace_existing=True, misfire_grace_time=_grace_to_midnight(21, 15))
        logger.info("[STARTUP] Scheduled post_close_refresh at 21:15 UTC weekdays")

        # Daily NAV snapshot (the fund's track record) after the US close.
        from api.routers.fund import take_nav_snapshot as _take_one_snapshot

        async def take_nav_snapshot():
            """Every fund's daily NAV (each in its own database and base currency)."""
            from api import funds as _funds
            for f in _funds.list_funds():
                tok = _funds.CURRENT.set(f["id"])
                try:
                    await _take_one_snapshot()
                except Exception as e:                                    # noqa: BLE001 — one fund must not stop the rest
                    logger.warning("[nav] snapshot for fund %s failed: %s", f["id"], e)
                finally:
                    _funds.CURRENT.reset(tok)
        _scheduler.add_job(
            func=take_nav_snapshot,
            trigger=CronTrigger(day_of_week="mon-fri", hour=21, minute=30),
            id="daily_nav_snapshot",
            replace_existing=True, misfire_grace_time=_grace_to_midnight(21, 30))
        logger.info("[STARTUP] Scheduled daily_nav_snapshot at 21:30 UTC weekdays")

        # The cron only fires while the server is up: when it starts after today's close and today's NAV is missing,
        # record it now (same day, so the marks are still today's). Earlier missed days stay as gaps — a snapshot taken
        # later would use later prices.
        async def _nav_catch_up():
            from datetime import datetime as _dt, timezone as _tz
            from api import fund_store
            now = _dt.now(_tz.utc)
            if now.weekday() < 5 and (now.hour, now.minute) >= (21, 30):
                from api import funds as _funds
                for f in _funds.list_funds():                             # each fund's own record
                    tok = _funds.CURRENT.set(f["id"])
                    try:
                        have = {r.get("date") for r in (fund_store.nav_history() or [])}
                        if now.date().isoformat() not in have:
                            await _take_one_snapshot()
                            logger.info("[STARTUP] daily_nav_snapshot caught up for fund %s, %s", f["id"], now.date())
                    except Exception as e:                                # noqa: BLE001
                        logger.warning("[STARTUP] NAV catch-up failed for fund %s: %s", f["id"], e)
                    finally:
                        _funds.CURRENT.reset(tok)
        _scheduler.add_job(func=_nav_catch_up, trigger="date", id="nav_catch_up", replace_existing=True)

        # Stock splits on held positions (every fund): unambiguous ones applied, the rest left for review.
        async def _apply_splits():
            from api import corporate_actions as _ca, funds as _funds
            for f in _funds.list_funds():
                tok = _funds.CURRENT.set(f["id"])
                try:
                    r = await asyncio.to_thread(_ca.apply_pending_automatically)
                    if r["applied"] or r["needs_review"]:
                        logger.info("[corp-actions] fund %s: %d applied, %d for review", f["id"],
                                    len(r["applied"]), len(r["needs_review"]))
                except Exception as e:                                    # noqa: BLE001
                    logger.warning("[corp-actions] fund %s failed: %s", f["id"], e)
                finally:
                    _funds.CURRENT.reset(tok)
        _scheduler.add_job(func=_apply_splits, trigger=CronTrigger(hour=6, minute=5), id="apply_splits",
                           replace_existing=True, misfire_grace_time=MORNING_GRACE)
        _scheduler.add_job(func=_apply_splits, trigger="date", id="apply_splits_startup", replace_existing=True)

        # Massive (Polygon) store of daily bars for every US stock: backfill two years once (resumable, ~1¾ h at the
        # free plan's 5 requests a minute), then top up after each US close. No-op without MASSIVE_API_KEY.
        def _massive_topup():
            from api.providers import massive as _massive
            if _massive.start_backfill():
                logger.info("[massive] backfill / top-up started: %s missing days", _massive.status()["missing"])
        # Started directly, not as a run-now scheduler job: a "date" job added before the scheduler starts is skipped as
        # a misfire when start-up takes longer than the 1 s default grace (the backfill silently never resumed).
        threading.Thread(target=_massive_topup, name="massive-startup", daemon=True).start()
        # 05:30 UTC (after midnight in New York): the free plan releases a day only once it has closed
        _scheduler.add_job(func=_massive_topup, trigger=CronTrigger(day_of_week="tue-sat", hour=5, minute=30),
                           id="massive_topup", replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)

        # Fundamental screener (FSCR, api/marketdata/fundamental_screen.py): rebuild after the price top-up — only
        # companies with a new filing are re-read — then re-run saved screens and alert on new entries. On start, build
        # once if the table is missing or more than two days old. FSCREEN=0 disables.
        def _fscreen_build():
            if os.getenv("FSCREEN") == "0" or os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
                return
            from api.marketdata import fundamental_screen as _fs
            if _fs.start_build():
                logger.info("[fscreen] rebuild started")
        _scheduler.add_job(func=_fscreen_build, trigger=CronTrigger(day_of_week="tue-sat", hour=7, minute=15),
                           id="fscreen_build", replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)

        def _fscreen_startup():
            from api.marketdata import fundamental_screen as _fs
            t = _fs.TABLE_FILE
            if not t.exists() or time.time() - t.stat().st_mtime > 2 * 86400:
                _fscreen_build()
        threading.Timer(120, _fscreen_startup).start()           # after start-up work settles

        # Event feeds (api/marketdata/event_feeds.py): yesterday's SEC filings once SEC has published its daily index.
        # EVENT_FEEDS=0 disables.
        def _event_feeds_build():
            if os.getenv("EVENT_FEEDS") == "0" or os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
                return
            from api.marketdata import event_feeds as _ef
            if _ef.start_build():
                logger.info("[events] feed build started")
        _scheduler.add_job(func=_event_feeds_build, trigger=CronTrigger(day_of_week="tue-sat", hour=8, minute=30),
                           id="event_feeds_build", replace_existing=True, misfire_grace_time=6 * 3600, coalesce=True)

        def _event_feeds_startup():
            from api.marketdata import event_feeds as _ef
            s = _ef.SNAPSHOT
            if not s.exists() or time.time() - s.stat().st_mtime > 86400:
                _event_feeds_build()
        threading.Timer(300, _event_feeds_startup).start()       # after the screener's start-up check

        # Company announcements outside the US (api/marketdata/world_announcements.py): each exchange's disclosure list,
        # twice a day, 09:15 and 19:15 UTC (after the Asian close and after the European close). WORLD_ANNOUNCEMENTS=0 disables.
        def _world_announcements():
            if os.getenv("WORLD_ANNOUNCEMENTS") == "0" or os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
                return
            from api.marketdata import world_announcements as _wa
            if _wa.start_run():
                logger.info("[wann] announcement run started")
        _scheduler.add_job(func=_world_announcements, trigger=CronTrigger(day_of_week="mon-sat", hour="9,19", minute=15),
                           id="world_announcements", replace_existing=True, misfire_grace_time=4 * 3600, coalesce=True)

        def _world_announcements_startup():
            from api.marketdata import world_announcements as _wa
            last = _wa.last_run()
            if not last or (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() > 12 * 3600:
                _world_announcements()
        threading.Timer(360, _world_announcements_startup).start()

        # Daily consensus snapshots (api/marketdata/consensus_snapshots.py): the global universe's analyst consensus,
        # recorded every weekday after the US close. A missed day is lost for good, so start-up also fills today's
        # if the scheduled run hasn't happened. CONSENSUS_SNAPSHOTS=0 disables.
        def _consensus_snapshot():
            if os.getenv("CONSENSUS_SNAPSHOTS") == "0" or os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
                return
            from api.marketdata import consensus_snapshots as _cs
            if _cs.start_run():
                logger.info("[consensus] snapshot started")
        _scheduler.add_job(func=_consensus_snapshot, trigger=CronTrigger(day_of_week="mon-fri", hour=23, minute=0),
                           id="consensus_snapshot", replace_existing=True, misfire_grace_time=8 * 3600, coalesce=True)

        def _consensus_startup():
            from api.marketdata import consensus_snapshots as _cs
            now = datetime.now(timezone.utc)
            if now.weekday() < 5 and now.hour >= 23 and not _cs.recorded_today():
                _consensus_snapshot()
        threading.Timer(420, _consensus_startup).start()

        # Operations monitor: feed state changes every 10 minutes, the accuracy audit after each US close (api/ops_monitor.py)
        def _ops_feeds():
            from api import ops_monitor as _ops
            try:
                for ev in _ops.check_feeds():
                    # a recovery is news, not a problem: only a feed getting worse marks the job "warned" (§123)
                    (logger.info if ev["to"] == "live" else logger.warning)(
                        "[ops] feed %s: %s → %s", ev["source"], ev["from"], ev["to"])
            except Exception as e:                                        # noqa: BLE001
                logger.info("[ops] feed check failed: %s", e)

        def _ops_audit():
            from api import ops_monitor as _ops
            try:
                logger.info("[ops] accuracy audit: %s", _ops.run_audit().get("detail"))
            except Exception as e:                                        # noqa: BLE001
                logger.warning("[ops] accuracy audit failed: %s", e)
        # Macro monitoring (api/macro_workspace.py): keep the dashboard snapshot current, then run due account/fund
        # schedules. In-app alerts only. MACRO_MONITOR=0 disables.
        async def _macro_monitor():
            if os.getenv("MACRO_MONITOR") == "0":
                return
            from api import macro_workspace as _mw
            try:
                from api.handlers.dashboard_handler import get_dashboard_data
                await get_dashboard_data(mode="live")      # cached / stale-while-revalidate; a new build is snapshotted
            except Exception as e:                        # noqa: BLE001 — runs record stale input instead
                logger.info("[macro-monitor] dashboard refresh failed: %s", e)
            try:
                ran = await asyncio.to_thread(_mw.tick)
                if ran:
                    logger.info("[macro-monitor] ran %d schedule(s)", len(ran))
            except Exception as e:                        # noqa: BLE001
                logger.warning("[macro-monitor] tick failed: %s", e)
        _scheduler.add_job(func=_macro_monitor, trigger="interval", minutes=5, id="macro_monitor", replace_existing=True,
                           max_instances=1, coalesce=True)
        _scheduler.add_job(func=_ops_feeds, trigger="interval", minutes=10, id="ops_feeds", replace_existing=True,
                           max_instances=1, coalesce=True)
        _scheduler.add_job(func=_ops_audit, trigger=CronTrigger(day_of_week="mon-fri", hour=23, minute=30), id="ops_audit",  # after the 21:15–22:45 jobs
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=3 * 3600)

        # T+1 reconciliation of positions against the fills ledger, for funds with governance on (a break halts).
        async def _reconcile_funds():
            from api import fund_store as _fs, funds as _funds, governance as _gov
            for f in _funds.list_funds():
                tok = _funds.CURRENT.set(f["id"])
                try:
                    if (await asyncio.to_thread(_fs.get_settings)).get("governance"):
                        r = await asyncio.to_thread(_gov.reconcile, "system")
                        logger.info("[governance] fund %s reconciliation: %s", f["id"], "clean" if r["ok"] else f"{len(r['breaks'])} breaks")
                except Exception as e:                                    # noqa: BLE001
                    logger.warning("[governance] reconciliation for fund %s failed: %s", f["id"], e)
                finally:
                    _funds.CURRENT.reset(tok)
        _scheduler.add_job(func=_reconcile_funds, trigger=CronTrigger(day_of_week="mon-fri", hour=6, minute=30),
                           id="governance_reconcile", replace_existing=True, misfire_grace_time=MORNING_GRACE)

        # After the US close: score the earnings calls whose companies have reported, and remind analysts of
        # post-mortems overdue (api/earnings_preview.auto_score, api/post_mortems.remind_overdue), fund by fund.
        async def _research_follow_ups():
            from api import earnings_preview as _ep, funds as _funds, pitches as _pitches, post_mortems as _pm
            for f in _funds.list_funds():
                tok = _funds.CURRENT.set(f["id"])
                try:
                    r = await asyncio.to_thread(_ep.auto_score)
                    if r["scored"] or r["failed"]:
                        logger.info("[research] fund %s: %d earnings calls scored, %d waiting, %d failed", f["id"],
                                    r["scored"], len(r["waiting"]), len(r["failed"]))
                    closed = await asyncio.to_thread(_pitches.list_pitches, "closed")
                    sent = await asyncio.to_thread(_pm.remind_overdue, closed)
                    if sent:
                        logger.info("[research] fund %s: %d overdue post-mortem reminders", f["id"], len(sent))
                    from api import ethics as _eth                    # code-of-ethics reports due within a week / overdue
                    due = await asyncio.to_thread(_eth.remind)
                    if due:
                        logger.info("[compliance] fund %s: %d code-of-ethics reminders", f["id"], len(due))
                    from api import compliance_calendar as _cc         # the compliance calendar's due / overdue items
                    cal = await asyncio.to_thread(_cc.remind)
                    if cal:
                        logger.info("[compliance] fund %s: %d compliance-calendar reminders", f["id"], len(cal))
                except Exception as e:                                    # noqa: BLE001
                    logger.warning("[research] follow-ups for fund %s failed: %s", f["id"], e)
                finally:
                    _funds.CURRENT.reset(tok)
        _scheduler.add_job(func=_research_follow_ups, trigger=CronTrigger(day_of_week="mon-fri", hour=22, minute=45),
                           id="research_follow_ups", replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=_grace_to_midnight(22, 45))

        # OFAC's sanctions lists (api/sanctions.py): daily, and at startup when none is loaded or the copy is over a day old
        def _sanctions_refresh():
            from api import sanctions as _sx
            try:
                m = _sx.refresh()
                logger.info("[sanctions] lists refreshed: %s; %s entities", ", ".join(f"{k} {v.get('published')}" + (" (not refreshed)" if v.get("error") else "") for k, v in (m.get("sources") or {}).items()), m.get("entities"))
            except Exception as e:                                    # noqa: BLE001 — the previous lists stay
                logger.warning("[sanctions] refresh failed (previous lists kept): %s", e)
        _scheduler.add_job(func=_sanctions_refresh, trigger=CronTrigger(hour=5, minute=40), id="sanctions_refresh",
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=MORNING_GRACE)
        try:
            from api import sanctions as _sx0
            _st = _sx0.status()
            if not _st.get("loaded") or _st.get("stale") or set(_sx0.SOURCE_LISTS) - set(_st.get("sources") or {}):
                _scheduler.add_job(func=_sanctions_refresh, trigger="date", id="sanctions_refresh_startup", replace_existing=True)
        except Exception:                                             # noqa: BLE001
            pass

        # On the 1st, freeze last month's internal pack for every fund with governance on (the track record's audit trail).
        async def _archive_packs():
            from api import fund_store as _fs, funds as _funds, governance_reports as _gr
            for f in _funds.list_funds():
                tok = _funds.CURRENT.set(f["id"])
                try:
                    if (await asyncio.to_thread(_fs.get_settings)).get("governance"):
                        r = await asyncio.to_thread(_gr.archive_month)
                        logger.info("[governance] fund %s monthly pack %s: %s", f["id"], r["month"], "archived" if r["archived"] else r["reason"])
                except Exception as e:                                    # noqa: BLE001
                    logger.warning("[governance] monthly pack for fund %s failed: %s", f["id"], e)
                finally:
                    _funds.CURRENT.reset(tok)
        def _backup():
            from api import backup as _bk
            try:
                r = _bk.run_backup()
                (logger.info if r["ok"] else logger.warning)("[backup] %s: %d files%s", r["day"], len(r["files"]),
                                                              f", errors: {r['errors']}" if r["errors"] else "")
            except Exception as e:                                        # noqa: BLE001
                logger.warning("[backup] failed: %s", e)
        _scheduler.add_job(func=_backup, trigger=CronTrigger(hour=3, minute=15), id="daily_backup", replace_existing=True,
                           max_instances=1, coalesce=True, misfire_grace_time=12 * 3600)
        def _curve_snapshot():
            from api import vintage_archive as _va
            try:
                r = _va.snapshot_commodity_curves()
                logger.info("[archive] commodity curves %s: %d saved, %d failed", r["day"], len(r["saved"]), len(r["failed"]))
            except Exception as e:                                        # noqa: BLE001
                logger.warning("[archive] commodity curve snapshot failed: %s", e)
        # after the US settlement: the point-in-time history that commodity carry will be tested on
        _scheduler.add_job(func=_curve_snapshot, trigger=CronTrigger(day_of_week="mon-fri", hour=22, minute=45),
                           id="commodity_curve_snapshot", replace_existing=True, max_instances=1, coalesce=True,
                           misfire_grace_time=6 * 3600)
        def _challenger():
            from api.models_ml.recession_challenger import get_challenger
            r = get_challenger()                                          # retrains on a new month; logs the forecast
            logger.info("[challenger] %s", r.get("promotion", {}).get("status") if r.get("available") else r.get("reason"))
        # the ML challenger's shadow record: one forecast a month, scored as outcomes arrive
        _scheduler.add_job(func=_challenger, trigger=CronTrigger(hour=6, minute=30), id="recession_challenger",
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=12 * 3600)
        from api.ml.inflation_pilot import register_job as register_cpi_job
        register_cpi_job(_scheduler, MORNING_GRACE)
        from api.ml.global_vol import register_job as register_global_vol_job
        register_global_vol_job(_scheduler, MORNING_GRACE)            # global volatility shadow: settle, issue days 1–7
        from api.ml.autopilot import register_job as register_autopilot_job
        register_autopilot_job(_scheduler, MORNING_GRACE)             # 07:50 UTC: decide (advise) or apply (auto) per task
        def _ml_tasks():
            from api.ml import engine as _ml
            logger.info("[ml] tasks: %s", _ml.run_all())                  # queues a durable native_fit job if a result is not fresh; never fits here
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        def _neural_learning():
            from api.ml.continual import cycle
            logger.info("[ml] automatic neural learning: %s", cycle().get('action'))
        _scheduler.add_job(func=_neural_learning, trigger="interval", hours=6,
                           id="neural_continual_learning", replace_existing=True, max_instances=1, coalesce=True)
        _scheduler.add_job(func=_neural_learning, trigger="date", run_date=_dt.now(_tz.utc) + _td(seconds=180),
                           id="neural_learning_startup", replace_existing=True, max_instances=1)
        def _online_sources():
            from api.ml.online import cycle
            logger.info("[ml] provider supervisor: %s",cycle())
        _scheduler.add_job(func=_online_sources,trigger='interval',minutes=1,id='ml_provider_supervisor',
                           replace_existing=True,max_instances=1,coalesce=True)
        def _inst_feature_snapshot():
            from api.ml.institutional_features import collect_and_record_snapshot
            res = collect_and_record_snapshot()
            logger.info('[ml] institutional PIT feature snapshot: available=%s count=%s', res.get('available'), res.get('feature_count'))
        _scheduler.add_job(func=_inst_feature_snapshot, trigger=CronTrigger(day_of_week='mon-fri', hour=21, minute=30),
                           id='ml_institutional_feature_snapshot', replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=MORNING_GRACE)
        def _autonomous_daily():
            from api.ml.autonomous import due
            result=due()
            if result.get('action') not in ('not_due','non_session','already_completed'):
                logger.info('[ml] autonomous daily pipeline: %s',result)
        _scheduler.add_job(func=_autonomous_daily,trigger='interval',minutes=10,
                           id='ml_autonomous_daily',replace_existing=True,max_instances=1,coalesce=True)
        from api.ml.factor_discovery import request as _discover_factors
        _scheduler.add_job(func=_discover_factors, trigger=CronTrigger(day=3,hour=7,minute=30),
                           id='ml_factor_discovery',replace_existing=True,max_instances=1,coalesce=True, misfire_grace_time=MONTHLY_GRACE)
        def _retrain_check():
            # Daily, after the shadow update: submits one idempotent retraining check to the durable queue.
            from api.ml import jobs as _jobs
            _jobs.submit('retrain_check', 'scheduler', {}, idempotency_key='retrain_check:' + _dt.now(_tz.utc).strftime('%Y-%m-%d'),
                         source='schedule')
        def _quant_paper_capture():
            # opt-in scheduled decision capture for local paper deployments (api/quant/paper_schedule.py);
            # MACRO_PAPER_CAPTURE=0 disables it
            if os.getenv("MACRO_PAPER_CAPTURE") == "0":
                return
            from api.quant import paper_schedule
            paper_schedule.tick()
        _scheduler.add_job(func=_quant_paper_capture, trigger="interval", minutes=5, id="quant_paper_capture",
                           replace_existing=True, max_instances=1, coalesce=True)

        def _quant_sandbox_reconcile():
            # owned Quant sandbox containers past their wall-clock deadline or whose job ended (api/quant/sandbox.py)
            from api.quant import jobs as _qjobs
            _qjobs.reconcile_sandboxes()
        _scheduler.add_job(func=_quant_sandbox_reconcile, trigger="date", id="quant_sandbox_reconcile_startup",
                           replace_existing=True)
        _scheduler.add_job(func=_quant_sandbox_reconcile, trigger="interval", minutes=2, id="quant_sandbox_reconcile",
                           replace_existing=True, max_instances=1, coalesce=True)
        _scheduler.add_job(func=_retrain_check, trigger=CronTrigger(hour=9, minute=0), id='ml_retrain_check',
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=MORNING_GRACE)
        _scheduler.add_job(func=_discover_factors,kwargs={'shadow_only':True},trigger=CronTrigger(hour=8,minute=30),
                           id='ml_factor_shadow',replace_existing=True,max_instances=1,coalesce=True, misfire_grace_time=MORNING_GRACE)
        def _knowledge_scan():
            from api.models_ml import knowledge_scanner as _ks
            r = _ks.screen()
            logger.info("[ml] knowledge scan: %s", [x["series"] for x in r.get("results", []) if x.get("status") == "proposed"] or "nothing passed the gate")
        _scheduler.add_job(func=_ml_tasks, trigger=CronTrigger(hour=7, minute=0), id="ml_tasks", replace_existing=True,
                           max_instances=1, coalesce=True, misfire_grace_time=12 * 3600)
        _scheduler.add_job(func=_knowledge_scan, trigger=CronTrigger(day=2, hour=7, minute=30), id="ml_knowledge_scan",
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=3 * 24 * 3600)
        # after a restart: published results are served at once; a separate native_fit worker refits only what is not fresh
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        _scheduler.add_job(func=_ml_tasks, trigger="date", run_date=_dt.now(_tz.utc) + _td(seconds=60), id="ml_tasks_warm",
                           replace_existing=True, misfire_grace_time=3600)
        def _ml_diagnostics():
            from api.ml import forecast_diagnostics as _fd
            logger.info("[ml] forecast diagnostics warm: %s", _fd.warm())   # reads published records; never fits
            from api.ml import forecast_moves as _fm
            logger.info("[ml] forecast moves warm: %s tasks", len(_fm.summary()["tasks"]))   # rebuilds the served logistic only
        # daily after the 07:00 task check, and once after start-up (results are also kept on disk per published fit)
        _scheduler.add_job(func=_ml_diagnostics, trigger=CronTrigger(hour=7, minute=40), id="ml_diagnostics",
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=12 * 3600)
        _scheduler.add_job(func=_ml_diagnostics, trigger="date", run_date=_dt.now(_tz.utc) + _td(seconds=300),
                           id="ml_diagnostics_warm", replace_existing=True, misfire_grace_time=3600)
        _scheduler.add_job(func=_archive_packs, trigger=CronTrigger(day=1, hour=7, minute=0), id="governance_monthly_pack",
                           replace_existing=True, misfire_grace_time=3 * 24 * 3600, coalesce=True)

        # FIXED: Phase 7 - Add new consolidated data refresh jobs
        # Price refresh every 60 seconds via new provider architecture
        _scheduler.add_job(
            func=lambda: refresh_coordinator.refresh_prices(),
            trigger="interval",
            seconds=60,
            id="consolidated_price_refresh",
            replace_existing=True,
        )
        logger.info("[STARTUP] Scheduled consolidated_price_refresh every 60s")

        # Macro data refresh every 15 minutes
        _scheduler.add_job(
            func=lambda: refresh_coordinator.refresh_macro(),
            trigger="interval",
            minutes=15,
            id="consolidated_macro_refresh",
            replace_existing=True,
        )
        logger.info("[STARTUP] Scheduled consolidated_macro_refresh every 15min")

        # Stock ideas: rescreen the S&P 500 after the US close (an async job on the asyncio
        # scheduler). The ideas endpoint also rebuilds on demand when the list is stale.
        from api.stock_ideas import build_in_background as _ideas_build
        _scheduler.add_job(
            func=_ideas_build,
            trigger=CronTrigger(day_of_week="mon-fri", hour=21, minute=45),
            id="stock_ideas_post_close",
            replace_existing=True, misfire_grace_time=_grace_to_midnight(21, 45))
        logger.info("[STARTUP] Scheduled stock_ideas_post_close at 21:45 UTC weekdays")

        # Auto (paper) book: one trading cycle after the ideas rebuild (fills pending orders
        # at the latest open, processes exits, places orders for the next session).
        from api.auto_trader import run as _auto_run
        _scheduler.add_job(
            func=_auto_run,
            trigger=CronTrigger(day_of_week="mon-fri", hour=22, minute=20),
            id="auto_book_run",
            replace_existing=True, misfire_grace_time=_grace_to_midnight(22, 20))
        logger.info("[STARTUP] Scheduled auto_book_run at 22:20 UTC weekdays")

        # Macro Trader (paper): fills yesterday's orders at the open, marks to the close and
        # rebalances to the macro model's targets — after the auto book.
        from api.macro_trader import run as _macro_run
        _scheduler.add_job(
            func=_macro_run,
            trigger=CronTrigger(day_of_week="mon-fri", hour=22, minute=35),
            id="macro_trader_run",
            replace_existing=True, misfire_grace_time=_grace_to_midnight(22, 35))
        logger.info("[STARTUP] Scheduled macro_trader_run at 22:35 UTC weekdays")

        # Markets price alerts: evaluated every 5 minutes for all users.
        from api.marketdata.usertools import check_alerts as _check_alerts
        _scheduler.add_job(func=_check_alerts, trigger="interval", minutes=5, id="mkt_price_alerts", replace_existing=True)
        logger.info("[STARTUP] Scheduled mkt_price_alerts every 5 minutes")
        def _alert_outbox():
            # Retries and post-restart recovery of external alert deliveries (leased, bounded backoff).
            from api import alert_outbox
            from api.marketdata.usertools import _conn as _alerts_conn
            alert_outbox.dispatch(_alerts_conn)
        _scheduler.add_job(func=_alert_outbox, trigger="interval", minutes=1, id="alert_outbox", replace_existing=True,
                           max_instances=1, coalesce=True)
        def _ops_flush():
            from api import ops_summary
            ops_summary.flush()
        _scheduler.add_job(func=_ops_flush, trigger="interval", minutes=15, id="ops_summary_flush", replace_existing=True,
                           max_instances=1, coalesce=True)
        from api.marketdata.supply_archive import sync_awards, sync_shipments
        _scheduler.add_job(sync_shipments, trigger="interval", hours=1, id="supply_shipments",
                           replace_existing=True, max_instances=1, coalesce=True)
        _scheduler.add_job(sync_awards, trigger="interval", hours=1, id="uk_supply_awards",
                           replace_existing=True, max_instances=1, coalesce=True)
        from api.ml.valuation_shadow import collect as collect_valuation_observations
        _scheduler.add_job(collect_valuation_observations, CronTrigger(day_of_week="mon-fri", hour=22, minute=15, timezone="UTC"),
                           id="valuation_shadow_capture", replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=_grace_to_midnight(22, 15))
        def _revisions_record():
            from api.marketdata import revisions_record as _rr
            try:
                _rr.collect()
            except Exception as e:                                        # noqa: BLE001
                logger.warning("[revisions] record failed: %s", e)
        # analysts' estimate revisions, one row per symbol after the US close: a record to test them on (§93)
        _scheduler.add_job(_revisions_record, CronTrigger(day_of_week="mon-fri", hour=22, minute=25, timezone="UTC"),
                           id="revisions_record", replace_existing=True, max_instances=1, coalesce=True,
                           misfire_grace_time=_grace_to_midnight(22, 25))
        # disk space: an early warning (the readiness probe fails only below 500 MB); shows on Scheduled jobs (§106)
        from api import storage as _storage
        _scheduler.add_job(_storage.check, CronTrigger(hour=5, minute=40, timezone="UTC"), id="storage_check",
                           replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=MORNING_GRACE)
        from api.workflows.monitor import run_due as _research_monitor_due
        _scheduler.add_job(func=_research_monitor_due,trigger="interval",minutes=1,id="research_monitor",replace_existing=True,max_instances=1,coalesce=True)


        # Catch-up: cron jobs only fire while the process is up, so a backend that was down
        # at 06:00 UTC left the CSV stale until the next day. If it is over 24h old, run the
        # pipeline once, a few minutes after startup (after the warm-up's FRED requests).
        _csv = PROJECT_ROOT / "data" / "us_economic_data.csv"
        _csv_age_h = (time.time() - _csv.stat().st_mtime) / 3600 if _csv.exists() else float("inf")
        if _csv_age_h > 24:
            def _catchup(attempt: int = 1):
                from api import fred_guard
                if fred_guard.is_open():          # FRED refusing requests: don't run a partial refresh
                    res = {"csv_updated": False}
                else:
                    res = run_daily_pipeline(_served_dashboard_cache(), _DASHBOARD_CACHE_LOCK)
                if (not res.get("csv_updated") or fred_guard.is_open()) and attempt < 8:
                    logger.warning("[PIPELINE] catch-up attempt %d did not update the CSV — retrying in 15 min", attempt)
                    _scheduler.add_job(func=_catchup, args=[attempt + 1], trigger="date",
                                       run_date=datetime.now(timezone.utc) + timedelta(minutes=15),
                                       id="catchup_pipeline", replace_existing=True)
            _scheduler.add_job(
                func=_catchup,
                trigger="date",
                run_date=datetime.now(timezone.utc) + timedelta(minutes=3),
                id="catchup_pipeline",
                replace_existing=True,
            )
            logger.info("[STARTUP] CSV is %.1fh old — catch-up pipeline run scheduled in 3 min", _csv_age_h)

    except Exception as e:
        raise RuntimeError("Failed to initialize scheduler") from e

    # The report archiver is a second, independent scheduler -- not the APScheduler
    # above. It renders by calling back into this process over HTTP, so it needs the
    # port we actually bound rather than its 8000 default.
    try:
        from api.report_scheduler import start_scheduler
        start_scheduler(api_base_url=os.getenv("SCHEDULER_API_URL", "http://localhost:8000"))
        logger.info("[STARTUP] Report scheduler started")
    except Exception as e:
        logger.error(f"[STARTUP] Failed to start report scheduler: {e}")



# FastAPI App

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Standardize log format across all app modules before anything else logs.
    """Start-up and shutdown: initialise databases, warm caches and start the scheduled jobs; stop them on exit."""
    from api.logging_config import setup_logging
    setup_logging()
    from api.core.app_db import app_db_path
    app_db_path()  # Reject an unsupported store before accepting requests.
    try:            # worker threads for sync endpoints / offloaded work: 40 by default, which a burst of slow outside
        import anyio.to_thread   # calls (a network change leaves connections hanging) can use up — then even
        anyio.to_thread.current_default_thread_limiter().total_tokens = 100   # /api/health stalls
    except Exception as e:
        logger.warning(f"[STARTUP] thread limiter: {e}")
    try:
        from api.core.accounts import migrate as _migrate_accounts
        _migrate_accounts()         # users table, security columns, default-password flags
    except Exception as e:
        logger.warning(f"[STARTUP] users table init failed: {e}")
    logger.info("Clearing dashboard cache to force fresh computation")
    with _DASHBOARD_CACHE_LOCK:
        _served_dashboard_cache().clear()

    # Live AIS collector (whole world): start with the server so SHIP has a picture when opened
    # and the worldwide satellite presence layer (GFW, refreshed daily) for areas without receivers
    if not os.getenv("PYTEST_CURRENT_TEST"):
        try:
            from api.marketdata.tracking import ais_collector, presence_start
            if os.getenv("AISSTREAM_API_KEY"):
                ais_collector()
            if os.getenv("GFW_API_TOKEN"):
                presence_start()
            from api.marketdata.flows import snapshots_start
            snapshots_start()                      # daily ETF shares-outstanding snapshots (fund flows)
            from api.marketdata.airtraffic import sweep_start
            sweep_start()                          # live ADS-B sweep of hubs OpenSky covers poorly
            import threading
            from api.marketdata import edge
            from api.marketdata import insights
            from api.marketdata import predmarkets, research, funds, fixed_income, bridgewater
            predmarkets.refresher_start()          # keeps PRED and the odds panels warm (Kalshi + Polymarket)

            def _warm():
                # spread out: hundreds of Yahoo requests at once (breadth, option chains) get the server
                # rate-limited, which then breaks ordinary quote screens for a while
                import time as _t
                _t.sleep(90)
                # Research-mode function screens that load cold in 7–13 s: ECO (calendar, the default 14-day
                # view), ECST, RMON (world country matrix) and MRGR (SEC merger deals)
                from api.marketdata import econ as _econ, countries as _countries, corporate as _corporate
                from api.marketdata import freedata as _freedata, eps_revisions as _eps
                from api.marketdata import monitors as _mon0
                for f in (_mon0.world_map_markets,              # the default landing screen first
                          lambda: _econ.calendar(14, None, "Low"), lambda: _econ.surprise_index("2010-01-01"),
                          _countries.world_data, _corporate.deals,
                          _freedata.shiller_cape, _freedata.aaii_sentiment, _freedata.nyfed_nowcast,
                          _freedata.cboe_put_call, _eps.sector_revisions):
                    try:
                        f()
                    except Exception as e:
                        logger.info(f"[STARTUP] warm-up research screen: {e}")
                    _t.sleep(5)
                from api.marketdata import tracking as _tracking, corporate as _corp2, monitors as _monitors
                from api.marketdata import flows as _flows
                from api.marketdata import bbgplus as _bbg, bbgstd as _std, bbgextra as _ext, bbgfree as _free
                # slowest cold sources first (IMF PortWatch ports ~110 s, trade nowcast ~70 s, ETF flows ~75 s): the
                # edge board, which combines them, is then ready early in the first pass after a restart
                heavy = (edge.ports_trade, edge.trade, _flows.etf, edge.cot, insights.implied_moves, insights.uoa, edge.board,
                         research.credit, fixed_income.treasuries, funds.etf_screener, bridgewater.environments,
                         bridgewater.debt_cycles, bridgewater.world_order, insights.vol, insights.risk, insights.breadth,
                         # 8–22 s cold on first open
                         _tracking.chokepoints, lambda: _corp2.actions_calendar(14), _monitors.money_markets,
                         # IMF PortWatch trade calendar: 30-150 s (§113)
                         __import__("api.marketdata.tracking_trade", fromlist=["port_trade"]).port_trade,
                         lambda: _monitors.heatmap("US", 300), _countries.world_data, _corporate.deals,
                         # 25–60 s cold: FX carry, world map, policy rates and the Bloomberg-standard screens
                         fixed_income.fx_carry, _monitors.world_map_markets, _bbg.world_bonds, _bbg.world_valuations,
                         _bbg.total_returns, lambda: _bbg.index_movers("SPX"), lambda: _bbg.member_returns("SPX", "YTD"),
                         _std.economic_forecasts, _std.fomc, _std.forward_curves, lambda: _std.earnings_analysis("SPX"),
                         _ext.borrow_screen, _ext.league_table, _ext.spf_consensus,
                         _free.swap_curves, _free.credit_indices, _free.single_name_cds,
                         # the Stock Signal Lab rebuilds itself in the background once its saved result is a day old
                         lambda: __import__("api.quant.alphalab", fromlist=["x"]).status_or_result())
                # Every 30 minutes, paced: with stale-while-revalidate in the cache (api/marketdata/core.py) a lapsed
                # screen is served at once and refreshed behind; this keeps every heavy screen inside that window.
                while True:
                    for f in heavy:
                        try:
                            f()
                        except Exception as e:                   # one slow source must not stop the rest
                            logger.info(f"[warm] markets {getattr(f, '__name__', f)}: {e}")
                        _t.sleep(20)
                    _t.sleep(1800)
            threading.Thread(target=_warm, name="warm-markets", daemon=True).start()
        except Exception as e:
            logger.warning(f"[STARTUP] ship collectors not started: {e}")

    # FIXED: Write port file on startup (dynamic port detection)
    port = int(os.environ.get("RUNTIME_API_PORT", 8000))
    write_port_file(port)

    # FIXED: Log FRED API key status at startup
    from api.config import FRED_API_KEY
    if FRED_API_KEY:
        logger.info("[config] FRED_API_KEY loaded: YES (%d characters)", len(FRED_API_KEY))   # never log key material
    else:
        logger.warning("[config] FRED_API_KEY loaded: NO — CHECK .env file")

    # Warm the dashboard cache in the background and keep it fresh. The dashboard
    # aggregates many live fetches (15-20s cold) which exceeds the frontend's 8s
    # timeout; a warm cache lets the UI load instantly. TTL is 60s, refresh at 45s.
    import asyncio as _asyncio

    async def _dashboard_warm_loop():
        from api.handlers.dashboard_handler import warm_dashboard_cache
        while True:
            await warm_dashboard_cache("live")
            await _asyncio.sleep(45)

    try:
        # not under tests: a warm loop mid-fetch holds the test client's shutdown (and pytest's exit) for minutes
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
            raise RuntimeError("background loops disabled (tests / MACRO_NO_BACKGROUND)")
        _BACKGROUND_TASKS.add(_asyncio.create_task(_dashboard_warm_loop()))
        logger.info("[STARTUP] Dashboard cache warm loop started")
    except Exception as e:
        logger.warning(f"[STARTUP] Could not start dashboard warm loop: {e}")

    async def _risk_warm_loop():
        # Keep the factor-proxy and held-position price histories warm so the first
        # load of the factor/VaR/stress panels doesn't wait ~30s on cold fetches.
        from api.handlers.market_handler import _fetch_dated_closes_literal
        from api.calculations.factor_model import FACTOR_TICKERS
        from api import portfolio_store
        while True:
            try:
                syms = set(FACTOR_TICKERS)
                for p in portfolio_store.list_positions(None):
                    if p.get("symbol"):
                        syms.add(str(p["symbol"]).upper())
                for s in syms:
                    await _fetch_dated_closes_literal(s)
            except Exception as e:
                logger.debug(f"[risk warm] {e}")
            await _asyncio.sleep(480)  # < the 600s history TTL

    try:
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
            raise RuntimeError("background loops disabled (tests / MACRO_NO_BACKGROUND)")
        _BACKGROUND_TASKS.add(_asyncio.create_task(_risk_warm_loop()))
        logger.info("[STARTUP] Risk price-history warm loop started")
    except Exception as e:
        logger.warning(f"[STARTUP] Could not start risk warm loop: {e}")

    async def _endpoints_warm_loop():
        # Keep the slow live-data endpoints' TTL caches warm so user requests always hit the
        # cache and never wait on a cold FRED/yahoo fetch. Each fetch is offloaded to a worker
        # thread (its own event loop) so the blocking I/O never stalls the main event loop —
        # this is the piece that stops the dashboard mount-storm saturation. Best-effort:
        # any failure just leaves that endpoint's own ttl_cache to handle the next request.
        await _asyncio.sleep(8)  # let the first dashboard warm settle
        try:
            from api.routers.market import get_rates, get_market_overview
            from api.routers.signals import get_yield_curve_signal
            from api.routers.model import model_latest as _model_latest   # 40y model + backtest: ~35s cold
            from api.routers.business import get_morning_brief as _morning_brief
            targets = [health_check, get_cot_data, get_economic_calendar,
                       get_rates, get_market_overview, get_yield_curve_signal,
                       # Heavy v1 analytics panels — pre-warm their TTL caches so a fresh
                       # dashboard load / fast scroll doesn't compute-storm the single backend
                       # and leave 9 panels showing "Unavailable — Timed out" on first paint.
                       quadrants_v1, stream_agreement_v1, factor_validation_v1,
                       risk_parity_compare_v1, regime_transition_v1, event_vol_v1,
                       correlation_matrix_v1, anomalies_v1, signal_attribution_v1,
                       get_cycle_risk_v1, _model_latest,
                       # out-of-sample evidence the ensemble weights by (6h cache)
                       signals_backtest_v1,
                       # 6–18 s cold: the Daily Brief, composite-signal history, next central-bank decisions,
                       # S&P 500 EPS revisions
                       _morning_brief, composite_history_v1, central_banks_next_v1, get_earnings_revisions]
        except Exception as e:
            logger.warning(f"[warm] could not resolve endpoint targets: {e}")
            return

        def _run_in_fresh_loop(fn):
            try:
                _asyncio.run(fn())
            except Exception as e:
                logger.debug(f"[warm] {getattr(fn, '__name__', '?')}: {str(e)[:80]}")

        while True:
            for fn in targets:
                try:
                    await _asyncio.to_thread(_run_in_fresh_loop, fn)
                except Exception as e:
                    logger.debug(f"[warm] offload failed: {str(e)[:80]}")
            await _asyncio.sleep(20)  # < every TTL, so caches never lapse

    try:
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
            raise RuntimeError("background loops disabled (tests / MACRO_NO_BACKGROUND)")
        _BACKGROUND_TASKS.add(_asyncio.create_task(_endpoints_warm_loop()))
        logger.info("[STARTUP] Slow-endpoint warm loop started")
    except Exception as e:
        logger.warning(f"[STARTUP] Could not start endpoints warm loop: {e}")

    try:   # free-data source monitor: every source parsed and dated, every 6 hours (alerts on new failures)
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
            raise RuntimeError("background loops disabled (tests / MACRO_NO_BACKGROUND)")
        import threading as _th
        from api import source_monitor
        _th.Thread(target=source_monitor.loop, name="source-monitor", daemon=True).start()
        logger.info("[STARTUP] Source monitor started (every 6 h)")
    except Exception as e:
        logger.info(f"[STARTUP] Source monitor not started: {e}")

    try:   # Daily Brief delivery on a schedule (opt-in: BRIEF_DELIVERY_TIME + an alert channel in .env)
        from api import brief_delivery
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
            raise RuntimeError("background loops disabled (tests / MACRO_NO_BACKGROUND)")
        if brief_delivery.schedule()["enabled"]:
            _BACKGROUND_TASKS.add(_asyncio.create_task(brief_delivery.loop()))
            logger.info(f"[STARTUP] Daily Brief delivery at {brief_delivery.schedule()['time']} "
                        f"{brief_delivery.schedule()['tz']} (weekdays)")
    except Exception as e:
        logger.info(f"[STARTUP] Daily Brief delivery not scheduled: {e}")

    try:   # live ship positions: one persistent aisstream.io connection, if a key is configured
        from api.marketdata.tracking import ais_collector
        if ais_collector():
            logger.info("[STARTUP] AIS collector started")
    except Exception as e:
        logger.warning(f"[STARTUP] AIS collector not started: {e}")

    async def _pit_snapshot_loop():
        # Periodic point-in-time snapshots for the audit "time machine".
        from api import audit_store
        await _asyncio.sleep(30)  # let the first dashboard warm complete
        while True:
            try:
                state = await _build_pit_snapshot()
                if state:
                    await _asyncio.to_thread(audit_store.add_snapshot, state, "auto")
            except Exception as e:
                logger.debug(f"[pit snapshot] {e}")
            await _asyncio.sleep(300)  # every 5 minutes

    try:
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1":
            raise RuntimeError("background loops disabled (tests / MACRO_NO_BACKGROUND)")
        _BACKGROUND_TASKS.add(_asyncio.create_task(_pit_snapshot_loop()))
        logger.info("[STARTUP] Point-in-time snapshot loop started")
    except Exception as e:
        logger.warning(f"[STARTUP] Could not start snapshot loop: {e}")

    # Order reconciliation (api/oms): on startup, settles orders a previous process left `submitting` /
    # `submission_unknown` / working (lookup by client order id — never re-submission); then every 20 s per fund.
    # Off under tests and MACRO_NO_BACKGROUND=1 unless OMS_RECONCILER=1.
    async def _oms_reconcile_loop():
        from api import funds as _funds
        from api.oms import modes as _modes, service as _oms

        def _all():
            out = {}
            for fid in _funds.for_each():
                try:
                    r = _oms.reconcile_all(_modes.adapter_for)
                    if r["checked"]:
                        out[fid] = r
                except Exception as e:                                 # noqa: BLE001 — next fund
                    out[fid] = {"error": str(e)}
            return out
        first = True
        while True:
            try:
                res = await _asyncio.to_thread(_all)
                if first or any(v.get("changed") or v.get("error") for v in res.values()):
                    logger.info(f"[oms reconcile] {res}")
                first = False
            except Exception as e:
                logger.warning(f"[oms reconcile] {e}")
            await _asyncio.sleep(20)

    try:
        from api.oms import fixture as _fixture
        if _fixture.enabled():
            logger.warning("[STARTUP] TEST FIXTURE BROKER ENABLED (OMS_FIXTURE_BROKER=1, scratch DATABASE_URL) — "
                           "acceptance testing only; not broker paper, not live")
        elif os.getenv("OMS_FIXTURE_BROKER") == "1":
            logger.warning("[STARTUP] OMS_FIXTURE_BROKER=1 ignored: it needs an explicit scratch DATABASE_URL")
    except Exception:
        pass
    if os.getenv("OMS_RECONCILER") == "1" or not (os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1"
                                                  or os.getenv("OMS_RECONCILER") == "0"):
        _BACKGROUND_TASKS.add(_asyncio.create_task(_oms_reconcile_loop()))
        logger.info("[STARTUP] OMS reconciliation loop started")

    # Bootstrap free official institutional-feed adapters on startup (never overrides licensed vendor adapters)
    if os.getenv("DISABLE_FREE_INSTITUTIONAL_FEEDS") != "1":
        try:
            from api.providers.free_institutional_adapters import register_free_official_providers
            _boot = register_free_official_providers()
            if _boot.get("registered"):
                logger.info(f"[STARTUP] Registered free official institutional adapters: {_boot['registered']}")
        except Exception as e:
            logger.warning(f"[STARTUP] Could not bootstrap free institutional adapters: {e}")

    # Intraday risk-limit monitor loop (evaluates limits + margin + DV01 across funds every 5 min)
    async def _intraday_risk_loop():
        from api import fund_store as _fs, funds as _funds, limit_monitor as _lm, portfolio_store as _ps
        from api.calculations.limits import evaluate_limits, merge_limits
        from api.calculations.macro_risk import portfolio_margin_summary, portfolio_rates_credit_risk
        from api.routers import fund as _fund_router
        await _asyncio.sleep(45)
        while True:
            for fid in _funds.for_each():
                try:
                    raw = await _asyncio.to_thread(_ps.list_positions, None)
                    if not raw:
                        continue
                    settings = await _asyncio.to_thread(_fs.get_settings)
                    state = await _fund_router._book_state(raw, settings, include_liquidity=False, include_factors=False)
                    limits_cfg = merge_limits(await _asyncio.to_thread(_fs.get_limit_overrides))
                    ev = evaluate_limits(state.get("metrics") or {}, limits_cfg)
                    pos = state.get("positions") or []
                    nav = float(state.get("nav") or 0.0)
                    cash = float(state.get("cash") or 0.0)
                    margin = portfolio_margin_summary(pos, nav=nav, cash=cash)
                    rates = portfolio_rates_credit_risk(pos)
                    auto_halt = os.getenv("INTRADAY_AUTO_HALT", "0") == "1"
                    margin_lim = float((limits_cfg.get("margin_to_equity") or {}).get("hard") or 0.50)
                    dv01_lim_raw = (limits_cfg.get("dv01") or {}).get("hard")
                    dv01_lim = float(dv01_lim_raw) if dv01_lim_raw is not None else (nav * 0.0025 if nav > 0 else None)
                    await _asyncio.to_thread(
                        _lm.run_intraday_risk_check, ev, nav, margin, margin_lim, rates, dv01_lim, auto_halt,
                    )
                except Exception as e:
                    logger.debug(f"[intraday risk {fid}] {e}")
            await _asyncio.sleep(300)

    if os.getenv("INTRADAY_RISK_MONITOR") == "1" or not (os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1"
                                                         or os.getenv("INTRADAY_RISK_MONITOR") == "0"):
        _BACKGROUND_TASKS.add(_asyncio.create_task(_intraday_risk_loop()))
        logger.info("[STARTUP] Intraday risk monitor loop started (every 5 min)")

    # Durable ML job supervisor: claims queued research jobs (scheduled and manual), renews their leases,
    # and recovers jobs a previous process abandoned. Off under tests and MACRO_NO_BACKGROUND=1.
    # ML_JOB_SUPERVISOR=1 forces it on even with MACRO_NO_BACKGROUND=1 (isolated operations drills); =0 forces it off.
    _sup = os.getenv("ML_JOB_SUPERVISOR")
    if _sup == "1" or not (os.getenv("PYTEST_CURRENT_TEST") or os.getenv("MACRO_NO_BACKGROUND") == "1" or _sup == "0"):
        try:
            from api.ml import jobs as _ml_jobs
            _ml_jobs.start_supervisor()
            logger.info("[STARTUP] ML job supervisor started")
        except Exception as e:
            logger.warning(f"[STARTUP] ML job supervisor failed to start: {e}")

    yield

    # Cancel and drain background asyncio tasks cleanly before tearing down supervisors
    try:
        for _t in list(_BACKGROUND_TASKS):
            if not _t.done():
                _t.cancel()
        if _BACKGROUND_TASKS:
            await asyncio.gather(*_BACKGROUND_TASKS, return_exceptions=True)
        _BACKGROUND_TASKS.clear()
    except Exception as e:
        logger.warning(f"[SHUTDOWN] Background task cancellation error: {e}")

    try:
        from api.ml import jobs as _ml_jobs
        _ml_jobs.stop_supervisor()
    except Exception as e:
        logger.warning(f"[SHUTDOWN] ML job supervisor stop error: {e}")

    # Stop the stream's sampling loops before the scheduler, so no frame is built against a
    # half-torn-down app.
    try:
        await _ml_stream_bridge.shutdown()
    except Exception as e:
        logger.warning(f"[SHUTDOWN] ML stream shutdown error: {e}")

    # Remove port file on shutdown
    try:
        port_path = _ROOT / ".api_port"
        if port_path.exists():
            port_path.unlink()
    except Exception:
        pass

from api.core.json_safe import SafeJSONResponse

app = FastAPI(
    default_response_class=SafeJSONResponse,   # NaN/Inf → null on every route (api/core/json_safe.py)
    title="Macro Research Platform API",
    description="Macro research and portfolio management API",
    version="2.0.0",
    lifespan=lifespan,
)

# Authentication: verify the bearer token on every request (see api/core/access.py).
# Registered first so it runs INSIDE the auth middleware and sees request.state.user (api/core/rate_limit.py).
from api.core.rate_limit import rate_limit_middleware as _rate_limit_middleware
app.middleware("http")(_rate_limit_middleware)
from api.core.access import auth_middleware as _auth_middleware
app.middleware("http")(_auth_middleware)


@app.middleware("http")
async def _prometheus_metrics_middleware(request, call_next):
    response = await call_next(request)
    try:
        from api.observability import record_http_request
        route = request.scope.get("route")
        tmpl = getattr(route, "path", None) or request.url.path
        record_http_request(tmpl, response.status_code)
    except Exception:
        pass
    return response

# FIXED: Global exception handler to catch all unhandled exceptions
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """Catch-all exception handler to prevent silent 500s."""
    from uuid import uuid4
    request_id = getattr(request.state, "request_id", None) or uuid4().hex
    logger.error("[request %s] Unhandled exception", request_id, exc_info=(type(exc), exc, exc.__traceback__))
    return JSONResponse(status_code=500, content={"error": "Internal Server Error"},
                        headers={"X-Request-ID": request_id})

from fastapi.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)   # world ship / flight snapshots are several MB of JSON

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in FRONTEND_ORIGINS if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Fund", "X-Request-ID", "X-MT-Key", "X-User"],
    expose_headers=["X-Request-ID"],
)

# FIXED: Phase 7 - Register new diagnostics routers
app.include_router(health_router)
app.include_router(diagnostics_router)

# FIXED: Phase 3 - Register modular routers
from api.routers import dashboard_router, market_router, signals_router, risk_router, business_router
app.include_router(dashboard_router)
app.include_router(market_router)
app.include_router(signals_router)
app.include_router(risk_router)
app.include_router(business_router)
from api.routers.fund import router as fund_router  # hedge-fund layer: NAV, limits, rebalance
app.include_router(fund_router)
from api.routers.admin import router as admin_router  # user administration (admin role)
app.include_router(admin_router)
from api.routers.desk import router as desk_router  # role desk: action queue + key numbers
app.include_router(desk_router)
from api.routers.model import router as model_router  # systematic macro model
app.include_router(model_router)
from api.routers.stock import router as stock_router  # stock entry timing + screener
app.include_router(stock_router)
from api.routers.portfolios import router as portfolios_router  # model review, optimiser, auto book
app.include_router(portfolios_router)
from api.routers.governance import router as governance_router  # fund governance (model gates, controls, reporting)
from api.routers.portfolio_analytics import router as portfolio_analytics_router  # Brinson, TE, LVaR, lots, TCA
app.include_router(portfolio_analytics_router)
app.include_router(governance_router)
from api.routers.events import router as events_router  # macro event dataset (point-in-time releases, reactions)
app.include_router(events_router)
from api.routers.mfa import router as mfa_router  # two-factor sign-in (TOTP)
app.include_router(mfa_router)
from api.routers.auth import router as auth_router  # sign in / out, password, identity
app.include_router(auth_router)
from api.routers.audit import router as audit_router  # decision log and snapshots
app.include_router(audit_router)
from api.routers.book import router as book_router  # positions, trade ideas, VaR / stress / liquidity
app.include_router(book_router)
from api.routers.research import router as research_router  # macro, cross-asset and data-quality views
app.include_router(research_router)
from api.routers.positions import router as positions_router  # positions & tiers per fund
app.include_router(positions_router)
from api.routers.broker_ibkr import router as broker_ibkr_router  # IBKR link per fund (read-only)
app.include_router(broker_ibkr_router)
from api.routers.trading_desk import router as trading_desk_router   # pitch review (PMC) + pre-trade feasibility
app.include_router(trading_desk_router)
from api.routers.funds import router as funds_router   # several funds, each in its own database
app.include_router(funds_router)
if os.environ.get("ENABLE_PE_MODULE", "1").strip().lower() not in ("0", "false", "no"):
    from api.routers.pe import router as pe_router   # private equity: LBO workbench, deal pipeline, fund maths
    app.include_router(pe_router)
from api.routers.data_export import router as data_export_router  # spreadsheet / API access (CSV, JSON)
app.include_router(data_export_router)
from api.routers.strategies import router as strategies_router  # Strategy Lab
app.include_router(strategies_router)
from api.routers.quant import router as quant_router  # Quant Lab + Quant Trader + Macro Trader
app.include_router(quant_router)
from api.routers.optresearch import router as optresearch_router  # Quant Lab → Options research
app.include_router(optresearch_router)
from api.routers.data_sources import router as data_sources_router  # SEC EDGAR, ALFRED, DBnomics, factors
app.include_router(data_sources_router)
from api.routers.marketdata import router as marketdata_router  # Markets mode: universal search/quotes/screener
app.include_router(marketdata_router)
from api.routers.china_intelligence import router as china_intelligence_router
app.include_router(china_intelligence_router)
from api.routers.ai import router as ai_router  # AI research assistant (local Ollama / Groq)
app.include_router(ai_router)
from fastapi import Request
from api.routers.workflows import router as workflows_router
from api.routers.macro_extras import router as macro_extras_router  # Fed watch, margin debt
from api.routers.team import router as team_router  # team discussion inside each fund
from api.routers.baskets import router as baskets_router  # custom baskets (BSKT) inside each fund
from api.routers.fund_docs import router as fund_docs_router  # the fund's own documents for the assistant
from api.routers.xl import router as xl_router  # the Excel connection (API keys, data for the add-in)
from api.routers.compliance_lists import router as compliance_lists_router  # restricted list and watch list
from api.routers.earnings_preview import router as earnings_preview_router  # earnings previews and the fund's calls
from api.routers.post_mortems import router as post_mortems_router  # post-mortems of closed pitches
from api.routers.factsheet import router as factsheet_router  # the LP factsheet
from api.routers.capital_accounts import router as capital_router  # investor capital accounts
from api.routers.trade_errors import router as trade_errors_router  # trade-error log
from api.routers.best_execution import router as best_execution_router  # quarterly best-execution review
from api.routers.investor_portal import router as investor_portal_router  # investors' own statements
from api.routers.liquidity_stress import router as liquidity_stress_router  # investor liquidity stress test
from api.routers.annex_iv import router as annex_iv_router  # AIFMD Annex IV draft return
from api.routers.aaii import router as aaii_router  # AAII sentiment weeks entered by hand
from api.routers.compliance_ethics import router as compliance_ethics_router  # code of ethics, expert calls
app.include_router(workflows_router)
from api.routers.research_workbench import router as research_workbench_router
app.include_router(research_workbench_router)
from api.routers.macro_research import router as macro_research_router
app.include_router(macro_research_router)
from api.routers.macro_workspace import router as macro_workspace_router   # what changed, scenarios, monitoring
app.include_router(macro_workspace_router)
app.include_router(macro_extras_router)
app.include_router(team_router)
app.include_router(baskets_router)
app.include_router(fund_docs_router)
app.include_router(xl_router)
app.include_router(compliance_lists_router)
app.include_router(earnings_preview_router)
app.include_router(post_mortems_router)
app.include_router(factsheet_router)
app.include_router(capital_router)
app.include_router(trade_errors_router)
app.include_router(best_execution_router)
app.include_router(investor_portal_router)
app.include_router(liquidity_stress_router)
app.include_router(annex_iv_router)
app.include_router(aaii_router)
app.include_router(compliance_ethics_router)
from api.routers.ml_platform import router as ml_platform_router   # durable ML jobs, data contracts, experiments, serving
app.include_router(ml_platform_router)
from api.routers.ops_diagnostics import router as ops_diagnostics_router   # persisted operational summaries
app.include_router(ops_diagnostics_router)
from api.routers.macro_desk import router as macro_desk_router             # DLV, SWPM, CDSW, Global WIRP, FX-hedged WB, PORT attribution
app.include_router(macro_desk_router)
from api.routers.quant_models import router as quant_models_router         # HAR-RV, GJR-GARCH-t, Diebold-Li, DCC, Mean-CVaR, BVAR, Kalman DFM, GaR, Meta-Labeling
app.include_router(quant_models_router)


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics(request: Request):
    """Prometheus text exposition endpoint (Phase 3 observability).
    When METRICS_SCRAPE_TOKEN is configured, requires matching Bearer or X-Metrics-Token header."""
    import hmac
    from starlette.responses import PlainTextResponse
    from api.observability import render_prometheus_metrics
    expected = os.environ.get("METRICS_SCRAPE_TOKEN", "").strip()
    if expected:
        auth = (request.headers.get("authorization") or "").strip()
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        supplied = request.headers.get("x-metrics-token", "").strip() or bearer
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(401, "Invalid or missing metrics scrape token")
    return PlainTextResponse(render_prometheus_metrics(), media_type="text/plain; version=0.0.4; charset=utf-8")
from api.routers.oms import router as oms_router   # order management: intents, executions, reconciliation
app.include_router(oms_router)
from api.routers.macro_studio import router as macro_studio_router   # macro discretionary studio: theses, tilts, blotter
app.include_router(macro_studio_router)
from api.routers.data_health import router as data_health_router  # data contracts, provenance, source telemetry
app.include_router(data_health_router)

@app.middleware("http")
async def workflow_performance(request: Request, call_next):
    import re, time, uuid as _uuid
    from api.workflows.telemetry import observe,begin_request,end_request
    # Request correlation: accept a well-formed client id, else mint one; returned on every response and logged with
    # server errors (route template only — never the query string or body).
    rid = request.headers.get('x-request-id') or ''
    rid = rid if re.fullmatch(r'[A-Za-z0-9-]{8,64}', rid) else _uuid.uuid4().hex
    request.state.request_id = rid
    from api.logging_config import request_id_var
    rid_token = request_id_var.set(rid)
    started=time.monotonic(); status=500; token=begin_request()
    try:
        response=await call_next(request); status=response.status_code
        response.headers['X-Request-ID'] = rid
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        if request.url.scheme == 'https' or request.headers.get('x-forwarded-proto') == 'https':
            response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        return response
    finally:
        route=request.scope.get('route')
        observe(getattr(route,'path','UNMATCHED'),request.method,status,time.monotonic()-started,end_request(token))
        if status >= 500:
            logger.warning("[request %s] %s %s -> %s", rid, request.method, getattr(route,'path','UNMATCHED'), status)
        request_id_var.reset(rid_token)


# ═══════════════════════════════════════════════════════════════════════════════
# NATIVE WEBSOCKET ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

def _stream_user_allowed(token):
    from api.core.access import decode_token
    user = decode_token(token) if isinstance(token, str) and token else None
    return bool(
        user
        and user.get("role") != "investor"
        and not user.get("must_change_password")
        and not user.get("mfa_enrollment_required")
    )


@app.websocket("/ws/prices")
async def websocket_prices(websocket: WebSocket):
    """
    Native WebSocket endpoint for real-time price streaming.
    Falls back to cached data if real-time sources unavailable.
    """
    import asyncio
    await websocket.accept()
    try:
        credentials = await asyncio.wait_for(websocket.receive_json(), timeout=5)
    except WebSocketDisconnect:
        return
    except (TimeoutError, ValueError, KeyError):
        await websocket.close(code=1008)
        return
    token = credentials.get("token") if isinstance(credentials, dict) else None
    if not _stream_user_allowed(token):
        await websocket.close(code=1008)
        return
    logger.info("[WebSocket] Client connected to /ws/prices")

    try:
        # Send initial connection confirmation
        await websocket.send_json({
            "type": "connected",
            "timestamp": datetime.now().isoformat(),
            "message": "Connected to price stream"
        })

        # Simple heartbeat loop
        import asyncio
        while True:
            # Build exactly one payload per tick — a price-service failure just
            # degrades to a heartbeat rather than triggering a second send.
            payload = {"type": "heartbeat", "timestamp": datetime.now().isoformat()}
            try:
                from api.services.price_service import price_service
                # {SYMBOL: price} from the repository cache — no fetch inside the socket loop.
                # The store spreads `data` into its `prices` map, which is keyed SPX/NDX/VIX/
                # DXY/TENYR/..., so send the cache rather than a watchlist: the previous
                # SPY/QQQ/IWM/GLD/TLT list shares only GLD with what the UI reads.
                prices = price_service.get_current_prices()
                if prices:
                    payload = {"type": "prices", "timestamp": datetime.now().isoformat(), "data": prices}
            except Exception as e:
                logger.debug(f"[WebSocket] Price service unavailable: {e}")

            try:
                await websocket.send_json(payload)
            except (WebSocketDisconnect, RuntimeError) as e:
                # Client went away — stop the loop instead of retrying on a closed
                # socket forever (was spamming "Cannot call send once closed").
                logger.info(f"[WebSocket] client disconnected, stopping price loop: {e}")
                break

            await asyncio.sleep(5)

    except WebSocketDisconnect:
        logger.info("[WebSocket] Client disconnected from /ws/prices")
    except Exception as e:
        logger.error(f"[WebSocket] Unexpected error: {e}")
    finally:
        try:
            await websocket.close()
        except RuntimeError:  # WebSocket may already be closed
            pass


# FIXED: Mount Socket.IO app
socket_app = socketio.ASGIApp(sio, app)


@app.get("/api/port-info")
async def get_port_info():
    """Returns the port this server is running on."""
    port = int(os.environ.get("RUNTIME_API_PORT", read_port_file() or 8000))
    return {
        "port": port,
        "host": "localhost",
        "baseUrl": f"http://localhost:{port}",
        "wsUrl": f"ws://localhost:{port}",
    }


# ML observability stream (api/ml/stream.py). Registered here rather than inline so this module
# does not grow another handler block. It returns the per-client cleanup that disconnect awaits,
# because python-socketio keeps one handler per event: a second `disconnect` registered in the
# bridge would silently replace the one below, or be replaced by it.
from api.ml import socketio_bridge as _ml_stream_bridge
_ml_stream_cleanup = _ml_stream_bridge.register(sio)


@sio.event
async def connect(sid, environ, auth=None):
    """Socket.IO connection opened."""
    if not isinstance(auth, dict) or not _stream_user_allowed(auth.get("token")):
        return False
    logger.info(f"Client connected: {sid}")
    await sio.emit("connected", {"status": "ok", "message": "Connected to Macro Terminal"}, room=sid)


@sio.event
async def disconnect(sid):
    """Socket.IO connection closed."""
    logger.info(f"Client disconnected: {sid}")
    # Drop this client's stream sinks, or the broadcaster keeps sampling a topic nobody reads.
    await _ml_stream_cleanup(sid)


# The market-data subscription moved into its own module so main.py does not grow another handler
# block, and so the handler that acknowledges a subscription is the same one that starts sampling.
# Registering a second `subscribe_market_data` here would silently replace the module's, because
# python-socketio keeps one handler per event.
from api.marketdata import socketio_market as _market_stream
_market_stream.register(sio)


@app.get("/api/health")
@ttl_cache(120, offload=True)
async def health_check():
    """Liveness check for load balancers and the frontend."""
    df_live = load_processed_data()
    # No silent fallback to the synthetic sample dataset — report the live data's state.
    df = df_live
    model_status = {
        "recession":      _RECESSION_OK,
        "lei":            _LEI_OK,
        "credit_impulse": _CREDIT_OK,
        "risk_parity":    _RISKPARITY_OK,
        "fin_conditions": _FC_OK,
        "classifier":     _CLASSIFIER_OK,
    }
    # FIXED: Include data integrity check in health endpoint (BUG-14)
    integrity_status = "HEALTHY"
    integrity_errors = []
    if df is not None:
        # Quick validation of key metrics
        # Contracted series with ordered fallbacks (api/data_layer.py): CPI is FRED → BLS → BIS, so "unavailable"
        # means every free source failed, and a fallback or stale reading is named rather than hidden.
        from api import data_layer
        for _sid in ("gdp_growth", "cpi_yoy"):
            try:
                _r = await asyncio.to_thread(data_layer.get, _sid)
            except Exception as e:                                         # noqa: BLE001 — reported below
                _r = {"label": _sid, "status": "unavailable", "reasons": [str(e)[:200]]}
            if _r["status"] == "unavailable":
                integrity_errors.append(f"{_r['label']} unavailable ({'; '.join(_r['reasons'])[:200]})")
            elif _r["status"] == "degraded":
                integrity_errors.append(f"{_r['label']} degraded ({'; '.join(_r['reasons'])[:200]})")
        if integrity_errors:
            integrity_status = "DEGRADED"

    from api import fred_guard
    return {
        "fred_circuit_breaker": fred_guard.status(),
        "status": "ok" if df is not None else "error",
        "mode": "live" if df_live is not None else "none",
        "models": model_status,
        "data_rows": len(df) if df is not None else 0,
        "analyticalIntegrity": integrity_status,  # FIXED: Now reflects data integrity (BUG-14)
        "integrityErrors": integrity_errors[:5] if integrity_errors else [],
    }


@app.get("/api/v1/health/sources")
async def health_sources_v1():
    """Per-source data-feed health (FRED, market data, database) with response times.

    A PM needs to know exactly which upstream is degraded. Actively probes each
    dependency (cached ~30s) and reports status/latency/detail per source.
    """
    import asyncio as _aio
    from api.health_sources import get_sources_health
    try:
        return await _aio.to_thread(get_sources_health)
    except Exception as e:
        logger.error("[health/sources] probe failed: %s", e)
        return {"overall": "down", "live": 0, "total": 0, "sources": {},
                "checked_at": datetime.now().isoformat(), "error": str(e)[:160]}


@app.get("/api/v1/health")
async def health_v1():
    """Unified versioned health: analytics status + per-source feed health."""
    import asyncio as _aio
    from api.health_sources import get_sources_health
    try:
        sources = await _aio.to_thread(get_sources_health)
    except Exception as e:
        logger.error("[health/v1] source probe failed: %s", e)
        sources = {"overall": "down", "live": 0, "total": 0, "sources": {}, "error": str(e)[:160]}
    return {
        "status": "ok",
        "version": "v1",
        "dataSources": sources,
        "timestamp": datetime.now().isoformat(),
    }


@app.get("/api/v1/methodology")
async def methodology_v1():
    """Human-readable documentation of every core model (formula, inputs, units,
    output range, citation) so institutional users can audit model logic."""
    from api.calculations.models import MODELS
    research_citations = [
        {"model": "Four Quadrants regime classification (/api/v1/quadrants)",
         "citation": "Growth × inflation regime framework; risk parity per Qian (2005)",
         "confidence": "medium — surprise proxy uses trailing trend, not published consensus",
         "note": "Two-axis growth-surprise × inflation-surprise; cross-validated vs 6-regime HMM."},
        {"model": "Return-overlay Risk Parity (/api/v1/risk-parity-compare)",
         "citation": "Anon. (2025) 'Risk Parity and its Discontents', SSRN",
         "confidence": "high finding, exploratory local implementation",
         "note": "Pure risk weighting generally underperforms 60/40; an expected-return overlay helps."},
        {"model": "Hierarchical Risk Parity (HRP) & CVaR Risk Parity",
         "citation": "López de Prado (2016) HRP; Brazilian Review of Finance (2026) HRP/CVaR-RP comparison",
         "confidence": "low-medium — ~1yr local backtest only, no long-history validation",
         "note": "HRP clusters the correlation matrix (robust to estimation error); CVaR-RP allocates by tail risk."},
        {"model": "Risk-contribution fragility bands (/api/v1/risk-parity-compare)",
         "citation": "Shah — 'Uncertain Risk Parity'",
         "confidence": "medium — bootstrap over the available ~1yr window",
         "note": "Bootstraps inverse-vol risk contributions; live bands show RP does not truly equalise risk (SPX/HY ~27% each vs Commodities ~7%)."},
        {"model": "Signal stream agreement (/api/v1/stream-agreement)",
         "citation": "Independent evidence streams: macro data, intermarket prices, positioning/flows",
         "confidence": "medium — heuristic stream classifiers; conviction scales with independent agreement",
         "note": "Position sizing multiplier scales with the NUMBER of agreeing streams, not any single model's confidence."},
        {"model": "Factor out-of-sample validation (/api/v1/factor-validation)",
         "citation": "Harvey, Liu & Zhu (2016), '...and the Cross-Section of Expected Returns', Review of Financial Studies",
         "confidence": "medium — in/out-of-sample R² split on daily factor-ETF proxies",
         "note": "Flags factors whose R² collapses out-of-sample; live it flags Momentum (0.71→0.30) as unstable."},
        {"model": "US yield-curve recession model",
         "citation": "Estrella & Mishkin (1998) probit",
         "confidence": "high — strong published out-of-sample evidence"},
    ]
    return {"version": "v1", "models": MODELS, "count": len(MODELS),
            "research_citations": research_citations}


# moved to api/routers/book.py; imported here for main's own use (snapshots) and older callers
from api.routers.book import _enrich_positions


async def _aio_to_thread(fn, *args):
    return await asyncio.to_thread(fn, *args)


async def _build_pit_snapshot() -> dict:
    """Compact point-in-time state: regime, ensemble, key metrics, portfolio risk."""
    state: dict = {}
    try:
        from api.handlers.dashboard_handler import served_cache
        cached = served_cache().get("live")
        d = cached[1] if cached else None
        if d is not None:
            reg = getattr(d, "regime", None) or {}
            ens = getattr(d, "ensemble", None) or {}
            km = getattr(d, "keyMetrics", None) or {}
            def g(o, k):
                return getattr(o, k, None) if not isinstance(o, dict) else o.get(k)
            state["regime"] = {"current": g(reg, "current"), "confidence": g(reg, "confidenceScore")}
            state["ensemble"] = {"score": g(ens, "score"), "agreement": g(ens, "agreement"), "mode": g(ens, "mode")}
            rec = g(km, "recession")
            state["key_metrics"] = {"recession": (g(rec, "value") if rec else None)}
    except Exception as e:
        state["dashboard_error"] = str(e)[:100]
    try:
        from api import portfolio_store
        raw = portfolio_store.list_positions(None)
        if raw:
            enr = await _enrich_positions(raw)
            state["portfolio"] = {"gross_exposure": enr["summary"]["gross_exposure"],
                                  "net_exposure": enr["summary"]["net_exposure"],
                                  "total_unrealized_pnl": enr["summary"]["total_unrealized_pnl"],
                                  "position_count": enr["summary"]["position_count"]}
    except Exception as e:
        state["portfolio_error"] = str(e)[:100]
    return state


@app.get("/api/v1/freshness")
async def freshness_v1():
    """Per-field data freshness: each key macro input's last release date, age, and
    FRESH/STALE/CRITICAL status vs its expected cadence. Lets the UI flag an individual
    stale metric, not just a whole panel."""
    import asyncio as _aio
    from api.data_freshness import get_live_freshness
    try:
        return await _aio.to_thread(get_live_freshness)
    except Exception as e:
        logger.error("[freshness] failed: %s", e)
        return {"available": False, "reason": str(e)[:160], "series": []}


@app.get("/api/data-freshness")
async def get_data_freshness():
    """Get data freshness status for all FRED series."""
    from api.data_freshness import check_fred_data_freshness, get_freshness_summary
    from api.data_fetcher import CONTRACTS

    # Check freshness of key series
    statuses = []

    df = await asyncio.to_thread(load_processed_data)
    if df is not None:
        for metric_name, contract in CONTRACTS.items():
            if contract.fred_series:
                # Get last observation date from DataFrame
                col = contract.fred_series
                if col in df.columns:
                    last_date = df[col].dropna().index[-1] if not df[col].dropna().empty else None
                    status = check_fred_data_freshness(
                        contract.fred_series,
                        last_date,
                        metric_name
                    )
                    statuses.append(status)

    summary = get_freshness_summary(statuses)
    return {
        "summary": summary,
        "series": [
            {
                "seriesId": s.series_id,
                "metricName": s.metric_name,
                "lastObservation": s.last_observation_date.isoformat() if s.last_observation_date else None,
                "daysSinceUpdate": s.days_since_update,
                "isStale": s.is_stale,
                "isCritical": s.is_critical,
            }
            for s in statuses
        ]
    }


@app.get("/api/data-debug")
async def get_data_debug():
    """
    Debug endpoint showing data integrity status.
    Returns _dataErrors and _dataHealthy for UI debug panel.
    """
    # Validate the LIVE dashboard payload. This used to validate a stand-in dict built
    # from the stale CSV's last row with hardcoded values (HY 283bp, recession 30%,
    # regime "Stagflation"), so it reported on data no panel actually shows.
    import math as _math
    from api.handlers.dashboard_handler import get_dashboard_data
    try:
        dash = (await get_dashboard_data(mode="live")).model_dump()
    except Exception as e:
        return {"_dataHealthy": False, "_dataErrors": [f"dashboard unavailable: {e}"],
                "_errorCount": 1, "lastChecked": datetime.now().isoformat(), "dataAsOf": "unknown"}

    errors = []

    def _walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                _walk(v, f"{path}.{k}" if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                _walk(v, f"{path}[{i}]")
        elif isinstance(node, float) and not _math.isfinite(node):
            errors.append(f"NaN/Inf: {path}={node}")

    _walk(dash, "")

    def _get(path):
        v = dash
        for k in path.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        return v

    bounds = {
        "scores.growth": (0, 100), "scores.inflation": (0, 100),
        "scores.liquidity": (0, 100), "scores.risk": (0, 100),
        "recession.probability": (0, 1), "regime.confidenceScore": (0, 1),
        "keyMetrics.vix": (5, 90), "keyMetrics.tenYearYield": (-2, 20),
        "keyMetrics.twoYearYield": (-2, 20), "keyMetrics.fedRate": (0, 25),
        "keyMetrics.dxy": (60, 150), "keyMetrics.spxLevel": (500, 50000),
    }
    for path, (lo, hi) in bounds.items():
        v = _get(path)
        if v is None:
            errors.append(f"MISSING: {path}")
        elif isinstance(v, (int, float)) and _math.isfinite(v) and not (lo <= v <= hi):
            errors.append(f"OUT_OF_BOUNDS: {path}={v} expected [{lo}, {hi}]")

    meta = dash.get("metadata") or {}
    if meta.get("dataStatus") not in (None, "current"):
        errors.append(f"DATA_STATUS: {meta.get('dataStatus')} — {meta.get('validationWarnings')}")

    return {
        "_dataHealthy": len(errors) == 0,
        "_dataErrors": errors,
        "_errorCount": len(errors),
        "lastChecked": datetime.now().isoformat(),
        "dataAsOf": meta.get("latestDate") or "unknown",
    }




# PHASE 1: UNIFIED DASHBOARD API (Standardised Data Contract)

_REFRESH = {'running': False, 'started_at': None, 'by': None, 'last': None}
_REFRESH_LOCK = threading.Lock()


def _manual_refresh_run():
    """One manual pipeline run at a time; its outcome (including a failure) is kept for /api/data/refresh/status."""
    try:
        import api.data_pipeline as _dp
        result = _dp.run_daily_pipeline(_served_dashboard_cache(), _DASHBOARD_CACHE_LOCK)
    except Exception as e:                                                   # noqa: BLE001 — reported, not raised
        result = {'error': f'{type(e).__name__}: {e}'}
    with _REFRESH_LOCK:
        _REFRESH.update(running=False, last={**(result or {}), 'by': _REFRESH['by'], 'finished_at': datetime.now(timezone.utc).isoformat(timespec='seconds')})


@app.post("/api/data/refresh")
async def manual_refresh(request: Request, background_tasks: BackgroundTasks):
    """Force immediate data pipeline run with CSV update + cache invalidation (signed-in members; the auth middleware
    refuses anonymous and read-only callers). A refresh already running is reported instead of starting a second."""
    user = (getattr(request.state, 'user', None) or {}).get('username')
    with _REFRESH_LOCK:
        if _REFRESH['running']:
            return {'status': 'refresh_already_running', 'started_at': _REFRESH['started_at'], 'by': _REFRESH['by'],
                    'message': 'A data refresh is already running; follow it at /api/data/refresh/status'}
        _REFRESH.update(running=True, started_at=datetime.now(timezone.utc).isoformat(timespec='seconds'), by=user)
    background_tasks.add_task(_manual_refresh_run)
    return {
        'status': 'refresh_started',
        'message': 'Data pipeline running in background — check /api/data/refresh/status or /api/data/freshness in 30s',
        'scheduler_active': _scheduler.running if hasattr(_scheduler, 'running') else False
    }


@app.get("/api/data/refresh/status")
async def manual_refresh_status(request: Request):
    """Whether a manual refresh is running and how the last one ended (fields fetched, CSV updated, error)."""
    from api.core import web
    web.user(request, None)
    with _REFRESH_LOCK:
        return {k: _REFRESH[k] for k in ('running', 'started_at', 'by', 'last')}


# FIXED: R-01 - Data freshness endpoint with scheduler status
@app.get("/api/data/freshness")
async def data_freshness():
    """Return data freshness metrics and pipeline status."""
    try:
        csv_file = PROJECT_ROOT / "data" / "us_economic_data.csv"
        if csv_file.exists():
            df = pd.read_csv(csv_file, index_col=0, parse_dates=True)
            last_date = df.index.max()     # month of the latest row (the CSV is monthly)
            # Staleness = time since the pipeline last wrote the file. The index is a month
            # start, so measuring from it would flag a fresh file as up to 31 days old.
            age_secs = time.time() - csv_file.stat().st_mtime
        else:
            last_date = None
            age_secs = 999999

        # Age of the build actually being served. This used to read a second dict in this module
        # whose "timestamp" was only ever 0.0, so it reported time.time() — roughly 57 years.
        _served = _served_dashboard_cache().get('live')
        cache_age = (time.time() - _served[0]) if _served else None

        # Get scheduler status
        scheduler_jobs = []
        try:
            if _scheduler.running:
                for job in _scheduler.get_jobs():
                    next_run = job.next_run_time
                    scheduler_jobs.append({
                        'id': job.id,
                        'next_run': next_run.isoformat() if next_run else 'paused'
                    })
        except Exception:
            pass

        return {
            'csvLastDate': last_date.strftime('%Y-%m-%d') if last_date else 'Unknown',
            'csvAgeHours': round(age_secs / 3600, 1),
            'csvIsStale': age_secs > 36 * 3600,
            'cacheAgeSeconds': int(cache_age) if cache_age is not None else None,
            'cacheHasData': _served is not None,
            'schedulerActive': _scheduler.running if hasattr(_scheduler, 'running') else False,
            'schedulerJobs': scheduler_jobs,
            'nextScheduledRuns': {
                'daily_06utc': '06:00 UTC daily',
                'market_hours': 'Every 15min 13:00-21:00 UTC'
            }
        }
    except Exception as e:
        logger.error(f"[FRESHNESS] Error: {e}")
        return {
            'csvLastDate': 'Error',
            'csvAgeHours': 0,
            'csvIsStale': True,
            'cacheAgeSeconds': None,
            'cacheHasData': _served_dashboard_cache().get('live') is not None,
            'schedulerActive': False,
            'error': str(e)
        }




def _load_data_or_fail():
    df = load_processed_data()
    if df is None:
        raise HTTPException(status_code=503, detail="No data available. Run pipeline first.")
    return df


















def _sanitize_for_json(obj):
    """Convert NaN/Inf and numpy types to JSON-serializable values."""
    import math
    # FIXED: Handle numpy types
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    elif isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64, np.float32)):
        if np.isnan(obj) or np.isinf(obj):
            return None
        return float(obj)
    elif isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    elif isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    elif isinstance(obj, list):
        return [_sanitize_for_json(item) for item in obj]
    return obj






















# PHASE 6 ENDPOINTS - Factor Rotation, Geopolitical Risk, Options, Trends
















@app.post("/api/ask", response_model=AskResponse)
async def ask_question(request: AskRequest):
    """
    AI-powered question answering endpoint.
    Uses current dashboard data to provide context-aware responses.
    """
    try:
        # Use the canonical, validated dashboard data (single source of truth) instead of the
        # orphaned get_risk_indicators(), whose RiskIndicator shape no longer matches the schema
        # (value was a string like "270 bps") and raised a 503 on every /api/ask call — it also
        # never exposed recessionProbability, so the recession number was always 0.
        from api.handlers.dashboard_handler import get_dashboard_data
        dashboard = await get_dashboard_data(mode="live")

        question_lower = request.question.lower()

        km = dashboard.keyMetrics
        rec = getattr(dashboard, "recession", None)
        context = {
            "regime": dashboard.regime.current if dashboard.regime else "Unknown",
            "growth": km.growth.value if km and km.growth else 0,
            "inflation": km.inflation.value if km and km.inflation else 0,
            "recession_prob": round((rec.probability or 0) * 100, 1) if rec else 0,
        }

        # Generate response based on question type
        if "recession" in question_lower:
            answer = f"Current recession probability is {context['recession_prob']:.1f}%. Based on the {context['regime']} regime, we are monitoring labor market conditions and yield curve signals closely."
            confidence = "high" if context['recession_prob'] > 50 else "medium"
        elif "regime" in question_lower or "stagflation" in question_lower:
            answer = f"The current macro regime is classified as {context['regime']}. Growth signal reads {context['growth']:.0f}/100, inflation signal {context['inflation']:.0f}/100 (0 = weak, 50 = neutral, 100 = strong)."
            confidence = "high"
        elif "equity" in question_lower or "stock" in question_lower or "bond" in question_lower:
            answer = f"In the current {context['regime']} regime, typical asset performance varies. The growth signal at {context['growth']:.0f}/100 suggests {'favorable' if context['growth'] > 50 else 'challenging'} conditions for risk assets."
            confidence = "medium"
        else:
            answer = f"Based on current macro conditions ({context['regime']} regime), I recommend reviewing the dashboard indicators. Growth signal {context['growth']:.0f}/100, inflation signal {context['inflation']:.0f}/100."
            confidence = "medium"

        # AskResponse.confidence is a float 0-1 — map the textual level (schema mismatch that
        # otherwise 503'd on every call).
        confidence_num = {"high": 0.85, "medium": 0.6, "low": 0.35}.get(confidence, 0.6)
        return AskResponse(
            answer=answer,
            sources=["FRED Economic Data", "Growth × inflation regime classification", "Dashboard metrics"],
            confidence=confidence_num
        )
    except Exception as e:
        logger.error(f"Ask endpoint error: {e}")
        raise HTTPException(status_code=503, detail=f"Question answering unavailable: {e}")


# FIXED: Tier 3A - Additional missing endpoints
@app.get("/api/regime")
async def get_regime_endpoint():
    """Get current regime classification data — uses dashboard handler for consistency."""
    try:
        from api.handlers.dashboard_handler import get_dashboard_data
        dashboard = await get_dashboard_data(mode="live")
        if dashboard and dashboard.regime:
            return _sanitize_for_json(dashboard.regime)
        # No fallback to the legacy CSV classifier: it could name a different regime than
        # the rest of the terminal.
        raise HTTPException(status_code=503, detail="Regime unavailable")
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Regime data unavailable: {e}")




# NEW ENDPOINTS — Calendar Blackout, Earnings Revisions, COT, Horizon

@app.get("/api/calendar/blackout")
async def get_blackout_calendar():
    """
    Returns Fed blackout periods (10-day window before each FOMC meeting).
    """
    try:
        from datetime import datetime, timedelta

        today = datetime.now().date()

        # Real meeting dates from federalreserve.gov. Blackout runs from the second
        # Saturday before the meeting's first day through the day after the decision.
        meetings = [(datetime.fromisoformat(a_).date(), datetime.fromisoformat(b_).date())
                    for a_, b_ in _fetch_fomc_meetings()]
        if not meetings:
            return {"available": False, "reason": "FOMC calendar unavailable (federalreserve.gov unreachable)",
                    "is_blackout": False, "current_period": None, "next_meeting": None,
                    "next_blackout_start": None, "all_blackout_periods": [],
                    "last_updated": datetime.now().isoformat()}
        all_blackout_periods = []
        for first_day, meeting_date in meetings:
            all_blackout_periods.append({
                "start": _fomc_blackout_start(first_day).isoformat(),
                "end": (meeting_date + timedelta(days=1)).isoformat(),
                "meeting_date": meeting_date.isoformat(),
            })

        # Check if currently in blackout
        is_blackout = False
        current_period = None
        for period in all_blackout_periods:
            start = datetime.fromisoformat(period["start"]).date()
            end = datetime.fromisoformat(period["end"]).date()
            if start <= today <= end:
                is_blackout = True
                current_period = period
                break

        # Find next meeting and blackout
        next_meeting = None
        next_blackout_start = None
        for first_day, meeting_date in meetings:
            if meeting_date >= today:
                next_meeting = meeting_date.isoformat()
                next_blackout_start = _fomc_blackout_start(first_day).isoformat()
                break

        return {
            "is_blackout": is_blackout,
            "current_period": current_period,
            "next_meeting": next_meeting,
            "next_blackout_start": next_blackout_start,
            "all_blackout_periods": all_blackout_periods,
            "last_updated": datetime.now().isoformat(),
        }
    except Exception as e:
        logger.error(f"Blackout calendar error: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"error": str(e), "is_blackout": False, "all_blackout_periods": []}
        )




# FIXED (Fix 8): Canonical prices endpoint - single source of truth
# BUSINESS LAYER ENDPOINTS (Phase 3D)

# moved to api/routers/research.py; imported for main's startup warm-up and older callers
from api.routers.research import anomalies_v1, central_banks_next_v1, composite_history_v1, correlation_matrix_v1, event_vol_v1, factor_validation_v1, get_cot_data, get_cycle_risk_v1, get_earnings_revisions, get_economic_calendar, quadrants_v1, regime_transition_v1, risk_parity_compare_v1, signal_attribution_v1, signals_backtest_v1, stream_agreement_v1
