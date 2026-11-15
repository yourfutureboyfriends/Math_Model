/**
 * Options strategy research payloads: GET/POST /api/v1/quant/options-research/* (api/routers/optresearch.py,
 * api/quant/optresearch/{runner,registry,deploy}.py). Only the fields the dashboard reads are typed in detail.
 */

/** Performance over one segment (development, validation, walk-forward). */
export interface SegmentMetrics {
  total_return?: number | null;
  cagr: number | null;
  vol?: number | null;
  sharpe: number | null;
  sortino?: number | null;
  max_drawdown: number | null;
  calmar?: number | null;
  years?: number | null;
  yearly?: Record<string, number | null>;
}
export interface ShortMetrics { cagr: number | null; sharpe: number | null; max_drawdown: number | null }

export interface SurvivalTest { test: string; value: number | string | boolean | null; passed: boolean; needs?: unknown }
export interface BreakdownRow { group: string; trades: number; pnl: number | null; win_rate: number | null; expectancy_r: number | null; r_t_stat: number | null }
export interface SensitivityRow { value: number | string | null; dev_sharpe: number | null; dev_cagr: number | null; trades: number | null; expectancy_r: number | null }
export interface TradeStats {
  trades: number;
  win_rate: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  profit_factor: number | null;
  expectancy: number | null;
  expectancy_r: number | null;
  trades_per_year: number | null;
  avg_holding_days: number | null;
  turnover: number | null;
  assignments: number;
  assignment_rate: number | null;
  top5_pnl_share: number | null;
  underlyings: number;
  capital_utilisation_avg: number | null;
  capital_utilisation_peak: number | null;
  costs_pct_capital_per_year: number | null;
  costs_share_of_gross: number | null;
  /** Dollar cost by type (commissions, fees, spread, slippage). */
  costs?: Record<string, number>;
}
/** Equity curve: series[0] is growth of $1, series[1] the drawdown. */
export interface Curve { dates: string[]; series: (number | null)[][] }

export interface StrategyResult {
  label: string;
  chosen: { params: Record<string, number | string | boolean | null>; search_rank_metric?: string };
  data_class: string;
  observed_iv_share: number | null;
  trials: number;
  segments: { development: SegmentMetrics; validation: SegmentMetrics };
  walk_forward: { metrics: SegmentMetrics; bootstrap?: { sharpe_p05: number | null; sharpe_p95: number | null } | null };
  trade_bootstrap_validation?: { mean_r: number | null; p05: number | null; p95: number | null; prob_negative: number | null } | null;
  /** Stress name → metrics, e.g. spreads_1.5x. */
  cost_stress: Record<string, ShortMetrics & { excess_cagr: number | null }>;
  overfitting: { trials: number; pbo?: { pbo: number | null } | null; deflated_sharpe?: { dsr: number | null } | null };
  survival: { survived: boolean; tests: SurvivalTest[] };
  trades: TradeStats;
  breakdowns: Record<'by_exit' | 'by_dte' | 'by_premium_to_risk' | 'by_vol_regime' | 'by_iv_class' | 'by_year', BreakdownRow[] | undefined>;
  /** Parameter → one row per value tried. */
  sensitivity: Record<string, SensitivityRow[]>;
  greeks?: Record<string, { avg: number | null; peak_abs: number | null }>;
  curve?: Curve;
  limitations?: string[];
}

export interface SystemResult {
  label: string;
  segments: { development: SegmentMetrics; validation: SegmentMetrics; walk_forward_window: SegmentMetrics };
  curve?: Curve;
  note?: string;
  trades?: TradeStats;
}

export interface RegimeModel {
  model: string;
  classification_dev?: { balanced_accuracy: number | null; majority_accuracy?: number | null } | null;
  classification_val?: { balanced_accuracy: number | null; majority_accuracy: number | null } | null;
  portfolio_dev?: ShortMetrics | null;
  portfolio_val?: ShortMetrics | null;
}

export interface PortfolioRow {
  label: string;
  group: string;
  config: Record<string, number>;
  dev: ShortMetrics & { calmar?: number | null };
  val: ShortMetrics & { calmar?: number | null };
  avg_positions: number | null;
  capital_use: number | null;
  peak_delta: number | null;
}

/** A CBOE strategy-index comparison (model vs published index). */
export interface CboeComparison { corr: number | null; model_excess_annual: number | null; cboe_excess_annual: number | null; mean_gap_annual: number | null; tracking_error_annual: number | null }

export interface DataQuality {
  panel: {
    tickers: number;
    first: string;
    last: string;
    sessions: number;
    former_members_with_data: number;
    missing?: string[];
    survivorship: string;
  };
  underlyings: number;
  iv_model?: {
    fit?: { terms?: string[]; n?: number; train_end?: string; resid_sd?: number | null } | null;
    accuracy?: {
      by_underlying: { underlying: string; segment: string; days: number; mae_vol_pts: number | null; bias_vol_pts: number | null; corr: number | null; mean_observed: number | null }[];
      summary?: Record<string, { mae_vol_pts: number | null; bias_vol_pts: number | null; median_corr: number | null; underlyings: number }>;
    } | null;
  } | null;
  observed_iv_underlyings: string[];
  cboe_replication?: {
    note: string;
    atm_scale: number;
    atm_scale_vs_default: number;
    chosen_put_slope: number;
    out_of_sample: { put?: CboeComparison | null; cndr?: CboeComparison | null };
    before_calibration_out_of_sample: { put?: CboeComparison | null };
  } | null;
  /** Strategy → candidate count under the loosest filters. */
  candidates: Record<string, number>;
  missing_data: string[];
}

/** Stage 2–4 experiment result (result.json). */
export interface StageResult {
  experiment_id: string;
  stage: 2 | 3 | 4;
  universe: { underlyings: number; point_in_time: boolean; spec?: string };
  strategies: Record<string, StrategyResult>;
  systems: {
    systems: Record<string, SystemResult>;
    order: string[];
    assumptions: { accounting: string; capital: number; portfolio: { max_positions: number; risk_per_trade: number; max_total_risk: number } };
  };
  regimes: {
    models: RegimeModel[];
    chosen: string;
    chosen_by: string;
    error?: string | null;
    fixed_combined: { dev: ShortMetrics; val: ShortMetrics };
    /** Regime → strategy → weight. */
    gates: Record<string, Record<string, number>>;
    features: string[];
    /** Model → its latest regime call. */
    current?: Record<string, string> | null;
  };
  portfolio_research: { rows: PortfolioRow[]; reference: string; best_on_development: string; trials: number; note: string };
  data_quality: DataQuality;
  /** Stages 3 and 4 only. */
  survivorship: Record<string, { point_in_time: ShortMetrics; todays_list: ShortMetrics; sharpe_bias: number | null }> | null;
  leakage: { cut: string; passed: boolean; differing_values: Record<string, unknown> } | null;
  timings: Record<string, { seconds: number; peak_rss_mb: number }>;
  runtime_s: number;
  peak_rss_mb: number;
  trials: number;
  limitations: string[];
}
/** Stage 1: correctness checks on synthetic data. */
export interface StageOneResult {
  experiment_id: string;
  stage: 1;
  checks: { name: string; passed: boolean; detail: unknown }[];
  passed: boolean;
  timings: Record<string, { seconds: number; peak_rss_mb: number }>;
}
export type ExperimentResult = StageOneResult | StageResult;

/** One row of research_experiments; `summary` depends on how the run ended. */
export interface ExperimentRow {
  id: string;
  owner: string;
  kind: string;
  stage: number;
  label: string;
  data_class: string | null;
  state: string;
  started: number | null;
  finished: number | null;
  runtime_s: number | null;
  peak_mb: number | null;
  trials: number | null;
  holdout_reveals: number;
  summary: {
    superseded?: string;
    strategies?: Record<string, { survived: boolean; val_sharpe: number | null; wf_sharpe: number | null }>;
    passed?: boolean;
    error?: string;
  } | null;
}

export interface Hypothesis {
  id: string;
  title: string;
  hypothesis: string;
  evidence: string;
  strategy: string;
  status: string;
  method: string | null;
  dataset: string | null;
  config: unknown;
  results: unknown;
  limitations: string | null;
  experiments: string[] | null;
}

export interface ConfigEntry {
  file: string;
  strategy_id: string | null;
  version: number | null;
  status: string | null;
  created: string | null;
  experiment_id: string | null;
  stage: number | null;
  survived: boolean | null;
  approval: unknown;
  params: Record<string, unknown> | null;
  data_class: string | null;
}
export interface ProductionHistoryEntry { at: string; by: string; action: string; strategy: string; to: string | null; from: string | null; reason: string; warnings?: string[] }

/** GET /quant/options-research/overview. */
export interface OptOverview {
  stages: Record<string, string>;
  segments: { development: string[]; validation: string[]; holdout_start: string };
  criteria: Record<string, number>;
  strategies: Record<string, string>;
  hypotheses: Hypothesis[];
  experiments: ExperimentRow[];
  configs: {
    candidates: ConfigEntry[];
    approved: ConfigEntry[];
    /** Strategy → active approved file. */
    production: { schema: string; active: Record<string, string>; history: ProductionHistoryEntry[] };
  };
  /** Profile name → measured stage timings of the global backtest. */
  profiles: Record<string, { total_seconds: number | null; stages: Record<string, { seconds: number | null; peak_rss_mb: number | null }> }>;
  ab: {
    measured: string;
    rows: { what: string; before_s: number[]; after_s: number[]; check: string; how: string }[];
    profiles_note: string;
  } | null;
  limitations: string[];
}

/** GET /quant/options-research/experiments/{id}. */
export interface ExperimentResponse { experiment_id: string; meta: ExperimentRow | null; result: ExperimentResult | null }

/** A background job (api/quant/jobs.py Job.view). */
export interface OptJob { id: string; kind: string; state: string; message: string; error: string | null; elapsed_s: number; result?: { experiment_id?: string } | null }

/** POST /experiments/{id}/holdout. */
export interface HoldoutReveal { experiment_id: string; holdout_start: string; results: Record<string, ShortMetrics & { years?: number | null }>; reveals_total: number; warning: string }
