/**
 * GET /api/v1/mkt/dcf/{symbol} — the valuation model (api/routers/marketdata.py → marketdata valuation engine).
 * One payload shape serves three models: FCFF at WACC ('fcff'), excess return for banks and insurers
 * ('excess_return') and the dividend discount model ('ddm'); model-specific fields are optional.
 */

export type ValuationModel = 'fcff' | 'excess_return' | 'ddm';

export interface RiskComponents {
  risk_free: number;
  market_risk_premium: number;
  country_risk_premium: number;
  governance_risk_premium: number;
  systematic_premium: number;
  cost_of_equity_model: number;
  cost_of_equity: number;
  erp: number;
  formula: string;
}

/** The discount-rate build-up (FCFF and excess-return models). */
export interface Wacc {
  wacc: number;
  cost_of_equity: number;
  cost_of_equity_model?: number;
  ke_floored?: boolean;
  ke_method?: string;
  building_blocks?: unknown;
  risk_components?: RiskComponents;
  market_risk_premium?: number;
  country_risk_premium?: number;
  governance_risk_premium?: number;
  cost_of_debt_after_tax: number | null;
  beta: number;
  erp: number;
  risk_free: number;
  weight_equity: number;
  weight_debt: number;
}

/** The company's inputs: financials, market data and the sources of each default. */
export interface DcfInputs {
  symbol: string;
  name: string;
  currency: string | null;
  price_currency: string | null;
  price: number;
  country: string | null;
  revenue: number;
  ebit: number;
  pretax_income: number | null;
  income_tax: number | null;
  interest_expense: number | null;
  sbc: number | null;
  dna: number | null;
  capex: number | null;
  operating_cash_flow: number | null;
  cash: number | null;
  debt: number | null;
  leases: number | null;
  minority_interest: number | null;
  equity_book: number | null;
  as_of: string | null;
  source: string;
  shares: number;
  market_cap: number | null;
  beta_raw: number | null;
  beta_regression: number | null;
  beta: number;
  beta_source: string;
  risk_free: number;
  risk_free_source: string;
  risk_free_matched?: boolean;
  risk_free_basis?: string;
  debt_source: string;
  industry: string | null;
  is_financial: boolean;
  tax_effective: number | null;
  tax_marginal: number | null;
  tax_reference?: unknown;
  tax_marginal_source?: string;
  cost_of_debt: number | null;
  sales_to_capital: number | null;
  invested_capital: number | null;
  growth: number | null;
  analyst_view_note?: string;
  growth_source: string;
  margin: number | null;
  net_capex_to_revenue: number | null;
  roic: number | null;
  erp_implied?: number;
  erp_implied_source?: string;
  erp_implied_as_of?: string;
  erp_implied_fallback?: boolean;
  erp_mature?: number;
  erp_source: string;
  erp_basis?: string;
  /** Set when the ERP override already includes country risk. */
  erp_is_total_override?: boolean;
  country_risk_premium: number | null;
  country_rating: string | null;
  country_risk_available?: boolean;
  country_risk_source?: string;
  governance_risk_premium?: number;
  erp: number;
  captive_finance_receivables: number | null;
  debt_total: number | null;
  investments: number | null;
  net_income: number | null;
  payout_ratio: number | null;
  industry_benchmark?: unknown;
  market_cap_fin_ccy?: number;
  sales_to_capital_firm?: number | null;
  sales_to_capital_source?: string;
  margin_history?: unknown[];
  roic_history?: unknown[];
  target_margin_default?: number;
  target_margin_source?: string;
  cyclical?: boolean;
  growth_y1?: number | null;
  cashflow_evidence?: unknown;
  discount_override?: boolean;
  margin_basis_note?: string;
  tax_source?: string;
  statement_currency?: string | null;
  statement_currency_verified?: boolean;
  working_capital_to_sales?: number | null;
  working_capital_source?: string;
  /** Read by the valuation hub; the current feed does not send it. */
  price_date?: string;
}

interface AssumptionsBase {
  years: number;
  terminal_growth: number;
}
/** FCFF assumptions. */
export interface FcffAssumptions extends AssumptionsBase {
  /** 'three_stage' fades growth over `fade_years`. */
  method?: string;
  fade_years?: number;
  working_capital_ratio?: number | null;
  growth: number;
  growth_y1?: number;
  margin_now: number;
  target_margin: number;
  sales_to_capital: number;
  ronic: number;
  discount: number;
  discount_terminal: number;
  beta_terminal: number | null;
  tax_now: number;
  tax_terminal: number;
  mid_year: boolean;
  include_leases: boolean;
  roic_now: number | null;
}
/** Excess-return (banks and insurers) assumptions. */
export interface ExcessReturnAssumptions extends AssumptionsBase {
  working_capital_ratio?: number | null;
  roe_now: number;
  roe_terminal: number;
  payout_now: number;
  payout_terminal: number;
  cost_of_equity: number;
  beta: number;
  erp: number;
  risk_free: number;
}
/** Dividend-discount assumptions. */
export interface DdmAssumptions extends AssumptionsBase {
  growth: number;
  growth_source: string;
  high_years: number;
  terminal_growth_cap: number;
  cost_of_equity: number;
  cost_of_equity_terminal: number;
  cost_of_equity_model: number;
  beta: number;
  erp: number;
  risk_free: number;
  cashflow_currency: string;
  payout_now: number | null;
  payout_terminal: number | null;
  roe_now: number | null;
  roe_terminal: number | null;
}

export interface FcffProjectionRow {
  year: number;
  stage: string;
  growth: number;
  revenue: number;
  margin: number;
  ebit: number;
  tax_rate: number;
  nopat: number;
  reinvestment: number;
  fcff: number;
  discount_rate: number;
  discount_factor: number;
  pv: number;
}
export interface ExcessReturnProjectionRow {
  year: number;
  roe: number;
  book_value_start: number;
  net_income: number;
  payout: number;
  dividends: number;
  excess_return: number;
  discount_factor: number;
  pv: number;
  book_growth: number;
}
export interface DdmProjectionRow {
  year: number;
  growth: number;
  eps: number;
  payout: number;
  dividend: number;
  cost_of_equity: number;
  discount_factor: number;
  pv: number;
}

interface ValuationBase {
  per_share: number | null;
  price: number | null;
  upside: number | null;
  pv_terminal: number;
  terminal_value: number;
  terminal_share: number | null;
  checks: string[];
}
export interface FcffValuation extends ValuationBase {
  _model_archive?: {id?: string};
  model: 'fcff';
  base_per_share?: number | null;
  per_share_reporting_ccy: number | null;
  equity_value: number;
  equity_negative: boolean;
  enterprise_value: number;
  pv_explicit: number;
  terminal_fcff: number;
  terminal_reinvestment_rate: number;
  implied_ev_ebit_exit: number | null;
  net_debt: number;
  method: string;
  moat?: Moat | null;
  assumptions: FcffAssumptions;
  wacc: Wacc;
  projection: FcffProjectionRow[];
}
export interface ExcessReturnValuation extends ValuationBase {
  model: 'excess_return';
  per_share_reporting_ccy: number | null;
  equity_value: number;
  equity_negative: boolean;
  book_value: number;
  pv_excess: number;
  price_to_book_implied: number | null;
  assumptions: ExcessReturnAssumptions;
  wacc?: Wacc;
  projection: ExcessReturnProjectionRow[];
}
/** The dividend model — the selected model when model='ddm', otherwise reported alongside as `ddm`. */
export interface DdmValuation extends ValuationBase {
  model: 'ddm';
  implied_growth: number | null;
  dps: number;
  dividend_yield: number;
  pv_dividends: number;
  variant: string;
  dividend_history: { year: number; dps: number }[];
  dividend_cagr_5y: number | null;
  assumptions: DdmAssumptions;
  projection: DdmProjectionRow[];
}
export type DcfValuation = FcffValuation | ExcessReturnValuation | DdmValuation;

/** FCFF grids: WACC × terminal growth, and target margin × growth. */
export interface FcffSensitivity {
  /** How the discount-rate axis is defined (nominal WACC basis). */
  discount_basis?: string;
  discount_rates: number[];
  terminal_growth: number[];
  per_share: (number | null)[][];
  target_margins: number[];
  growth_rates: number[];
  per_share_growth_margin: (number | null)[][];
}
/** Excess-return grid: cost of equity × stable ROE. */
export interface ExcessReturnSensitivity {
  costs_of_equity: number[];
  terminal_roes: number[];
  per_share: (number | null)[][];
}
/** DDM grid: cost of equity × stable dividend growth. */
export interface DdmSensitivity {
  rows_label: string;
  cols_label: string;
  rows: number[];
  cols: number[];
  grid: (number | null)[][];
}

/** Expected price path: the price earns its cost of equity while closing the gap to the model value. */
export interface PriceOutlookData {
  path: { date: string }[];
  horizons?: unknown[];
  volatility: number;
  drift: number;
  half_life_years: number | null;
  value: number | null;
  price: number;
  cost_of_equity: number;
  dividend_yield: number;
  gap_closed_12m?: number;
  analyst_target: number | null;
  analysts: number | null;
  analyst_low: number | null;
  analyst_high: number | null;
  note?: string;
}

/** What today's price requires: reverse-DCF growth and margin, and rate stress. */
export interface DcfExpectations {
  price: number;
  currency: string | null;
  cashflow_currency: string | null;
  country: string | null;
  risk_basis: string;
  risk_free: number;
  erp: number;
  market_implied_mature_erp: number | null;
  market_implied_source: string | null;
  market_implied_as_of: string | null;
  normalized_mature_erp: number;
  implied_growth: number | null;
  implied_growth_normalized: number | null;
  selected_growth: number;
  growth_gap: number | null;
  implied_margin: number | null;
  selected_margin: number;
  terminal_share: number | null;
  currency_growth_ceiling: number;
  grid?: { growth: number; margin: number; per_share: number | null; upside: number | null; error?: string }[];
  rate_stress?: { rate_increase: number; discount?: number; per_share: number | null; change_vs_base: number | null; error?: string }[];
  findings?: string[];
  expectations_frontier?: { target_margin: number; implied_growth: number; per_share: number; revenue_final: number; reinvestment_explicit: number; price_residual: number }[];
  method: string;
}

/** The probability-weighted bear / base / bull matrix. */
export interface AnalystScenariosData {
  profile?: { profile?: string; basis?: string };
  risk?: Partial<Wacc> & { ke_floored?: boolean; ke_method?: string; beta?: number };
  matrix?: {
    scenario: string;
    probability: number;
    growth: number;
    wacc: number;
    terminal_wacc: number;
    per_share: number | null;
    enterprise_value: number | null;
    equity_negative: boolean;
    weighted_value: number | null;
    upside: number | null;
    error: string | null;
  }[];
  expected_value: number | null;
  expected_upside: number | null;
  complete_probability_mass: boolean;
  reverse_revenue_growth: number | null;
  reverse_fixed_cashflow_wacc: number | null;
  cashflow_currency: string;
  quote_currency: string;
  forecast_years: number;
  scenario_shifts?: Record<string, { growth: number; margin: number; wacc: number }>;
  note: string;
}

/** The local market's tax, risk-free and growth-ceiling assumptions. */
export interface MarketContext {
  country?: string | null;
  covered_developed_market?: boolean;
  registry_currency?: string | null;
  region?: string | null;
  cashflow_currency?: string | null;
  risk_free_source?: string | null;
  risk_free_basis?: unknown;
  country_risk_source?: string | null;
  country_risk_premium?: number | null;
  governance_risk_premium?: number | null;
  marginal_tax?: number | null;
  tax_source?: string | null;
  tax_reference?: unknown;
  terminal_growth_ceiling?: number | null;
  local_rate_series?: unknown;
  notes?: string[];
  classification_source?: string;
  classification_as_of?: string;
  method?: string;
}

export interface CashflowEvidence {
  status: string;
  reason?: string;
  source?: string;
  as_of?: string;
  period?: string;
  revenue?: number;
  capex?: number;
  dna?: number;
  working_capital_cash?: number;
  sbc?: number | null;
  cfo?: number;
  acquisitions_cash?: number | null;
  working_capital_investment?: number;
  net_capex?: number;
  reinvestment?: number;
  currency?: string;
  nopat?: number;
  observed_fcff?: number;
  cash_after_capex_and_sbc?: number | null;
  working_capital_forecast_ratio?: number;
  working_capital_basis?: string;
  working_capital_history_years?: number;
  working_capital_to_sales?: number;
  working_capital_forecast_basis?: string;
  note?: string;
}

/** The audit trail: every forecast step, the discount build-up and the equity bridge. */
export interface CalculationDetails {
  asset_references: { metric: string; source: string; per_share: number | null; currency: string; as_of: string; published_at?: string; age_days: number; stale: boolean; price_to_reported_assets?: number | null; note?: string }[];
  /** A curated issuer fact applied to the inputs (api/marketdata/dcf_fundamentals.py). */
  issuer_adjustment: ({ source: string; as_of: string; provider_ebit?: number | null; provider_source?: string } & Record<string, unknown>) | null;
  cashflow: CashflowEvidence | null;
  forecast_steps: {
    year: number;
    revenue: number;
    ebit: number;
    modeled_tax: number;
    nopat: number;
    reinvestment: number;
    fcff: number;
    discount_factor: number;
    present_value: number;
    incremental_return: number | null;
  }[];
  discount: Wacc | null;
  equity_bridge: {
    enterprise_value: number;
    debt: number;
    cash: number;
    investments: number;
    minority_interest: number;
    equity_value: number;
    captive_finance_excluded: number | null;
  } | null;
  cash_earnings_gap_to_sales: number | null;
  cash_conversion: number | null;
  maximum_cumulative_operating_deficit: number | null;
  funding_gap_after_cash: number | null;
  checks: string[];
  status: string;
  note: string;
}

interface DcfCommon {
  valuation_research?: { method: string; basis: string; source: string; measures: {label: string; value: number | null; unit: string}[] };
  recommended: ValuationModel;
  method: string;
  inputs: DcfInputs;
  market_implied_growth?: number | null;
  analyst_comparison?: { base: number | null; impact: {growth: number; margin: number} | null; growth_override: boolean; margin_override: boolean } | null;
  /** Analysts' 12-month price targets voted across panels (Yahoo, FMP), with the rating mix and recent changes. */
  street?: StreetView | null;
  market_implied_growth_bound?: 'below' | 'above' | null;
  market_implied_discount?: number | null;
  market_implied_roe?: number | null;
  ddm: DdmValuation | null;
  /** Why the requested model was replaced by another. */
  fallback_reason?: string | null;
  market_views?: MarketViews;
  expectations?: DcfExpectations;
  analyst_scenarios?: AnalystScenariosData;
  market_context?: MarketContext;
  calculation_details?: CalculationDetails;
  research_status?: { eligible: boolean; status: string; reasons: string[]; note: string };
  outlook: PriceOutlookData | null;
  uncertainty?: { rating: string; buy_below: number; sell_above: number; volatility: number };
}
export type FcffDcfResponse = DcfCommon & { model: 'fcff'; valuation: FcffValuation; sensitivity: FcffSensitivity };
export type ExcessReturnDcfResponse = DcfCommon & { model: 'excess_return'; valuation: ExcessReturnValuation; sensitivity: ExcessReturnSensitivity };
export type DdmDcfResponse = DcfCommon & { model: 'ddm'; valuation: DdmValuation; sensitivity: DdmSensitivity };
export type DcfResponse = FcffDcfResponse | ExcessReturnDcfResponse | DdmDcfResponse;

/** Competitive advantage rating from return-on-capital history (api/marketdata/dcf.py). */
export interface Moat { rating: string; fade_years: number; basis: string }

export interface MarketScenario { error?: string; per_share: number | null; terminal_share: number | null; assumptions: Record<string, string | number | boolean | null>; checks: string[]; cost_of_debt: number; erp: number }
export interface MarketView { mature_erp: number; scenarios: Record<string, MarketScenario>; range: { low: number; high: number } | null }
/** The same company valued at fundamental and at current-market risk premiums. */
export interface MarketViews {
  model: string;
  country_risk: { premium: number; basis: string; weights: unknown };
  suitability: { status: string; reasons: string[]; note: string; statement_date: string | null; statement_basis: string };
  fundamental: MarketView;
  current_market: MarketView;
  scenario_shifts: Record<string, Record<string, number>>;
  note: string;
}

/** Every model's valuation fields, optional: for views that read whichever fields the selected model returned. */
export type AnyValuation = Partial<Omit<FcffValuation, 'model' | 'assumptions' | 'projection'> & Omit<ExcessReturnValuation, 'model' | 'assumptions' | 'projection' | 'wacc'> & Omit<DdmValuation, 'model' | 'assumptions' | 'projection'>> & {
  model: ValuationModel;
  per_share: number | null;
  assumptions: Partial<FcffAssumptions & ExcessReturnAssumptions & DdmAssumptions>;
  projection: (FcffProjectionRow | ExcessReturnProjectionRow | DdmProjectionRow)[];
};
/** The DCF payload read model-agnostically (the valuation hub). */
export type AnyDcfResponse = DcfCommon & {
  model: ValuationModel;
  valuation: AnyValuation;
  sensitivity: Partial<FcffSensitivity & ExcessReturnSensitivity & DdmSensitivity>;
};

/** A bounded root-finder result (api/marketdata/dcf_scenarios.py solve_bounded). */
export interface SolvedRoot {
  value: number | null;
  status: 'solved' | 'multiple_roots' | 'no_root_in_bounds';
  roots: number[];
  bounds: [number, number];
  residual: number | null;
  search: string;
}
/** POST /mkt/dcf-scenarios — an analyst's own FCFF scenarios, probability-weighted, with the reverse DCF. */
export interface DcfScenarioResult {
  risk: Partial<RiskComponents> & { wacc?: number; cost_of_equity?: number };
  applied_base_wacc: number;
  wacc_override: number | null;
  matrix: {
    scenario: string;
    probability: number;
    fcf_growth?: number;
    wacc?: number;
    per_share: number | null;
    enterprise_value?: number;
    equity_value?: number;
    terminal_share?: number;
    weighted_value: number | null;
    upside?: number;
    status: string;
  }[];
  expected_value: number | null;
  expected_upside: number | null;
  complete_probability_mass: boolean;
  reverse: { implied_fcf_cagr: SolvedRoot; implied_wacc: SolvedRoot; implied_terminal_growth: SolvedRoot; forecast_years: number; interpretation: string };
  /** The regional profile applied, if any. */
  profile: { profile: string; country_risk_premium: number; governance_risk_premium: number; reference_wacc_band?: [number, number]; basis: string; note?: string } | null;
  note: string;
}

export interface StreetVote { source: string; value: number; analysts: number | null; weight: number; note: string; kept: boolean }
export interface StreetView {
  target: number; votes: StreetVote[]; agreement: string; low: number | null; high: number | null; analysts: number | null;
  rating: string | null; rating_mean: number | null; rating_mix: { buy: number; hold: number; sell: number; label: string | null; source: string } | null;
  recent_changes: { date: string; firm: string; from: string; to: string; action: string }[];
  upside_to_target: number | null; model_vs_target: number | null; model_position?: string; note: string;
  /** Which way analysts are moving their EPS forecasts (Yahoo's EPS trend and revision counts). */
  revisions?: StreetRevisions;
}
export interface RevisionRow { eps: number | null; change_30d: number | null; change_90d: number | null; up_30d: number | null; down_30d: number | null; breadth_30d: number | null }
export interface StreetRevisions { this_year?: RevisionRow; next_year?: RevisionRow; direction: 'rising' | 'falling' | 'stable'; basis: string }
