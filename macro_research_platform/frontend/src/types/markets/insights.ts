/**
 * Toolkit, analytics, gap, edge, insight, Bridgewater and region payloads (api/routers/marketdata.py → /api/v1/mkt/…).
 */
import type { NewsResponse } from './global';
import type { DatedRow } from './research';

// ── Toolkit ──────────────────────────────────────────────────────────────────

export interface SignalSummary { label: string; buy: number; sell: number; neutral: number; score: number }
/** GET /mkt/tech/{symbol} — technical summary, levels and a signal study. */
export interface TechResponse {
  symbol: string;
  name: string;
  currency: string | null;
  price: number;
  date: string;
  summary: { oscillators: SignalSummary; moving_averages: SignalSummary; overall: SignalSummary };
  oscillators: { name: string; value: number | null; signal: string; detail: string }[];
  moving_averages: { name: string; value: number | null; signal: string; distance: number | null }[];
  trend: { state: string; adx: number; last_golden_cross: string | null; last_death_cross: string | null; above_200d: boolean; pct_from_200d: number | null };
  levels: {
    swings: { level: number; touches: number; last: string; kind: string }[];
    pivots: Record<string, number>;
    high_52w: number;
    low_52w: number;
    from_high: number;
    from_low: number;
    atr: number;
    atr_pct: number;
    stop_long_2atr: number;
    stop_short_2atr: number;
  };
  bollinger: { upper: number; lower: number; pct_b: number; bandwidth: number };
  volume: { obv_trend_20d: string; rel_volume: number | null };
  realized_vol_20d: number;
  study: {
    signal: string;
    count: number;
    last: string | null;
    avg_20d: number | null;
    hit_20d: number | null;
    n_20d: number;
    base_20d: number | null;
    base_hit_20d: number | null;
    avg_60d: number | null;
    hit_60d: number | null;
    n_60d: number;
    base_60d: number | null;
    base_hit_60d: number | null;
  }[];
  study_years: number;
  chart: DatedRow[];
  note: string;
  source: string;
}

export interface SpreadTrade { open: string; z: number; side: string; ret: number; close?: string; reason?: string }
/** GET /mkt/sprd — pair spread, cointegration and a z-score backtest. */
export interface SprdResponse {
  a: string;
  b: string;
  name_a: string;
  name_b: string;
  currency_a: string | null;
  currency_b: string | null;
  start: string;
  hedge_ratio: number;
  coint_p: number;
  coint_t: number;
  verdict: string;
  half_life_days: number | null;
  z_now: number | null;
  z_full_now: number;
  ratio_now: number;
  ratio_percentile: number;
  corr_now: number | null;
  corr_full: number;
  return_a: number;
  return_b: number;
  backtest: {
    trades: number;
    win_rate: number | null;
    total_return: number;
    cagr: number;
    vol: number;
    max_drawdown: number;
    open: SpreadTrade | null;
    recent: SpreadTrade[];
    rules: string;
  };
  rows: DatedRow[];
  note: string;
  source: string;
}

export interface CentralBank {
  code: string;
  country: string;
  bank: string;
  rate: number;
  as_of: string;
  last_move: string | null;
  last_change_bp: number;
  change_1y_bp: number;
  hikes_12m: number;
  cuts_12m: number;
  peak_6y: number;
  trough_6y: number;
}
/** GET /mkt/cbrt — central-bank policy rates. */
export interface CbrtResponse {
  banks: CentralBank[];
  /** One row per date, keyed by bank code. */
  history: DatedRow[];
  easing_1y: number;
  tightening_1y: number;
  unchanged_1y: number;
  recent_moves: CentralBank[];
  source: string;
  note: string;
}

/** GET /mkt/ecos/search — FRED series search. */
export interface EcosSearchResponse {
  query: string;
  results: { id: string; title: string; frequency: string; units: string; sa: string; start: string; end: string; updated: string; popularity: number; active: boolean }[];
}
/** GET /mkt/ecos/series/{id} — one FRED series. */
export interface EcosSeriesResponse {
  id: string;
  title: string;
  units: string;
  frequency: string;
  frequency_short: string;
  sa: string;
  notes: string;
  updated: string;
  rows: { date: string; value: number }[];
  source: string;
}

/** GET /mkt/etfarb — ETF premiums and discounts to NAV. */
export interface EtfarbResponse {
  rows: {
    symbol: string;
    name: string;
    nav: number;
    close: number;
    close_basis: string;
    last: number;
    premium_bp: number;
    move_since_close_bp: number | null;
    aum: number | null;
    volume: number | null;
    expense_pct: number | null;
    as_of: string;
    group: string;
  }[];
  groups: { group: string; median_bp: number; n: number; why: string | null }[];
  flagged: string[];
  missing: string[];
  /** Funds set aside because their NAV looks stale. */
  unreliable: { symbol: string; nav: number; close: number }[];
  note: string;
}

// ── Regions and countries ────────────────────────────────────────────────────

export interface MarketPerf { change_1d: number | null; change_1m: number | null; change_ytd: number | null; change_1y: number | null }
export interface CountrySnapshot extends Partial<MarketPerf> {
  iso2: string;
  name: string;
  currency: string;
  iso3?: string;
  region?: string;
  region_name?: string;
  market?: string | null;
  fx_symbol?: string | null;
  etf?: (MarketPerf & { etf: string; label: string; price: number; date: string }) | null;
  index?: (MarketPerf & { symbol: string; label: string; price: number; date: string }) | null;
  fx?: (MarketPerf & { symbol: string | null; per_usd: number; pegged?: boolean }) | null;
  gdp_growth?: number | null;
  gdp_growth_next?: number | null;
  inflation?: number | null;
  inflation_next?: number | null;
  unemployment?: number | null;
  gov_debt?: number | null;
  current_account?: number | null;
  gdp_per_capita?: number | null;
  gdp_usd_bn?: number | null;
  yield_10y?: number | null;
  yield_date?: string | null;
  yield_source?: string | null;
  yield_change_1y_bp?: number | null;
  yield_1y_ago?: number | null;
  yield_change_1m_bp?: number | null;
  rating?: string | null;
  crp?: number | null;
  default_spread?: number | null;
  erp_total?: number | null;
}
/** GET /mkt/country/{iso} — one country's markets and economy. */
export type CountryResponse = CountrySnapshot;
/** GET /mkt/region/{region} — every country in a region. */
export interface RegionResponse {
  region: string;
  name: string;
  markets: string[];
  countries: CountrySnapshot[];
  sources: Record<string, string>;
  year: number;
}
/** GET /mkt/map/world — every country's markets and economy, keyed by ISO-2. */
export interface MapWorldResponse {
  countries: Record<string, CountrySnapshot>;
  numeric_to_iso2: Record<string, string>;
  year: number;
  sources: Record<string, string>;
}
/** GET /mkt/regions — the region catalogue. */
export interface RegionsResponse {
  regions: { id: string; name: string; markets: string[]; countries: string[] }[];
  names: Record<string, string>;
}

export interface MacroIndicator { value: number | null; period: string | null; source: string; state: string; status: string; next_expected_release?: string; qoq?: number }
/** One economy in GET /api/v1/global-macro. */
export interface MacroEconomy {
  code: string;
  name: string;
  region: string;
  cb: string;
  target: number | null;
  ccy: string;
  note: string | null;
  policy: { available: boolean; rate?: number; as_of?: string; change_12m_bp?: number; last_move?: { date: string; from: number; to: number; bp: number }; stance?: string; state?: string; status?: string; next_expected_release?: string; source?: string; reason?: string };
  cpi: MacroIndicator;
  unemployment: MacroIndicator;
  gdp: MacroIndicator;
  ten_year: MacroIndicator;
  three_month: MacroIndicator;
  ten_year_live?: { value: number; date: string; source: string };
  real_policy_rate: number | null;
  policy_vs_fed_bp: number | null;
  inflation_gap: number | null;
  ten_year_vs_us_bp: number | null;
  trend_growth: number | null;
  quadrant: string | null;
  curve_bp: number | null;
  equity: { index: string; ticker: string; level: number; as_of: string; change_1d: number | null; return_1m: number | null; return_ytd: number | null; return_ytd_usd: number | null } | null;
  fx: { pair: string; spot: number; as_of: string; ccy_vs_usd_1m: number | null; ccy_vs_usd_ytd: number | null } | null;
}
/** GET /api/v1/global-macro — policy rates, inflation, growth and markets for the major economies. */
export interface GlobalMacroResponse {
  available: boolean;
  as_of: string;
  regions: string[];
  economies: MacroEconomy[];
  recent_policy_moves: { economy: string; date: string; from: number; to: number; bp: number }[];
  sources: Record<string, { source_status: string; fetched_at: number }>;
  notes: string[];
}

export interface ScreenRow {
  symbol: string;
  name: string;
  price: number;
  change_pct: number;
  volume: number | null;
  market_cap: number | null;
  currency: string;
  avg_volume: number | null;
  exchange: string;
  pe: number | null;
  dividend_yield: number | null;
  sector: string | null;
  value_traded: number | null;
  market_cap_usd: number | null;
  value_traded_usd: number | null;
}
/** GET /mkt/movers — a market's most active, gainers or losers. */
export interface MoversResponse {
  region: string;
  region_name: string;
  kind: string;
  rows: ScreenRow[];
  source: string;
  note: string;
}
/** GET /mkt/screen — the equity screener. */
export interface ScreenResponse {
  total: number;
  rows: ScreenRow[];
  offset: number;
  next_offset: number | null;
  listed_total: number;
  source: string;
}

export interface EcoEvent {
    country: string;
    title: string;
    date: string;
    impact: string;
    forecast: string | null;
    previous: string | null;
    actual?: number;
    unit?: string;
    period?: string;
    series?: string;
    surprise?: number;
}
/** GET /mkt/eco/global — the global economic calendar. */
export interface EcoGlobalResponse {
  /** Set when a saved copy is served after a failed refresh (api/marketdata/core.py). */
  stale?: boolean;
  stale_age_s?: number;
  events: EcoEvent[];
  countries: string[];
  recorded_since: string;
  note: string;
  source: string;
}
export type RegionNewsResponse = NewsResponse;

// ── Analytics ────────────────────────────────────────────────────────────────

/** GET /mkt/seas/{symbol} — monthly seasonality. */
export interface SeasResponse {
  symbol: string;
  years: number;
  from: string;
  stats: { month: string; n: number; mean: number; median: number; hit_rate: number; best: number; worst: number; std: number; t_stat: number; this_year: number | null }[];
  yearly: { year: number; months: (number | null)[]; total: number }[];
  note: string;
  source: string;
}

/** GET /mkt/corr — correlation matrix of several instruments. */
export interface CorrResponse {
  symbols: string[];
  matrix: (number | null)[][];
  volatility: (number | null)[];
  observations: number;
  period: string;
  freq: string;
  calendar_basis: string;
  annualization: number;
  as_of: string;
  pair_observations: number[][];
  missing: string[];
  coverage: string;
  note: string;
  source: string;
}

/** GET /mkt/rrg — relative rotation graph. */
export interface RrgResponse {
  universe: string;
  benchmark: string;
  tail_weeks: number;
  points: { symbol: string; label: string; quadrant: string; rs_ratio: number; rs_momentum: number; trail: { date: string; x: number; y: number }[]; return_4w: number; relative_4w: number }[];
  as_of: string;
  universes: string[];
  method: string;
  source: string;
}

/** GET /mkt/frd — FX forwards from interest-rate parity. */
export interface FrdResponse {
  pair: string;
  spot: number;
  rates: Record<string, { rate: number; date: string; series: string }>;
  pip: number;
  tenors: { tenor: string; days: number; forward: number; points: number; annualised_premium: number }[];
  stale_rates: string[];
  method: string;
  source: string;
}

// ── Gap views ────────────────────────────────────────────────────────────────

/** GET /mkt/borrow/{symbol} — stock borrow fee and availability. */
export interface BorrowSymResponse {
  symbol: string;
  name: string;
  currency: string;
  rebate: number;
  fee: number;
  available: number;
  available_label: string;
  tier: string;
  as_of: string;
  market_file: string;
  note: string;
  source: string;
}
export interface BorrowRow { symbol: string; name: string; fee: number; rebate: number; available: number; available_label: string; dollar_volume: number | null; index: string | null; sector: string | null }
/** GET /mkt/borrow — the hardest-to-borrow names. */
export interface BorrowResponse {
  as_of: string;
  universe: number;
  hard_to_borrow: number;
  median_fee: number;
  hardest: BorrowRow[];
  index_members: BorrowRow[];
  note: string;
  source: string;
}

/** GET /mkt/dark/{symbol} — off-exchange (ATS and OTC) volume from FINRA. */
export interface DarkResponse {
  symbol: string;
  weeks: { week: string; ats: number; otc: number; total: number; ats_share: number; off_exchange_share: number; ats_trades: number }[];
  venues: { venue: string; kind: string; shares: number; trades: number; share_of_off_exchange: number; avg_trade: number }[];
  latest_week: string;
  off_exchange_share: number;
  ats_share: number;
  avg_off_exchange_share: number;
  note: string;
  source: string;
}

/** GET /mkt/prob/{symbol} — the option-implied price distribution. */
export interface ProbResponse {
  symbol: string;
  expiry: string;
  days: number;
  spot: number;
  atm_iv: number;
  rate: number;
  expected_move: number;
  percentiles: Record<string, number>;
  p_up: number;
  levels: { level: number; move: number; p_above: number; p_below: number; p_above_lognormal: number }[];
  mean: number;
  left_tail_vs_lognormal: number;
  curve: { price: number; density: number; lognormal: number; cdf: number; lognormal_cdf: number }[];
  expirations: string[];
  note: string;
  source: string;
}

/** GET /mkt/crpr/{symbol} — synthetic credit rating and balance-sheet scores. */
export interface CrprResponse {
  symbol: string;
  name: string;
  synthetic_rating: string;
  default_spread: number;
  cost_of_debt: number;
  interest_coverage: number | null;
  ebit_ttm: number | null;
  interest_ttm: number | null;
  interest_basis: string;
  total_debt: number | null;
  cash: number | null;
  net_debt: number | null;
  ebitda_ttm: number | null;
  net_debt_to_ebitda: number | null;
  debt_to_equity: number | null;
  current_ratio: number | null;
  altman_z: number | null;
  altman_zone: string;
  piotroski: number;
  piotroski_tests: { test: string; pass: boolean }[];
  coverage_history: { year_end: string; coverage: number | null; rating: string | null }[];
  scale: { rating: string; min_coverage: number | null; spread: number }[];
  note: string;
  source: string;
}

/** GET /mkt/leag — underwriter league table from EDGAR. */
export interface LeagResponse {
  from: string;
  to: string;
  rows: { bank: string; deals: number; companies: { company: string; filed: string; forms: string[] }[]; rank: number }[];
  missing: string[];
  note: string;
  source: string;
}

export interface SpfSeries { label: string; quarters: { period: string; median: number; previous_survey: number | null }[]; annual: { year: number; median: number; previous_survey: number | null }[] }
/** GET /mkt/spf — the Survey of Professional Forecasters. */
export interface SpfResponse {
  survey: string;
  series: Record<string, SpfSeries>;
  note: string;
  source: string;
}

// ── Edge ─────────────────────────────────────────────────────────────────────

/** GET /mkt/edge/board — the signal board. */
export interface EdgeBoardResponse {
  signals: { kind: string; title: string; detail: string; score: number; fn: string; symbol: string | null }[];
  generated: string;
  note: string;
}

export interface CotStats { net: number; pct_3y: number; z_3y: number; chg_1w: number; chg_4w: number; max_3y: number; min_3y: number }
/** GET /mkt/edge/cot — CFTC positioning. */
export interface EdgeCotResponse {
  markets: (CotStats & {
    code: string;
    market: string;
    group: string;
    date: string;
    spec_name: string;
    other_name: string;
    pct_oi: number;
    other: CotStats;
    open_interest: number;
    history: { date: string; spec: number; other: number }[];
    crowded: string | null;
  })[];
  source: string;
  note: string;
}

export interface DatedValue { date: string; value: number }
export interface InflationNowcast { latest: number; as_of: string; first: number; points: number }
/** GET /mkt/edge/nowcasts — GDPNow, WEI, NFCI and the Cleveland Fed inflation nowcasts (by period, then measure). */
export interface EdgeNowcastsResponse {
  gdpnow: DatedValue[];
  wei: DatedValue[];
  nfci: DatedValue[];
  infl_q: Record<string, Record<string, InflationNowcast>>;
  infl_m: Record<string, Record<string, InflationNowcast>>;
  source: string;
  note: string;
}
/** GET /mkt/edge/trade — world seaborne trade (PortWatch) and TradeNow country nowcasts. */
export interface EdgeTradeResponse {
  world: { date: string; trade_7d: number; container_7d: number; tanker_7d: number; dry_bulk_7d: number; portcalls: number }[];
  world_yoy: Record<string, number | null>;
  as_of: string | null;
  countries: {
    iso3: string;
    name: string;
    month: string;
    trade_value: number | null;
    trade_volume: number | null;
    exports: number | null;
    imports: number | null;
    value_yoy: number | null;
    exports_yoy: number | null;
    imports_yoy: number | null;
  }[];
  regions: { region: string; as_of: string; imports_t_day: number; exports_t_day: number; imports_yoy: number | null; exports_yoy: number | null }[];
  source: string;
  note: string;
}
/** GET /mkt/edge/ports — the biggest ports' cargo. */
export interface EdgePortsResponse {
  ports: { port: string; country: string; as_of: string; tonnes_day: number; calls_day: number; yoy: number | null; mom: number | null; calls_yoy: number | null; spark: number[] }[];
  source: string;
  note: string;
}

// ── Insights ─────────────────────────────────────────────────────────────────

export interface VolTermPoint { tenor: string; days: number; value: number }
/** GET /mkt/ins/vol — the volatility complex. */
export interface InsVolResponse {
  indices: { symbol: string; name: string; last: number; chg_1d: number; chg_1w: number; pct_3y: number | null; spark: number[] }[];
  term: { now: VolTermPoint[]; week_ago: VolTermPoint[]; month_ago: VolTermPoint[] };
  history: { date: string; vix: number; vix3m: number; rv21: number | null; ratio: number }[];
  realised: Record<string, number>;
  vix: number;
  ratio_vix_vix3m: number;
  ratio_pct_3y: number;
  variance_premium: number;
  regime: string;
  source: string;
  note: string;
  stale?: boolean;
  stale_age_s?: number;
}

/** A type alias (not an interface) so chart rows accept it as a record. */
export type BreadthRow = { date: string; above50: number; above200: number; adv: number; dec: number; ad_line: number; new_highs: number; new_lows: number; mcclellan: number };
/** GET /mkt/ins/breadth — S&P 500 breadth. */
export interface InsBreadthResponse {
  rows: BreadthRow[];
  latest: BreadthRow;
  members: number;
  sectors: { sector: string; members: number; above50: number; above200: number; new_highs: number; new_lows: number; median_1m: number }[];
  pct_3y: { above50: number; above200: number };
  source: string;
  note: string;
}

/** GET /mkt/ins/impm — option-implied earnings moves vs history (api/marketdata/insights.py implied_moves). */
export interface InsImpmResponse {
  rows: {
    symbol: string;
    expiry: string;
    days_to_expiry: number;
    spot: number;
    strike: number;
    straddle: number;
    implied_move: number;
    avg_abs_move?: number | null;
    moves?: number[];
    ratio?: number;
    company: string | null;
    date: string;
    timing: string | null;
    market_cap: number | null;
    eps_estimate: number | null;
  }[];
  source: string;
  note: string;
}

export interface UoaHit { symbol: string; kind: string; expiry: string; strike: number; volume: number; open_interest: number; vol_oi: number; last: number; premium: number; iv: number; spot: number; moneyness: number }
/** GET /mkt/ins/uoa — unusual options activity. */
export interface InsUoaResponse {
  hits: UoaHit[];
  tickers: { symbol: string; call_volume: number; put_volume: number; call_premium: number; put_premium: number; put_call: number | null; spot: number; unusual: number }[];
  as_of: string;
  source: string;
  note: string;
  stale?: boolean;
  stale_age_s?: number;
}

/** GET /mkt/ins/risk — the risk-on / risk-off regime score. */
export interface InsRiskResponse {
  score: number;
  regime: string;
  components: { key: string; name: string; value: number; unit: string; z: number; chg_4w: number | null; risk_on_when: string }[];
  history: { date: string; score: number }[];
  recession_prob_12m: number;
  curve_3m10y_avg: number;
  as_of: string;
  source: string;
  note: string;
}

/** GET /mkt/margin-debt — FINRA margin debt. */
export interface MarginDebtResponse {
  rows: { month: string; debit_bn: number; yoy: number | null; net_bn: number | null }[];
  latest: { month: string; debit_bn: number; yoy: number | null; net_bn: number | null };
  percentile_yoy: number | null;
  peak_bn: number;
  units: string;
  note: string;
  source: string;
}

// ── Bridgewater-style views ──────────────────────────────────────────────────

export interface QuadrantAssetStats { excess_annual: number; hit: number; months: number; t: number }
/** GET /mkt/bw/envr — growth / inflation environments and how assets did in each. */
export interface EnvrResponse {
  current: { quadrant: string; nickname: string; as_of: string; growth_yoy: number; growth_chg: number; inflation_yoy: number; inflation_chg: number };
  table: { quadrant: string; nickname: string; growth: string; inflation: string; months: number; share: number; assets: Record<string, QuadrantAssetStats> }[];
  baseline: Record<string, number>;
  sensitivity: Record<string, { growth: number; inflation: number }>;
  assets: string[];
  history: { date: string; growth_yoy: number; inflation_yoy: number; q: string }[];
  spells: { start: string; q: string }[];
  start: string;
  months: number;
  method: string;
  reference: string;
  source: string;
}

/** GET /mkt/bw/awp — an All Weather portfolio built and backtested. */
export interface AwpResponse {
  weights: { symbol: string; name: string; weight: number; risk_share: number; environments: string[] }[];
  environment_risk: Record<string, number>;
  leverage_now: number;
  vol_unlevered: number;
  performance: { key: string; label: string; cagr: number; vol: number; sharpe: number; max_drawdown: number; worst_year: number; best_year: number; worst_year_label: number }[];
  curves: DatedRow[];
  /** Return per strategy key (aw, aw_lev, rp, 6040, spy) in each quadrant. */
  by_quadrant: ({ quadrant: string } & { [key: string]: number | string })[];
  labels: Record<string, string>;
  weights_history: DatedRow[];
  start: string;
  target_vol: number;
  buckets: Record<string, string[]>;
  method: string;
  reference: string;
  source: string;
}

/** GET /mkt/bw/dcyc — debt cycles from BIS credit data. */
export interface DcycResponse {
  countries: {
    code: string;
    country: string;
    long_term: string;
    long_term_why: string;
    total_percentile: number | null;
    private_debt: number;
    private_3y: number;
    household: number;
    corporate: number;
    government: number | null;
    government_3y: number | null;
    total: number | null;
    credit_gap: number;
    credit_gap_1y: number;
    dsr: number | null;
    dsr_vs_avg: number | null;
    policy_rate: number | null;
    as_of: string;
    phase: string;
    why: string;
  }[];
  us: {
    available: boolean;
    stage: string;
    explanation: string;
    fed_funds: number;
    fed_balance_sheet_yoy: number;
    deficit_pct_gdp: number;
    federal_debt_pct_gdp: number;
    interest_share_of_receipts: number;
    nominal_gdp_growth: number;
    ten_year: number;
    r_minus_g: number;
    debt_dynamics: string;
    series: { fed_funds: { date: string; v: number }[]; balance_sheet: { date: string; v: number }[] };
  };
  history: DatedRow[];
  method: string;
  reference: string;
  source: string;
}

/** GET /mkt/bw/hgrl — the "holy grail": how many independent bets a set of assets gives. */
export interface HgrlResponse {
  curve: ({ n: number } & Record<string, number>)[];
  note: string;
  reference: string;
  symbols: string[];
  correlation: number[][];
  average_correlation: number;
  effective_bets: number;
  effective_bets_entropy: number;
  n: number;
  risk_reduction: number;
  portfolio_vol: number;
  average_vol: number;
  most_correlated: { a: string; b: string; rho: number }[];
  least_correlated: { a: string; b: string; rho: number }[];
  missing: string[];
  verdict: string;
}

/** GET /mkt/bw/wpwr — the major powers scored on eight measures. */
export interface WpwrResponse {
  countries: { code: string; country: string; scores: Record<string, number>; index: number; measures: number }[];
  measures: string[];
  detail: Record<string, { label: string; values: Record<string, number>; years: Record<string, number> }>;
  note: string;
  reference: string;
  source: string;
}
