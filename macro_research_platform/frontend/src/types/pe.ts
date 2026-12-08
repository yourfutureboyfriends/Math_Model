/**
 * Private-equity payloads (api/routers/pe.py → /api/v1/pe/…; api/pe/lbo.py, underwriting.py, deals.py, fundmath.py,
 * comps.py, market.py, opportunities.py). The LBO shapes come from a local run of lbo.default_inputs()/analyse().
 */

export interface LboTranche {
  name: string;
  kind: string;
  multiple: number;
  floating: boolean;
  spread?: number;
  floor?: number;
  coupon?: number;
  amort_pct: number;
  tenor: number;
  sweep: boolean;
  pik?: boolean;
}
export interface ScenarioShift { growth: number; margin: number; exit_multiple: number }
export interface EbitdaAdjustment { label: string; amount: number; source: string; approved?: boolean }
/** The LBO input set (GET /pe/defaults → inputs). Optional fields are advanced settings the engine defaults. */
export interface LboInputs {
  name: string;
  currency: string;
  symbol: string | null;
  revenue: number;
  ebitda: number;
  cash: number;
  debt: number;
  entry_multiple: number;
  transaction_fee_pct: number;
  financing_fee_pct: number;
  min_cash: number;
  rollover_equity: number;
  base_rate: number;
  base_rate_path: number[] | null;
  tranches: LboTranche[];
  revolver: { commitment: number; spread: number; commitment_fee: number; drawn_at_close: number; tenor?: number | null };
  sweep_pct: number;
  interest_on: string;
  years: number;
  revenue_growth: number | number[];
  ebitda_margin: number | number[];
  dna_pct: number;
  capex_pct: number;
  nwc_pct: number;
  tax_rate: number;
  interest_cap_pct: number;
  cases: { upside: ScenarioShift; downside: ScenarioShift };
  case_weights: { base: number; upside: number; downside: number };
  exit_year: number;
  exit_multiple: number | null;
  exit_fee_pct: number;
  mip_pct: number;
  hurdle_irr: number;
  covenants: { max_net_leverage: number | null; step_down: number; min_interest_cover: number };
  // advanced / optional
  ebitda_adjustments?: EbitdaAdjustment[];
  apply_adjustments_to_plan?: boolean;
  diligence?: Record<string, boolean>;
  tax_profile?: string;
  tax_adjustment?: number;
  interest_cap_basis?: string;
  interest_deduction_floor?: number;
  interest_income?: number;
  annual_nol_limit?: number | null;
  nol_utilization_pct?: number;
  opening_nol?: number;
  opening_disallowed_interest?: number;
  quarterly_cash_weights?: number[];
  quarterly_debt_weights?: number[];
  price?: number;
  shares?: number;
}

/** One projected year of the debt schedule; `balances` and `rates` are keyed by tranche name. */
export interface LboYear {
  year: number;
  revenue: number;
  growth: number;
  ebitda: number;
  margin: number;
  dna: number;
  ebit: number;
  capex: number;
  change_nwc: number;
  cash_interest: number;
  pik_interest: number;
  fee_amortisation: number;
  interest_deductible: number;
  interest_income: number;
  interest_disallowed_cf: number;
  tax_adjustment: number;
  nol_used: number;
  nol_balance: number;
  taxable_income: number;
  tax: number;
  net_income: number;
  fcf: number;
  mandatory: number;
  revolver_maturity: number;
  sweep: number;
  revolver_draw: number;
  revolver_repay: number;
  revolver: number;
  liquidity_gap: number;
  cash: number;
  balances: Record<string, number>;
  rates: Record<string, number>;
  base_rate: number;
  debt: number;
  net_debt: number;
  senior_debt: number;
  leverage: number;
  net_leverage: number;
  senior_leverage: number;
  interest_cover: number;
  fccr: number;
  fcf_to_debt: number;
}

/** One case (base / upside / downside) of the LBO. */
export interface LboCase {
  case: string;
  currency: string;
  years: number;
  exit_year: number;
  ebitda_bridge: { reported: number; accepted_adjustments: number; underwritten: number; items: unknown[]; plan_adjusted: boolean };
  calculation_checks: { interest_converged: boolean; interest_iterations: number; funded_through_exit: boolean; eligible_for_hurdle: boolean; seasonal_funded: boolean };
  entry: { ev: number; multiple: number; ebitda: number; revenue: number; net_debt_close: number; leverage_close: number; net_leverage_close: number; equity_pct: number };
  sources: Record<string, number>;
  uses: Record<string, number>;
  total_uses: number;
  debt_raised: number;
  sponsor_equity: number;
  rollover_equity: number;
  tranches: (LboTranche & { amount: number; spread: number | null; coupon: number | null; pik: boolean })[];
  schedule: LboYear[];
  exit: { year: number; multiple: number; ebitda: number; ev: number; net_debt: number; fees: number; equity_gross: number; mip: number; equity_net: number };
  returns: { sponsor_irr: number | null; moic: number; sponsor_proceeds: number; flows: number[]; hurdle_irr: number; clears_hurdle: boolean;
    /** Set when equity is wiped out (IRR −100%); `timing` states the annual cash-flow convention (api/pe/lbo.py). */
    irr_note?: string | null; timing?: string };
  bridge: { ebitda_growth: number; multiple: number; deleveraging: number; fees_and_costs: number; mip: number; total: number };
  covenants: {
    year: number;
    max_net_leverage: number | null;
    net_leverage: number;
    leverage_ok: boolean;
    leverage_headroom: number | null;
    min_interest_cover: number;
    interest_cover: number;
    cover_ok: boolean;
    liquidity_ok: boolean;
  }[];
  warnings: string[];
}

export interface IrrGrid { rows: number[]; cols: number[]; irr: (number | null)[][]; row_label: string; col_label: string }
export interface LiquidityQuarter {
  year: number;
  quarter: number;
  opening_cash: number;
  fcf: number;
  mandatory: number;
  sweep: number;
  draw: number;
  repayment: number;
  cash: number;
  revolver: number;
  undrawn: number;
  gap: number;
}
/** POST /pe/lbo — the three cases, weighting, liquidity, diligence, sensitivities and the maximum bid. */
export interface LboResult {
  cases: { base: LboCase; upside: LboCase; downside: LboCase };
  weighted: { irr: number | null; moic: number; weights: Record<string, number>; expected_cashflow_irr: number | null; note: string };
  liquidity: { quarters: LiquidityQuarter[]; peak_revolver: number; maximum_reserve_shortfall: number; /** "Y2 Q3" when the reserve first falls short. */ first_shortfall: string | null; note: string };
  diligence: { checks: { key: string; label: string; complete: boolean }[]; completed: number; total: number; status: string; reasons: string[]; note: string };
  sensitivity: { entry_exit: IrrGrid; leverage_growth: IrrGrid; year_exit: IrrGrid };
  max_entry: { hurdle: number; multiple: number | null; ev: number | null; exit_multiple: number; note?: string; price_per_share?: number; premium_to_price?: number } | null;
  cushion: { to_covenant_breach: number | null; to_liquidity_gap: number | null };
  inputs: LboInputs;
}
/** GET /pe/defaults. */
export interface PeDefaultsResponse { inputs: LboInputs; stages: string[] }

// ── Deals (api/pe/deals.py) ──────────────────────────────────────────────────
/** The saved base-case summary of a deal (api/pe/deals.py summarise). */
export interface DealSummary {
  irr: number | null;
  moic: number;
  weighted_irr: number | null;
  entry_multiple: number;
  ev: number;
  leverage: number;
  equity: number;
  currency: string | null;
  max_entry_multiple: number | null;
  diligence: LboResult['diligence'] | null;
  seasonal_shortfall: string | null;
  hurdle: number;
  warnings: string[];
  at: string;
}
export interface Deal {
  id: number;
  name: string;
  symbol: string | null;
  sector?: string | null;
  notes?: string | null;
  stage: string;
  owner: string;
  summary: DealSummary | null;
  created_at?: string;
  updated_at: string;
}
export interface DealDetail extends Deal {
  inputs: LboInputs;
  log: { at: string; author: string; kind: string; text: string }[];
}
/** GET /pe/deals. */
export interface DealsResponse { deals: Deal[]; stages: string[] }

/** GET /pe/credit — base rate and high-yield spreads (api/pe/market.py credit). */
export interface CreditConditions {
  currency: string;
  base_rate: number | null;
  base_rate_name: string;
  base_rate_series: string;
  bb_spread: number | null;
  b_spread: number | null;
  ccc_spread: number | null;
  treasury_5y: number | null;
  hy_yield: number | null;
  loan_spread: number | null;
  loan_funds: unknown;
  loan_source: string | null;
  source: string;
}
/** Damodaran industry EV/EBITDA for the company's region. */
export interface IndustryMultiple { industry: string | null; region?: string; ev_ebitda: number | null; firms?: number | null; source?: string }
/** GET /pe/company/{symbol} — an LBO input set filled from a listed company at an offer premium. */
export interface CompanyLboResponse {
  inputs: LboInputs;
  sources: Record<string, string>;
  credit: CreditConditions;
  industry: IndustryMultiple;
  market: { price: number; price_currency: string | null; shares: number; market_cap: number | null; offer_price: number; premium: number; net_debt: number; ev_at_offer: number };
}

/** The inputs as edited: a cleared number field is null until the user fills it (the engine applies defaults). */
export type LboDraft = { [K in keyof LboInputs]: LboInputs[K] extends number ? number | null : LboInputs[K] };

// ── Comparables and backdrop (api/pe/comps.py, market.py) ─────────────────────
export interface Quartiles { low: number; q1: number; median: number; q3: number; high: number; n: number }
export interface TradingComps {
  industry?: string | null;
  subject?: { symbol: string; ev_ebitda: number | null } | null;
  peers: { symbol: string; name: string; region: string | null; country: string | null; market_cap_usd: number | null; ev_ebitda: number | null; operating_margin: number | null; revenue_growth: number | null; usable: boolean }[];
  stats: Quartiles | null;
  by_region?: Record<string, Quartiles | null>;
  excluded?: string[];
  source: string;
  error?: string;
}
/** A precedent transaction (pe_precedents row plus its EV/EBITDA). */
export interface Precedent {
  id: number;
  date: string;
  target: string;
  acquirer: string | null;
  sector: string | null;
  region: string | null;
  currency: string | null;
  ev: number;
  ebitda: number;
  ev_ebitda: number | null;
  deal_type: string | null;
  source: string;
  notes: string | null;
  added_by: string | null;
  created_at: string | null;
}
/** GET /pe/benchmark — the entry and exit multiples against trading peers and precedents. */
export interface BenchmarkResponse {
  trading: TradingComps | null;
  precedents: Precedent[];
  precedent_stats: Quartiles | null;
  sector: string | null;
  industry_ev_ebitda: number | null;
  entry: { multiple: number | null; vs_precedents: string | null; vs_trading: string | null };
  exit: { multiple: number | null; vs_trading: string | null; vs_precedents: string | null };
  notes: string[];
}
/** GET /pe/macro — credit and macro backdrop for the deal. */
export interface PeMacroResponse {
  credit: CreditConditions;
  signal_regime?: string;
  recession_level?: string;
  recession_12m?: number | null;
  model_regime?: string | null;
  model_probability?: number | null;
  p_contraction?: number | null;
  b_spread_percentile?: number;
  b_spread_range?: { min: number; median: number; max: number; now: number; from: string; to: string; years: number };
  credit_conditions?: 'tight' | 'normal' | 'wide' | null;
}

// ── Fund maths (api/pe/fundmath.py) ───────────────────────────────────────────
export interface PmeResult { ks_pme?: number | null; direct_alpha?: number | null; ln_pme_irr?: number | null; index_return?: number; ln_pme_note?: string; error?: string }
/** POST /pe/fund/performance — IRR, TVPI/DPI/RVPI and public-market equivalents. */
export interface FundPerformanceResponse {
  paid_in: number;
  distributed: number;
  nav: number;
  as_of: string;
  dpi: number;
  rvpi: number;
  tvpi: number;
  irr: number | null;
  first: string;
  years: number;
  pme?: PmeResult;
  index_symbol: string | null;
}
/** POST /pe/fund/waterfall — a European distribution waterfall. */
export interface WaterfallResponse {
  rows: { date: string; amount: number; return_of_capital: number; preferred: number; catch_up_gp: number; catch_up_lp: number; split_lp: number; split_gp: number; lp: number; gp: number }[];
  totals: { return_of_capital: number; preferred: number; catch_up: number; split_lp: number; split_gp: number };
  lp_total: number;
  gp_carry: number;
  contributed: number;
  profit: number;
  gp_share_of_profit: number;
  lp_net_irr: number | null;
  gross_irr: number | null;
  lp_net_multiple: number | null;
  unreturned_capital: number;
  pref_outstanding: number;
  terms: { pref: number; carry: number; catch_up: number; compounding: string; style: string };
}

/** One return case from api/pe/opportunities.py `analyse` (downside / base / upside). */
export interface OpportunityCase { case: string; irr: number | null; moic: number; [key: string]: string | number | null }
/** Opportunity screen result (POST /pe/opportunities/analyse, and `analysis` on a saved opportunity). */
export interface OpportunityAnalysis {
  /** Headline metrics; booleans are threshold tests such as hurdle_met. */
  metrics: Record<string, number | boolean | null>;
  cases: OpportunityCase[];
  cashflows: { year: number; equity_cashflow: number }[];
  breakdown: string[];
  missing: string[];
  warnings: string[];
  status: string;
  reviewed: number;
  total_checks: number;
}
