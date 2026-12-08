/**
 * The macro allocation model (api/model/engine.py): GET /api/v1/model?economy=…, POST /model/run, /model/world,
 * /model/params and the order preview / staging endpoints. Asset-keyed maps use the asset-class names
 * ("US equity", "Gold" …); regime-keyed maps use the four growth × inflation regimes.
 */

export interface ModelEconomy {
  id: string;
  name: string;
  currency: string;
  cash: string;
  tradeable: boolean;
  benchmark_6040: { equity: string; bonds: string };
}

export interface ModelPortfolio {
  /** Asset → target weight. */
  weights: Record<string, number>;
  cash: number;
  gross: number;
  expected_vol: number | null;
  expected_excess_return: number | null;
  risk_contributions: Record<string, number>;
  /** Asset → the ETF that implements it. */
  etfs: Record<string, string>;
}

export interface BacktestStats { months: number; cagr: number | null; vol: number | null; sharpe: number | null; sortino: number | null; max_drawdown: number | null; calmar: number | null; hit_rate?: number | null }
/** Calibration bins: forecast probability vs observed frequency, with a Wilson 95% interval. */
export interface Reliability { count: number; bins: { lower: number; upper: number; count: number; mean_probability: number; observed_frequency: number; wilson_95: [number, number] }[] }
export interface DirectionSkill { skill: number | null; accuracy: number | null; brier?: number | null; brier_base_rate?: number | null; brier_persistence?: number | null; skill_vs_persistence?: number | null; persistence_skill?: number | null; months_scored?: number; reliability?: Reliability | null }

/** One month of the walk-forward timeline (what the model decided and why). */
export interface ModelTimelineRow {
  decided: string;
  month: string;
  growth: number;
  inflation: number;
  probs: Record<string, number>;
  top: string;
  p_g: number;
  p_i: number;
  weights: Record<string, number>;
  cash: number;
  realised?: string | null;
  next_12m?: { model: number | null; strategic: number | null; sixty_forty: number | null };
  /** The current decision: latest data, no hindsight yet. */
  live?: boolean;
}

export interface ModelBacktest {
  available: boolean;
  reason?: string;
  missing_assets?: string[];
  missing_month?: string;
  start: string;
  end: string;
  /** Strategy label ("Tactical (net of costs)", "60/40" …) → stats. */
  stats: Record<string, BacktestStats>;
  tactical_vs_strategic: { mean_monthly_diff: number; annualised_diff: number; t_stat: number; significant_5pct: boolean; tracking_error: number; information_ratio: number };
  avg_turnover_monthly: number;
  avg_cash: number;
  forecast_skill: {
    growth_direction: DirectionSkill;
    inflation_direction: DirectionSkill;
    top_regime_hit_rate?: number | null;
    months_scored: number;
    target_basis?: string;
  };
  /** Growth of 1 by strategy, monthly. */
  equity_curve: ({ month: string } & Record<string, number | string | null>)[];
  weights?: ({ month: string } & Record<string, number | string>)[];
  monthly_returns?: unknown[];
  timeline?: ModelTimelineRow[];
  returns_are: string;
  sixty_forty: { equity: string; bonds: string };
}

/** An input series of the growth / inflation factors. */
export interface ModelSeries {
  key: string;
  label: string;
  block: string;
  transform: string;
  lag_months: number;
  first: string;
  last: string;
  months_behind: number;
  available_month: string;
  latest_transformed: number | null;
  exclusion_reason: string | null;
  used: boolean;
  eligible?: boolean;
}

/** Data readiness and the factor drivers behind this run. */
export interface ModelDataQuality {
  status: string;
  decision_month?: string;
  target_month?: string;
  completed_months_behind?: number;
  used_assets?: number;
  configured_assets?: number;
  excluded_assets?: string[];
  used_inputs?: number;
  configured_inputs?: number;
  drivers?: { key: string; label: string; block: string; loading: number; latest_transformed?: number | null; available_month: string; note?: string }[];
  warnings?: string[];
  vintage_basis?: string;
  point_in_time_verified?: boolean;
  interpretation?: string;
}

/** GET /api/v1/model?economy=… (and POST /model/run). `snapshot` marks a saved result being refreshed. */
export interface ModelResponse {
  available: boolean;
  reason?: string;
  version: string;
  economy: ModelEconomy;
  run_at?: string;
  run_id?: string;
  as_of: string;
  params: Record<string, number | boolean>;
  params_hash: string;
  state: {
    growth_factor: number;
    growth_change_3m: number;
    inflation_factor: number;
    inflation_change_3m: number;
    factor_as_of: string;
    /** Block (growth / inflation) → series key → loading. */
    loadings?: Record<string, Record<string, number>>;
    history: { month: string; growth: number; inflation: number }[];
  };
  regime: {
    probabilities: Record<string, number>;
    most_likely: string;
    p_growth_rising: number;
    p_inflation_rising: number;
    base_rates: { growth_rising: number; inflation_rising: number };
    independence_assumption?: boolean;
    markov_switching?: { p_contraction_regime: number; regime_means?: number[]; expected_duration_months: number; method?: string } | null;
    observations_per_regime: Record<string, number>;
  };
  /** Asset → expected excess return (model, Black–Litterman posterior, equilibrium prior, by regime). */
  expected_returns: Record<string, { model: number; posterior: number; prior_implied?: number; by_regime?: Record<string, number> }>;
  portfolios: { strategic: ModelPortfolio; tactical: ModelPortfolio };
  backtest?: ModelBacktest | null;
  data: { series: ModelSeries[]; sources: string[]; stale_after_months?: number };
  methodology: { factors: string; regimes?: string; expected_returns?: string; portfolio: string; limitations: string[] };
  data_quality?: ModelDataQuality | null;
  computed_at?: string;
  snapshot?: { saved_at: string; note?: string; age_seconds?: number } | null;
}

/** One economy's card on GET /api/v1/model/world. */
export interface WorldModelRow {
  economy: ModelEconomy;
  available: boolean;
  reason?: string;
  /** The fields below are set whenever `available`. */
  as_of: string;
  factor_as_of: string;
  growth_factor: number;
  growth_change_3m: number;
  inflation_factor: number;
  inflation_change_3m: number;
  regime: string;
  probabilities: Record<string, number>;
  p_growth_rising: number;
  p_inflation_rising: number;
  p_contraction?: number | null;
  top_weights?: [string, number][];
  cash?: number;
}

/** GET /api/v1/model/params. */
export interface ModelParamsMeta { defaults: Record<string, number | boolean>; descriptions: Record<string, string> }

/** POST /api/v1/model/orders/preview: the orders that move the sleeve to the model's weights. */
export interface ModelOrderPreview {
  order_count: number;
  sleeve_capital?: number;
  sleeve_capital_base?: number | null;
  sleeve_capital_basis?: string;
  turnover_pct_nav?: number | null;
  est_total_cost?: number | null;
  base_currency?: string;
  single_name_limit?: number;
  /** Symbol → the model weight and the weight after the fund's single-name limit. */
  clipped_by_limits?: Record<string, { model_weight: number; capped_weight: number }>;
  orders: { symbol: string; side: string; action?: string; quantity: number; notional: number; target_weight: number }[];
}
/** POST /api/v1/model/orders/stage. */
export interface ModelOrdersStaged { staged: number; orders?: { symbol?: string; pretrade?: { decision: string } }[] }

// ── Strategy lab (GET /api/v1/strategies): published systematic strategies side by side ──
export interface StrategyPerformance { cagr: number | null; vol: number | null; sharpe: number | null; sortino: number | null; max_drawdown: number | null; calmar: number | null; years?: Record<string, number>; periods_per_year?: number }
export interface StrategyLabResponse {
  available: boolean;
  reason?: string;
  as_of?: string;
  build_seconds?: number;
  window?: { start: string; end: string };
  strategies?: { key: string; label: string; citation: string; performance: StrategyPerformance; turnover_annual: number | null; deflated_sharpe: number | null }[];
  /** Strategy key (and "combined") → performance over the common window. */
  same_period?: Record<string, StrategyPerformance>;
  correlation?: Record<string, Record<string, number>>;
  combined_weights?: Record<string, number>;
  combined_avg_weights?: Record<string, number>;
  trials?: number;
  drawdowns?: Record<string, {peak: string | null; trough: string; depth: number; recovery: string | null; sessions: number}[]>;
  curve?: ({ date: string } & Record<string, number | string>)[];
  /** Strategy key → its current positions. */
  positions?: Record<string, { symbol: string; name: string; weight: number; side: string; as_of?: string; country: string | null; cagr?: number | null; sharpe?: number | null; max_drawdown?: number | null }[]>;
  labels?: Record<string, string>;
  citations?: Record<string, string>;
  findings?: { tone: string; title: string; text: string }[];
  /** The background rebuild. */
  status?: { running: boolean; stage?: string | null; error?: string | null; running_for_s?: number | null };
}
