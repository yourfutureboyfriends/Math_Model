# MACRO OS v8.0 Architecture

This document describes the system architecture after the Phase 1-6 refactoring.

***

## System Overview

MACRO OS v8.0 is a quantitative finance platform that combines:
- **Macro regime classification** (4 regimes: Goldilocks, Reflation, Stagflation, Slowdown)
- **Recession forecasting** (probability-based with multiple indicators)
- **Signal generation** (multi-layer signal stack with conviction scoring)
- **Portfolio construction** (sector allocation and trade recommendations)
- **Risk analytics** (volatility, drawdown, VaR, positioning)

**Tech Stack:**
- **Backend:** FastAPI, Python 3.11+, PostgreSQL
- **Frontend:** React, TypeScript, Tailwind CSS
- **Data:** FRED API, Finnhub, Groq (real-time streaming)

***

## Architecture Principles

1. **Separation of Concerns:** Routing → Handlers → Services → Data Layer
2. **Domain-Driven Design:** Code organized by business domain (signals, risk, market)
3. **Explicit Dependencies:** Dependency injection over global state
4. **Defensive Programming:** Validation, logging, and fallback at every boundary
5. **Performance:** TTL caching, lazy evaluation, streaming where appropriate

***

## Backend Architecture

### Layer Breakdown

```
┌─────────────────────────────────────────────────────────────┐
│                         main.py                             │
│              (App startup, CORS, router includes)           │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                        Routers                              │
│   (Endpoint definitions — routing logic only)               │
│                                                             │
│   • dashboard.py    — /api/dashboard, /api/v2, /api/v3     │
│   • market.py       — /api/rates, /api/fx, /api/commodities│
│   • signals.py      — /api/signals, /api/momentum-veto     │
│   • risk.py         — /api/recession, /api/risk/full       │
│   • business.py     — /api/business-layer, /api/trade-ideas│
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                       Handlers                              │
│   (Business logic orchestration)                            │
│                                                             │
│   • dashboard_handler.py  — Compose dashboard from services│
│   • signal_handler.py     — Signal stack calculation       │
│   • risk_handler.py       — Risk analytics and recession   │
│   • market_handler.py     — Rates, FX, commodities         │
│   • business_handler.py   — Trade ideas and recommendations│
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                       Services                              │
│   (Reusable business services)                              │
│                                                             │
│   • validation_orchestrator.py  — Runtime validation       │
│   • event_logger.py             — Forecast/signal logging  │
│   • runtime_status.py           — Diagnostics and health   │
│   • [14 validation services]    — Domain validators        │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    Domain Modules                           │
│   (Core calculation and data logic)                         │
│                                                             │
│   • signalling/         — Signal generation algorithms     │
│   • models_ml/          — ML models (recession, regime)    │
│   • brokerage/          — Trading integration              │
│   • backtesting/        — Historical performance           │
│   • performance/        — Analytics and metrics            │
│   • normalization/      — Data normalization               │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                   Data & Persistence                        │
│                                                             │
│   • repository/         — Data access abstractions         │
│   • database/           — ORM models, migrations           │
│   • providers/          — External data sources (FRED, etc)│
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                      Utilities                              │
│                                                             │
│   • utils/cache.py       — TTLCache for all cached data    │
│   • utils/validators.py  — NaN/Inf cleaning, type coercion │
│   • utils/formatting.py  — FORMAT_* constants              │
│   • utils/helpers.py     — safe_float, scrub_nans, etc.    │
│   • utils/errors.py      — Exception handling utilities    │
└─────────────────────────────────────────────────────────────┘
```

### Request Flow

```
HTTP Request
    │
    ▼
┌─────────────┐
│   Router    │  — Validates input, calls handler
└──────┬──────┘
       │
       ▼
┌─────────────┐
│   Handler   │  — Orchestrates business logic
└──────┬──────┘
       │
       ▼
┌─────────────┐
│  Services   │  — Validation, logging, caching
└──────┬──────┘
       │
       ▼
┌─────────────┐
│   Domain    │  — Calculations, ML models
└──────┬──────┘
       │
       ▼
┌─────────────┐
│    Data     │  — Repositories, database
└─────────────┘
```

***

## Frontend Architecture

### Component Hierarchy

```
App.tsx
    │
    ├── TerminalShell (layout)
    │       ├── Topbar (market data, navigation)
    │       ├── Sidebar (section navigation)
    │       └── DashboardPage
    │               ├── sections/macro/
    │               │       ├── RegimeSection
    │               │       ├── KeyMetricsSection
    │               │       └── NowcastSection
    │               ├── sections/signals/
    │               │       ├── SignalStackSection
    │               │       ├── MomentumSection
    │               │       └── FactorsSection
    │               ├── sections/rates/
    │               │       ├── RatesMonitorSection
    │               │       └── FXMonitorSection
    │               ├── sections/risk/
    │               │       ├── RiskAnalyticsSection
    │               │       └── AlertsSection
    │               └── sections/equity/
    │                       ├── SectorAllocationSection
    │                       └── ExpectedReturnsSection
    └── stores/
            └── macroStore (Zustand state management)
```

### State Management

**Zustand Store (macroStore):**
- `prices`: Real-time price data
- `regime`: Current macro regime classification
- `signals`: Multi-layer signal stack
- `meta`: Dashboard metadata (last update, data status)
- WebSocket connection management

**Custom Hooks:**
- `useApiData<T>`: Standardized API fetching
- `useNeuralStream`: ML observability push stream (Socket.IO)

***

## Data Flow

### Real-time Data Pipeline

```
External APIs
    │ (FRED, Finnhub, etc.)
    ▼
┌─────────────┐
│   Providers │  api/providers/
└──────┬──────┘
       │
       ▼
┌─────────────┐
│  Refresh    │  api/services/refresh_coordinator.py
│ Coordinator │  (scheduled updates, caching)
└──────┬──────┘
       │
       ▼
┌─────────────┐
│  Repository │  api/repository/
│   Layer     │  (data access abstraction)
└──────┬──────┘
       │
       ▼
┌─────────────┐
│   Cache     │  api/utils/cache.py
│   (TTL)     │  (price_cache, etc.)
└──────┬──────┘
       │
       ▼
┌─────────────┐
│  WebSocket  │  api/websocket_manager.py
│   Server    │  (broadcasts to clients)
└──────┬──────┘
       │
       ▼
┌─────────────┐
│   Frontend  │  no consumer today: panels poll /api/v1/mkt/*
│   Clients   │  (useMarketStream was removed unused, 2026-11)
└─────────────┘
```

### Dashboard Request Flow

```
User Request
    │
    ▼
GET /api/dashboard
    │
    ▼
Dashboard Router
    │
    ├── Handler calls:
    │       ├── Regime service
    │       ├── Key metrics service
    │       ├── Signal stack service
    │       └── Risk analytics service
    │
    ▼
Validation (if enabled)
    │
    ▼
Event Logging (if enabled)
    │
    ▼
Return DashboardData
```

***

## Key Design Patterns

### 1. Router-Handler Separation

Routers handle HTTP concerns (routing, input validation via Pydantic).
Handlers contain business logic and orchestrate service calls.

```python
# Router — api/routers/dashboard.py
@router.get("/api/dashboard")
async def get_dashboard(mode: str = "live") -> DashboardData:
    """Get complete dashboard data."""
    from api.handlers.dashboard_handler import get_dashboard_data
    return await get_dashboard_data(mode=mode)

# Handler — api/handlers/dashboard_handler.py
async def get_dashboard_data(mode: str) -> DashboardData:
    """Build dashboard with validation and logging."""
    # ... orchestrate services
    # ... validation
    # ... event logging
    return dashboard
```

### 2. Service Layer

Reusable business services shared across handlers.

```python
# Validation service
from api.services.validation_orchestrator import validate_dashboard_payload
validation = validate_dashboard_payload(dashboard_dict)

# Event logging service
from api.services.event_logger import log_dashboard_event
log_dashboard_event(dashboard_dict, metadata={"mode": mode})
```

### 3. Defensive Programming

Every boundary has error handling and fallbacks.

```python
from api.utils.errors import safe_execute

result = safe_execute(
    lambda: risky_calculation(),
    default={"error": "Calculation failed"},
    error_msg="Risk calculation failed"
)
```

### 4. TTL Caching

Centralized cache management.

```python
from api.utils.cache import TTLCache

price_cache = TTLCache(ttl_seconds=300, name="prices")

# Get with auto-refresh
data = price_cache.get(fetch_function)
```

***

## Environment Configuration

### Feature Flags

| Variable | Default | Description |
|----------|---------|-------------|
| `ENABLE_RUNTIME_VALIDATION` | `true` | Enable payload validation |
| `ENABLE_EVENT_LOGGING` | `true` | Enable event logging |
| `ENABLE_DIAGNOSTICS` | `true` | Enable diagnostics endpoints |
| `ENABLE_WEBSOCKET` | `true` | Enable WebSocket server |

### Data Sources (as implemented)

| Source | Module | Purpose | Notes |
|--------|--------|---------|-------|
| FRED / ALFRED | `api/providers/fred_provider.py`, `alfred.py` | Macro series; real-time vintages and revision comparison | ALFRED vintage dates are dates only (no time of day); imported vintages are never prospective evidence |
| Yahoo Finance (yfinance) | `api/providers/yahoo_provider.py`, `api/marketdata/*` | Prices, daily bars, fund data | Daily bars; today's bar is delayed and in progress until the close |
| SEC EDGAR (XBRL company facts) | `api/providers/sec_edgar.py` | Public-company financial evidence | Original filing is point-in-time; later amendments/restatements kept separately (`annual_with_history`) |
| Companies House | `api/pe/registry/companies_house.py` | UK private-company discovery (PE) | Needs `COMPANIES_HOUSE_API_KEY`; registry facts only — no listing status, deal availability or financials inferred |
| Coinbase / Binance | `api/providers/crypto_live.py` | Live crypto spot | No provider trade time; the fetch time is shown |
| Benzinga, FMP, Finnhub, Massive, Futu, IBKR TWS | `api/providers/*`, `api/marketdata/*` | Optional data connections | Read-only; a plan refusal is a final HTTP 424, not a retried 502 |

### Private-company registries (PE)

`api/pe/registry/`: `providers.py` (one adapter per source behind a common search / lookup / profile / capabilities
interface), `model.py` (common record: identity, names in original script plus transliterated / trading / former names,
identifiers such as LEI, separately labelled addresses, original industry codes with a recorded NACE-section mapping,
employees and financial facts with currency, period, scope, basis, kind and extraction, six separate classification
fields with evidence, and a result category), `http.py` (per-provider rate limit, timeout, bounded read retries, error
vocabulary — refused / rate_limited / unavailable / timeout / malformed / not found — and persisted health in
`registry_provider_health`), `service.py` (per-provider search with classification filtering, coverage by country,
duplicate suggestions) and the older UK-specific `companies_house.py`.

Sources: GLEIF (worldwide LEI holders), Recherche d'entreprises (FR), Brønnøysund (NO), PRH (FI), CRO open data (IE),
ARES (CZ), data.gov.sg UEN entities (SG), Corporations Canada (lookup only) and Companies House (UK, key required).
Details and access terms: [docs/PRIVATE_COMPANY_SOURCES.md](docs/PRIVATE_COMPANY_SOURCES.md).

Identity is `<jurisdiction>:<registry>:<number>` — unique within a registry, never a ticker; numbers are kept as text
(leading zeros). Routes: `GET /api/v1/pe/registry/coverage`, `GET /api/v1/pe/registry/providers/{provider}/search`,
`GET /api/v1/pe/registry/providers/{provider}/company/{number}` (the UK-specific `/api/v1/pe/registry/{jurisdiction}/…`
routes remain). The browser runs one request per (country, source) with at most three in flight, shows results as they
arrive, keeps each source's status and supports cancellation.

The shortlist (`pe_opportunities` in each fund's database) stores identity, preserved registry captures, deal status
(identified / qualified / sale_process / fundraising, plus legacy documented) with dated evidence and expiry,
qualification fields, the basis of each entered figure, an optimistic `version` and an idempotent `request_id`.
Probable duplicates (same LEI, LEI local number = registry number, same name in the same jurisdiction) need an explicit
same / separate decision, kept in `pe_identity_decisions`; names alone never merge records.

### Alerts

Triggered alerts and their external delivery intents are written in one transaction (`api/alert_outbox.py`,
table `alert_deliveries` in the app database). A dispatcher (scheduler job `alert_outbox`, every minute, and after each
check) leases due intents, sends via `api/notify.send`, and records delivered / retry with backoff / exhausted.
Delivery is at-least-once with a stable delivery id. Installation-wide destinations apply only to owners listed in
`ALERT_EXTERNAL_OWNERS`.

### Research workflow storage

`api/workflows/store.py` keeps versioned, fund- and owner-scoped records (`workflow_records`, immutable
`workflow_versions`, `workflow_events`, review history). Investment cases pin exact evidence versions; a case's subject is
a symbol or a private-company identity. Deep links: `/api/v1/workflows/workbench/records/{id}/versions/{v}`; comparisons,
"changes since last review" and research packages are derived from the stored versions (no second archive).

### Request handling

* Every response carries `X-Request-ID` (a well-formed client id is kept, otherwise one is minted); server errors are
  logged with the id and the route template only.
* Dashboard panels use `useApiData` (bounded retries, 4xx and malformed bodies final, stale data kept with
  `refreshError`); Markets pages use `useJSON`; ML uses `getJSON` (20 s timeout); PE uses `api()` in `peShared.lib.ts`
  (timeout, cancellation, bounded read retries, writes never retried, uncertain-write errors). Several panels still use
  older direct fetches; they were not rewritten.

***

### Order management and execution (api/oms)

Orders start as trade ideas with side, quantity and terms (`api/routers/fund.py`: create → four-eyes approve →
execute; `PATCH` amends terms and invalidates an approval). Execution goes through the order management system:

- `api/oms/service.py` — durable intents (`oms_orders`, client order id `MM-<fund>-<idea>-<attempt>`), state history
  (`oms_order_events`), executions (`oms_executions`, `UNIQUE(order_id, exec_id)`). One `BEGIN IMMEDIATE` claims an
  approved order; each execution, its ledger booking (`blotter_store.book_fill_in`) and the idea's state change commit
  together. Uncertain submissions become `submission_unknown` and are settled by lookup, never by re-sending.
- `api/oms/states.py` — normalised states beside the raw broker status; monotone resolution.
- `api/oms/adapters.py` — `LocalSimulator` (explicit simulation, application-managed brackets) and
  `AlpacaPaperAdapter` (paper host only, client order id, lookup, cancel). IBKR stays read-only (`api/brokerage/ibkr.py`);
  the former Alpaca client/router/mock are quarantined in `api/brokerage/_legacy_alpaca` (import raises).
- `api/oms/modes.py` — local simulation · broker paper · read-only live data · live (disabled). No fallback between modes.
- `api/oms/{instruments,quotes,ticket}.py` — contract record, quote status (never invented bid/ask), ticket rules and
  price collars, re-checked at submission with pre-trade limits including working-order reservations.
- `api/oms/replay.py` — deterministic historical replay with its own simulated account (`replay_sessions`).
- Application-managed bracket exits are sized to the open position before they are evaluated (`service.size_exit`);
  reported executions are always booked in full, and unexpected exposure (overfill, an exit reversing a position) opens
  an incident and, in a governed fund, a halt. Busts replay the position from before the busted fill
  (`blotter_store.reverse_fill_in`) and write one explicit reversal row.
- `api/oms/fixture.py` — TEST FIXTURE BROKER for acceptance runs: only with `OMS_FIXTURE_BROKER=1` **and** an explicit
  scratch `DATABASE_URL`; its own labelled mode and endpoints (`/api/v1/oms/fixture*`, PM/risk only).
- Routes: `api/routers/oms.py` (`/api/v1/oms/*`, `/api/v1/replay*`). A reconciliation loop runs at startup and every
  20 s per fund (`OMS_RECONCILER`; off under tests / `MACRO_NO_BACKGROUND=1` unless set to 1).
- UI: `frontend/src/components/trading/TradingWorkstation.tsx` (Trading → Decide → Trading Workstation) with
  `components/ui/PriceChart.tsx` (indicators in `lib/chartIndicators.ts`, drawings in `lib/chartDrawings.ts`).

Operating switches: `EXECUTION_MODE` (`local_simulation` default | `broker_paper`; `live` is refused),
`ALPACA_API_KEY` / `ALPACA_SECRET_KEY` (paper keys, set by the account holder) and `ALPACA_PAPER_ACCOUNT` (pinned
account), `OMS_RECONCILER` (1 forces the reconciliation loop on, 0 off), `OMS_FIXTURE_BROKER` (acceptance only, as above).

Capability status and evidence: `docs/TRADING_CAPABILITY_AUDIT.md`; broker-paper acceptance and live checklist:
`docs/LIVE_EXECUTION_READINESS.md`.

## Performance Considerations

1. **Caching Strategy:** TTL-based with automatic refresh
2. **WebSocket Updates:** Push only changed data
3. **Lazy Loading:** Components fetch data on mount
4. **Memoization:** Expensive calculations cached
5. **Bundle Splitting:** Code-split by route

***

## Security Model

1. **Input Validation:** Pydantic models at API boundary
2. **Runtime Validation:** Optional payload validation
3. **Error Handling:** Generic error messages to clients
4. **Logging:** Audit trail for critical operations
5. **Dependencies:** Automated security auditing with pip-audit

***

## Monitoring & Observability

### Health and diagnostics endpoints

- `GET /api/health` — basic health check
- `GET /api/v1/ops/summary` — persisted operational windows (`api/ops_summary.py`, table `ops_windows`): route latency by
  template, provider availability / refusal counters, cache counters, receipt-collection outcomes, alert-delivery states,
  configured registries. One row per 15-minute window per process; a restart starts a new process id and is listed.
- `GET /api/v1/ml/ops/status|schedules|reliability|incidents` — ML operations (schedules include receipt waits and
  collection outcomes)

### What is not implemented

No distributed cache, no metrics backend or OpenTelemetry exporter, and no structured JSON log pipeline. Telemetry is
in-process with periodic SQLite snapshots. OpenTelemetry remains an optional interoperability path, not deployed.

***

**Last Updated:** 2026-11-14
**Version:** 8.0.0

## Macro workspace (2026-11-15)

Prospective macro snapshots (`api/macro_workspace.py`, table `macro_snapshots`) are captured after each successful live
dashboard build and power "What changed", nowcast evidence and monitoring rules (fund+owner scoped, alerts into
`workflow_events`). Unit contracts live in `api/macro_units.py`. The frontend store separates connection, request and
data freshness (`frontend/src/lib/macroFreshness.ts`). See `docs/MACRO_WORKSPACE.md` and `docs/MACRO_UPGRADE_AUDIT.md`.

## Quant research evidence, jobs and retention (2026-11-15)

* Evidence categories (`api/quant/evidence.py`): in-sample, historical out-of-sample, retrospective post-freeze,
  prospectively recorded paper, broker execution (none in the Quant workspace). The scorecard (`proof.py`) labels
  every row; prospective evidence comes only from versioned deployments' `paper_daily` rows, which carry spec hash,
  engine version, data, decision / information times and recording lag; revisions go to `paper_corrections`.
* Statistics: one convention (`docs/QUANT_STATISTICS.md`) in `robust.py` and the engine's `metrics`.
* Jobs (`api/quant/jobs.py`, `docs/QUANT_JOBS.md`): durable acceptance, per-process leases, persisted cancellation,
  fenced transitions, explicit resubmit.
* Results (`store.code_results`): pinned / protected results are never pruned; research bundles and reproduction
  checks (`api/quant/bundle.py`) compare component input hashes recorded by `codeserver.load_data`.
* Capabilities (`api/quant/capabilities.py`): per-run engine / data card and a workspace matrix.
* Deployments carry a frozen hand-off record (paper simulation only). Since 2026-11-23 a deployment's latest recorded
  decision can be staged into Trading as 'Proposed' trade ideas (`api/quant/oms_handoff.py`; contract in
  `docs/QUANT_OMS_HANDOFF_CONTRACT.md`): idempotent intent ids, sizing against the OMS book, four-eyes approval;
  nothing executes from Quant.
* Prospective paper days require a decision recorded before the session (`paper_decisions`,
  `evidence.classify_day`); catch-up and legacy days are retrospective.


## Upgrade programme round (2026-11-23)

Record: `docs/UPGRADE_ROUND_2026-11-23.md`.

* **Data layer** (`api/data_layer.py`, `api/routers/data_health.py`): headline series have a contract (units,
  frequency, release lag, expected range, freshness window) and an ordered chain of free sources (CPI: FRED → BLS →
  BIS). `resolve()` returns the first valid observation with provenance `{source, ref, fetched_at, as_of, vintage}`
  and a status: ok, degraded (fallback or stale, reasons named) or unavailable (value None, every attempt listed).
  Per-source telemetry (calls, error rate, cache hits, p50/p95 latency, last success / error) is recorded by the
  FRED HTTP loader, Yahoo downloads and every chain source. `GET /api/v1/data/health` shows contracts, telemetry and
  the source monitor; it is the "Data health" panel under System Health. `/api/health` integrity uses the contracts.
* **Price bars** (`api/market_dates.py`): US-session histories lose NYSE-holiday and placeholder bars
  (`drop_bad_bars`); `excluded_bars(ticker)` lists what was dropped and why.
* **Macro engine**: the regime payload carries `callRecord` (hit rate per confirmed call vs the S&P 500's next 63
  trading days, with episodes) and `drivers` (score moves over 21 trading days, thresholds crossed). The recession
  ensemble reports its rolling-origin record at 6, 12 and 18 months and per-input attribution (inside `evaluation`).
  The GDP nowcast carries a statistical error band (±1 RMSE of GDPNow's final estimates) and its release-calendar
  position.
* **Risk limits** (`api/limit_monitor.py`): append-only status transitions with acknowledgement; uncomputable
  limits read N/A.
* **Platform**: `GET /api/ready` (database, dataset, disk; 503 when not ready); request ids on every log line
  (`LOG_FORMAT=json` for JSON lines); per-client token-bucket rate limits for anonymous traffic and the login route
  (`api/core/rate_limit.py`). Quant Lab runs record their seed.
* **Frontend**: the chart engine (ECharts) is loaded lazily; the entry chunk is 146 kB gzip.
