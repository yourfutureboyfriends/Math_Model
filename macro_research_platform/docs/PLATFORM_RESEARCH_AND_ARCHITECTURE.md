# Macro Research Platform — Quantitative Research, Mathematical Foundations & System Architecture

> **Version:** Institutional v9 (Macro Terminal & Multi-Asset Quant Research OS)
> **Scope:** Full technical whitepaper documenting the econometric models, systematic alpha sleeves, fixed-income/derivatives pricing engines, institutional ML/deep-learning stack, official public market-data infrastructure, risk/accounting/OMS safety controls, and full-stack software architecture.

---

## 1. Executive Overview & Design Philosophy

The **Macro Research Platform** is an end-to-end institutional macroeconomic research, multi-asset portfolio construction, derivatives analytics, machine-learning forecasting, and paper-execution workstation. Unlike equity-only retail dashboards, the platform is architected around the workflows of a global macro and multi-strategy quantitative desk:

- **Scale:** 60 FastAPI routers exposing **1,035 OpenAPI endpoints**, 46 pure mathematical calculation engines, 20 market/macro data providers (**14 live zero-cost official institutional public feeds**), 88 ML/deep-learning modules, 71 quant backtesting & options modules, 387 Python test suites, and 872 TypeScript/TSX frontend files powered by Apache ECharts.
- **Core Engineering Invariants:**
  1. **Zero Fabricated Market Data:** Upstream data outages fail transparently (`{"available": False, "error": ...}`) rather than substituting synthetic numbers or stale guesses.
  2. **Pure Math Separation:** All pricing, risk, attribution, and signal engines (`api/calculations/`) are pure functions with zero I/O, enabling deterministic unit testing and mathematical auditability.
  3. **Fail-Closed Research Promotion:** Offline ML models and options research artifacts cannot influence portfolio construction unless an approved manifest passes canonical SHA-256 integrity checks (`api/quant/promotion_bridge.py`).
  4. **Hard Paper-Only Execution Safety Rail:** Live broker order routing is hard-disabled (`LIVE_ENABLED = False` in `api/oms/modes.py`) across every execution path.
  5. **Point-in-Time (PIT) Discipline:** Macro, curve, volatility, and positioning features are timestamped and stored append-only to guard against look-ahead and revision bias.

### System Architecture

```mermaid
flowchart TB
    subgraph Feeds["Official Public Institutional Data Feeds (14 Live, Zero Paid Licenses)"]
        F1["US Treasury Curves & Fiscal Auctions"]
        F2["DTCC SDR (OTC SOFR/EUR/GBP Swaps & CDX/CDS Tape)"]
        F3["G7/G10 Central Banks (ECB, Japan MOF, BoC, RBA, BIS)"]
        F4["OFR Funding Monitor & NY Fed Repo / Primary Dealers"]
        F5["CBOE Multi-Asset Vol & Skew + CFTC 28-Contract COT"]
        F6["FRED / BLS / BEA / Eurostat / IMF Macro Releases"]
    end

    subgraph Backend["FastAPI Institutional Backend (60 Routers · 1,035 OpenAPI Paths)"]
        Cache["TTL Singleflight Cache & PIT Feature Store"]
        Macro["Econometric & Regime Engines\n(2x2, Markov, MIDAS, DFM, Probit)"]
        Desk["Fixed Income, Rates, Credit & FX Pricers\n(DLV, SWPM, CDSW, GWIRP, FXWB, PORT)"]
        Alpha["Systematic Macro Alpha & Allocator\n(TSMOM, FX Carry/Value, Rates Roll, Commodity Carry)"]
        ML["Institutional ML & Deep Learning\n(iTransformer, RevIN, EWC-DR, GBDT, ACI, DSR/PBO)"]
        Bridge["Fail-Closed SHA-256 Promotion Bridge"]
        Risk["Nonlinear Risk & Accounting\n(Student-t VaR/ES, KRD, BSM/Black-76 Greeks, Margin)"]
        OMS["Paper OMS & Governance\n(LIVE_ENABLED=False, RBAC, MFA, Audit Trail)"]
    end

    subgraph Storage["Persistence & Async Workers"]
        DB["SQLite WAL / TimescaleDB\n(Books, Fills, PIT Snapshots, Audit Log)"]
        Redis["Redis + Scheduler / Celery\n(Daily PIT Cron, Limit Checks, Pub/Sub)"]
    end

    subgraph Frontend["React 19 + TypeScript + Apache ECharts Terminal"]
        UI1["Macro Studio & Global Economies"]
        UI2["Markets & Bloomberg Macro Desk (DLV/SWPM/CDSW/MRSK)"]
        UI3["ML Studio & Institutional Promotion Cockpit"]
        UI4["Trading Workstation, Risk Analytics, Quant Lab & PE"]
    end

    Feeds --> Cache
    Cache --> Macro & Desk & Alpha & ML
    ML --> Bridge --> Alpha
    Macro & Desk & Alpha --> Risk --> OMS
    Backend <--> Storage
    Backend <-->|"REST + WebSocket + Generated OpenAPI Types"| Frontend
```

---

## 2. Macroeconomic Econometrics & Regime Classification

The macro research core (`api/calculations/macro_model/`, `api/routers/macro*.py`, `api/routers/model.py`) models business-cycle regimes, inflation persistence, monetary policy paths, and cross-country spillovers.

### 2.1 Bridgewater-Style 2×2 Growth / Inflation Regime Matrix
Economic states are partitioned along orthogonalized real-growth momentum $g_t$ and inflation impulse $\pi_t$ (standardized z-scores across activity, labor, PMI/ISM, CPI/PCE, and breakeven inflation indicators):

| Quadrant | Condition | Macro Regime | Strategic Asset Tilts |
|---|---|---|---|
| **Q1** | $g_t > 0,\ \pi_t \le 0$ | **Goldilocks / Disinflationary Expansion** | Equities, IG/HY Credit, Growth Duration |
| **Q2** | $g_t > 0,\ \pi_t > 0$ | **Reflation / Overheating** | Commodities, TIPS, Cyclicals, Value, Short Nominal Duration |
| **Q3** | $g_t \le 0,\ \pi_t > 0$ | **Stagflation** | Gold, Energy/Commodities, Short-End Cash/T-Bills, Defensive FX |
| **Q4** | $g_t \le 0,\ \pi_t \le 0$ | **Deflationary Contraction / Recession** | Long Sovereign Duration (10Y/30Y Treasuries), USD/JPY/CHF Safe Havens |

Soft regime probabilities $\mathbf{p}_t = (p_{1,t}, p_{2,t}, p_{3,t}, p_{4,t})$ are produced via temperature-scaled logistic mapping over $(g_t, \pi_t)$ and cross-checked with a **Hamilton (1989) 2-state Markov-Switching** filter estimating transition matrix $\mathbf{P}_{ij} = \mathbb{P}(S_t = j \mid S_{t-1} = i)$ and smoothed recession/expansion posteriors.

### 2.2 Recession Probability Models
1. **Estrella–Mishkin (1998) Yield-Curve Probit:** Models 12-month-ahead recession probability from the 10-year minus 3-month Treasury spread $s_t = y_{10Y,t} - y_{3M,t}$:
   $$\mathbb{P}(\text{Recession}_{t+12} = 1 \mid s_t) = \Phi(\alpha + \beta \, s_t)$$
   where $\Phi(\cdot)$ is the standard normal CDF and $\beta < 0$ captures curve inversion stress.
2. **Sahm Rule Recession Indicator (Sahm 2019):**
   $$\text{Sahm}_t = \overline{u}_{t}^{(3m)} - \min_{k \in [0, 11]} \overline{u}_{t-k}^{(3m)}$$
   flagging real-time labor-market recession onset when $\text{Sahm}_t \ge 0.50\text{ pp}$.
3. **Composite Recession Risk Ensemble:** Combines the Probit probability, Sahm Rule, credit spread impulse (HY OAS), and leading-indicator breadth with calibrated recession warnings.

### 2.3 Dynamic Factor Models (DFM) & Mixed-Data Sampling (MIDAS)
- **Dynamic Factor Nowcasting (Stock & Watson 2002):** Extracts latent common activity and inflation factors $\mathbf{f}_t$ from high-dimensional asynchronous monthly/weekly macro releases via PCA / Kalman smoothing, handling ragged-edge publication lags.
- **MIDAS Regression (Ghysels, Santa-Clara & Valkanov 2004):** Maps high-frequency (daily/weekly financial conditions, claims, oil, credit spreads) directly onto quarterly GDP/inflation targets using normalized exponential Almon lag polynomials:
  $$y_t = \beta_0 + \beta_1 \sum_{k=0}^{K} w(k; \theta_1, \theta_2)\, x_{t - k/m} + \varepsilon_t, \qquad w(k; \theta) = \frac{\exp(\theta_1 k + \theta_2 k^2)}{\sum_{j=0}^{K} \exp(\theta_1 j + \theta_2 j^2)}$$

### 2.4 Monetary Policy Rules & G10 Central Bank Meeting Paths (`GWIRP`)
- **Inertial & Balanced-Approach Taylor Rules (Taylor 1993, 1999):**
  $$i_t^{\star} = r_t^{\star} + \pi_t + 0.5(\pi_t - \pi^{\star}) + \gamma_y (y_t - y_t^{\star}), \qquad i_t = \rho \, i_{t-1} + (1-\rho)\, i_t^{\star}$$
- **OIS-Implied Meeting Path (`api/calculations/bbg_macro_desk.py`):** Bootstraps piecewise-constant overnight policy rates across scheduled central-bank meeting dates (Fed, ECB, BoE, BoJ, BoC, RBA) from OIS/short-rate curves, yielding meeting-by-meeting implied rate $r_m$, expected move $\Delta r_m$ (bps), implied 25bp hike/cut probability $\Delta r_m / 25$, cumulative change, and terminal rate.

---

## 3. Systematic Macro Alpha & Multi-Sleeve Portfolio Construction

Pure mathematical implementations live in `api/calculations/macro_alpha.py`, wired live via `GET /api/v1/desk/macro-alpha/live` and blended in `GET /api/v1/desk/multi-sleeve-allocator`.

### 3.1 The Four Systematic Macro Risk-Premia Sleeves

1. **Multi-Asset Futures CTA / Time-Series Momentum (TSMOM — Moskowitz, Ooi & Pedersen 2012):**
   For each liquid contract $i$ across horizons $h \in \{21, 63, 126, 252\}$ trading days, compute volatility-normalized trend signals using EWMA realized volatility $\hat{\sigma}_{i,t}$ (21-day half-life, 2% floor):
   $$s_{i,t} = \frac{1}{|H|} \sum_{h \in H} \tanh\!\left(\frac{r_{i,t-h:t}}{\hat{\sigma}_{i,t}\sqrt{h / 252}}\right), \qquad w_{i,t}^{\text{TSMOM}} = \operatorname{clip}\!\left(s_{i,t} \cdot \frac{\sigma_{\text{target}}}{N \, \hat{\sigma}_{i,t}},\ -w_{\max},\ w_{\max}\right)$$
   followed by gross leverage normalization $\| \mathbf{w}_t \|_1 \le L_{\max}$.

2. **G10 / EM FX Carry & BIS REER Value (Lustig, Roussanov & Verdelhan 2011; Asness et al. 2013):**
   Combines forward-implied / policy-rate carry $c_{i,t} = r_{i,t} - r_{\text{USD},t}$ with Real Effective Exchange Rate valuation reversion $v_{i,t} = -\text{zscore}(\ln \text{REER}_{i,t})$:
   $$z_{i,t}^{\text{FX}} = \alpha \, \text{zscore}(c_{i,t}) + (1 - \alpha)\, v_{i,t}$$
   scaled inversely by FX volatility and demeaned cross-sectionally for **USD neutrality** ($\sum_i w_i = 0$).

3. **Sovereign Rates Duration, Carry & Roll-Down:**
   Ranks sovereign bond markets (US, DE/EUR, JP, CA, AU, UK) by total 12-month horizon carry plus curve roll-down per unit DV01:
   $$\text{Score}_{i,t}^{\text{Rates}} = \frac{(y_{10Y,i} - r_{\text{policy},i}) + \text{Dur}_{10Y,i} \cdot (y_{10Y,i} - y_{9Y,i})}{\text{DV01}_{10Y,i}}$$
   constructing DV01-neutral relative-value sovereign books and 2s10s steepener/flattener expressions.

4. **Commodity Term-Structure / Roll-Yield Carry (Gorton, Hayashi & Rouwenhorst 2013):**
   Computes annualized front-vs-deferred roll yield capturing backwardation ($> 0$, positive carry) vs. contango ($< 0$, negative carry):
   $$y^{\text{roll}}_{i,t} = \left(\frac{F_{\text{front}}}{F_{\text{deferred}}} - 1\right) \cdot \frac{365}{\Delta \tau}$$
   volatility-scaled and cross-sectionally balanced across Energy, Metals, and Agriculture.

### 3.2 Portfolio Construction, Shrinkage & Multi-Sleeve Blending
- **Covariance Estimation:** Ledoit–Wolf (2004) analytical shrinkage toward the constant-correlation target $\hat{\mathbf{\Sigma}}_{\text{LW}} = (1-\delta)\mathbf{S} + \delta \mathbf{F}$ prevents ill-conditioned matrix inversion in high-dimensional multi-asset universes.
- **Equal Risk Contribution / Risk Parity (Maillard, Roncalli & Teïletche 2010):** Solves $w_i (\mathbf{\Sigma}\mathbf{w})_i = \frac{1}{N} \mathbf{w}^\top \mathbf{\Sigma} \mathbf{w}$ so no single asset class dominates portfolio variance.
- **Hierarchical Risk Parity (HRP — Lopez de Prado 2016):** Performs correlation-distance hierarchical clustering, quasi-diagonalization, and recursive inverse-variance bisection without requiring covariance matrix inversion.
- **Black–Litterman (1992) + Fail-Closed ML View Tilts:** Blends equilibrium / risk-budget priors $\mathbf{\Pi} = \lambda \mathbf{\Sigma} \mathbf{w}_{\text{eq}}$ with active views $(\mathbf{P}, \mathbf{Q}, \mathbf{\Omega})$:
  $$\mathbf{\mu}_{\text{BL}} = \left[(\tau \mathbf{\Sigma})^{-1} + \mathbf{P}^\top \mathbf{\Omega}^{-1} \mathbf{P}\right]^{-1} \left[(\tau \mathbf{\Sigma})^{-1} \mathbf{\Pi} + \mathbf{P}^\top \mathbf{\Omega}^{-1} \mathbf{Q}\right]$$
  In `GET /api/v1/desk/multi-sleeve-allocator`, equal-risk-budget weights across the 4 macro sleeves are optionally tilted via `apply_promoted_ml_views()` strictly when an approved, SHA-256-verified ML serving manifest exists.

---

## 4. Institutional Fixed-Income, Rates, Credit, FX & Derivatives Pricing Engines

Implemented as pure math in `api/calculations/bbg_macro_desk.py` and `api/calculations/macro_risk.py`, exposed under `/api/v1/desk/*` and `/api/v1/risk/*`.

### 4.1 US Treasury Futures Basis & CTD (`DLV`)
- **CME 6% Conversion Factor:** Follows CME's quarterly maturity rounding convention (rounding months from delivery to maturity down to multiples of 3) and discounts semi-annual cash flows at 6.0% nominal notional yield.
- **Basis & Implied Repo Rate (IRR):**
  $$\text{Gross Basis} = P_{\text{clean}} - (F \cdot \text{CF}), \qquad \text{Net Basis (BNOC)} = \text{Gross Basis} - \text{Carry}$$
  $$\text{IRR} = \left(\frac{F \cdot \text{CF} + \text{AI}_{\text{delivery}} + \text{Coupons}_{\text{reinv}}}{P_{\text{clean}} + \text{AI}_{\text{settle}}} - 1\right) \cdot \frac{360}{d}$$
- **Cheapest-to-Deliver & Hedge Ratio:** CTD maximizes IRR (equivalently minimizes net basis). DV01 hedge ratio for a cash Treasury position is $h = \frac{\text{DV01}_{\text{cash}}}{\text{DV01}_{\text{CTD}}} \cdot \text{CF}_{\text{CTD}}$.

### 4.2 Interest Rate Swap Manager (`SWPM`)
- **Zero-Curve Bootstrapping:** Iteratively solves discount factors $P(T_n)$ from par swap rates $S_n$ with accrual fractions $\alpha_i$:
  $$P(T_n) = \frac{1 - S_n \sum_{i=1}^{n-1} \alpha_i P(T_i)}{1 + \alpha_n S_n}$$
- **Valuation & Sensitivities:** Exact fixed/floating leg schedule, NPV, par rate, PV01/DV01, convexity, Key-Rate DV01s at standard pillars $(2\text{Y}, 5\text{Y}, 10\text{Y}, 30\text{Y})$, and a parallel/steepener shock matrix.

### 4.3 ISDA Reduced-Form Credit Default Swap Pricer (`CDSW`)
- Calibrates constant hazard rate $\lambda$ such that protection leg equals premium leg under market par spread $s$:
  $$\text{Survival } S(t) = e^{-\lambda t}, \qquad \text{RPV01} = \sum_i \alpha_i D(t_i) S(t_i) + \text{Accrual-on-Default}$$
  $$\text{Upfront} = (s_{\text{mkt}} - c_{\text{std}}) \cdot \text{RPV01}, \qquad \text{JTD} = N \cdot (1 - R) - \text{MtM}$$
- Outputs clean/dirty upfront points & cash, CS01, Jump-to-Default, cumulative default probability curve, and CDS-cash basis.

### 4.4 FX-Hedged Sovereign Yield Ranking (`FXWB`)
Using Covered Interest Parity (CIP), converts foreign 10Y sovereign yields into the investor's base currency (USD, EUR, JPY, GBP, CAD, AUD):
$$y_{\text{hedged}} = y_{10Y,\text{foreign}} + h_{\text{FX}}, \qquad h_{\text{FX}} \approx \frac{F_{\text{fwd}} - S_{\text{spot}}}{S_{\text{spot}}} \cdot \frac{365}{d} \approx r_{\text{short,base}} - r_{\text{short,foreign}}$$

### 4.5 Analytical Options Pricing & Greeks (`macro_risk.py`)
Supports **Black–Scholes–Merton** (equities, indices, FX with dividend/foreign yield $q$) and **Black-76** (futures options):
- Analytical **Delta** ($\Delta$), **Gamma** ($\Gamma$), **Vega** ($\nu$), **Theta** ($\Theta$), **Rho** ($\rho$), and second-order cross-Greeks **Vanna** ($\partial \Delta / \partial \sigma = \partial \nu / \partial S$) and **Volga / Vomma** ($\partial^2 V / \partial \sigma^2$).

### 4.6 Multi-Asset Performance Attribution (`PORT`)
Implements **Campisi (2000)** fixed-income attribution unified with FX and Equity/Commodity returns so components sum identically to realized portfolio return:
$$R_{\text{FI}} = \underbrace{y_0 \Delta t}_{\text{Income Carry}} + \underbrace{(-\text{Dur}\cdot \Delta y_{\text{roll}})}_{\text{Roll-Down}} + \underbrace{(-\text{Dur}\cdot \Delta y_{\parallel} + \tfrac{1}{2}\text{Conv}\cdot \Delta y_{\parallel}^2)}_{\text{Parallel Shift}} + \underbrace{\sum_k (-\text{KRD}_k \cdot \Delta y_k^{\perp})}_{\text{Curve Twist}} + \underbrace{(-\text{SDur}\cdot \Delta s)}_{\text{Credit Spread}}$$
$$R_{\text{FX}} = R_{\text{spot}} + R_{\text{carry}} + R_{\text{fwd\_hedge}}$$

---

## 5. Institutional Machine Learning & Deep Learning Stack

The ML subsystem (`api/ml/` and `api/ml/institutional/`) is engineered specifically for non-stationary macro-financial time series where naive ML pipelines overfit rapidly.

### 5.1 Point-in-Time (PIT) Institutional Feature Store
`api/ml/institutional_features.py` aggregates live snapshots from official public feeds into append-only JSONL/Parquet PIT history (updated via a daily automated cron job in `api/main.py` and atomic temp-file writes):
- **Rates & Curves:** US 2Y/5Y/10Y/30Y par & TIPS real yields, breakevens, 2s10s/5s30s slopes, DTCC SDR SOFR swap spreads, G7 sovereign differentials.
- **Credit & Funding Stress:** DTCC SDR CDX IG/HY median spreads, OFR Short-Term Funding Monitor repo rates (SOFR/TGCR/BGCR/EFFR spreads), NY Fed Primary Dealer financing.
- **Cross-Asset Volatility:** CBOE VIX term structure (`VIX9D`, `VIX`, `VIX3M`, `VIX6M`, contango/backwardation ratio), `VVIX`, `SKEW`, `OVX`, `GVZ`, `VXN`.
- **Institutional Positioning:** **28 CFTC Disaggregated & Traders in Financial Futures (TFF) contracts** across Treasury futures, SOFR/Eurodollar, G10 FX, Equity indices, Energy, Metals, and Ags — transformed into rolling 52-week/156-week percentile and z-score crowding metrics.

### 5.2 Model Families & Neural Architectures
1. **Reversible Instance Normalization (`RevIN` — Kim et al. 2022):** Normalizes each input sequence instance by its mean/variance before encoding and denormalizes outputs, directly mitigating macro distribution shift across interest-rate regimes.
2. **Inverted Transformer (`iTransformer` — Liu et al. 2024):** Embeds each macro/market variate as a token and applies self-attention across variates rather than raw timestamps, capturing cross-asset lead-lag relationships (e.g., funding stress → credit spreads → equity drawdown) with lower overfitting.
3. **Temporal Fusion / Gated Residual Networks & Heteroscedastic Ensembles:** Predicts both conditional mean $\hat{\mu}_t$ and aleatoric variance $\hat{\sigma}_t^2$ via Gaussian / Student-t NLL loss, combined with epistemic variance across ensemble members.
4. **Continual Learning via EWC-DR (`EWCDRLoss` — Kirkpatrick et al. 2017):** Regularizes parameter updates across rolling macro regimes using the diagonal Fisher information matrix $F_i$ anchored to prior regime weights $\theta_i^\star$ plus dynamic experience replay:
   $$\mathcal{L}_{\text{EWC}}(\theta) = \mathcal{L}_{\text{new}}(\theta) + \frac{\lambda}{2} \sum_i F_i (\theta_i - \theta_i^\star)^2$$
   Safely persisted and restored via `EWCDRLoss.load()` across retraining cycles.
5. **Tabular GBDT & Linear Baselines:** LightGBM, XGBoost, CatBoost, Ridge, and ElasticNet models benchmarked identically against neural models. *(Note: On macOS, PyTorch (`libiomp5`) and LightGBM (`libomp`) are strictly isolated into separate test/worker processes enforced by `api/tests/conftest.py` to prevent OpenMP flat-namespace collisions.)*

### 5.3 Conformal Uncertainty, Overfitting Guards & Promotion Gate
- **Adaptive Conformal Inference (`ACI` — Gibbs & Candès 2021):** Dynamically updates miscoverage rate $\alpha_{t+1} = \alpha_t + \gamma(\alpha - \mathbb{1}\{y_t \notin C_t\})$ so prediction intervals maintain target finite-sample coverage $(1-\alpha)$ even under sudden macro regime breaks.
- **Purged & Embargoed Walk-Forward Cross-Validation:** Enforces label-horizon purging and post-fold embargo gaps so overlapping multi-day return targets never leak across train/validation splits.
- **Deflated Sharpe Ratio (`DSR`) & Probability of Backtest Overfitting (`PBO` — Bailey & Lopez de Prado 2014):** Adjusts out-of-sample Sharpe ratios for skewness, kurtosis, sample length, and multiple-testing trials ($N_{\text{trials}}$).
- **Fail-Closed Promotion Bridge (`api/quant/promotion_bridge.py`):** Production serving requires an explicit `serving.json` manifest in `approved`/`production` state with matching canonical SHA-256 digest before `apply_promoted_ml_views()` may tilt portfolio weights.

### 5.4 Institutional Quantitative Model Expansion (`api/calculations/quant_models.py`, `api/ml/institutional/small_n_models.py`, `/api/v1/models/*`)
Following a full platform-wide quantitative model audit, six institutional model families and two small-$N$ neural baselines were added (alongside fixing scale-divergence in `RecessionModel.calibrate()`, neutral-zero dropping in `CreditStressModel`/`FinancialConditionsModel`, `.bfill()` leakage + sign ambiguity in `NowcastingModel`, and soft-mixture shrunk covariance + relative Black–Litterman views in `optimizer.py`):
1. **Asymmetric HAR-RV & GJR-GARCH(1,1)-$t$ (`POST /api/v1/models/har-rv`, `POST /api/v1/models/gjr-garch-t`):** Corsi (2009) daily/weekly/monthly realized-variance forecasting with negative-return leverage + Glosten–Jagannathan–Runkle (1993) Student-$t_\nu$ MLE and multi-step fat-tailed Monte Carlo VaR/ES (eliminating invalid $\sqrt{h}$ normal scaling).
2. **Dynamic Diebold–Li (2006) State-Space Yield Curve (`GET /api/v1/models/diebold-li/live`, `POST /api/v1/models/diebold-li`):** Nelson–Siegel Level/Slope/Curvature $(L_t, S_t, C_t)$ extraction + stabilized VAR(1) forecasting and exact 12M carry + roll-down per tenor directly on live official US Treasury par yields.
3. **Engle (2002) DCC-GARCH(1,1) & Rockafellar–Uryasev (2000) Mean-CVaR LP (`POST /api/v1/models/dcc-garch`, `POST /api/v1/models/mean-cvar`):** Two-step time-varying correlation matrix $R_t$ and exact HiGHS Linear Programming tail-risk optimization minimizing Conditional Value-at-Risk.
4. **Minnesota-Prior Bayesian VAR & EM-Kalman Ragged-Edge DFM (`POST /api/v1/models/bvar`, `POST /api/v1/models/kalman-dfm`):** Closed-form Litterman/Minnesota shrinkage BVAR($p$) with order-invariant Pesaran–Shin (1998) GIRFs & FEVD spillovers, plus true missing-row Kalman Filter + RTS Smoother DFM with deterministic pro-cyclical sign anchoring.
5. **Adrian–Boyarchenko–Giannone (2019) Growth-at-Risk & Online Discounted Hedge BMA (`POST /api/v1/models/growth-at-risk`, `POST /api/v1/models/hedge-ensemble`):** Exact LP quantile regression $Q_\tau(\Delta y_{t+h} \mid \text{FCI}_t, \Delta y_t)$ for downside macro tail risk + adaptive discounted Hedge ensemble weighting over proper scoring rules.
6. **Triple-Barrier + Meta-Labeling Filter & Small-$N$ Neural Baselines (`POST /api/v1/models/meta-labeling`, `small_n_models.py`):** López de Prado (2018) volatility-scaled barriers with calibrated half-Kelly secondary filtering, plus lightweight PyTorch `DLinearMacroForecaster` (Zeng et al. 2023) and `PatchTSTMacroForecaster` (Nie et al. 2023) with RevIN and strict non-crossing `MonotonicQuantileHead`.

---

## 6. Risk Management, Multi-Asset Accounting & Paper OMS Controls

### 6.1 Nonlinear Full-Revaluation VaR, Expected Shortfall & Key-Rate Risk
- **Student-t (`df=5`) Full-Revaluation VaR / ES (`GET /api/v1/risk/nonlinear-var`):** Simulates correlated fat-tailed shocks across equities, rates (parallel + twist), credit spreads, FX, and implied volatility, repricing every option via exact BSM/Black-76 and every bond/swap via duration + convexity + interpolated Key-Rate Durations at (2Y, 5Y, 10Y, 30Y). Reports 95% and 99% VaR and Expected Shortfall (CVaR).
- **Intraday Risk-Limit Enforcement (`api/main.py`):** Background risk loop evaluates live book DV01, gross/net leverage, concentration, and margin-to-equity against configurable `limits_cfg` thresholds and emits real-time breach alerts.
- **Prime-Broker / FCM Margin Engine:** Tracks Initial Margin, Maintenance Margin, daily futures Variation Margin (with strict idempotency keys in `multi_asset_accounting.py`), haircutted collateral, and free liquidity buffer.

### 6.2 Multi-Book Accounting & Atomic Paper OMS
- **Multi-Book Reconciliation (`api/calculations/multi_asset_accounting.py`):** Aggregates cash, NAV, distributions (correct outflow sign), realized/unrealized P&L, and variation margin cleanly across multi-fund books (`macro_trader`, equity, credit, PE sleeves).
- **Atomic Fill Cash Posting (`api/oms/blotter_store.py`):** Every simulated execution posts position changes and cash debits/credits inside a single SQLite transaction, eliminating partial-fill drift.
- **Paper-Only Safety Rail (`api/oms/modes.py`):** `LIVE_ENABLED = False` is enforced at the OMS core; all routing stays strictly in paper/simulation mode with full pre-trade compliance checks and an immutable audit trail ("Audit Time-Machine" in `MRSK`).

---

## 7. Official Public Institutional Market Data Feeds (14 Live Feeds)

All 14 live feeds in `api/providers/official_rates_credit_feeds.py` require **zero paid API licenses** and can be verified anytime via `make verify-feeds`:

| # | Feed / Source | Primary Endpoint / Authority | Data Extracted | Platform Consumers |
|---|---|---|---|---|
| 1 | **US Treasury Par Curve** | `home.treasury.gov` | Daily 1M–30Y Treasury par yields | `DLV`, `FXWB`, `Macro Studio`, PIT ML |
| 2 | **US Treasury Real (TIPS) Curve** | `home.treasury.gov` | Daily 5Y–30Y real yields & breakevens | Inflation Regime, `Macro Studio`, PIT ML |
| 3 | **US Treasury Fiscal Auctions** | `api.fiscaldata.treasury.gov` | Live deliverable CUSIPs, coupons, maturities | `DLV` CTD basket |
| 4 | **DTCC SDR OTC Rates** | DTCC Public Dissemination (`CFTC_CUMULATIVE_RATES`) | Live SOFR / EUR / GBP par swap curves | `SWPM`, PIT ML |
| 5 | **DTCC SDR OTC Credit** | DTCC Public Dissemination (`CFTC_CUMULATIVE_CREDITS`) | Live CDX IG/HY & single-name CDS tape | `CDSW`, Credit Stress, PIT ML |
| 6 | **ECB Eurozone AAA Curve & €STR** | `data-api.ecb.europa.eu` | Eurozone AAA zero curve + €STR short rate | `FXWB`, `GWIRP`, Rates Carry |
| 7 | **Japan MOF JGB Curve** | `mof.go.jp` (`jgbcme.csv`) | Daily 1Y–40Y JGB par yields | `FXWB`, `GWIRP`, Rates Carry |
| 8 | **Bank of Canada Valet API** | `bankofcanada.ca/valet` | GoC benchmark yields & policy rate | `FXWB`, `GWIRP`, FX/Rates Carry |
| 9 | **Reserve Bank of Australia F2** | `rba.gov.au` (`f2-data.csv`) | Australian sovereign yield curve | `FXWB`, `GWIRP`, FX/Rates Carry |
| 10 | **BIS Policy Rates & REER** | Bank for International Settlements | G10/EM policy rates & REER valuation indices | `FXWB`, FX Carry/Value sleeve |
| 11 | **OFR Short-Term Funding Monitor** | `data.financialresearch.gov/v1` | SOFR, TGCR, BGCR, tri-party/sponsored repo | `REPO`, Funding Stress, PIT ML |
| 12 | **NY Fed Markets & Primary Dealers** | `markets.newyorkfed.org` | Repo operations, EFFR/SOFR, dealer positioning | `REPO`, Liquidity Stress |
| 13 | **CBOE Official Vol & Skew CSVs** | `cdn.cboe.com` | `VIX9D`, `VIX`, `VIX3M`, `VIX6M`, `VVIX`, `SKEW`, `OVX`, `GVZ`, `VXN` | `VOLS`, Macro Vol Regime, PIT ML |
| 14 | **CFTC Disaggregated & TFF COT** | `publicreporting.cftc.gov` | 28 futures contracts (Rates, FX, Equity, Commods) | `MRSK` 28-COT Crowding, PIT ML |

Heavy multi-feed aggregations (`GET /api/v1/desk/institutional-pulse`) run behind a **300-second TTL singleflight cache**, preventing thundering-herd fan-out across concurrent browser tabs.

---

## 8. Full-Stack Software, Security & Visualization Architecture

### 8.1 Institutional Workspace Architecture (Frontend)
Built with **React 19, TypeScript (strict), Vite, Tailwind CSS, and Apache ECharts**, with auto-generated OpenAPI TypeScript schemas (`frontend/src/types/api-generated.ts`):

- **Macro Studio:** Regime 2×2 quadrants, yield curve & real-rate decomposition, Taylor rule tracker, global economies comparison, recession probability ensemble, macro model backtester & simulator.
- **Markets & Bloomberg Macro Desk:** Interactive cross-asset breadth strip, diverging performance bars & asset-class treemap (`MarketVisualSummary.tsx`), plus full institutional desk screens: `DLV`, `SWPM`, `CDSW`, `GWIRP`, `FXWB`, `REPO`, `VOLS`, `PORT`, and `MRSK` (Macro Risk & Multi-Sleeve Ops with 28-COT z-score chart, live FX/Rates carry, Multi-Sleeve Allocator, and Audit Time-Machine).
- **ML Studio:** Institutional training cockpit, neural vs. tabular leaderboard, conformal coverage diagnostics, DSR/PBO overfitting gate, feature importance, and promotion workflow.
- **Trading Workstation & EMS/OMS:** Multi-pane resizable workstation, paper order blotter, live P&L, execution analytics, perpetuals/derivatives tools.
- **Risk Analytics:** Nonlinear Student-t VaR/ES, Factor Exposure ECharts decomposition, P&L Explain waterfall, Liquidity Stress & Margin buffers.
- **Quant Lab & Options Research:** QuantConnect/LEAN-style strategy IDE, parameter optimizer, backtest tearsheets, options surface (`OVML`/`SWPT`) & decision engine.
- **Private Equity & Alternatives:** Fund cash-flow J-curve, PME/TVPI/DPI/IRR analytics, deal workbench, and portfolio company monitor.

### 8.2 Security & Operational Hardening
- **Authentication & Atomic MFA:** Password login lockout (`api/core/accounts.py`) and TOTP/recovery code consumption (`api/core/mfa.py`) execute inside SQLite `BEGIN IMMEDIATE` transactions to eliminate race conditions.
- **Authorization & RBAC:** Sensitive read endpoints (`SENSITIVE_READ_PREFIXES` in `api/core/access.py`), PIT feature recording (`?record=true`), and investor-portal WebSocket boundaries are strictly capability-gated.
- **Rate Limiting & Transport Security:** Rightmost `X-Forwarded-For` proxy-aware rate limiter with upfront bucket eviction (`api/core/rate_limit.py`), HSTS, `Permissions-Policy`, CSP/security headers, localhost-bound Redis in Docker Compose, and Nginx `deny all` on `/reports/`.
- **Quality Gates (CI-Enforced):**
  - Python static gate: `test_pyflakes_gate.py` (0 undefined names / unused imports)
  - Backend regression & ML tests: split offline tabular/API/security suite + isolated `MACRO_TEST_TORCH=1` PyTorch suite
  - Frontend strictness: `tsc --noEmit` (0 errors), ESLint `--max-warnings 0` (bans raw `.toFixed()` in favor of `fixedDp()`, bans `any`), `vite build`, and Vitest unit tests.

---

## 9. Academic & Industry References

1. **Asness, C. S., Moskowitz, T. J., & Pedersen, L. H. (2013).** *Value and Momentum Everywhere.* Journal of Finance, 68(3), 929–985.
2. **Bailey, D. H., & López de Prado, M. (2014).** *The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting, and Non-Normality.* Journal of Portfolio Management, 40(5), 94–107.
3. **Black, F., & Litterman, R. (1992).** *Global Portfolio Optimization.* Financial Analysts Journal, 48(5), 28–43.
4. **Campisi, S. (2000).** *Primer on Fixed Income Performance Attribution.* Journal of Performance Measurement, 4(4), 14–25.
5. **Estrella, A., & Mishkin, F. S. (1998).** *Predicting U.S. Recessions: Financial Variables as Leading Indicators.* Review of Economics and Statistics, 80(1), 45–61.
6. **Ghysels, E., Santa-Clara, P., & Valkanov, R. (2004).** *The MIDAS Touch: Mixed Data Sampling Regression Models.* CIRANO Working Paper.
7. **Gibbs, I., & Candès, E. (2021).** *Adaptive Conformal Inference Under Distribution Shift.* NeurIPS 2021.
8. **Gorton, G. B., Hayashi, F., & Rouwenhorst, K. G. (2013).** *The Fundamentals of Commodity Futures Returns.* Review of Finance, 17(1), 35–105.
9. **Hamilton, J. D. (1989).** *A New Approach to the Economic Analysis of Nonstationary Time Series and the Business Cycle.* Econometrica, 57(2), 357–384.
10. **Kim, T., Kim, J., Tae, Y., Park, C., Choi, J.-H., & Choo, J. (2022).** *Reversible Instance Normalization for Accurate Time-Series Forecasting against Distribution Shift (RevIN).* ICLR 2022.
11. **Kirkpatrick, J., et al. (2017).** *Overcoming Catastrophic Forgetting in Neural Networks (EWC).* PNAS, 114(13), 3521–3526.
12. **Ledoit, O., & Wolf, M. (2004).** *Honey, I Shrunk the Sample Covariance Matrix.* Journal of Portfolio Management, 30(4), 110–119.
13. **Liu, Y., et al. (2024).** *iTransformer: Inverted Transformers Are Effective for Time Series Forecasting.* ICLR 2024.
14. **López de Prado, M. (2016).** *Building Diversified Portfolios that Outperform Out-of-Sample (Hierarchical Risk Parity).* Journal of Portfolio Management, 42(4), 59–69.
15. **Lustig, H., Roussanov, N., & Verdelhan, A. (2011).** *Common Risk Factors in Currency Markets.* Review of Financial Studies, 24(11), 3731–3777.
16. **Maillard, S., Roncalli, T., & Teïletche, J. (2010).** *The Properties of Equally Weighted Risk Contribution Portfolios.* Journal of Portfolio Management, 36(4), 60–70.
17. **Moskowitz, T. J., Ooi, Y. H., & Pedersen, L. H. (2012).** *Time Series Momentum.* Journal of Financial Economics, 104(2), 228–250.
18. **Sahm, C. (2019).** *Direct Stimulus Payments to Individuals.* Brookings Institution / Hamilton Project.
19. **Stock, J. H., & Watson, M. W. (2002).** *Macroeconomic Forecasting Using Diffusion Indexes.* Journal of Business & Economic Statistics, 20(2), 147–162.
20. **Taylor, J. B. (1993).** *Discretion Versus Policy Rules in Practice.* Carnegie-Rochester Conference Series on Public Policy, 39, 195–214.
