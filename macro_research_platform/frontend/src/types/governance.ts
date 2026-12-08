/**
 * Fund governance (api/routers/governance.py, api/governance.py): settings and risk policy, the model gate process,
 * approved instruments, controls (halts, incidents, reconciliations), the monthly pack, track record, due
 * diligence, budget, milestones, data-source licences and break-even costs. Typed from what the governance page
 * reads; the endpoints require a signed-in user.
 */

export interface RiskPolicy {
  allow_short: boolean;
  daily_loss_pause: number | null;
  max_gross_leverage: number | null;
  max_model_risk_share: number | null;
  max_order_pct_nav: number | null;
  max_price_age_days: number | null;
  max_theme_risk_share: number | null;
  price_band: number | null;
  strategy_dd_review: number | null;
  strategy_dd_suspend: number | null;
}

export interface GovernanceSettings {
  enabled: boolean;
  fund_name: string;
  stage_label: string;
  base_currency?: string;
  capital?: number | null;
  capital_basis?: string;
  mandate_text?: string;
  require_approved_model?: boolean;
  risk_policy: RiskPolicy;
}

/** A model gate (G0 … G5): who signs it off and what evidence it needs. */
export interface ModelGate { name: string; authority: string; evidence: string[] }

/** GET /api/v1/governance. */
export interface GovernanceState {
  label: string;
  settings: GovernanceSettings;
  halt: { kind: string; reason: string; started_at: string; incident_id?: number | null } | null;
  open_incidents: number;
  gates: Record<string, ModelGate | undefined>;
  /** Sleeve key → label. */
  sleeves: Record<string, string | undefined>;
  /** Gate → the roles whose distinct sign-offs it needs. */
  gate_signoffs: Record<string, string[]>;
}

/** GET /api/v1/governance/scorecard: the fund's institutional-readiness scorecard. */
export interface GovernanceScorecard {
  organisation: {
    budget: { spent: number; total: number };
    done?: number;
    milestones?: number;
    signed_off?: number;
    incidents_open: number;
    kill_switch_tests: number;
  };
  research: { models: number; approved_to_rejected: string | number | null };
  trading_and_risk: { cost_vs_estimate_bps: number | null; limit_exceptions: number; max_drawdown_pct: number | null; reconciliation_rate: number | null };
  data: { sources: number; unreviewed: number; not_allowed_or_restricted: number };
  commercial: { note: string };
}

export interface ModelEvent { id: number; ts: string; user: string; role: string; action: string; gate_from?: string | null; gate_to?: string | null; note?: string | null; evidence?: { facts?: Record<string, unknown> } | null; g?: string }
/** A governed model (GET /api/v1/governance/models/{id}; the list returns the summary fields). */
export interface GovernedModel {
  id: number;
  name: string;
  version: number;
  sleeve: string;
  book: string;
  owner: string;
  gate: string;
  status: string;
  next_gate?: string | null;
  mechanism?: string;
  target_variable?: string;
  null_hypothesis?: string;
  dataset?: string;
  horizon?: string;
  allocation?: number | null;
  max_loss_budget?: number | null;
  retirement_criterion?: string;
  pending_signoffs: { user: string; role: string }[];
  events: ModelEvent[];
}
/** GET /api/v1/governance/models/{id}/shadow: the shadow deployment's live record against its backtest. */
export interface ModelShadow {
  available: boolean;
  reason?: string;
  active?: boolean;
  ready?: boolean;
  name?: string;
  deployment_id?: number;
  deployed_at?: string;
  sessions?: number;
  min_sessions?: number;
  live?: { return: number | null; vol: number | null; sharpe: number | null; max_drawdown: number | null } | null;
  /** Set whenever the model has a deployment. */
  backtest: { cagr: number | null; vol: number | null; sharpe: number | null };
  drift_flags?: string[];
}
/** GET /api/v1/governance/models/{id}/g1-report: data checks for the G1 gate. */
export interface G1DataReport {
  overall: string;
  generated_at: string;
  note?: string;
  evidence: Record<string, string> & { Coverage?: string };
  series: {
    symbol: string; role: string; status: string; first: string | null; last: string | null; known_at?: string | null; coverage_pct: number | null;
    issues?: string[]; warnings?: string[]; large_moves: { date: string; return_pct: number }[];
  }[];
}

export interface ApprovedInstrument { symbol: string; name: string; asset_class: string; theme: string; status: string; tradable: boolean; approved_by?: string | null; note?: string | null }

export interface GovernanceControls {
  halt: { kind: string; reason: string; incident_id?: number | null } | null;
  incidents: { id: number; ts: string; kind: string; description: string; status: string; fix?: string | null; fixed_by?: string | null; signed_off_by?: string | null }[];
  reconciliations: { id: number; ts: string; ok: boolean; checked: number; breaks: unknown[]; run_by: string; notes?: string }[];
}

/** One month's pack (GET /api/v1/governance/report/monthly). */
export interface MonthlyPack {
  month: string;
  label: string;
  stage: string;
  currency: string;
  generated_at: string;
  returns: {
    nav_start: number | null; nav_end: number | null; month_return: number | null; cumulative_return: number | null; series_start?: string;
    /** Date → external flow. */
    cash_flows: Record<string, number>; realised_pnl: number | null; unrealised_pnl: number | null;
    trading_costs: { commission: number | null; taxes: number | null };
    benchmark?: { code: string; month_return: number | null; active_return: number | null } | null;
  };
  risk: {
    gross: number | null; net: number | null; volatility_ann: number | null; max_drawdown_to_date: number | null;
    halts: unknown[]; incidents: unknown[]; limit_exceptions: unknown[];
    stress?: { note?: string; scenarios?: { id: string; label: string; kind: string; start?: string; end?: string; pnl: number | null; pnl_pct_gross: number | null; coverage?: number | null; result?: string }[] } | null;
  };
  attribution: Record<'by_sleeve' | 'by_instrument', Record<string, { pnl?: number | null; realised: number | null; costs: number | null; fills?: number; unrealised_change?: number | null; unrealised_now?: number | null }>> & {
    by_regime: Record<string, { days: number; return_pct: number | null }>;
    note?: string;
  };
  implementation: { fills: number; not_filled: number; rejected_orders: number; signal_to_fill_hours_median: number | null; slippage_bps_avg: number | null };
  validation: { clean: boolean; breaks: number; reconciliations: number; conventions: string };
  research_changes: { ts: string; model: string; action: string; gate?: string | null; by: string }[];
}

export interface TrackRecordResponse {
  label: string;
  stage: string;
  currency: string;
  inception: string | null;
  as_of: string | null;
  stats: {
    months: number; cumulative_pct: number | null; return_ann_pct: number | null; volatility_ann_pct: number | null; sharpe_ann: number | null;
    max_drawdown_pct: number | null; best_month_pct: number | null; worst_month_pct: number | null; positive_months_pct: number | null;
  };
  /** months: '01' … '12' → return (%). `partial` marks an incomplete year. */
  years: { year: number | string; months: Record<string, number | null>; total: number; partial?: boolean }[];
  notes: string[];
  archived_packs: string[];
}

export interface DdqResponse {
  label: string;
  stage: string;
  generated_at: string;
  counts: Record<string, number>;
  answers: { section: string; question: string; answer: string; source: string; status: string }[];
  note: string;
}
export interface BackupStatus {
  last: { day: string; ok: boolean; files: string[] } | null;
  kept_days: string[];
  off_disk: boolean | string | null;
  restore_tested: { ok: boolean; time: string } | null;
  note: string;
}

export interface BudgetResponse {
  total_budget: number;
  total_spent: number;
  variance: number;
  lines: { id: number | string; category: string; amount: number; spent: number; remaining: number; currency?: string; outcome?: string | null }[];
  expenses: { id: number; date: string; category: string; description: string; amount: number; currency: string; recorded_by: string; approved_by?: string | null }[];
}

export interface Milestone { id: number | string; period: string; output: string; plan?: string; acceptance: string; owner: string; status: string; evidence?: string | null; signed_off_by?: string | null }

export interface DataSourceLicence {
  name: string;
  provider: string;
  type: string;
  type_note?: string;
  feeds: string;
  url?: string;
  status: string;
  terms_reference?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  note?: string | null;
}
export interface DataSourcesResponse { sources: DataSourceLicence[]; types: Record<string, string>; note: string }

/** GET /api/v1/governance/break-even?costs=…: the gross return each cost level needs. */
export interface BreakEvenResponse { formula: string; note: string; thresholds: ({ cost: number } & Record<string, number>)[] }

/** GET /api/v1/positions/me (as the governance page reads it). */
export interface GovernanceMe { position: { title: string; tier: number } | null; capabilities?: Record<string, boolean> }
