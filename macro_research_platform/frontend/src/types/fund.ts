import type { OmsOrder } from '@/types/oms';
/**
 * Fund cockpit payloads: NAV and track record (GET /api/v1/fund/overview), risk limits (/api/v1/risk/limits),
 * pre-trade checks, the risk-budget rebalance, the order workflow, the blotter and the model scorecard.
 * Only the fields the cockpit reads are typed.
 */

export interface TrackRecord {
  available: boolean;
  basis?: string;
  label?: string;
  observations: number;
  total_return: number | null;
  annualized_vol: number | null;
  sharpe: number | null;
  sharpe_se_annual?: number | null;
  probabilistic_sharpe?: number | null;
  max_drawdown: number | null;
  longest_drawdown_days?: number | null;
  hit_rate?: number | null;
  method?: string;
  ratio_note?: string;
  history?: { date: string; nav: number }[];
}

/** GET /api/v1/fund/overview. */
export interface FundOverview {
  fund?: { fund_name?: string; base_currency?: string; inception_date?: string; vol_target?: number | null };
  nav: number | null;
  cash: number | null;
  realized_pnl: number | null;
  unrealized_pnl: number | null;
  commissions: number | null;
  exposures?: { gross?: number | null; net?: number | null };
  var95_1d_usd?: number | null;
  factor_exposure_usd?: { equity?: number | null; rates?: number | null; usd?: number | null };
  track_record?: TrackRecord | null;
  /** The model book's pro-forma record before the fund's own history is long enough. */
  proforma?: {
    basis?: string;
    dates?: string[];
    nav?: number[];
    stats?: { available?: boolean; annualized_return?: number | null; annualized_vol?: number | null; max_drawdown?: number | null; sharpe?: number | null; observations?: number };
  } | null;
}

export interface RiskLimit {
  metric: string;
  label: string;
  unit: string;
  value: number | null;
  soft: number;
  hard: number;
  utilization: number | null;
  status: string;
  available: boolean;
  /** Set on a book's own limit (metric "book:<book>:<metric>"). */
  book?: string;
}
/** GET /api/v1/risk/limits. */
export interface RiskLimitsResponse { overall: string; limits: RiskLimit[]; unavailable?: string[]; data_window?: string;
  books?: Record<string, Record<string, number | null>> }
/** GET /api/v1/risk/limits/history: one limit status transition. */
export interface LimitEvent {
  id: number; metric: string; label: string | null; from_status: string | null; to_status: string;
  value: number | null; soft: number | null; hard: number | null; unit: string | null; nav: number | null;
  source: string | null; at: string; ack_by: string | null; ack_at: string | null; ack_note: string | null;
}

/** POST /api/v1/risk/pretrade. */
export interface PretradeCheck {
  decision: string;
  detail?: string;
  reasons: string[];
  trade?: { notional?: number | null; pct_nav?: number | null; quantity?: number | null };
  /** The traded name's volume and position (api/liquidity.py); absent for FX pairs and indices. */
  liquidity?: { symbol: string; avg_daily_volume: number | null; held: number; after: number; participation: number; source: string };
  checks?: { metric: string; after: number | null }[];
}

/** GET /api/v1/portfolio/rebalance?book=…: risk-budget target weights and the orders to reach them. */
export interface RebalancePlan {
  available: boolean;
  reason?: string;
  book: string;
  method: string;
  regime?: string;
  sleeve_nav?: number | null;
  expected_vol?: number | null;
  leverage: number | null;
  gross_capped?: boolean;
  turnover_pct_nav?: number | null;
  est_total_cost?: number | null;
  order_count?: number;
  weights: { symbol: string; name?: string; budget?: number | null; risk_share?: number | null; weight: number }[];
  orders: { symbol: string; side: string; action?: string; quantity: number; notional?: number | null; est_cost?: number | null }[];
}

/** An order in the approve / execute workflow (GET /api/v1/orders → orders). */
export interface FundOrder {
  id: number;
  symbol: string;
  side: string;
  quantity: number;
  book: string;
  state: string;
  notional?: number | null;
  est_cost?: number | null;
  created_by?: string | null;
  approved_by?: string | null;
  action?: string;
  state_history?: { state: string; at?: string; by?: string; note?: string | null }[];
}
export interface OrdersResponse { orders: FundOrder[]; execution_mode?: string }

/** A fill on GET /api/v1/blotter. */
export interface BlotterTrade {
  id: number;
  ts: string;
  symbol: string;
  side: string;
  quantity: number;
  price: number;
  realized_pnl: number;
  position_after?: number | null;
  source?: string;
}
export interface BlotterResponse { trades: BlotterTrade[]; cash?: number | null; realized_pnl?: number | null; commissions?: number | null }

/** An error body from the order endpoints: a message or a structured refusal. */
export interface OrderError { detail?: string | { message?: string; reasons?: string[]; detail?: string } }
/** POST /api/v1/orders. */
export interface OrderSubmitted { order: { id: number }; pretrade: { decision: string; reasons?: string[] } }
/** POST /api/v1/orders/{id}/execute (approve/reject return the order). */
/** `trade` is null until something fills; `oms` is the order-management record (api/routers/fund.execute_order). */
export interface OrderExecuted { trade: { side: string; quantity: number; symbol: string; price: number; source?: string } | null;
  oms?: OmsOrder; execution_mode?: string; warning?: string }

/** GET /api/v1/models/scorecard: live forecast records of the regime, recession and signal models. */
export interface ModelScorecard {
  regime_transition?: {
    method?: string; forecasts?: number; hit_rate?: number | null; naive_persistence_hit_rate?: number | null;
    skill_vs_naive?: number | null; brier?: number | null; verdict?: string;
  };
  recession?: {
    logged_forecasts?: number; resolved?: number; pending?: number; excluded_non_genuine?: number;
    brier?: number | null; next_resolution?: string | null; note?: string;
  };
  signals?: { label: string; independent?: number; hit_rate_independent?: number | null; sharpe?: number | null; p_value?: number | null }[];
}

// ── Portfolio analytics (api/routers/portfolio_analytics.py) ──
// Each response carries `available`; when false only `reason` is set.
interface Availability { available: boolean; reason?: string }

/** GET /api/v1/portfolio/analytics/brinson: Brinson–Fachler attribution vs the fund benchmark. */
export interface BrinsonResponse extends Availability {
  currency?: string;
  benchmark: string;
  benchmark_label?: string;
  portfolio_return: number | null;
  benchmark_return: number | null;
  active_return_bps: number | null;
  ex_post_tracking_error?: number | null;
  information_ratio?: number | null;
  by_sector: { sector: string; allocation: number | null; selection: number | null; interaction: number | null; total_bps: number | null }[];
  benchmark_construction_bps?: number | null;
  effects_bps: Record<'allocation' | 'selection' | 'interaction', number | null>;
  /** Base-currency return split into local + currency + cross (api/handlers/portfolio_analytics.py). */
  currency_attribution?: {
    basis: string; portfolio_local_return: number; benchmark_local_return: number; portfolio_currency_bps: number;
    benchmark_currency_bps: number; net_currency_bps: number; net_cross_bps: number; portfolio_residual_bps: number | null; note: string;
  } | null;
  period: { start: string; end: string; sessions: number };
  method: string;
  limitations: string;
}
/** GET /api/v1/portfolio/analytics/tracking-error. */
export interface TrackingErrorResponse extends Availability {
  benchmark: string;
  ex_ante_tracking_error: number;
  portfolio_beta: number | null;
  invested_net?: number;
  /** The ad-hoc-ticker path names these `invested` / `weights`; the registered-benchmark path `invested_net` / `active_weights`. */
  invested?: number;
  weights?: Record<string, number>;
  /** Symbol → active weight and its share of tracking error. */
  active_weights?: Record<string, number>;
  te_contribution: Record<string, number | null>;
  as_of: string;
  note: string;
}
/** GET /api/v1/portfolio/analytics/liquidity. */
export interface LiquidityResponse extends Availability {
  liquidity_cost_total: number;
  max_days_to_liquidate: number;
  impact_cost_total: number;
  exit_cost_stressed_total: number;
  /** Positions without volume or volatility history: excluded from the stressed total, never costed at zero. */
  positions_without_full_costing: number;
  /** Liquidity-adjusted VaR over the exit horizon; null when book VaR is unavailable. */
  lvar: { confidence: number; method: string; var_1d: number; horizon_days: number; var_over_horizon: number; exit_cost_stressed: number; lvar: number; horizon_rule: string } | null;
  positions: { symbol: string; book: string; market_value: number | null; pct_of_adv: number | null; days_to_liquidate: number | null; spread_bps: number | null; liquidity_cost: number | null;
    impact_bps?: number | null; impact_cost?: number | null; stressed_spread_bps?: number | null; stressed_spread_cost?: number | null; total_exit_cost_stressed?: number | null }[];
  method: string;
}
/** GET /api/v1/portfolio/lots: open tax lots by symbol. */
export interface LotsResponse extends Availability {
  lots: Record<string, { date: string; quantity: number; price: number; holding_days?: number | null; term?: string | null; source: string }[]>;
  method: string;
}
/** GET /api/v1/portfolio/tca: fills against arrival, VWAP proxy and close. */
export interface TcaResponse extends Availability {
  /** `shortfall_usd` is null when a fill lacks FX; `known_shortfall_usd` sums the fills that have it. */
  by_book: Record<string, { fills: number; median_vs_arrival_bps: number | null; avg_vs_arrival_bps?: number | null; shortfall_usd: number | null; known_shortfall_usd: number; incomplete_cost_fills: number }>;
  fills: {
    fill_date: string; book: string; symbol: string; side: string; fill_price: number; currency: string;
    vs_arrival_bps: number | null; vs_vwap_proxy_bps: number | null; vs_close_bps: number | null; shortfall_usd: number | null;
    fx_date?: string | null; arrival_basis?: string | null; vwap_basis?: string | null;
  }[];
  method: string;
}
/** GET /api/v1/portfolio/ideas/performance: how proposed ideas did since. */
export interface IdeasPerformanceResponse extends Availability {
  summary: { ideas: number; with_prices: number; hit_rate: number | null; average_return: number | null };
  ideas: {
    id: number | string; source: string; symbol: string; direction: string; created: string; entry: number | null;
    entry_used: number | null; entry_adjusted?: boolean; entry_vs_market_pct?: number | null; return: number | null;
    status: string; closed_on?: string | null; max_favourable: number | null; max_adverse: number | null;
  }[];
  method: string;
}
/** GET /api/v1/portfolio/news: headlines and filings per holding. */
export interface HoldingNewsResponse extends Availability {
  holdings: Record<string, {
    side: string; topic?: string; average_tone?: number | null; against_position?: boolean;
    headlines: { tone: number; title: string; url?: string; publisher: string; time?: string | null }[];
    filings?: { form?: string; type?: string; date?: string; filed?: string }[];
  }>;
  method: string;
}

// ── Broker link (api/routers/broker.py: /api/v1/broker/ibkr …) ──
export interface IbkrStatus { account_id?: string | null; flex_configured: boolean; gateway_url?: string; gateway?: { reachable?: boolean; authenticated?: boolean } | null; env_keys: string[] }
export interface IbkrSnapshot {
  source: string;
  account_id?: string | null;
  positions: { symbol: string; quantity: number; cost_price?: number | null; mark_price?: number | null; market_value?: number | null; currency?: string; exchange?: string }[];
  cash?: { currency: string; ending_cash: number | null }[];
}
/** One reconciliation row, keyed by account-scoped contract id; `unmapped` rows are ticker-only and list candidate contracts. */
export interface IbkrBreak {
  conid?: string | number | null; ticker: string; platform_symbols?: string[]; broker?: number | null; platform?: number | null; difference?: number | null; status: string;
  broker_symbol?: string | null; exchange?: string | null; currency?: string | null; asset_class?: string | null;
  candidates?: { conid: string | number; broker_symbol?: string | null; exchange?: string | null; currency?: string | null; asset_class?: string | null; broker?: number | null }[];
}
export interface IbkrReconcile { ok: boolean; matched: number; breaks: IbkrBreak[]; rows?: IbkrBreak[]; account_id?: string | null;
  other_account?: { symbol: string; account: string }[]; identity?: string }
export interface IbkrImport { source: string; account_id?: string | null; imported: number; notes?: string[] }

// ── Team positions (api/routers/positions.py: /api/v1/positions …) ──
export interface TeamPosition {
  key: string;
  title: string;
  tier: number;
  base_role: string;
  capabilities: string[];
  panels: string[];
  description: string;
  seats: number;
  holders: string[];
  people?: number;
  created_at?: string;
}
export interface TeamPositionsResponse {
  can_manage: boolean;
  positions: TeamPosition[];
  /** Capability key → label. */
  capabilities: Record<string, string>;
  base_roles: string[];
  tiers: Record<string, string>;
  templates: string[];
}
/** GET /api/v1/positions/me: the caller's position and what it can do. */
export interface MyAccessResponse {
  role: string;
  read_only?: boolean;
  position: { title: string; tier: number; tier_label: string } | null;
  capabilities: Record<string, boolean>;
  capability_labels: Record<string, string>;
}

// ── Trade lifecycle (api/routers/trading.py: /api/v1/trading/lifecycle, /corporate-actions, /fund/nav-series) ──
export interface LifecycleOrder {
  order_id: number;
  symbol: string;
  side: string;
  quantity: number;
  state: string;
  approved_by?: string | null;
  history: { state?: string; by?: string }[];
  pitch?: { id?: number; status?: string; missing?: boolean } | null;
  assessment?: { id?: number; ts?: string; user?: string; verdict?: string; total_bps?: number | null; market_state?: string | null; link?: string; decision_price?: number | null; price_currency?: string } | null;
  /** Aggregated over the OMS executions (api/trade_lifecycle.py): `complete` is false for a partial fill. */
  fill?: { id?: number | null; price: number; source: string; ts: string; quantity?: number | null; commission?: number | null; taxes?: number | null;
    currency?: string | null; requested_quantity?: number | null; complete?: boolean; execution_state?: string; fills?: number } | null;
  tca?: {
    decision_price?: number | null;
    fill_price?: number | null;
    reference_price?: number | null;
    notional_local?: number | null;
    estimate?: { execution_bps?: number | null; explicit_bps?: number | null; total_bps?: number | null } | null;
    actual: { delay_bps: number | null; execution_bps: number | null; cross_bps?: number | null; explicit_bps: number | null; implementation_shortfall_bps: number | null };
    actual_minus_estimate_bps?: { execution?: number | null; explicit?: number | null } | null;
    note?: string;
    note_impact?: string;
    note_fx?: string;
  } | null;
}
export interface LifecycleResponse {
  summary: { orders: number; executed: number; with_assessment: number; with_pitch: number; avg_estimated_bps: number | null; avg_shortfall_bps: number | null };
  orders: LifecycleOrder[];
  method: string;
}
export interface CorporateActionsResponse {
  pending: { book: string; symbol: string; ex_date: string; ratio: number; quantity: number; reason?: string; needs_review?: boolean }[];
  applied: { id: number; book: string; symbol: string; ex_date: string; ratio: number; how?: string; quantity_before: number; quantity_after: number; avg_cost_before: number | null; avg_cost_after: number | null; applied_by: string; applied_at: string }[];
  method?: string;
}
export interface NavSeriesResponse { series: { currency: string; start: string; end: string; snapshots: number; current: boolean }[] }

// ── Trade workflow (api/routers/portfolio*.py: /portfolio/what-if, /portfolio/trade-ideas, /portfolio/generate-ideas) ──
interface BookSnapshot { summary?: { gross_exposure?: number | null; net_exposure?: number | null }; var_95_1d: number | null }
/** POST /api/v1/portfolio/what-if: the book before and after a proposed trade, with vol-based sizing. */
export interface PortfolioWhatIf {
  available: boolean;
  reason?: string;
  proposed: { symbol: string; quantity: number; price: number | null; notional: number | null };
  before: BookSnapshot;
  after: BookSnapshot;
  /** Change after − before (var_95_1d, gross_exposure, net_exposure). */
  delta: Record<string, number | null>;
  sizing?: { daily_vol: number; max_notional: number | null; suggested_shares: number | null } | null;
}
export interface DeskTradeIdea { id: number; symbol: string; direction: string; conviction: string; thesis: string; state: string }
/** GET /api/v1/portfolio/generate-ideas: regime-driven candidate trades. */
export interface GeneratedIdeas {
  available: boolean;
  reason?: string;
  regime?: string;
  book?: string;
  ideas: { kind: string; factor?: string; proxy: string; direction: string; rationale: string }[];
}
