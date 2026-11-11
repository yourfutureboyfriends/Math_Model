/**
 * Research-workflow payloads (api/routers/workflows.py → /api/v1/workflows/…). These are evidence tools, rendered
 * field by field; only the fields the screens read are typed, and everything a run may omit is optional.
 */

/** POST /workflows/replay (macro vintages): vintage vs revised regime probabilities. */
export interface MacroVintageResult {
  comparison: {
    month: string;
    vintage_growth_probability: number | null;
    revised_growth_probability: number | null;
    vintage_inflation_probability: number | null;
    revised_inflation_probability: number | null;
    regime_changed: boolean;
  }[];
  common_scored_months?: number;
  macro_vintage_selected?: boolean;
  release_change_evidence?: {
    through: string;
    counts: { new_observation: number; revision: number; withdrawn: number };
    note: string;
    truncated?: boolean;
    changes: { series: string; observation_date: string; kind: string; before: number | null; after: number | null }[];
  }[];
}

/** POST /workflows/stress-inputs: a portfolio stress with liquidity and redemption. */
export interface PortfolioStressResult {
  positions: { symbol: string; pnl_base: number | null; indicative_liquidation_days: number | null }[];
  scenario_pnl_base?: number | null;
  covered_gross_fraction?: number | null;
  cash_after_redemption_base?: number | null;
  cash_gap_including_margin_base?: number | null;
  base_currency?: string;
  uncovered?: { symbol: string; reason: string }[];
  reverse_stress?: { path_scale: number | null; reason?: string } | null;
}

/** Probability calibration of scored forecasts. */
export interface CalibrationResult {
  bins: { lower: number; upper: number; count: number; mean_probability: number | null; observed_frequency: number | null; wilson_95: [number, number] }[];
  count?: number;
  brier?: number | null;
  log_loss?: number | null;
  brier_skill?: number | null;
}

/** POST /workflows/experiment-audit: research families, runs and holdout reuse. */
export interface ExperimentAuditResult {
  families: { family: string; runs: number; distinct_specs: number; runs_without_sharpe: number; holdout_evaluations: number; holdout_reused: boolean }[];
}

/** Any evidence-workbench result; the tab and the fields present say which. */
export type EvidenceResult = Partial<MacroVintageResult & PortfolioStressResult & CalibrationResult & ExperimentAuditResult>;

/** GET /workflows/inbox — captured source changes and analyst-linked events. */
export interface InboxResponse {
  events: {
    id: number;
    created_at: string;
    review_status: string;
    known_direct_weight: number | null;
    payload: { symbol?: string; summary?: string; relation?: string; source_url?: string } & Record<string, unknown>;
  }[];
  exposure_coverage?: string;
}

/** GET /workflows/capture-coverage — how many saved captures carry integrity envelopes. */
export interface CaptureCoverageResponse {
  captures: number;
  with_integrity_envelope: number;
  datasets: Record<string, number>;
  quality_flags: Record<string, number>;
  note: string;
}

// ── Institutional macro (/workflows/macro/…) ─────────────────────────────────

/** Financial-conditions impulse (Fed FCI-G) with its component contributions. */
export interface ConditionsResult {
  latest: { date: string; value: number; contributions: Record<string, number | null> };
  previous?: { date: string } | null;
  change?: number | null;
  change_contributions?: Record<string, number | null>;
  units?: string;
  stale_observation?: boolean;
  observation_age_days?: number;
  retrieved_at?: string;
  publication_timestamp?: string | null;
  source_url?: string;
  vintage_basis?: string;
}
/** Research challengers scored against the production regime model on vintage data. */
export interface ChallengersResult {
  common_scored_months?: number;
  requested_evaluation_months?: number;
  unscored_target_months?: string[];
  reason?: string;
  vintage?: {
    research_challengers?: {
      reason?: string;
      sleeves?: Record<string, Record<string, number | null>>;
      joint_regime?: { count?: number; scores?: Record<string, Record<string, number | null>> };
      joint_unavailable_months?: number;
      joint_unscored_months?: number;
      note?: string;
    };
  };
}
/** GDP bridge-equation nowcast with its evaluation. */
export interface GdpBridgeResult {
  available?: boolean;
  evaluation?: { count?: number; rmse?: number | null; baseline_rmse?: number | null };
  target_name?: string;
  units?: string;
  forecasts?: Record<string, unknown>[];
}
/** Building-block strategic return assumptions. */
export interface StrategicReturnsResult {
  horizon_years?: number;
  base_currency?: string;
  annual_base_nominal_return?: number;
  annual_base_real_return?: number;
  components?: Record<string, number>;
}
export interface ScenarioPortfolio {
  available?: boolean;
  reason?: string;
  expected_annual_return: number;
  worst_scenario_return: number;
  annual_volatility: number;
  cash_weight: number;
  weights: Record<string, number>;
}
/** Scenario-weighted allocation across user-supplied cases. */
export interface ScenarioAllocationResult { risk_basis?: string; horizon_basis?: string; portfolios?: Record<string, ScenarioPortfolio> }
/** Black–Litterman tau sensitivity. */
export interface UncertaintyAuditResult {
  maximum_tau_difference?: number;
  prior_monthly?: number[];
  default_posterior_monthly: number[];
  independent_variance_posterior_monthly?: number[];
}
/** Any macro-workflow result; the tab says which. */
export type MacroWorkflowResult = Partial<ConditionsResult & ChallengersResult & GdpBridgeResult & StrategicReturnsResult & ScenarioAllocationResult & UncertaintyAuditResult> & {
  note?: string;
  availability_basis?: string;
};

export interface ReleaseEntry { id: string | number; entry_type: string; source: string; value: number | null; linked_symbols?: string[]; server_received_at?: string; predeclared_before_scheduled_release?: boolean; source_url?: string }
/** GET /workflows/macro/releases — the release ledger: frozen forecasts, first actuals and revisions. */
export interface ReleaseLedgerResponse {
  events: {
    event_id: string;
    identity: { country: string; indicator: string; reference_period: string; units: string; transformation: string; seasonal_adjustment: string };
    entries: (ReleaseEntry & Record<string, unknown>)[];
    comparisons: Record<string, unknown>[];
    /** The latest recorded actual, which a revision supersedes. */
    latest_actual_id?: string | number | null;
  }[];
  note?: string;
  truncated?: boolean;
}
/** A versioned macro view (GET /workflows/macro/views). */
export interface MacroView {
  id: string;
  version: number;
  horizon: string;
  title: string;
  thesis: string;
  review_at: string;
  invalidation: string;
  quantitative_baseline: string;
  override_rationale?: string | null;
}
export interface MacroViewsResponse { views: MacroView[] }

// ── Connected tools (records, monitoring, attribution, identities, risk, reconciliation, validation) ──

type Num = number | null;
type Rows = Record<string, unknown>[];
/** Any connected-tool action result; the tab and the fields present say which. */
export type ConnectedToolResult = {
  // valuation bridge
  before?: Num; after?: Num; change?: Num; residual?: Num; contributions?: Rows; method?: string;
  // security identity
  id?: string; symbol?: string; exchange?: string; currency?: string; financial_currency?: string; evidence?: string;
  // earnings-quality adjustments
  reported_net_income?: Num; adjusted_net_income?: Num; adjusted_eps?: Num; period_end?: string; adjustments?: Rows;
  cash_evidence?: { reason?: string; source?: string } | null;
  // portfolio risk
  scenario_pnl?: Num; indicative_margin?: Num; stressed_equity?: Num; equity_buffer_after_margin?: Num; indicative_funding_gap?: Num;
  known_position_pnl?: Num; scenario_model?: string; positions?: Rows; unpriced?: unknown[];
  // reconciliation
  breaks?: Num; base_currency?: string; priced_at?: string; rows?: Rows;
  comparison_coverage?: { market_value_difference?: Num; fx_rate_difference?: Num };
  // validation
  accepted?: Num; rejected?: Num; duplicates_excluded?: Num; brier?: Num; benchmark_brier?: Num; skill?: Num; calibration?: Rows;
  drift?: { earlier_brier?: Num; recent_brier?: Num } | null;
  note?: string;
};
/** GET /workflows/earnings-quality/{symbol} — reported income against cash. */
export interface EarningsQualityResult {
  as_of?: string | null;
  currency?: string;
  reported_net_income?: Num;
  operating_cash_flow?: Num;
  cash_conversion?: Num;
  sbc_to_sales?: Num;
  checks?: string[];
  note?: string;
  source?: string;
}
/** GET /workflows/research/{id}/history — a record's revisions. */
export interface RecordHistory {
  record: { id: string; kind: string; version: number; payload: { symbol?: string } & Record<string, unknown> };
  versions: ({ version: number; recorded_at: string } & Record<string, unknown>)[];
}
/** The GET feed behind the open tab: research records, performance diagnostics or validation. */
export interface ConnectedToolsFeed {
  // research
  records?: ({ id: string; kind: string; version: number; updated_at: string; payload: { symbol?: string } & Record<string, unknown> })[];
  monitor?: { enabled: boolean; interval_minutes: number; next_run: string | null; status: string | null; symbols: string[] } | null;
  events?: { created_at: string; payload: Record<string, unknown> }[];
  // performance
  note?: string;
  uptime_seconds?: Num;
  async_cache_entries?: Num;
  counters?: Record<string, number>;
  stages?: Record<string, Record<string, unknown>>;
  routes?: Rows;
  market_cache?: { entries?: Num; background_refreshes?: Num };
  upstream_work?: { capacity?: Num; inflight?: Num };
  // validation
  evidence?: string;
  reason?: string;
  models?: Record<string, Record<string, unknown>>;
}
