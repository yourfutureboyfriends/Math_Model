/**
 * Security function payloads (api/routers/marketdata.py → /api/v1/mkt/…):
 * ERN, ANR, HDS, DVD, OMON, RV, HP, BETA and fund holdings.
 */

export interface EarningsEvent {
  date: string;
  eps_estimate: number | null;
  eps_reported: number | null;
  surprise_pct: number | null;
}
/** Consensus estimates as Yahoo publishes them, one table per kind. */
export interface EarningsEstimates {
  eps?: { period: string; avg?: number | null; low?: number | null; high?: number | null; yearAgoEps?: number | null; numberOfAnalysts?: number | null; growth?: number | null; currency?: string }[];
  revenue?: { period: string; avg: number | null; low: number | null; high: number | null; numberOfAnalysts: number | null; yearAgoRevenue?: number | null; growth: number | null; currency?: string }[];
  eps_trend?: ({ period: string; current: number | null; currency?: string } & Record<string, number | string | null>)[];
  eps_revisions?: { period: string; upLast7days?: number | null; upLast30days?: number | null; downLast30days?: number | null; downLast7Days?: number | null; currency?: string }[];
  growth?: { period: string; stockTrend: number | null; indexTrend: number | null }[];
}
/** GET /mkt/ern/{symbol} — earnings history, upcoming dates and estimates. */
export interface ErnResponse {
  symbol: string;
  history: EarningsEvent[];
  upcoming: EarningsEvent[];
  estimates: EarningsEstimates;
  beat_rate: number | null;
  avg_surprise_pct: number | null;
  surprise_sample?: number | null;
  retrieved_at?: string;
  coverage_note?: string;
  currency?: string | null;
  note: string | null;
  source: string;
}

export interface RecommendationCounts { strongBuy: number; buy: number; hold: number; sell: number; strongSell: number }
/** GET /mkt/anr/{symbol} — analyst recommendations and price targets. */
export interface AnrResponse {
  symbol: string;
  summary: ({ row?: string; period: string } & RecommendationCounts)[] | null;
  targets: { current: number | null; high: number | null; low: number | null; mean: number | null; median: number | null } | null;
  changes: { date: string; Firm: string; ToGrade: string; FromGrade: string; Action: string; priceTargetAction?: string; currentPriceTarget?: number | null; priorPriceTarget?: number | null }[];
  recommendation: string | null;
  analysts: number | null;
  recommendation_mean: number | null;
  currency: string | null;
  source: string;
  analyst_actions: {
    date: string;
    time: string;
    ticker: string;
    name: string;
    firm: string;
    analyst: string | null;
    action: string;
    pt_action: string;
    rating: string;
    rating_prior: string;
    pt: number | null;
    pt_prior: number | null;
    pt_change: number | null;
    currency: string;
    importance: number;
    url: string;
  }[] | null;
  fmp: {
    symbol: string;
    consensus: (RecommendationCounts & { label: string }) | null;
    target: { consensus: number; median: number; high: number; low: number } | null;
    target_trend: { window: string; count: number; average: number | null }[];
    grade_changes: { date: string; firm: string; from: string; to: string; action: string }[];
    source: string;
  } | null;
}

/** A holder row as Yahoo publishes it (column names are Yahoo's). */
export interface HolderRow {
  row?: string;
  'Date Reported': string;
  Holder: string;
  pctHeld: number | null;
  Shares: number | null;
  Value: number | null;
  pctChange: number | null;
}
/** GET /mkt/hds/{symbol} — ownership split, top institutions and funds, insider trades. */
export interface HdsResponse {
  symbol: string;
  breakdown: Record<string, number | null>;
  institutions: HolderRow[];
  value_currency: string | null;
  funds: HolderRow[];
  insiders: {
    row?: string;
    Shares: number | null;
    Value: number | null;
    URL: string;
    Text: string;
    Insider: string;
    Position: string;
    Transaction: string;
    'Start Date': string;
    Ownership: string;
  }[];
  note: string | null;
  source: string;
}

/** GET /mkt/dvd/{symbol} — dividend history. */
export interface DvdResponse {
  symbol: string;
  payments: { date: string; amount: number }[];
  annual: { year: number; total: number }[];
  growth: Record<string, number | null>;
  consecutive_increases: number;
  currency: string | null;
  dividend_yield: number | null;
  ttm_dividends: number | null;
  yield_basis: string;
  payout_ratio: number | null;
  ex_dividend_date: number | null;
  forward_rate: number | null;
  splits: { date: string; ratio: number }[];
  source: string;
}

export interface OptionContract {
  last_trade_time?: string | null;
  contract: string;
  strike: number;
  last: number | null;
  bid: number | null;
  ask: number | null;
  change_pct: number | null;
  volume: number | null;
  open_interest: number | null;
  iv: number | null;
  itm: boolean;
  delta: number | null;
  gamma: number | null;
  theta: number | null;
  vega: number | null;
  rho: number | null;
}
/** GET /mkt/omon/{symbol} — one expiry's option chain with Greeks. */
export interface OmonResponse {
  symbol: string;
  underlying: number;
  currency: string | null;
  expiry: string;
  expirations: string[];
  days: number;
  sessions: number;
  quote_time: string;
  time_basis: string;
  rate: number;
  dividend_yield: number;
  calls: OptionContract[];
  puts: OptionContract[];
  put_call_oi: number | null;
  put_call_volume: number | null;
  max_pain: number | null;
  atm_iv: number | null;
  smile: { strike: number; iv: number; moneyness: number }[];
  quotes_stale: boolean;
  warning: string | null;
  expected_move: number | null;
  source: string;
}
/** GET /mkt/omon/{symbol}/term — ATM implied vol by expiry. */
export interface OmonTermResponse {
  symbol: string;
  term: { expiry: string; days: number; sessions: number; atm_iv: number | null }[];
}

/** The multiples and fundamentals compared across peers. */
export interface PeerMetrics {
  pe: number | null;
  forward_pe: number | null;
  ev_ebitda: number | null;
  price_to_book: number | null;
  price_to_sales: number | null;
  gross_margin: number | null;
  operating_margin: number | null;
  roe: number | null;
  revenue_growth: number | null;
  dividend_yield: number | null;
}
export interface PeerRow extends PeerMetrics {
  symbol: string;
  name: string;
  country: string | null;
  region: string | null;
  currency: string | null;
  market_cap_usd: number | null;
  multiples_currency: string | null;
  ev: number | null;
  mcap_fin: number | null;
  captive_finance: boolean;
  beta: number | null;
  subject: boolean;
  peer_basis?: string;
}
export type PeerMedian = Partial<PeerMetrics> & { n: number };
/** GET /mkt/rv/{symbol} — relative value against industry peers. */
export interface RvResponse {
  symbol: string;
  industry: string | null;
  sector: string | null;
  rows: PeerRow[];
  peer_median: PeerMedian;
  valuation_peers: string[];
  peer_harmonic?: Record<string, number | string | null>;
  region_harmonic?: Record<string, Record<string, number | string | null>>;
  regions: string[] | null;
  region_median: Record<string, PeerMedian> | null;
  /** Share price implied by each multiple, globally and per region. */
  implied_price: Record<string, Record<string, number | null>>;
  price_currency: string | null;
  home_region: string | null;
  multiples_note: string;
  source: string;
}

export interface PriceBar { date: string; open: number | null; high: number | null; low: number | null; close: number | null; volume: number | null; change_pct?: number | null }
/** GET /mkt/hp/{symbol} — price history. */
export interface HpResponse {
  symbol: string;
  period: string;
  interval: string;
  rows: PriceBar[];
  currency: string | null;
  note: string;
  source: string;
}

/** GET /mkt/beta/{symbol} — regression beta against a benchmark. */
export interface BetaResponse {
  symbol: string;
  benchmark: string;
  period: string;
  frequency: string;
  observations: number;
  beta: number;
  beta_se: number;
  alpha_annual: number;
  r2: number;
  correlation: number;
  adjusted_beta: number;
  scatter: { x: number; y: number }[];
  rolling: { date: string; beta: number }[];
  note: string;
  source: string;
}

/** GET /mkt/fund/{symbol} — what an ETF or fund owns. */
export interface FundResponse {
  symbol: string;
  holdings: { symbol: string; name: string; weight: number | null }[];
  top_weight: number;
  sectors: { sector: string; weight: number }[];
  assets: Record<string, number>;
  /** Holdings date; the current feed does not send it. */
  as_of?: string;
  facts: { category?: string | null; family?: string | null; legal_type?: string | null; expense_ratio?: number | null; turnover?: number | null };
  source: string;
}
