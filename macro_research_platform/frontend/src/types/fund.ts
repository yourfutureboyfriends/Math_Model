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
}
/** GET /api/v1/risk/limits. */
export interface RiskLimitsResponse { overall: string; limits: RiskLimit[] }

/** POST /api/v1/risk/pretrade. */
export interface PretradeCheck {
  decision: string;
  detail?: string;
  reasons: string[];
  trade?: { notional?: number | null; pct_nav?: number | null };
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
export interface OrderExecuted { trade: { side: string; quantity: number; symbol: string; price: number; source?: string } }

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
  period: { start: string; end: string; sessions: number };
  method: string;
  limitations: string;
}
/** GET /api/v1/portfolio/analytics/tracking-error. */
export interface TrackingErrorResponse extends Availability {
  benchmark: string;
  ex_ante_tracking_error: number;
  portfolio_beta: number | null;
  invested_net: number;
  /** Symbol → active weight and its share of tracking error. */
  active_weights: Record<string, number>;
  te_contribution: Record<string, number | null>;
  as_of: string;
  note: string;
}
/** GET /api/v1/portfolio/analytics/liquidity. */
export interface LiquidityResponse extends Availability {
  liquidity_cost_total: number;
  max_days_to_liquidate: number;
  positions: { symbol: string; book: string; market_value: number | null; pct_of_adv: number | null; days_to_liquidate: number | null; spread_bps: number | null; liquidity_cost: number | null }[];
  method: string;
}
/** GET /api/v1/portfolio/lots: open tax lots by symbol. */
export interface LotsResponse extends Availability {
  lots: Record<string, { date: string; quantity: number; price: number; holding_days?: number | null; term?: string | null; source: string }[]>;
  method: string;
}
/** GET /api/v1/portfolio/tca: fills against arrival, VWAP proxy and close. */
export interface TcaResponse extends Availability {
  by_book: Record<string, { fills: number; median_vs_arrival_bps: number | null; shortfall_usd: number | null }>;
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
