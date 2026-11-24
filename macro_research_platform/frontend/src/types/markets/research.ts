/**
 * Standard, extras and research function payloads (api/routers/marketdata.py → /api/v1/mkt/…):
 * IMOV, TRA, WPE, VAP, MRR, GE, WB, DS, FWCV, ECFC, FOMC, FEDWATCH, EM, EA, WIRP, AUCT, EIA, IPO, WETR,
 * INSD, 13F, CF, CRED, FAC and PORT.
 */
import type { InsiderTrade } from './terminal';

/** A chart/table row: the date plus one value per series key. */
export type DatedRow = { date: string } & Record<string, number | string | null>;

export interface IndexMover { symbol: string; name: string; sector: string; weight: number; price: number; change_pct: number; contrib_bps: number; contrib_pts: number }
/** GET /mkt/imov/{code} — who moved the index today. */
export interface ImovResponse {
  code: string;
  name: string;
  as_of: string;
  prev_date: string;
  level: number;
  change_pts: number;
  change_bps: number;
  implied_bps: number;
  coverage: number;
  advancers: number;
  decliners: number;
  count: number;
  leaders: IndexMover[];
  laggards: IndexMover[];
  sectors: { sector: string; contrib_bps: number }[];
  top10_share: number;
  note: string | null;
  source: string;
}

/** GET /mkt/tra — total returns by period for a set of instruments; period keys hold the return. */
export interface TraResponse {
  set: string;
  sets: string[];
  periods: string[];
  as_of: string;
  rows: ({ symbol: string; name: string; vol_1y: number | null } & Record<string, number | string | null>)[];
  source: string;
}

/** GET /mkt/wpe — country P/E from country ETFs. */
export interface WpeResponse {
  as_of: string;
  median_pe: number;
  rows: { iso: string; etf: string; name: string; pe: number; earnings_yield: number; div_yield: number | null; aum: number | null; ret_1y: number | null; vs_median: number }[];
  source: string;
}

/** GET /mkt/vap/{symbol} — volume at price. */
export interface VapResponse {
  symbol: string;
  days: number;
  from: string;
  to: string;
  last: number;
  bins: { low: number; high: number; volume: number; share: number }[];
  poc: number;
  value_low: number;
  value_high: number;
  position: string;
  source: string;
}

/** GET /mkt/mrr/{code} — member returns ranked against the index; period keys ("1D" … "1Y") hold returns. */
export interface MrrResponse {
  code: string;
  name: string;
  period: string;
  periods: string[];
  as_of: string;
  index_return: number;
  index_returns: Record<string, number>;
  count: number;
  members_total: number;
  beat_index: number;
  median: number;
  equal_weight: number;
  cap_weight: number;
  top_quintile: number;
  bottom_quintile: number;
  positive: number;
  sectors: { sector: string; median: number; count: number }[];
  rows: ({ symbol: string; name: string; sector: string; weight: number; rank: number } & Record<string, number | string | null>)[];
  source: string;
}

export type SdBands = Record<'-2sd' | '-1sd' | 'mean' | '+1sd' | '+2sd', number>;
/** GET /mkt/ge/{symbol} — P/E history with standard-deviation bands. */
export interface GeResponse {
  symbol: string;
  years: number;
  as_of: string;
  price: number;
  eps_ttm: number;
  pe: number;
  mean: number;
  median: number;
  sd: number;
  min: number;
  max: number;
  percentile: number;
  z: number;
  bands: SdBands;
  band_prices: SdBands;
  points: { date: string; price: number; eps: number; pe: number; earnings_yield: number }[];
  earnings_yield: number;
  basis: string;
  eps_history: { date: string; eps: number }[];
  note: string;
  source: string;
}

/** GET /mkt/wb — world 10-year bond yields. */
export interface WbResponse {
  as_of: string;
  rows: {
    iso: string;
    name: string;
    region: string;
    currency: string;
    rating: string | null;
    yield_10y: number;
    date: string;
    daily: boolean;
    stale: boolean;
    source: string;
    change_1m_bp: number | null;
    change_1y_bp: number | null;
    spread_us_bp: number | null;
    spread_de_bp: number | null;
    policy_rate: number | null;
    term_spread_bp: number | null;
    inflation: number | null;
    inflation_source: string | null;
    real_yield: number;
    market_real_yield: number | null;
    yield_2y: number | null;
    yield_30y: number | null;
    slope_2s10s_bp: number | null;
    gov_debt: number | null;
  }[];
  us_10y: number;
  de_10y: number;
  median_10y: number;
  inverted: string[];
  negative_real: string[];
  source: string;
  us_tips_10y: { yield: number; date: string } | null;
  note: string;
}

/** GET /mkt/ds/{symbol} — full-text search of a company's filings. */
export interface DsResponse {
  symbol: string;
  query: string;
  terms: string[];
  also: string[];
  forms: string[];
  hits: { form: string; filed: string; period: string; url: string; section: string; part: string; text: string; score: number; coverage: number }[];
  matches: number;
  documents: { form: string; filed: string; period: string; url: string; passages: number }[];
  source: string;
}

/** GET /mkt/fwcv — forward rates implied by government curves. */
export interface FwcvResponse {
  curves: {
    code: string;
    name: string;
    date: string;
    source: string;
    pairs: { label: string; start: number; length: number; rate: number; spot_end: number; change_1m_bp: number | null }[];
    one_year: { start: number; rate: number; spot: number }[];
    spot: { tenor: number; yield: number }[];
    priced_1y_change_bp: number | null;
  }[];
  unavailable: Record<string, string>;
  note: string;
  source: string;
}

/** GET /mkt/ecfc — IMF growth and inflation forecasts by country. */
export interface EcfcResponse {
  year: number;
  rows: {
    iso: string;
    name: string;
    region: string;
    gdp_usd_bn: number | null;
    gdp_growth: number | null;
    gdp_growth_next: number | null;
    inflation: number | null;
    inflation_next: number | null;
    cpi_latest: number | null;
    cpi_month: string | null;
    unemployment: number | null;
    current_account: number | null;
    gov_debt: number | null;
    policy_rate: number | null;
    real_policy_rate: number | null;
  }[];
  regions: { region: string; count: number; gdp_growth: number; gdp_growth_next: number; inflation: number; inflation_next: number }[];
  world_growth_usd_weighted: number;
  note: string;
  source: string;
}

/** One FOMC meeting priced from fed funds futures. */
export interface MeetingPricing {
  meeting: string;
  implied_rate: number;
  change_bp: number;
  cumulative_bp: number;
  /** Move ("+25bp", "-25bp" …) → probability. */
  probabilities: Record<string, number>;
  p_cut: number;
  p_hike: number;
}
export interface SepVariable { label: string; years: { year: number; median: number; low: number; high: number }[]; longer_run: number | null }
/** GET /mkt/fomc — policy rate, decisions, the dot plot and market pricing. */
export interface FomcResponse {
  target_upper: number;
  target_lower: number;
  target_date: string;
  effective: number;
  effective_date: string;
  last_move: { date: string; change_bp: number; upper: number; lower: number } | null;
  hikes_2y: number;
  cuts_2y: number;
  decisions: { date: string; change_bp: number; upper: number; lower: number }[];
  sep: Record<string, SepVariable>;
  market: { next_meeting: MeetingPricing | null; path: MeetingPricing[]; year_end: number | null; next_year_end: number | null; as_of: string } | null;
  dots_vs_market: { year: number; dots: number; market: number; gap_bp: number }[];
  note: string;
  source: string;
}

export interface FedTone { score: number; hawkish: Record<string, number>; dovish: Record<string, number>; words: number; label: string }
/** GET /mkt/fedwatch — statement tone, the redline against the previous statement, and speeches. */
export interface FedwatchResponse {
  latest: { date: string; link: string; tone: FedTone; dissent: string | null; vote: string; dissents: number; text: string };
  previous: { date: string; link: string; tone: FedTone } | null;
  redline: { op: string; text: string }[];
  words_changed: number;
  statements: { date: string; link: string; score: number; label: string; dissent: string | null; vote: string; dissents: number }[];
  speeches: { date: string; speaker: string; title: string; link: string; tone: FedTone }[];
  method: string;
  source: string;
}

export interface EmPeriod { eps: number | null; revenue: number | null; eps_yoy: number | null; revenue_yoy: number | null }
/** GET /mkt/em/{symbol} — EPS and revenue by fiscal year and quarter. */
export interface EmResponse {
  symbol: string;
  name: string;
  rows: (EmPeriod & { fiscal_year: number; year_end: string; complete: boolean; quarters: (EmPeriod & { q: number; end: string })[] })[];
  ttm_eps: number | null;
  ttm_revenue: number | null;
  last_quarter_end: string;
  source: string;
}

export interface EarningsReport {
  symbol: string;
  name: string;
  sector: string;
  datetime: string;
  eps_estimate: number;
  eps_reported: number;
  surprise_pct: number;
  outcome: string;
  reaction: number | null;
  weight: number;
}
/** GET /mkt/ea/{code} — an index's earnings season so far. */
export interface EaResponse {
  code: string;
  name: string;
  window_days: number;
  as_of: string;
  reported: number;
  members: number;
  reported_weight: number;
  beat_rate: number;
  miss_rate: number;
  in_line_rate: number;
  median_surprise: number | null;
  avg_reaction: number | null;
  avg_reaction_beat: number | null;
  avg_reaction_miss: number | null;
  beat_and_fell: number;
  missed_and_rose: number;
  sectors: { sector: string; reported: number; members: number; beat_rate: number; median_surprise: number | null; avg_reaction: number | null }[];
  biggest_beats: EarningsReport[];
  biggest_misses: EarningsReport[];
  biggest_reactions: EarningsReport[];
  reports: EarningsReport[];
  upcoming: { symbol: string; datetime: string; eps_estimate: number | null; name: string }[];
  note: string;
  source: string;
}

/** GET /mkt/wirp — the FOMC path priced from fed funds futures. */
export interface WirpResponse {
  effective_rate: number;
  target_lower: number;
  target_upper: number;
  meetings: MeetingPricing[];
  path: { month: string; implied_rate: number }[];
  as_of: string;
  method: string;
  source: string;
}

/** GET /mkt/auct — Treasury auction results. */
export interface AuctResponse {
  kind: string;
  auctions: {
    cusip: string;
    term: string;
    auction_date: string;
    issue_date: string;
    maturity: string;
    high_yield: number | null;
    bid_to_cover: number | null;
    size_bn: number | null;
    indirect: number | null;
    direct: number | null;
    dealers: number | null;
    reopening: boolean;
    btc_vs_avg?: number | null;
    indirect_vs_avg?: number | null;
  }[];
  source: string;
  note: string;
}

/** GET /mkt/eia — the EIA weekly petroleum and natural-gas storage reports. */
export interface EiaResponse {
  week: string;
  petroleum: { item: string; latest: number; week_ago: number; change: number; year_ago: number | null; vs_year_ago_pct: number | null }[];
  cushing: { latest: number; change: number; year_ago: number | null } | null;
  units: string;
  gas_week: string;
  gas_release: string;
  gas: { region: string; latest: number; change: number; vs_year_ago_pct: number | null; five_year_avg: number | null; vs_5yr_pct: number | null }[];
  gas_units: string;
  source: string;
}
/** GET /mkt/eia/history — weekly EIA series (keyed by series id) and their summary. */
export interface EiaHistoryResponse {
  as_of: string;
  series: DatedRow[];
  summary: { series: string; label: string; unit: string; latest: number; week_change: number | null; year_ago: number | null; five_year_avg: number | null }[];
  labels: Record<string, string>;
  units: Record<string, string>;
  source: string;
}

/** GET /mkt/ipo — the IPO calendar (Nasdaq; Finnhub as the fallback). */
export interface IpoResponse {
  ipos: { date: string; symbol: string | null; name: string | null; exchange: string | null; price: string | number | null; shares: number | null; value: number | null; status: string | null }[];
  note?: string;
  source: string;
}

/** GET /mkt/wetr — US heating and cooling degree days vs 10-year normals. */
export interface WetrResponse {
  days: { date: string; hdd: number; cdd: number; hdd_normal: number; cdd_normal: number }[];
  totals: { hdd: number; cdd: number; hdd_normal: number; cdd_normal: number };
  cities: { city: string; temps: number[]; hdd_16d: number; hdd_normal_16d: number }[];
  signal: string;
  method: string;
  source: string;
}

/** GET /mkt/insd/{symbol} — insider transactions from Form 4 filings. */
export interface InsdResponse {
  symbol: string;
  company: string;
  transactions: InsiderTrade[];
  filings_requested: number;
  filings_parsed: number;
  failed_filings: unknown[];
  fetched_at: string;
  open_market_buys_6m: number;
  open_market_sales_6m: number;
  buyers_6m: number;
  sellers_6m: number;
  note: string;
  source: string;
}

/** GET /mkt/13f — a manager's 13F holdings and the change on the quarter. */
export interface F13Response {
  cik: string;
  manager: string;
  filer: string;
  period: string;
  filed: string;
  previous_period: string | null;
  filing_url: string;
  positions: number;
  total_value: number;
  holdings: { issuer: string; ticker: string; cusip: string; put_call: string | null; value: number; weight: number; shares: number; change: string; shares_change_pct: number | null }[];
  sold_out: { issuer: string; cusip: string; put_call: string | null }[];
  managers: { cik: string; name: string }[];
  note: string;
  source: string;
}

export interface CompanyFiling {
  form: string;
  label: string;
  filed: string;
  accepted: string;
  accepted_date: string;
  after_close: boolean;
  period: string | null;
  items: { code: string; label: string; severity: string | null }[];
  url: string;
  index: string;
  acc: string;
  size: number;
  material: boolean;
  reaction_day?: string;
  reaction?: number | null;
  abnormal?: number | null;
  reaction_5d?: number | null;
}
/** GET /mkt/cf/{symbol} — a company's SEC filings with the market reaction; non-US filers get external links. */
export interface CfResponse {
  symbol: string;
  cik: number;
  name: string;
  sic: string | null;
  fiscal_year_end: string | null;
  filings: CompanyFiling[];
  /** Set instead of `filings` for companies that don't file with the SEC. */
  external_filings?: { label: string; url: string }[];
  typical_earnings_move: number | null;
  earnings_events: number;
  red_flags: number;
  note: string | null;
  source: string;
}
/** GET /mkt/cf/text — a filing (and an 8-K's press release) as plain text. */
export interface FilingTextResponse {
  url: string;
  text: string;
  truncated: boolean;
  exhibits: { name: string; text: string }[];
}

/** GET /mkt/cred — credit spreads (ICE BofA OAS) with history and signals. */
export interface CredResponse {
  series: {
    id: string;
    name: string;
    group: string;
    last: number;
    date: string;
    chg_1w_bp: number | null;
    chg_1m_bp: number | null;
    chg_3m_bp: number | null;
    chg_1y_bp: number | null;
    percentile: number;
    z: number;
    min: number;
    max: number;
    start: string;
    unit: string;
  }[];
  history: DatedRow[];
  derived: Record<string, { last: number; percentile: number; label: string }>;
  signals: string[];
  note: string;
  source: string;
}

export interface FactorLoading { factor: string; name: string; beta: number; t: number; return_contribution?: number }
/** GET /mkt/fac/{symbol} — Fama–French factor exposure. */
export interface FacResponse {
  symbol: string;
  available: boolean;
  model: string;
  start: string;
  end: string;
  days: number;
  alpha_annual: number;
  alpha_t: number;
  r2: number;
  loadings: FactorLoading[];
  excess_return_annual: number;
  note: string;
  rolling: DatedRow[];
  variance_share: Record<string, number>;
  idiosyncratic_share: number;
  factor_names: Record<string, string>;
  us_factors_note: string | null;
  source: string;
}

/** One book position, priced (api/calculations/portfolio.py enrich_position; prices are null when unavailable). */
export interface PortfolioPosition {
  id?: number;
  symbol: string;
  quantity: number | string;
  avg_cost?: number | string | null;
  book?: string | null;
  asset_class?: string | null;
  entry_date?: string | null;
  strategy_bucket?: string | null;
  current_price: number | null;
  market_value: number | null;
  unrealized_pnl: number | null;
  unrealized_pnl_pct: number | null;
  price_available: boolean;
  currency?: string;
  usd_per_unit?: number;
  /** Share of the book's market value, in percent. */
  weight_pct?: number | null;
}
/** GET /api/v1/portfolio/positions — the book's positions (api/routers/book.py). */
export interface PortfolioPositionsResponse {
  positions?: PortfolioPosition[];
  summary?: unknown;
  books?: unknown;
  currency?: string;
  priced_at?: string;
}

export interface PortPosition {
  symbol: string;
  name: string;
  quantity: number;
  price: number | null;
  currency: string | null;
  ccy: string;
  value_usd: number | null;
  day_change: number | null;
  type: string;
  sector: string;
  country: string;
  weight: number;
  vol?: number | null;
  risk_share: number;
  beta?: number | null;
  return_1y?: number | null;
}
export interface PortScenario { scenario: string; driver: string; pnl: number; return: number; worst: { symbol: string; impact: number; pnl: number }[]; best: { symbol: string; impact: number; pnl: number }[] }
export interface PortReplay { episode: string; start: string; end: string; return: number; pnl: number; spx: number | null; proxied: string[]; worst: { symbol: string; return: number; pnl: number }[] }
/** api/providers/factor_library.py attribution(): unavailable when there is under a year of overlap. */
export type FactorAttribution =
  | { available: true; model: string; start: string; end: string; days: number; alpha_annual: number; alpha_t: number; r2: number | null; loadings: FactorLoading[]; excess_return_annual: number; note: string }
  | { available: false; reason: string };
/** POST /mkt/port/risk — portfolio risk for a list of holdings (api/marketdata/research.py portfolio_risk). */
export interface PortRiskResponse {
  positions: PortPosition[];
  missing_history: string[];
  summary: {
    gross_usd: number;
    net_usd: number;
    net_exposure: number;
    positions: number;
    day_pnl: number;
    vol: number | null;
    beta: number | null;
    var95_1d: number;
    var99_1d: number;
    es95_1d: number;
    var95_pct: number;
    max_drawdown: number | null;
    cagr: number | null;
    sharpe_like: number | null;
    effective_n: number | null;
    top5_weight: number;
    history_from: string;
  };
  exposure: Record<string, { name: string; weight: number }[]>;
  correlation: { symbols: string[]; matrix: number[][] };
  scenarios: PortScenario[];
  replays: PortReplay[];
  factors: FactorAttribution | null;
  curve: { date: string; value: number }[];
  worst_days: { date: string; return: number; pnl: number }[];
  note: string;
  source: string;
}

/** GET /api/v1/mkt/cbwatch — world central-bank watch (api/marketdata/cbwatch.py). */
export interface CbwItem {
  date: string | null; kind: 'speech' | 'decision' | 'minutes'; speaker: string | null; title: string; link: string;
  score: number | null; label?: 'hawkish' | 'dovish' | 'balanced'; words?: number; action?: 'hike' | 'hold' | 'cut' | null;
  hawkish?: Record<string, number>; dovish?: Record<string, number>; negated?: Record<string, number>; error?: string;
}
export interface CbwBank {
  id: string; name: string; currency: string; status: 'ok' | 'degraded' | 'unavailable'; reasons: string[];
  items: CbwItem[]; history_items: number;
  summary: { mean_30d: number | null; n_30d: number; mean_prior_60d: number | null; n_prior_60d: number; change: number | null;
    label: 'hawkish' | 'dovish' | 'balanced' | null };
  latest_decision: { date: string | null; title: string; link: string; action: 'hike' | 'hold' | 'cut' | null; score: number | null; label: string | null } | null;
}
export interface CbwResponse { as_of: string; banks: CbwBank[]; method: string; source: string; stale?: boolean }

/** GET /api/v1/mkt/brv — Treasury bond search and relative value (api/marketdata/bond_rv.py). */
export interface BrvSecurity {
  cusip: string; type: 'Bill' | 'Note' | 'Bond' | 'Tips' | 'Frn' | string; coupon: number; maturity: string; price: number; years: number;
  ytm?: number; modified?: number; convexity?: number; dv01?: number; term?: number; issue_date?: string | null; age_years?: number | null;
  outstanding_bn?: number | null; on_the_run: boolean; seasoned?: boolean; fitted?: number | null; rich_cheap_bp?: number | null; z?: number | null;
  change_5d_bp?: number | null; history_n?: number; rolldown_bp?: number; carry_3m_pct?: number; carry_roll_3m_pct?: number; breakeven_bp?: number;
}
export interface BrvFit { params: number[]; n: number; dropped: number; rmse_bp: number; range: [number, number] }
export interface BrvResponse {
  price_date: string; settle: string; securities: BrvSecurity[]; fits: { nominal: BrvFit | null; real: BrvFit | null };
  curve: { nominal: { years: number; ytm: number }[]; real: { years: number; ytm: number }[] }; on_the_run: string[];
  funding: { rate: number | null; basis: string }; history_days: number; debt_statement_date: string | null; reasons: string[];
  method: string; caveats: string; source: string; as_of: string; stale?: boolean;
}

/** GET /api/v1/mkt/ovml — FX option (api/marketdata/derivs.py). */
export interface OvmlEtfVol { symbol?: string; expiry?: string; dte?: number; atm?: number; usable: boolean; reason: string }
export interface OvmlResponse {
  pair: string; spot: number; forward: number; strike: number; days: number; expiry: string; type: 'call' | 'put'; notional: number;
  notional_ccy: string; premium_ccy: string; rates: Record<string, { rate: number; date: string; series: string; fallback?: boolean }>;
  vol: number; vol_label: string;
  premium: { pips: number; per_unit: number; quote_ccy: number; pct_of_notional: number; base_ccy: number };
  greeks: { delta_spot: number; delta_forward: number; delta_premium_adjusted: number; delta_notional: number; gamma_per_1pct: number;
    vega_per_vol_point: number; theta_per_day: number; prob_itm: number };
  breakeven_at_expiry: number; delta_strikes: Record<string, number>;
  vol_sources: { realised_1m?: number | null; realised_3m?: number | null; realised_1y?: number | null; etf: OvmlEtfVol; realised_as_of?: string };
  method: string; caveats: string; source: string;
}
/** GET /api/v1/mkt/swpt — swaption (api/marketdata/derivs.py). */
export interface SwptVolSource { bp?: number | null; iv30?: number; duration?: number; basis?: string; error?: string }
export interface SwptResponse {
  ccy: string; curve_date: string; expiry_years: number; tenor_years: number; type: 'payer' | 'receiver'; notional: number;
  forward: number; annuity: number; strike: number; moneyness_bp: number; vol_bp: number; vol_label: string;
  vol_sources: { move?: SwptVolSource; ief?: SwptVolSource; tlt?: SwptVolSource };
  premium: { bp_upfront: number; amount: number; bp_running: number };
  greeks: { delta: number; dv01: number; gamma_per_bp: number; vega_per_bp: number; theta_per_day: number; prob_itm: number };
  daily_breakeven_bp: number; par_curve: { years: number; rate: number }[];
  extrapolated: boolean; curve_years: number | null;
  grid: ({ expiry: string } & Record<string, { forward: number; straddle_bp: number; extrapolated?: boolean } | null | string>)[]; grid_note: string;
  method: string; caveats: string; source: string;
}
