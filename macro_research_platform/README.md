# Macro Research Platform (Institutional v9)

An institutional **Global Macro, Fixed-Income/Derivatives, Systematic Alpha, Machine Learning, Risk, and Paper-OMS Workstation** built with FastAPI, PyTorch/LightGBM, React 19, TypeScript, and Apache ECharts.

> Looking for the full mathematical derivations, model specifications, 14 official public feeds, and academic references? See **[docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md](docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md)** and the top-level **[repository showcase README](../README.md)**.

---

## Finding Your Way

- **[docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md](docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md)** — Full research whitepaper covering econometrics, systematic alpha, `DLV`/`SWPM`/`CDSW`/`GWIRP`/`FXWB`/`PORT` pricing math, PyTorch/GBDT ML stack, risk/OMS governance, and 14 live official feeds.
- **[docs/CODEBASE_MAP.md](docs/CODEBASE_MAP.md)** — Every backend module and UI file with what it does (regenerate via `python scripts/gen_codebase_map.py`).
- **[docs/README.md](docs/README.md)** — Methodology index (positions, factor model, VaR/stress, attribution, multi-fund operations, Quant Lab).
- **Live OpenAPI / Swagger Docs** — `http://localhost:8000/docs` when the backend is running (`1,035` routes across `60` routers).
- **Conventions:**
  - Routers use `api/core/web.py` & `api/core/access.py` for identity, RBAC capabilities, errors, and audit logging.
  - Pure math lives in `api/calculations/` (zero I/O, fail-closed validation).
  - UI panels use `src/lib/http.ts` (`apiCall`), `src/lib/format.ts` (`fixedDp`, never raw `.toFixed()`), and Apache ECharts via `src/components/charts/EChart.tsx`.

---

## Quick Start

### Prerequisites
- Python **3.11+**
- Node.js **20+**
- Optional: Docker & Docker Compose (for containerized API + Redis + Scheduler + Nginx frontend)

### Local Development (Fastest)

Run from `macro_research_platform/`:

```bash
python3 -m venv ../.venv
source ../.venv/bin/activate
pip install -r api/requirements.txt
cp .env.example .env            # optional FRED_API_KEY; 14 official feeds work with zero keys

cd frontend && npm install && cd ..

# Launch FastAPI (:8000) + React/Vite (:5173) together
make dev
```

Or start backend and frontend individually:

```bash
# Terminal 1 — FastAPI backend (http://localhost:8000)
uvicorn api.main:socket_app --reload --port 8000

# Terminal 2 — React/Vite frontend (http://localhost:5173)
cd frontend && npm run dev
```

### Docker Compose (Production Stack)

```bash
cp .env.example .env   # set JWT_SECRET and MFA_ENCRYPTION_KEY
make start             # starts api (:8000), frontend (:3000), scheduler, redis
make status            # checks container & /health status
make backup            # WAL-safe SQLite snapshot + archived reports
make stop              # stops containers (preserves volumes)
```

---

## Architecture Overview

```text
┌───────────────────────────┐     ┌──────────────────────────────────┐     ┌────────────────────────────┐
│  React 19 + TypeScript    │────▶│  FastAPI Backend (60 Routers)    │────▶│  14 Official Public Feeds  │
│  Apache ECharts Terminal  │◄────│  Pure Math · ML · Risk · Paper   │◄────│  Treasury · DTCC · ECB/MOF │
│  (7 Institutional Desks)  │ WS  │  OMS (LIVE_ENABLED = False)      │     │  OFR · NY Fed · CBOE · CFTC│
└───────────────────────────┘     └────────────────┬─────────────────┘     └────────────────────────────┘
                                                   │
                                  ┌────────────────┴─────────────────┐
                                  ▼                                  ▼
                       ┌─────────────────────┐            ┌─────────────────────┐
                       │  SQLite WAL /       │            │  Redis + Scheduler  │
                       │  TimescaleDB        │            │  Daily PIT Cron &   │
                       │  (Books, PIT, Audit)│            │  Intraday Limits    │
                       └─────────────────────┘            └─────────────────────┘
```

---

## Core Capabilities

- **Macro & Econometrics:** 2×2 Growth/Inflation regime classifier, Hamilton Markov-Switching, Estrella–Mishkin Probit, Sahm Rule, Dynamic Factor Model, MIDAS nowcasting, and Taylor Rules.
- **Bloomberg-Style Macro Desk (`api/calculations/bbg_macro_desk.py`):** `DLV` (Treasury futures CTD/IRR), `SWPM` (IRS/OIS zero-curve bootstrap & KRD), `CDSW` (ISDA hazard-rate CDS pricer), `GWIRP` (G10 OIS meeting path), `FXWB` (FX-hedged sovereign yields), `PORT` (Campisi FI + FX + Equity attribution), and `MRSK` (28-COT crowding + live FX/Rates carry + Multi-Sleeve Allocator + Audit Time-Machine).
- **Systematic Alpha (`api/calculations/macro_alpha.py`):** Multi-asset TSMOM CTA, G10/EM FX Carry + BIS REER Value, Sovereign Rates Carry/Roll-Down, and Commodity Term-Structure Carry.
- **Institutional ML (`api/ml/institutional/`):** PyTorch `iTransformer`, `RevIN`, `EWC-DR` continual learning, LightGBM/XGBoost tabular ensembles, Adaptive Conformal Inference (`ACI`), Purged CV, `DSR`/`PBO` overfitting gates, and SHA-256 fail-closed promotion (`api/quant/promotion_bridge.py`).
- **Risk & Paper OMS:** Full-revaluation Student-t (`df=5`) VaR/ES, BSM/Black-76 analytical Greeks (incl. Vanna/Volga), KRD interpolation, PB/FCM margin engine, atomic fill cash posting, and hard-disabled live routing (`LIVE_ENABLED = False`).

---

## Testing, Linting & Feed Verification

```bash
make test           # Full offline gate: backend tabular + isolated PyTorch + frontend Vitest
make lint           # Pyflakes gate + TypeScript tsc --noEmit + ESLint (--max-warnings 0)
make verify-feeds   # Live connectivity check across all 14 official public market feeds
make test-live      # Integration checks against a running backend on :8000
```

Individual test groups:

```bash
make test-backend   # Unit + API + security + pyflakes regression (no torch)
make test-torch     # api/ml/institutional PyTorch tests (MACRO_TEST_TORCH=1)
make test-frontend  # cd frontend && npx vitest run
```

> **macOS OpenMP Isolation:** Backend tests run in two separate processes intentionally. PyTorch ships `libiomp5.dylib` while LightGBM resolves Homebrew's `libomp.dylib`; loading both in one macOS process causes flat-namespace OpenMP symbol collisions. `api/tests/conftest.py` guards against mixed collection automatically.

---

## Project Structure

```text
macro_research_platform/
├── api/
│   ├── main.py                # FastAPI ASGI app, security headers, PIT cron & intraday risk loop
│   ├── calculations/          # 46 pure math engines (rates, credit, alpha, risk, accounting)
│   ├── providers/             # 20 market/macro feeds (14 zero-cost official public feeds)
│   ├── ml/                    # 88 ML modules (PyTorch, GBDT, PIT feature store, conformal, DSR/PBO)
│   ├── quant/                 # 71 quant backtest, LEAN runner, options & promotion bridge modules
│   ├── oms/                   # Paper-only OMS (LIVE_ENABLED=False), blotter & pre-trade compliance
│   ├── core/                  # RBAC, atomic MFA/lockout, rate limiter, audit trail
│   ├── routers/               # 60 FastAPI routers (1,035 OpenAPI paths)
│   └── tests/                 # 387 test modules
├── frontend/                  # React 19 + strict TypeScript + Apache ECharts (872 TS/TSX files)
├── investor-portal/           # Light-themed investor reporting portal
├── docs/                      # Research whitepaper, codebase map & methodology docs
├── scripts/                   # Local launcher, feed verifier, backup/start/stop/update scripts
├── docker-compose.yml         # Hardened multi-service stack
└── Makefile                   # Standardized developer & ops commands
```

---

## License & Disclaimer

For quantitative research, educational, and paper-trading simulation use only. Live order routing is disabled (`LIVE_ENABLED = False`).
