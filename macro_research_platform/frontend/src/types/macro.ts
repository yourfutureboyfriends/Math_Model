/**
 * Macro panels that fetch their own endpoint (api/routers/*): anomalies, growth/inflation quadrants, the event
 * dataset, data providers, the regime outlook, the decision / snapshot audit, data quality and central banks.
 */

/** GET /api/v1/anomalies: market metrics far from their recent history. */
export interface AnomaliesResponse {
  available: boolean;
  reason?: string;
  window: number;
  anomaly_count: number;
  metrics: {
    metric: string; ticker: string; unit: string; current: number; historical_mean: number; historical_std: number;
    z_score: number; is_anomalous: boolean; observations: number;
  }[];
  source: string;
  as_of: string;
}

/** GET /api/v1/quadrants: growth/inflation surprise quadrant and its playbook. */
export interface QuadrantsResponse {
  available: boolean;
  reason?: string;
  quadrant: string;
  label: string;
  growth_axis: string;
  inflation_axis: string;
  growth_surprise: number;
  inflation_surprise: number;
  playbook: { favored: string[]; unfavored: string[]; note: string };
  regime_6?: string;
  regime_mapped_quadrant?: string;
  agreement?: boolean;
  cross_validation?: string;
  source: string;
  data_as_of?: string;
  citation?: string;
  as_of: string;
}

/** One release and the market reaction around it (GET /api/v1/research/events). */
export interface MacroEvent {
  event: string;
  label: string;
  date: string;
  time_et: string;
  period: string;
  actual: number | null;
  prior: number | null;
  expectation_proxy: number | null;
  surprise: number | null;
  surprise_z: number | null;
  proxy?: string;
  /** Asset → reaction by horizon (h0 same day, h5 five days). */
  reactions: Record<string, { h0: number | null; h5: number | null; unit: string }>;
}
export interface EventDatasetResponse {
  version: string;
  hash: string;
  built_at: string;
  start: string;
  /** Event types that failed to build → why. */
  errors: Record<string, unknown>;
  event_types: Record<string, string>;
  assets: Record<string, { source: string; close_et: string; unit: string }>;
  method: string;
  events: MacroEvent[];
  count: number;
}
/** GET /api/v1/research/events/summary: reaction per one-sd surprise, by asset. */
export interface EventSummaryResponse {
  inflation_pilot?: { adaptive_mae?: number | null; replay_history?: {period: string; actual: number; estimate: number; baseline: number; adaptive: {estimate: number; ridge_weight: number}}[]; paired_performance?: {review?: {status: string; required: number; lower_gain_pp?: number}; version: string; matured: number; paired: number; awaiting_print: number; ridge_mae: number | null; neural_mae: number | null}; paper_link_supported?: boolean; latest_cycle?: {recorded_at: string; status: string} | null; decision_open: boolean; desk_review?: {paper?: {idea_id: number; status: string; currency: string | null; net_pnl: number | null; costs?: number; position?: number}; period: string; house_view: number; house_error: number; model_error: number; actual: number; action: string} | null; promotion: {status: string; observed: number; required: number}; interval_coverage: number | null; interval_width: number | null; version: string; origins: number; assessed: number; model_mae: number | null; baseline_mae: number | null; scored: {adaptive_error?: number; challenger_error?: number; period: string; error: number; actual: number} | null; issued: {adaptive?: {estimate: number; ridge_weight: number; origins: number}; challenger?: {version: string; status: string; estimate?: number}; empirical_radius?: number | null; snapshot: string; period: string; estimate: number; recorded_at: string; baseline: number; inputs_through: string} | null; latest_replay: {period: string; estimate: number; actual: number} | null };
  opinion?: { forecast: number | null; evaluated: number; model_mae: number | null; baseline_mae: number | null; through: string | null; status: string };
  event: string;
  horizon: string;
  events: number;
  /** `mechanical` assets (moved by construction, e.g. a yield on its own release) carry a note instead of a fit. */
  by_asset: Record<string, { n: number; beta_per_1sd: number | null; t_stat: number | null; corr: number | null; unit: string; mechanical?: boolean; note?: string }>;
  caveat: string;
  hash?: string;
  version?: string;
}

/** A market-data provider on GET /api/v1/providers. */
export interface DataProvider {
  name: string;
  priority: number;
  asset_classes: string[];
  healthy: boolean;
  served: number;
  errors: number;
  fallbacks_triggered: number;
  last_error: string | null;
  down_minutes: number;
}

/** GET /api/v1/regime-transition: Markov outlook from the current regime. */
export interface RegimeOutlookResponse {
  available: boolean;
  reason?: string;
  current_regime: string;
  cycle_regime?: string;
  confidence?: number | null;
  outlook: {
    current: string;
    ranked: { regime: string; prob: number }[];
    stay_prob: number;
    expected_persistence_periods: number | null;
    most_likely_change?: { to: string; prob: number } | null;
  };
  matrix?: { states: string[]; matrix: Record<string, Record<string, number>> };
  months_analysed: number;
  taxonomy?: string;
  note: string;
  source: string;
  as_of: string;
}

/** A logged desk decision (GET /api/v1/audit/decisions → decisions). */
export interface AuditDecision { id: number; ts: string; user: string; action: string; target?: string | null; rationale: string }
/** A state snapshot (GET /api/v1/audit/snapshots → snapshots; /snapshots/{id} adds `state`). */
export interface AuditSnapshot {
  id: number;
  ts: string;
  state?: {
    regime?: { current?: string; confidence?: number | null };
    ensemble?: { score?: number | null; agreement?: number | null; mode?: string | null };
    key_metrics?: { recession?: number | null };
    portfolio?: { position_count?: number; gross_exposure: number; net_exposure: number; total_unrealized_pnl: number };
  };
}

/** GET /api/v1/data-quality: jump and z-score checks on the core series. */
export interface DataQualityResponse {
  available: boolean;
  overall: string;
  /** Status (PASS / WARN / FAIL) → number of series. */
  counts: Record<string, number>;
  series: { series: string; status: string; observations: number; jump_count: number; zscore_count: number; latest: number | null; jump_outliers?: unknown[]; zscore_outliers?: unknown[] }[];
  checked_at: string;
}

/** A central bank's next meeting with the market-implied move (GET /api/v1/central-banks/next). */
export interface CentralBankNext {
  bank: string;
  currency: string;
  date: string | null;
  consensus: string | null;
  previous: string | null;
  consensus_source: string | null;
  real_policy_rate?: number | null;
  inflation_gap?: number | null;
  market_implied?: {
    meeting?: string;
    /** Move ("+25bp" …) → probability. */
    probabilities?: Record<string, number>;
    most_likely?: string;
    expected_change_bp?: number;
    source: string;
    tenor_years?: number;
    yield?: number;
    policy_rate?: number;
    spread_bp?: number;
    read?: string;
    curve_date?: string;
  };
  note?: string;
}
export interface CentralBanksNextResponse { banks: CentralBankNext[]; as_of: string; method: string }

// ── System health (api/source_monitor.py, api/ops_monitor.py, api/usage.py) ──
/** GET /api/v1/system/sources (and POST …/check): each free data feed's last good observation. */
export interface SourceMonitorResponse {
  checked_at: string;
  summary: { ok: number; stale: number; degraded: number; failing: number };
  sources: { name: string; feeds: string; max_age_days: number | null; checked_at: string; latest: string | null; age_days: number | null; status: string; error?: string; seconds: number; since: string; series_id?: string; last_observation_date?: string }[];
  interval_hours: number;
}

/** An ops event: a feed state change or an audit run. */
export interface OpsEvent {
  time: string;
  kind: string;
  severity: string;
  detail: string;
  source?: string;
  from?: string;
  to?: string;
  target?: { value?: string | number | null };
}
/** One failed check in the after-close accuracy audit. */
export interface AuditFailure { check: string | null; area?: string; status?: string; ours?: number | null; ref?: number | null; value?: number | null; detail: string }
/** GET /api/v1/ops/monitor: open incidents, the last accuracy audit and recent feed events. */
export interface OpsMonitorResponse {
  feeds: Record<string, string>;
  open_incidents: OpsEvent[];
  last_audit: (OpsEvent & { counts?: Record<string, number>; report: string; seconds: number; failures: AuditFailure[] }) | null;
  events: OpsEvent[];
  note: string;
}

/** GET /api/v1/usage/summary?days=N: which screens are read. */
export interface UsageSummaryResponse {
  tracking_since: string | null;
  known_screens: number;
  viewed_screens: number;
  /** Most-viewed first; `seconds` is total time on screen. */
  screens: { screen: string; label: string; area?: string; views: number; users: number; seconds: number }[];
  never_viewed: { screen: string; label: string; area?: string }[];
  concentration: { of: number; screens_for_80pct_of_views: number };
  note: string;
}

// ── Morning brief (GET /api/morning-brief; api/routers/business.py) ──
export interface MorningBriefPriorityRaw { type?: string; severity?: string; title: string; implication: string }
export interface MorningBriefRiskRaw { type?: string; text?: string; severity?: 'WARNING' | 'INFO' | 'CRITICAL' }
export interface MorningBriefTradeRaw { ticker?: string; asset?: string; direction: 'LONG' | 'SHORT'; conviction: 'HIGH' | 'MEDIUM' | 'LOW'; entry?: number; target?: number; stop?: number; thesis?: string; rationale?: string }
/** The brief as the backend sends it; priorities and risks may be plain strings. */
export interface MorningBriefResponse {
  date?: string;
  regime?: string;
  duration_months?: number | null;
  confidence?: number | null;
  priorities?: (string | MorningBriefPriorityRaw)[];
  risks?: (string | MorningBriefRiskRaw)[];
  conviction_trades?: MorningBriefTradeRaw[];
  position_modifier?: number | null;
  model_caution?: boolean;
  overnight?: { ticker: string; name: string; change: number; unit?: string; sigma?: number | null; as_of?: string }[];
  sinceLastBrief?: { since?: string; changes?: { item: string; text: string }[]; note?: string } | null;
  todaysReleases?: { event: string; time_et: string; forecast?: string | null; previous?: string | null }[];
  earnings?: { available: boolean; holdings?: { symbol: string; datetime: string }[]; large_caps?: { symbol: string; datetime: string }[] } | null;
  positioning?: {
    aaii?: { latest?: { spread: number } | null; spread_percentile?: number | null };
    put_call?: { latest?: { equity: number } | null; equity_10d_avg?: number | null };
    cot_extremes?: { market: string; cot_index: number }[];
  };
}
/** GET /api/v1/brief/delivery: scheduled delivery channels. */
export interface BriefDeliveryStatus { channels?: Record<string, boolean>; schedule?: { enabled?: boolean; time?: string; tz?: string }; last_sent?: string | null; how?: string }

// ── Market panels (GET /api/v1/event-vol, /api/global-correlation, /api/global-markets) ──
export interface EventRow { date: string; event: string; impact: string; release_id: number | null; source: string; days_away: number }
/** Realised volatility around scheduled releases vs the baseline. */
export interface EventVolResponse {
  available: boolean;
  reason?: string;
  next_event: EventRow | null;
  upcoming: EventRow[];
  /** Set whenever `available`. */
  baseline_vol: number;
  event_vol: number;
  expansion_pct: number | null;
  n_events: number;
  per_event?: { event_date: string; window_vol: number }[];
  window: number;
  source: string;
  historical_dates_source?: string;
  note: string;
  as_of: string;
}
export interface GlobalCorrelationResponse { available: boolean; reason?: string; as_of: string; source: string; window: number; labels: string[]; matrix: (number | null)[][]; observations: number }
export interface GlobalMarketsResponse {
  available: boolean;
  markets: {
    name: string; region: string; ticker: string; level: number | null; change1d: number | null; change1m: number | null; spark: number[];
    valuation?: { etf: string; pe: number | null; earnings_yield_pct: number | null; dividend_yield_pct: number | null };
    available: boolean;
  }[];
  regions_covered: string[];
  source: string;
  as_of: string;
}

/** One alert on GET /api/alerts (`alert-normal` is the all-clear placeholder). */
export interface BackendAlert { id: string; type?: string; severity: string; message: string; timestamp: string; active?: boolean }

/** GET /api/v1/system/jobs — each scheduled job's last run and next run (api/job_runs.py). */
export interface JobRun {
  id: string;
  next_run?: string | null;
  scheduled: boolean;
  runs: number;
  outcome?: 'ok' | 'warned' | 'error';
  last_started?: string;
  last_finished?: string;
  last_success?: string;
  last_problem?: string;
  seconds?: number;
  failures_in_row?: number;
  messages?: string[];
}
export interface JobRunsResponse { jobs: JobRun[]; summary: { ok: number; warned: number; error: number; not_run_yet: number }; checked_at: string }

/** GET /api/v1/system/storage — free disk space and the platform's largest stores (api/storage.py). */
export interface StorageResponse {
  level: 'ok' | 'low' | 'critical';
  free_gb: number; total_gb: number; used_pct: number; platform_gb: number;
  warn_below_gb: number; critical_below_gb: number;
  stores: { path: string; bytes: number; mb: number }[];
}
