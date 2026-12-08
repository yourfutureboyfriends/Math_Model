/**
 * Risk, recession, and analytics types
 */

// ── Risk Indicators ────────────────────────────────────────────────────────────

/**
 * Risk indicators. The live payload is {vix, vixState, yieldSpread, creditSpread, riskScore (0–1 risk appetite),
 * riskState}; legacy payloads carry an indicators table and a 0–10 compositeScore (high = more risk).
 */
export interface RiskIndicatorsData {
  indicators?: RiskIndicator[];
  compositeScore?: number | null;
  regime?: string;
  vix?: number | null;
  vixState?: string;
  yieldSpread?: number | null;
  creditSpread?: number | null;
  riskScore?: number | null;
  riskState?: string;
  lastUpdated?: string;
}

export interface RiskIndicator {
  name: string;
  value: string;
  level: 'low' | 'medium' | 'high' | 'extreme';
  interpretation: string;
}

// ── Recession ─────────────────────────────────────────────────────────────────

export interface RecessionData {
  probability: number;
  level: string;
  logisticProb: number;
  emProbitProb: number;
  sahmValue: number;
  sahmSignal: string;
  description: string;
  /** Headline model name, its target and the reading before calibration (GET /api/recession). */
  model?: string;
  target?: string;
  rawProbability?: number | null;
  ensembleProb?: number | null;
  /** Out-of-sample record, when the backtest has been built. */
  evaluation?: RecessionEvaluation | null;
}

export interface AdvancedIndicator {
  name: string;
  value: string;
  status: string;
  trend: string;
  description: string;
}

/** A leading indicator as the backend sends it: {value, signal, …}; risk parity carries a regime and allocations. */
export interface AdvancedIndicatorRaw {
  value?: number | string | null;
  signal?: string;
  status?: string;
  regime?: string;
  trend?: string;
  change?: number | null;
  threshold?: number | null;
  description?: string;
  allocations?: { stocks?: number; bonds?: number; commodities?: number };
}

export interface AdvancedIndicatorsData {
  sahmRule?: AdvancedIndicatorRaw;
  creditImpulse?: AdvancedIndicatorRaw;
  /** The activity composite: `lei` in the live payload, `leiComposite` in older ones. */
  lei?: AdvancedIndicatorRaw;
  leiComposite?: AdvancedIndicatorRaw;
  riskParity?: AdvancedIndicatorRaw;
  lastUpdated?: string;
}

// ── Portfolio Analytics ────────────────────────────────────────────────────────

export interface PortfolioHolding {
  asset: string;
  ticker: string;
  currentWeight: number;
  targetWeight: number;
  drift: number;
  pnl: number;
  regimeAlignment: 'aligned' | 'neutral' | 'contrarian';
}

export interface PortfolioAnalytics {
  holdings: PortfolioHolding[];
  totalValue: number;
  dayPnl: number;
  totalReturn: number;
  volatility: number;
  sharpe: number;
  maxDrawdown: number;
  beta: number;
  correlationToBenchmark: number;
  sectorExposure: Record<string, number>;
  factorExposure: Record<string, number>;
}

export interface PortfolioSimulationMetrics {
  totalReturn: number;
  annReturn: number;
  sharpe: number;
  maxDrawdown: number;
  winRate: number | null;
}

export interface PortfolioSimulationHolding {
  etf: string;
  signal: string;
  weight: number;
  pnlPct: number;
  entryDate: string;
}

export interface PortfolioSimulationData {
  inceptionDate: string;
  benchmark: string;
  metrics: {
    terminal: PortfolioSimulationMetrics;
    benchmark6040: PortfolioSimulationMetrics;
    spy: PortfolioSimulationMetrics;
  };
  holdings: PortfolioSimulationHolding[];
  monthsTracked: number;
  monthlyReturns: number[];
  benchmarkReturns: number[];
  lastUpdated: string;
}

// ── Alerts ────────────────────────────────────────────────────────────────────

export interface AlertItem {
  id: string;
  severity: 'critical' | 'warning' | 'info';
  triggered: boolean;
  triggeredAt?: string;
  message: string;
  action: string;
  currentValue: number | string;
  threshold: number | string;
  acknowledged: boolean;
}

export interface AlertsData {
  active: AlertItem[];
  count: {
    critical: number;
    warning: number;
    info: number;
  };
  lastEvaluated: string;
}

// ── Trade Ideas ─────────────────────────────────────────────────────────────────

export interface TradeIdea {
  id: number | string;
  ticker: string;
  asset?: string;            // optional alias used as a render-key fallback
  direction: 'LONG' | 'SHORT';
  thesis: string;
  /** Older payloads name the thesis `rationale`. */
  rationale?: string;
  entry?: number | null;
  target?: number | null;
  stop?: number | null;
  rr?: number;
  kelly_size?: number;
  suggested_size?: number;
  position_size_pct?: number;
  horizon_days?: number | null;
  conviction: 'HIGH' | 'MEDIUM' | 'LOW';
  category: string;
  regime_valid: boolean;
  regime_current: string;
  status: 'ACTIVE' | 'REVIEW';
  days_open?: number | null;
  pnl_pct?: number | null;
  exit_conditions?: string[];
}

export interface TradeIdeasData {
  ideas?: TradeIdea[];
  regime?: string;
  total_ideas?: number;
  generated_at?: string;
  lastUpdated?: string;
  timestamp?: string;
  risk_budget?: number;
}

// ── Trade Recommendations (Dynamic Engine) ───────────────────────────────────────

export interface TradeComponentScores {
  regime_alignment: number;
  factor_alignment: number;
  momentum: number;
  fundamental: number;
  macro: number;
  analyst: number;
}

export interface TradeRecommendation {
  ticker: string;
  name: string;
  asset_class: string;
  sector: string;
  factor: string;
  composite_score: number;
  confidence: number;
  component_scores: TradeComponentScores;
  kelly_pct: number;
  position_pct?: number;
  market_cap: number;
  avg_volume: number;
  last_price: number;
  pe?: number;
  div_yield?: number;
  beta?: number;
}

export interface PairTrade {
  long_ticker: string;
  long_name: string;
  short_ticker: string;
  short_name: string;
  sector: string;
  regime: string;
  long_score: number;
  short_score: number;
  net_score: number;
  long_position: number;
  short_position: number;
}

export interface TradeRecommendationsSummary {
  total_scored: number;
  qualified_count: number;
  long_count: number;
  short_count: number;
  avg_confidence: number;
  avg_long_score: number;
  avg_short_score: number;
  pair_trade_count: number;
}

export interface TradeRecommendationsData {
  regime: string;
  macro_score: number;
  generated_at: string;
  longs: TradeRecommendation[];
  shorts: TradeRecommendation[];
  pair_trades: PairTrade[];
  summary: TradeRecommendationsSummary;
  duration_seconds?: number;
}

// ── Panels that fetch their own endpoint ─────────────────────────────────────

/** GET /api/v1/correlation-matrix?window=N. */
export interface CorrelationMatrixResponse {
  available: boolean;
  reason?: string;
  as_of: string;
  source: string;
  labels: string[];
  /** Row-major, aligned with labels; null where a pair has too little overlap. */
  matrix: (number | null)[][];
  window: number;
  observations: number;
}

/** A macro-model portfolio's response to the scenario (api/what_if.py _portfolio_move). */
export interface WhatIfPortfolioMove {
  return: number;
  by_asset: { asset: string; instrument: string | null; weight: number; move: number; contribution: number }[];
  not_estimated: string[];
}
/** POST /api/v1/risk/what-if: the book's P&L by factor and each macro model's portfolio move. */
export interface WhatIfResponse {
  sliders: Record<string, number>;
  vix_level?: number | null;
  factor_shocks?: Record<string, number>;
  model_shocks?: Record<string, number>;
  book: { available: true; pnl: number; pnl_pct_capital: number | null; capital: number | null; by_factor: { factor: string; label: string; pnl: number }[] }
    | { available: false; reason?: string } | null;
  /** Each economy's model, with both portfolios' moves when it is available. */
  models: ({ economy: string; name: string; available: true; currency: string; tactical: WhatIfPortfolioMove; strategic: WhatIfPortfolioMove }
    | { economy: string; name: string; available: false; currency?: undefined })[];
  method: string;
}

// ── Cycle & systemic risk (api/research_indicators.py, GET /api/v1/risk/cycle) ────────────────
// Each indicator carries `available`; when false only `reason` is set, so read the rest after checking it.
interface CycleIndicator { available: boolean; reason?: string; as_of: string }
export interface CycleRiskResponse {
  near_term_forward_spread?: CycleIndicator & {
    value_pp: number; percentile: number; signal: string; recession_probability_12m: number;
    history: { date: string; value: number }[]; source?: string; method?: string;
  } | null;
  excess_bond_premium?: CycleIndicator & {
    ebp_pp: number; gz_spread_pp?: number; fed_recession_probability_12m: number; ebp_percentile: number; ebp_change_12m_pp: number;
    signal: string; history: { date: string; ebp: number; probability?: number }[]; source?: string;
  } | null;
  turbulence?: CycleIndicator & {
    assets: string[]; value: number; avg_20d: number; percentile: number; percentile_20d_avg: number; threshold_75th: number;
    turbulent: boolean; turbulent_days_last_20: number; history: { date: string; value: number }[]; method?: string;
  } | null;
  absorption_ratio?: CycleIndicator & {
    assets: string[]; eigenvectors: number; value: number; percentile: number; standardized_shift: number; signal: string;
    history: { date: string; value: number }[]; method?: string;
  } | null;
  environmental_balance?: {
    available: boolean; reason?: string;
    environments: string[];
    /** Asset class → environments it does well in. */
    asset_environments: Record<string, string[]>;
    balanced_weights: Record<string, number>;
    proxies: Record<string, string>;
    proxy_volatility: Record<string, number>;
    /** The fund book's balance, or null without positions. */
    book: { balance_score?: number | null; risk_by_environment?: Record<string, number> } | null;
    method: string;
  } | null;
  as_of: string;
  compute_seconds?: number;
}

// ── Recession model record (GET /api/recession → evaluation; /api/v1/models/recession/challenger) ──
export interface RecessionScore { auroc: number | null; brier?: number | null; brier_skill_vs_base_rate: number | null; log_loss?: number | null }
export interface RecessionEvaluation {
  forecasts: number;
  recession_months: number;
  from: string;
  to: string;
  models?: Partial<Record<'ensemble' | 'ensemble_calibrated' | 'term_spread_only' | 'base_rate', RecessionScore>>;
  since_2005?: Partial<Record<'ensemble' | 'ensemble_calibrated' | 'term_spread_only', RecessionScore>>;
  calibration?: { range: string; forecasts: number; mean_probability: number; recession_frequency: number; frequency_95: [number, number] }[];
  method: string;
  robustness?: (RecessionScore & { model: string; since_2005: RecessionScore; from?: string; to?: string }) | null;
  /** The same rolling-origin record with the target window at 6, 12 and 18 months. */
  horizons?: Record<string, (RecessionScore & { forecasts: number; from: string; to: string }) | null> | { error: string };
  /** Each input's contribution to the probit index today (level vs training mean) and since last month. */
  attribution?: { inputs: RecessionAttribution[]; previous_month: string | null; units: string; method: string };
}
export interface RecessionAttribution {
  input: string; value: number | null; training_mean: number; beta: number;
  level_contribution_z: number | null; change_contribution_z: number | null; probits: string[];
}
export interface RecessionChallenger {
  available: boolean;
  reason?: string;
  mode?: string;
  month?: string;
  probability: number;
  raw_probability?: number;
  headline_probability: number;
  inputs?: Record<string, number>;
  /** Input → contribution to the probability. */
  contributions?: Record<string, number>;
  training_months?: number;
  backtest?: {
    from: string; to: string; forecasts: number;
    overall?: Record<string, RecessionScore>;
    by_era?: Record<string, { headline?: RecessionScore; challenger?: RecessionScore; blend?: RecessionScore; blend_brier_gain?: number }>;
    blend_brier_gain?: number;
    p_no_gain?: number | null;
    variants_tried?: number;
  } | null;
  live?: { logged: number; first?: string; scored: number };
  promotion?: { eligible: boolean; requires_human_approval: boolean; status: string };
  model: string;
  method: string;
}

/** GET /api/v1/risk-parity-compare: risk-parity methods vs 60/40, out of sample, with risk-share bootstrap bands. */
export interface RiskParityCompareResponse {
  available: boolean;
  reason?: string;
  universe: string[];
  observations: number;
  out_of_sample_days?: number;
  period?: { start: string; end: string };
  costs: string;
  lookback_days: number;
  rebalance_days: number;
  results: {
    method: string;
    ann_return_pct: number | null; ann_vol_pct: number | null; sharpe: number | null; sortino: number | null; max_drawdown_pct: number | null;
    weights?: Record<string, number>;
    /** null for the 60/40 benchmark itself. */
    beats_6040_sharpe: boolean | null;
  }[];
  risk_contribution_uncertainty?: {
    available: boolean; n_boot?: number; target_risk_share: number;
    per_asset: { asset: string; mean_risk_share: number; p5: number; p95: number; band_width?: number }[];
    fragility_ratio?: number; note: string;
  } | null;
  note: string;
  citations: string[];
  as_of: string;
}

// ── Fund book risk (api/routers/book.py: /api/v1/risk/var, /stress-test, /concentration, /var/backtest) ──
type VarHorizons = { '1d': number; '10d': number };
type VarMethods = Record<'historical' | 'parametric' | 'monte_carlo', VarHorizons>;
/** GET /api/v1/risk/var: dollar VaR by confidence, method and horizon, with tail-risk models. */
export interface BookVarResponse {
  available: boolean;
  reason?: string;
  book: string;
  observations: number;
  gross_exposure?: number;
  /** The P&L sample and how each figure is defined (api/routers/book.py). */
  sample?: { from: string | null; to: string | null; positions: string[] };
  method?: { measure: string; horizons: string; confidence: number[]; historical: string; parametric: string; monte_carlo: string; exclusions: string; signed_tail_returns: string };
  var: Record<'95' | '99', VarMethods>;
  tail_risk: {
    expected_shortfall_975: { historical: number; normal: number; filtered_hs: number };
    var_95_1d_models: { cornish_fisher: number; ewma_094: number; filtered_hs: number };
    pnl_moments: { skew?: number; excess_kurtosis?: number } & Record<string, number>;
    notes: string;
  };
  component_var_95_1d: { symbol: string; component_var: number; pct_of_var: number }[];
  component_var_basis?: string;
  computed_at: string;
}
/** GET /api/v1/risk/stress-test: historical factor scenarios on the book (`scenarios` empty when unavailable). */
export interface StressTestResponse {
  available: boolean;
  reason?: string;
  book?: string;
  dollar_exposures?: Record<string, number>;
  scenarios: { id: string; label: string; shocks?: Record<string, number>; total_pnl: number }[];
  computed_at?: string;
}
/** POST /api/v1/risk/stress-test: one custom scenario (total_pnl set when available). */
export interface CustomStressResponse { available: boolean; reason?: string; shocks?: Record<string, number>; total_pnl: number }
/** GET /api/v1/risk/concentration. */
export interface ConcentrationResponse {
  available: boolean;
  reason?: string;
  largest_name: string;
  largest_weight: number;
  top5_concentration: number;
  hhi: number;
  single_name_limit?: number | null;
  limit_basis?: string;
  breaches: { symbol: string; pct_nav: number | null; limit: number }[];
  warnings?: { symbol: string; pct_nav: number | null; limit: number }[];
}
/** GET /api/v1/risk/var/backtest: recorded VaR against realised NAV changes (Kupiec / Christoffersen). */
export interface VarBacktestResponse {
  available: boolean;
  reason?: string;
  days: number;
  exceptions: number;
  expected: number;
  kupiec_p: number | null;
  christoffersen_ind_p: number | null;
  traffic_light: string;
  basis?: string;
}
