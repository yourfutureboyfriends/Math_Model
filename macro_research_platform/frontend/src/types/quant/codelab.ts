/**
 * Code Lab payloads: a backtest result from api/quant/codelab.py evaluate() (browser worker or server job), its
 * analysis (POST /quant/code/analyze: deep report, Monte Carlo, factor lens, trial registry), saved runs
 * (/quant/code/runs) and the deep-analysis report (api/quant/deep.py) shared with the traders and the library.
 * Only what the dashboards read is typed; sections a run may omit are optional.
 */

export interface PerfMetrics {
  cagr: number | null;
  vol: number | null;
  sharpe: number | null;
  sortino?: number | null;
  max_drawdown: number | null;
  calmar: number | null;
  log_growth?: number | null;
  hit_rate?: number | null;
  years?: number | null;
  total_return?: number | null;
  cash_rate?: number | null;
}

/** Average cost per year as a fraction of capital (turnover is ×/yr). */
export interface CodeCosts {
  commission: number;
  spread: number;
  impact: number;
  fees: number;
  borrow: number;
  dividend_tax?: number;
  hedge_pnl?: number;
  financing_net: number;
  turnover: number;
  avg_long: number;
  avg_short: number;
  total_trading: number;
}

export type ParamValue = number | string | boolean | null;
export interface GridPoint extends PerfMetrics { params: Record<string, ParamValue> }
export interface Optimisation {
  walk_forward?: boolean;
  chosen?: { year: number | string; params: Record<string, ParamValue>; trailing?: number | null }[];
  switches?: unknown[];
  oos_start?: string;
  in_sample_best?: GridPoint | null;
  grid?: GridPoint[];
  /** Layered versions of a multi-pod strategy. */
  variants?: (PerfMetrics & { label: string })[];
  events?: { date: string; pod: string; event: string }[];
  n_events?: number;
  note?: string;
  mode?: string;
  /** The single parameter set of a non-optimised run. */
  params?: Record<string, ParamValue>;
}

export interface Execution {
  unfilled_order_days: number;
  stale_position_days: number;
  listings_ended: number;
  board_lots?: boolean;
  lot_residual_avg?: number | null;
  fx_hedged?: string[];
  fx_unhedged?: string[];
  option_notional_avg?: number | null;
  option_notional_max?: number | null;
  options_expired?: number;
}

export interface Provenance {
  engine_version?: string;
  cost_schema_version?: string;
  runtime?: string;
  /** Cost settings the run used (commission_bps, spread_mult …). */
  costs?: Record<string, number | string | null>;
  params?: Record<string, unknown>;
  universe?: string[];
  data_first?: string;
  data_last?: string;
  data_hash?: string;
  code_hash?: string | null;
  seed?: number | null;
  rf_known?: boolean;
  record_type?: string;
  adjustment?: string;
  stale_symbols?: string[];
  account_currency?: string;
  universe_selection?: string;
  engine_mismatch?: string;
  fx?: { pairs?: Record<string, unknown>; missing_fx?: string[]; dropped_no_fx?: string[] } | null;
  cash_rate?: { source?: string; kind?: string; note?: string; stale_since?: string } | null;
  market_rules?: { options?: Record<string, { vol_source?: string }>; board_lot_listings?: Record<string, unknown> } | null;
}

export interface Validation {
  causality?: {
    passed: boolean | null;
    note?: string;
    cuts?: { as_of: string; first?: { date: string; ticker: string; full_history?: number | null; data_to_date?: number | null } }[];
  } | null;
  pbo?: { pbo: number | null; splits?: number; candidates?: number; median_oos_percentile?: number | null; prob_oos_loss?: number | null; note?: string } | null;
  cpcv?: {
    paths: number; groups?: number; test_groups?: number; embargo_days?: number;
    sharpe_mean: number | null; sharpe_min: number | null; sharpe_max: number | null; share_positive: number | null;
  } | null;
}

export interface CapacityLevel { capital: number; cagr: number | null; sharpe: number | null; trading_costs: number | null; impact: number | null; capped_days: number; lot_residual: number | null }
export interface CapacityReport { levels: CapacityLevel[]; capacity: number | null; note?: string }

export interface AttributionReport {
  per_year?: {
    securities?: number; of_which_currency?: number; trading_costs?: number; borrow?: number;
    cash_interest?: number; dividend_tax?: number; fx_hedge?: number;
  };
  top?: { ticker: string; per_year: number; currency_part?: number | null; name?: string | null }[];
  bottom?: { ticker: string; per_year: number; currency_part?: number | null; name?: string | null }[];
  by?: { sector?: Record<string, number>; country?: Record<string, number>; currency?: Record<string, number> };
  brinson?: {
    by: string;
    rows: { group: string; allocation: number; selection: number; interaction: number }[];
    total: { allocation: number; selection: number; interaction: number; cash: number };
    note?: string;
  } | null;
  note?: string;
}

export interface RiskReport {
  lookback_days: number;
  vol: number | null; beta: number | null; var99_1d: number | null; es99_1d: number | null;
  hist_var99_1d: number | null; hist_es99_1d: number | null; gross: number | null; net: number | null; effective_positions: number | null;
  positions?: { ticker: string; weight: number; risk_share: number }[];
  risk_by?: { sector?: Record<string, number>; country?: Record<string, number>; currency?: Record<string, number> };
  stress?: { scenario: string; start?: string; end?: string; book: number | null; benchmark: number | null; coverage: number | null }[];
  factor_model?: {
    error?: string; vol?: number | null; factor_share?: number | null; specific_share?: number | null;
    style_exposures?: Record<string, number>; risk_share?: Record<string, number>; estimation_universe?: number; days?: number; note?: string;
  } | null;
  note?: string;
}

export interface IcRow { horizon: number; mean_ic: number | null; ic_ir?: number | null; t_stat: number | null; positive: number | null; days?: number }
export interface SignalReport {
  error?: string;
  coverage?: number | null;
  ic?: IcRow[];
  ic_sector_neutral?: IcRow[];
  sectors?: number;
  quantiles?: { horizon: number; annualised_excess: number[]; spread: number | null; monotonic?: boolean } | null;
  top_quantile_turnover?: number | null;
  rank_autocorrelation?: Record<string, number | null>;
  note?: string;
}

export interface OrderRow { date: string; ticker: string; side: string; quantity: number; price: number; value: number; costs: number; type: string }
export interface TradesReport {
  stats?: {
    orders?: number; closed_trades?: number; open_trades?: number; win_rate?: number | null; profit_loss_ratio?: number | null;
    profit_factor?: number | null; expectancy?: number | null; avg_win?: number | null; avg_loss?: number | null;
    largest_win?: number | null; largest_loss?: number | null; avg_days_held?: number | null;
    long_trades?: number; short_trades?: number; total_costs?: number | null;
  };
  orders?: OrderRow[];
  orders_total?: number;
  closed?: { ticker: string; side: string; entry: string; exit: string; days: number; pnl: number; return: number | null }[];
  open?: { ticker: string; side: string; entry: string; unrealised: number | null }[];
  note?: string;
}

/** Custom charts from plot(): chart → series → [date, value] points. */
export type CustomCharts = Record<string, Record<string, [string, number][]>>;

/** A Code Lab backtest result. */
export interface CodeResult {
  /** 'lean' when real LEAN produced the result (api/quant/capabilities.engine_of). */
  engine?: string;
  /** Where it ran: 'browser (Pyodide)' or 'server sandbox' (set by the client). */
  runtime?: string;
  metrics?: PerfMetrics;
  metrics_gross?: PerfMetrics | null;
  costs?: CodeCosts | null;
  optimisation?: Optimisation | null;
  weights_last?: Record<string, number> | null;
  holdings_last?: Record<string, number> | null;
  execution?: Execution | null;
  events?: { date: string; ticker?: string | null; event: string }[];
  baseline_equal_weight?: PerfMetrics | null;
  dates: string[];
  returns: number[];
  gross?: number[] | null;
  baseline_returns?: number[] | null;
  account_currency?: string;
  exposure?: { currency?: Record<string, number>; country?: Record<string, number>; sector?: Record<string, number> } | null;
  benchmark?: number[] | null;
  benchmark_metrics?: PerfMetrics | null;
  benchmark_definition?: string;
  benchmark_label?: string;
  validation?: Validation | null;
  trades?: TradesReport | null;
  charts?: CustomCharts | null;
  attribution?: AttributionReport | null;
  risk?: RiskReport | null;
  signal?: SignalReport | null;
  capacity?: CapacityReport | null;
  provenance?: Provenance;
  holdout?: { start: string; in_sample?: PerfMetrics | null; holdout?: PerfMetrics | null; baseline_holdout?: PerfMetrics | null } | null;
  /** True while the look-ahead, capacity and factor checks are still running. */
  checks_pending?: boolean;
}

/** research_checks() output from the browser worker, folded into a result. */
export interface CodeChecks { causality?: Validation['causality']; capacity?: CapacityReport; signal?: SignalReport; factor_model?: RiskReport['factor_model'] }

export interface MonteCarloReport {
  years: number;
  paths: number;
  mean_block_days: number;
  based_on_days: number;
  fan: { year: number; p5: number; p25: number; p50: number; p75: number; p95: number }[];
  /** Percentile ("5", "50", "95" …) → value. */
  cagr_pct: Record<string, number>;
  max_dd_pct: Record<string, number>;
  p_loss: number;
  p_dd: Record<string, number>;
  hist: { cagr: number; count: number }[];
  leverage: { leverage: number; median_cagr: number; p5_cagr: number; median_max_dd: number; p_dd: number; p_loss: number }[];
  kelly_full?: number | null;
  growth_optimal_leverage: number;
  recommended_leverage: number;
  rule: string;
}

export interface FactorLensReport {
  start: string; end: string; weeks: number; r2: number; alpha: number; alpha_t: number;
  factors: { factor: string; beta: number; t: number; contribution: number }[];
  note: string;
}

/** The trial registry for this strategy family (deflated Sharpe across every run). */
export interface TrialRegistry {
  record_label?: string;
  runs: number;
  distinct_trials: number;
  deflated_sharpe?: number | null;
  haircut_sharpe?: { available: boolean; trials: number; bhy: { sharpe: number; haircut: number } } | null;
  min_backtest_length?: { available: boolean; trials: number; years: number } | null;
  /** Account-wide trial registry (api/quant/store.py): the conservative count across every run name. */
  family?: string; first_run?: string | null; holdout_views?: number;
  account_distinct_trials?: number; account_families?: number; deflated_sharpe_account?: number | null;
  registry_since?: string | null; family_definition?: string; completeness?: string;
}

/** POST /quant/code/analyze. */
export interface CodeAnalysis {
  deep?: DeepReportData;
  monte_carlo?: MonteCarloReport;
  metrics?: PerfMetrics;
  factor_lens?: FactorLensReport | null;
  registry?: TrialRegistry | null;
}

/** A saved run row (GET /quant/code/runs). */
export interface RunSummary {
  id: number;
  label: string;
  code_hash: string | null;
  engine_version: string | null;
  record_type: string | null;
  ts: string;
  /** Pinned by the user; `protected` names why it can never be pruned (deployment, governance evidence). */
  pinned?: boolean;
  protected?: string | null;
  evidence?: string | null;
  summary: {
    cagr?: number | null; vol?: number | null; sharpe?: number | null; max_drawdown?: number | null; calmar?: number | null;
    period?: (string | null)[]; trading_costs?: number | null; causality?: boolean | null; pbo?: number | null;
    capacity?: number | null; account?: string | null; tickers?: number;
  };
}
/** One saved run with its result (GET /quant/code/runs/{id}). */
export interface SavedRun extends RunSummary { code: string | null; result: CodeResult; analysis: CodeAnalysis | null; capabilities?: RunCapabilities | null }
/** GET /quant/code/runs: the list and what retention keeps (api/quant/store.retention_policy). */
export interface RunRetention { keep_latest: number; rule: string; never_pruned: string[]; delete_removes: string; delete_keeps: string }
export interface RunsResponse { runs: RunSummary[]; retention?: RunRetention }
/** POST /quant/code/runs/{id}/reproduce-check (api/quant/bundle.reproduce_check); 'checking' is the client's pending state. */
export interface ReproCheck { status: string; reason?: string; scheme?: string; compared?: string[]; changed?: string[]; not_rechecked?: string[] }
/** One row of the Quant run queue (api/quant/jobs.Job.view). */
export interface QueueJob { id: string; kind: string; state: string; message?: string | null; error?: string | null; elapsed_s: number;
  cancel_requested?: boolean; cancel_acknowledged?: boolean; recovery?: string | null; resubmittable?: boolean; resubmitted_from?: string | null }

// ── deep analysis (api/quant/deep.py) ─────────────────────────────────────────
export interface DeepSummary {
  cagr?: number | null; sharpe?: number | null; sortino?: number | null; max_drawdown?: number | null; calmar?: number | null;
  ulcer_index?: number | null; cvar95?: number | null; var95?: number | null; skew?: number | null; excess_kurtosis?: number | null;
  tail_ratio?: number | null; pct_positive?: number | null; longest_win_streak?: number; longest_loss_streak?: number; years?: number;
  [stat: string]: number | null | undefined;
}
export interface DeepTradeGroup { group: string; trades: number; win_rate: number | null; avg: number | null; total: number | null }
export interface DeepTrade { symbol?: string | null; entry_date: string; exit_date: string; reason?: string; r?: number | null; ret?: number | null }
export interface DeepReportData {
  label: string;
  start: string;
  end: string;
  frequency: string;
  benchmark_label?: string | null;
  deployed_at?: string | null;
  live_days?: number;
  summary?: DeepSummary;
  benchmark_summary?: DeepSummary | null;
  relative?: {
    alpha: number | null; beta: number | null; correlation: number | null; up_capture: number | null; down_capture: number | null;
    tracking_error: number | null; information_ratio: number | null; pct_months_beating: number | null;
    best_relative_year?: { year: number; diff: number } | null; worst_relative_year?: { year: number; diff: number } | null;
  } | null;
  underwater: { date: string; equity: number; drawdown: number; benchmark_equity?: number; benchmark_drawdown?: number }[];
  rolling: { date: string; sharpe_12m?: number | null; return_12m?: number | null; vol_12m?: number | null; beta_24m?: number | null; corr_24m?: number | null }[];
  distribution: { bin: string; strategy: number; benchmark?: number | null }[];
  /** months: month number (1–12) → return. */
  calendar: { year: number; months: Record<string, number | null>; total: number; benchmark?: number | null }[];
  drawdowns: DeepDrawdown[];
  benchmark_drawdowns?: DeepDrawdown[] | null;
  regimes?: Partial<Record<'environment' | 'volatility' | 'market_trend', { regime: string; months: number; return: number | null; sharpe: number | null; benchmark_return?: number | null }[]>>;
  crises?: { episode: string; start: string; end: string; return: number; benchmark: number | null }[];
  robustness?: {
    psr?: number | null;
    min_track_record_years?: number | null;
    pct_years_positive_sharpe?: number | null;
    sharpe_dispersion?: number | null;
    bootstrap?: ({ max_drawdown?: { p50: number; p95_worst: number } } & Partial<Record<'1y' | '3y' | '5y', { p5: number; p25: number; p50: number; p75: number; p95: number; prob_loss: number }>>) | null;
    first_half?: Partial<Record<'cagr' | 'sharpe' | 'max_drawdown' | 'vol', number | null>>;
    second_half?: Partial<Record<'cagr' | 'sharpe' | 'max_drawdown' | 'vol', number | null>>;
    by_year: { year: number; return: number; sharpe: number | null }[];
  };
  trades?: {
    trades: number; win_rate: number | null; unit: string; avg_win: number | null; avg_loss: number | null; payoff_ratio: number | null;
    profit_factor: number | null; expectancy: number | null; t_stat: number | null; max_consecutive_losses: number;
    histogram: { bin: string; count: number }[];
    by_exit?: DeepTradeGroup[]; by_holding?: DeepTradeGroup[]; by_group?: DeepTradeGroup[]; by_year?: DeepTradeGroup[];
    group_name?: string;
    best: DeepTrade[];
    worst: DeepTrade[];
  } | null;
  notes?: string[];
  trades_note?: string;
  data_quality?: { rule: string; excluded_jump_trades?: number | null; positions_closed_on_suspect_jumps?: number | null } | null;
}
export interface DeepDrawdown { start: string; trough: string; recovered: string | null; depth: number; days_to_trough: number; days_to_recover: number | null }

// ── running code (api/quant/sandbox.py, qcalgo.py, leanrun.py, customdata.py) ──
/** QuantConnect compatibility report for an imported LEAN algorithm (static). */
export interface QcHeader {
  class?: string;
  api_version?: string;
  report?: { level: string; line?: number | null; feature: string; message: string; discover?: boolean }[];
  universe?: string[];
  dynamic_universe?: boolean;
  start?: string | null;
  end?: string | null;
  error?: string;
}
/** POST /quant/code/check: the code's header as the deploy sandbox reads it, or why it cannot deploy. */
export interface CodeCheck {
  ok: boolean;
  error?: string;
  universe?: string[];
  start?: string | null;
  params?: Record<string, unknown>;
  benchmark?: string;
  holdout?: string | null;
  tradable?: string | null;
  account?: string;
  runtime?: string;
  /** Bar resolution: 'hour' runs on the server (Yahoo 60-minute bars, ~2 years; US listings and crypto). */
  resolution?: 'daily' | 'hour';
  fx_hedge?: number | null;
  options?: { name: string }[];
  fundamentals?: string[];
  mode?: string;
  custom?: string[];
  qc?: QcHeader | null;
}
/** The header the browser worker reads from the code before loading data. */
export interface CodeHeader { universe: string[]; start: string; benchmark: string; account?: string; options?: unknown[]; fundamentals?: string[]; custom?: string[] }

/** A server job (api/quant/jobs.py Job.view). */
/** DELETE /quant/code/jobs/{id} (api/quant/jobs.cancel). */
export interface JobCancelResult { accepted: boolean; cancelled?: boolean; state: string | null; acknowledged: boolean; message?: string }
export interface CodeJob<R = unknown> { id: string; kind: string; state: string; message: string; error: string | null; elapsed_s?: number; result?: R }

/** GET /quant/lean/status. */
export interface LeanStatus { available: boolean; reason: string | null; image?: string; image_date?: string }
/** A finished real-LEAN run; `codelab` is LEAN's curve in the Code Lab result shape. */
export interface LeanRunResult {
  engine: string;
  image: string;
  image_date?: string;
  order_count: number;
  statistics?: Record<string, string | number | null>;
  equity_curve?: { date: string; equity: number }[];
  runtime_errors?: string[];
  data?: { skipped?: string[]; notes?: string[]; source?: string; data_start?: string; data_end?: string };
  isolation?: string;
  codelab?: CodeResult | null;
}

/** GET /quant/custom-data → datasets. */
export interface CustomDataset { name: string; columns: string[]; first: string; last: string; rows: number; owner: string }

/** GET /quant/code/universes. */
export interface TradableCatalog {
  universes: { name: string; about: string; count: number | null }[];
  countries: { code: string; name: string | null; count: number; currencies: string[] }[];
  account_currencies: { code: string; source: string | null; kind: string | null; note: string | null; known: boolean; stale_since?: string }[];
  total: number;
}

// ── strategy library, 13F holdings, deploy (api/quant/library.py, smartmoney.py, trader.py) ──
export interface LibraryCard {
  id: string;
  name: string;
  source: string;
  family: string;
  summary: string;
  evidence: string;
  code: string | null;
  /** Headline numbers when a result is cached, else null. */
  headline: {
    metrics: PerfMetrics | null; gross: PerfMetrics | null; costs: CodeCosts | null;
    recommended_leverage: number | null; cagr_p50: number | null; oos_start: string | null; evaluated_at: string | null;
  } | null;
}
/** GET /quant/library/{id}: the evaluation and its analysis in one object. */
export type LibraryResult = CodeResult & Omit<CodeAnalysis, 'metrics'> & { id: string; evaluated_at: string };

/** GET /quant/smartmoney/latest. */
export interface SmartMoneyLatest {
  funds: { cik: string; name: string; style: string; period: string; filed: string; positions: number; value: number; top: { ticker: string | null; issuer: string; weight: number }[] }[];
  as_of: string;
}

/** POST /quant/trader/deploy. */
export interface DeployResponse { name: string; book: string; deployed_at: string; preparing?: boolean }

/** One LEAN optimisation run (api/quant/leanrun.py optimize). */
export interface LeanOptRow { excluded?: string; parameters?: Record<string, number | string>; metrics?: Record<string, number | null>; orders?: number | null; period?: [string, string] | null; error?: string; errors?: string[] | null }
/** The finished LEAN optimisation job result. */
export interface LeanOptResult { objective?: string; split?: string | null; ranked?: Record<string, number | string>[]; rows?: LeanOptRow[]; best?: LeanOptRow | null; holdout?: LeanOptRow | null; decay?: number | null; note?: string }

/** A saved strategy (GET /quant/strategies, api/quant/store.py); code strategies carry spec.code. */
export interface SavedStrategy {
  id: number;
  name: string;
  owner: string;
  /** Legacy (pre-code) specs carry `signal` instead of `code`. */
  spec: { kind?: string; name?: string; description?: string; code?: string; signal?: string } & Record<string, unknown>;
  template: string | null;
  created_at: string;
  updated_at: string;
}

// ── capabilities (api/quant/capabilities.py) ──────────────────────────────────
export interface CapabilityRow { capability: string; status: string; detail: string }
/** The capability card of one stored result (capabilities.for_result). */
export interface RunCapabilities { engine?: { id?: string; label: string; version: string }; runtime?: string; account_currency?: string; rows?: CapabilityRow[] }
/** GET /quant/capabilities: the workspace matrix. */
export interface CapabilityMatrixResponse {
  engines: { label: string; status: string; detail: string; module: string }[];
  data: { capability: string; status: string; detail: string; module: string }[];
}
