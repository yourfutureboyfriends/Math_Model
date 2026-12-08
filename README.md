# Macro Research Platform — Institutional Macro, Quant & Multi-Asset Terminal

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-1%2C035%20Endpoints-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 19 + TypeScript](https://img.shields.io/badge/React%2019-TypeScript%20Strict-3178C6?logo=typescript&logoColor=white)](https://react.dev/)
[![Apache ECharts](https://img.shields.io/badge/Visualization-Apache%20ECharts-AA344D)](https://echarts.apache.org/)
[![PyTorch + GBDT](https://img.shields.io/badge/ML-PyTorch%20%7C%20LightGBM%20%7C%20Conformal-EE4C2C?logo=pytorch&logoColor=white)](https://pytorch.org/)
[![Paper Mode](https://img.shields.io/badge/Execution-Paper%20Only%20(LIVE__ENABLED%3DFalse)-2E7D32)](#safety--governance-rails)

An institutional-grade **Global Macro Research, Fixed-Income/Derivatives Analytics, Systematic Alpha, Machine Learning, Risk Management, and Paper-Trading Workstation** — powered by **14 live zero-cost official public institutional data feeds** (US Treasury, DTCC SDR, ECB, Japan MOF, Bank of Canada, RBA, BIS, OFR, NY Fed, CBOE, and CFTC) with zero paid market-data licenses and zero fabricated fallback data.

> **Deep Technical Report:** Read the complete mathematical derivations, neural architectures, data-feed provenance, and academic bibliography in **[PLATFORM_RESEARCH_AND_ARCHITECTURE.md](macro_research_platform/docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md)**.

---

## Platform At a Glance

| Dimension | Verified Scale | Highlights |
|---|---|---|
| **Backend API** | **60 routers · 1,035 OpenAPI routes** | FastAPI + ASGI/WebSockets + auto-generated TypeScript OpenAPI types |
| **Pure Quant & Pricing Engines** | **46 pure math modules** | Zero-I/O pricing, risk, attribution & systematic alpha (`api/calculations/`) |
| **Live Official Public Feeds** | **14 official institutional feeds** | DTCC SDR OTC Swaps/CDS, G7 sovereign curves, OFR repo, CBOE vol, CFTC 28-COT |
| **Machine Learning & Deep Learning** | **88 ML modules** | PyTorch (`iTransformer`, `RevIN`, `EWC-DR`), LightGBM/XGBoost, `ACI`, `DSR`/`PBO` |
| **Quant Lab & Options Research** | **71 quant modules** | LEAN-style strategy runner, parameter optimizer, BSM/Black-76 & SVI surfaces |
| **Frontend Terminal** | **540 TSX · 332 TS files** | React 19, strict TypeScript (`0` errors, `0` ESLint warnings), Apache ECharts |
| **Automated Verification** | **387 Python test files + Vitest** | Offline CI gate, Pyflakes gate, isolated PyTorch/tabular suites, OpenAPI drift check |

---

## System Architecture

```mermaid
flowchart LR
    A["14 Official Public Feeds\nTreasury · DTCC SDR · ECB · MOF · BoC\nRBA · BIS · OFR · NY Fed · CBOE · CFTC"] --> B["FastAPI Backend\nTTL Singleflight Cache\nPIT Feature Store"]
    B --> C["Macro & Regime Models\n2x2 · Markov · MIDAS · Probit"]
    B --> D["Bloomberg Macro Desk\nDLV · SWPM · CDSW\nGWIRP · FXWB · PORT"]
    B --> E["Systematic Alpha & ML\nTSMOM · FX/Rates/Commd Carry\niTransformer · RevIN · EWC-DR"]
    E -->|"SHA-256 Fail-Closed\nPromotion Bridge"| F["Multi-Sleeve Allocator\nRisk Parity · HRP · Black-Litterman"]
    C & D & F --> G["Nonlinear Risk & Paper OMS\nStudent-t VaR/ES · KRD · Greeks\nLIVE_ENABLED = False"]
    G <-->|"REST · WS · OpenAPI"| H["React 19 + ECharts Terminal\n7 Institutional Workspaces"]
```

---

## Institutional Workspaces & Capabilities

### 1. Macro Studio & Global Econometrics
- **Regime Classification:** Bridgewater-style 2×2 Growth/Inflation quadrant probabilities cross-checked with Hamilton (1989) Markov-Switching filters.
- **Recession Analytics:** Estrella–Mishkin (1998) 10Y–3M yield-curve Probit, real-time Sahm Rule, and composite leading-indicator ensemble.
- **Nowcasting & Policy:** Stock–Watson Dynamic Factor Models, Ghysels MIDAS regressions, inertial/balanced Taylor Rules, and multi-economy comparisons (US, Euro Area, UK, Japan, China/EM).

### 2. Markets & Bloomberg-Style Macro / Rates / Credit Desk
- **Cross-Asset Visual Overview:** Live session breadth bar, asset-class pulse pills, and interactive ECharts diverging performance bars & treemap (`1D` / `1M` / `YTD` drill-down).
- **`DLV` — Treasury Futures Basis & CTD:** Live US Treasury Fiscal Data CUSIP baskets, CME 6% conversion factors, gross/net basis (BNOC), Implied Repo Rate (IRR), and DV01 hedge ratios.
- **`SWPM` — Vanilla IRS / OIS Swap Manager:** Live DTCC SDR SOFR/EUR/GBP par swap curves, iterative zero-curve bootstrapping, cash-flow schedule, DV01, convexity, Key-Rate DV01s (2Y/5Y/10Y/30Y), and shock grids.
- **`CDSW` — ISDA Credit Default Swap Pricer:** Live DTCC SDR CDX IG/HY & single-name CDS tape, hazard-rate calibration, survival curves, RPV01, upfront points, CS01, and Jump-to-Default (JTD).
- **`GWIRP` & `FXWB`:** G10 central bank meeting-by-meeting OIS implied paths + Covered Interest Parity FX-hedged sovereign 10Y yield rankings.
- **`MRSK` — Macro Risk & Multi-Sleeve Ops:** Live FX Carry/Value & Sovereign Rates Carry/Roll-Down sleeves, 28-contract CFTC COT crowding z-score charts, Multi-Sleeve Allocator with promoted ML views, and Audit Time-Machine.

### 3. Institutional Machine Learning Studio
- **Point-in-Time (PIT) Feature Store:** Append-only daily snapshots across sovereign curves, DTCC swap/credit spreads, OFR repo funding, CBOE vol term structure, and 28 CFTC COT contracts.
- **Deep Learning & Tabular Ensembles:** PyTorch `iTransformer` + `RevIN` + heteroscedastic ensembles with **EWC-DR** continual learning alongside LightGBM/XGBoost/Ridge baselines.
- **Calibration & Overfitting Defense:** Adaptive Conformal Inference (`ACI`) prediction intervals, purged/embargoed walk-forward CV, Deflated Sharpe Ratio (`DSR`), Probability of Backtest Overfitting (`PBO`), and a **fail-closed SHA-256 promotion bridge** (`serving.json`).

### 4. Risk Analytics, Multi-Book Accounting & Paper OMS
- **Nonlinear Full-Revaluation VaR & ES:** Correlated multivariate Student-t (`df=5`) Monte Carlo with exact BSM/Black-76 option repricing, convexity, and interpolated Key-Rate Durations.
- **Multi-Asset Attribution (`PORT`):** Campisi fixed-income decomposition (carry, roll-down, parallel, twist, spread) + FX + Equity/Commodity attribution reconciling identically to total return.
- **Trading Workstation, Quant Lab & Private Equity:** Multi-pane EMS/OMS blotter with atomic fill cash posting, QuantConnect/LEAN-compatible strategy IDE & optimizer, options surfaces (`OVML`/`SWPT`), and PE J-curve/PME/TVPI/DPI fund workbench.

---

## Safety & Governance Rails

- **Hard Paper-Only Execution:** `LIVE_ENABLED = False` is enforced in `macro_research_platform/api/oms/modes.py` — no order can ever route to a live brokerage account.
- **Zero Synthetic Market Data:** Every official feed returns explicit `{"available": False, "error": ...}` when unreachable instead of fabricating prices or curves.
- **Security Hardening:** Capability-gated RBAC (`SENSITIVE_READ_PREFIXES`), SQLite `BEGIN IMMEDIATE` atomic login lockout & TOTP/recovery MFA consumption, rightmost `X-Forwarded-For` rate limiting, HSTS/Permissions-Policy headers, and hardened Nginx/Docker Compose defaults.

---

## Quick Start

### Option 1 — Local Development (Recommended)

```bash
# 1. Clone and enter the platform directory
git clone https://github.com/yourfutureboyfriends/Math_Model.git
cd Math_Model/macro_research_platform

# 2. Create Python environment & install backend dependencies
python3 -m venv ../.venv
source ../.venv/bin/activate
pip install -r api/requirements.txt

# 3. Configure environment variables (optional FRED_API_KEY; 14 official feeds work with zero keys)
cp .env.example .env

# 4. Install frontend dependencies
cd frontend && npm install && cd ..

# 5. Launch backend (:8000) + frontend (:5173) together
make dev
```

- **Terminal UI:** `http://localhost:5173`
- **FastAPI Interactive Docs (Swagger):** `http://localhost:8000/docs`
- **Verify all 14 live official public feeds:** `make verify-feeds`

### Option 2 — Docker Compose (Production Stack)

```bash
cd macro_research_platform
cp .env.example .env   # set JWT_SECRET and MFA_ENCRYPTION_KEY
make start             # launches api (:8000), frontend (:3000), scheduler & redis
```

---

## Testing & Verification

```bash
cd macro_research_platform

# Full offline verification gate (backend tabular + isolated PyTorch + frontend Vitest)
make test

# Static & type-safety verification (Pyflakes + TypeScript + ESLint --max-warnings 0)
make lint

# Live connectivity audit of all 14 official central-bank / Treasury / SDR / CBOE / CFTC feeds
make verify-feeds
```

> **macOS OpenMP Note:** `make test` intentionally runs PyTorch (`make test-torch`) and LightGBM/tabular (`make test-backend`) in separate processes to avoid `libiomp5.dylib` vs. `libomp.dylib` flat-namespace collisions (`api/tests/conftest.py` enforces this boundary).

---

## Repository Layout

```text
Math_Model/
├── README.md                                        # Project overview & showcase (this file)
└── macro_research_platform/
    ├── api/
    │   ├── main.py                                  # FastAPI ASGI entrypoint, middleware, daily PIT cron & intraday risk loop
    │   ├── calculations/                            # 46 pure math engines (bbg_macro_desk, macro_alpha, macro_risk, accounting)
    │   ├── providers/                               # 20 data providers incl. 14 official public feeds
    │   ├── ml/                                      # 88 ML modules (PyTorch iTransformer/RevIN/EWC-DR, GBDT, ACI, PIT features)
    │   ├── quant/                                   # 71 quant backtesting, LEAN engine, options & SHA-256 promotion bridge
    │   ├── oms/                                     # Paper-only OMS (LIVE_ENABLED=False), atomic blotter & compliance
    │   ├── core/                                    # RBAC, atomic MFA/lockout, rate limiting, audit log
    │   ├── routers/                                 # 60 FastAPI routers (1,035 OpenAPI paths)
    │   └── tests/                                   # 387 Python test suites
    ├── frontend/                                    # React 19 + TypeScript + Apache ECharts terminal (872 TS/TSX files)
    ├── investor-portal/                             # Dedicated light-theme investor reporting portal
    ├── docs/
    │   ├── PLATFORM_RESEARCH_AND_ARCHITECTURE.md    # Full mathematical & engineering research whitepaper
    │   ├── CODEBASE_MAP.md                          # Complete module-by-module inventory
    │   └── README.md                                # Documentation & methodology index
    ├── scripts/                                     # dev_local.py, verify_live_official_feeds.py, backup/start/stop/update
    ├── docker-compose.yml                           # Hardened multi-service stack (api, scheduler, redis, frontend)
    └── Makefile                                     # Standardized dev, test, lint, backup & Docker workflows
```

---

## Documentation Index

- **[Full Quantitative Research & Architecture Whitepaper](macro_research_platform/docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md)** — All econometric models, systematic alpha formulas, pricing equations, neural architectures, feeds, security controls, and 20 academic references.
- **[Platform Developer Guide](macro_research_platform/README.md)** — Setup, Makefile targets, OpenMP notes, and local workflow conventions.
- **[Documentation & Methodology Index](macro_research_platform/docs/README.md)** — Phase-by-phase methodology guides, multi-fund operating model, and Quant Lab API docs.
- **[Codebase Map](macro_research_platform/docs/CODEBASE_MAP.md)** — Complete file-level map of backend routers, calculations, and UI panels.

---

## Disclaimer

This software is built for **quantitative research, education, and paper-trading simulation only**. Live order execution is disabled by design (`LIVE_ENABLED = False`). Nothing in this repository constitutes investment advice or a solicitation to buy or sell any financial instrument.
