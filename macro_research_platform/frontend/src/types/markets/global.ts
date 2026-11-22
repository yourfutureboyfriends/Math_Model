/**
 * Market-wide function payloads (api/routers/marketdata.py → /api/v1/mkt/…):
 * EVTS, WCRS, BTMM, IMAP, CRYPTO, CMDTY (futures), GC, N (news), COMP, and the free-data views
 * (SWAP, CDSX, CDSA, EXTH, TRAN, BOND).
 */

/** GET /mkt/evts — earnings calendar, each company placed in a country and region. */
export interface EvtsResponse {
  start: string;
  end: string;
  rows: {
    symbol: string;
    /** The home listing of a US OTC line, when known. */
    home_symbol?: string | null;
    otc_foreign?: boolean;
    company: string | null;
    market_cap: number | null;
    event: string | null;
    datetime: string;
    timing: string | null;
    eps_estimate: number | null;
    eps_reported: number | null;
    surprise_pct: number | null;
    revenue_estimate?: number | null;
    revenue_reported?: number | null;
    country: string | null;
    region: string | null;
  }[];
  offset: number;
  source: string;
}

/** GET /mkt/wcrs — cross rates and 1-day changes between major currencies. */
export interface WcrsResponse {
  currencies: string[];
  matrix: Record<string, Record<string, number>>;
  change_1d: Record<string, Record<string, number>>;
  strength_vs_usd: { ccy: string; usd_change_1d: number }[];
  as_of: string | null;
  note: string;
  checks: string[];
  previous_basis: Record<string, string>;
  source: string;
}

/** GET /mkt/btmm — money-market and bond yields with changes. */
export interface BtmmResponse {
  groups: {
    group: string;
    rows: {
      series: string;
      name: string;
      value: number;
      date: string;
      change_1w_bp: number | null;
      change_1m_bp: number | null;
      change_3m_bp: number | null;
      change_1y_bp: number | null;
      spark: number[];
    }[];
  }[];
  units: string;
  source: string;
  stale?: boolean;
  stale_age_s?: number;
}

export interface ImapRow { symbol: string; name: string; sector: string; market_cap_usd: number; price: number; change_1d: number | null; change_5d: number | null }
export interface ImapSector { sector: string; market_cap_usd: number; count: number; change_1d: number | null; change_5d: number | null }
/** GET /mkt/imap — a country's market heatmap by sector. */
export interface ImapResponse {
  country: string;
  rows: ImapRow[];
  sectors: ImapSector[];
  countries: string[];
  note: string;
  source: string;
}

export interface CryptoRow {
  price_source?: string;
  quote_currency?: string;
  price_time?: string | null;
  symbol: string;
  coin: string;
  name: string;
  rank: number;
  price: number;
  market_cap: number | null;
  volume_24h: number | null;
  change_1h: number | null;
  change_24h: number | null;
  change_7d: number | null;
  change_30d: number | null;
  ath_change: number | null;
  spark: number[];
  live?: boolean;
}
/** GET /mkt/crypto — the top coins by market cap. */
export interface CryptoResponse {
  rows: CryptoRow[];
  total_market_cap: number | null;
  btc_dominance: number | null;
  source: string;
}

/** GET /mkt/futures — the futures roots that have curves. */
export interface FuturesRootsResponse {
  roots: { root: string; name: string; exchange: string }[];
}
export interface FuturesPoint {
  contract: string;
  month: string;
  price: number;
  last_date: string;
  change_1d: number | null;
  price_1m_ago: number | null;
  price_1y_ago: number | null;
}
/** GET /mkt/futures/{root} — one commodity's futures curve. */
export interface FuturesCurveResponse {
  root: string;
  name: string;
  exchange: string;
  points: FuturesPoint[];
  front: FuturesPoint;
  slope: number;
  slope_months: number;
  full_slope: number | null;
  last_month: string;
  annualised_roll_yield: number | null;
  shape: string;
  note: string;
  source: string;
}

export interface CurveTenorPoint { tenor: number; yield: number }
export interface GovCurve {
  code: string;
  name: string;
  date: string;
  source: string;
  points: (CurveTenorPoint & { change_1w_bp: number | null; change_1m_bp: number | null })[];
  week_ago: { date: string; points: CurveTenorPoint[] } | null;
  month_ago: { date: string; points: CurveTenorPoint[] } | null;
  slope_2s10s_bp: number | null;
}
/** GET /mkt/gc — government yield curves by country. */
export interface GcResponse {
  curves: Record<string, GovCurve>;
  /** Country code → why its curve is missing. */
  unavailable: Record<string, string>;
  order: string[];
  note: string;
  source: string;
}

export interface NewsItem {
  title: string;
  source: string;
  url: string;
  summary: string;
  time: string;
  sentiment: number;
  countries: string[];
  region: string | null;
  regions: string[];
  tickers?: string[];
}
/** GET /mkt/news — the news hub, filterable by region, country and query. */
export interface NewsResponse {
  query: string | null;
  region: string | null;
  country: string | null;
  items: NewsItem[];
  sources: string[];
  count: number;
  source: string;
  sentiment_note: string;
  note: string;
}

/** GET /mkt/comp — total-return comparison of several instruments. */
export interface CompResponse {
  pair_observations: Record<string, Record<string, number>>;
  symbols: string[];
  missing: string[];
  period: string;
  start: string;
  /** Growth of 1 per symbol, by date. */
  curve: ({ date: string } & Record<string, number | string | null>)[];
  stats: {
    symbol: string;
    total_return: number;
    cagr: number | null;
    vol: number | null;
    sharpe: number | null;
    observations: number;
    annualization: number;
    risk_free_rate: number;
    max_drawdown: number;
  }[];
  correlation: Record<string, Record<string, number | null>>;
  note: string;
  as_of: string;
  coverage: string;
  source: string;
}

// ── Free-data views ──────────────────────────────────────────────────────────

/** GET /mkt/swap — SOFR / €STR swap curves from DTCC trades, and US swap spreads. */
export interface SwapResponse {
  date: string;
  curves: {
    code: string;
    name: string;
    points: { tenor: number; rate: number; trades: number; notional: number; low: number; high: number; change_bp: number | null }[];
    history: ({ date: string } & Record<string, number | string | null>)[];
  }[];
  us_swap_spreads: { tenor: number; swap: number; treasury: number; spread_bp: number }[];
  note: string;
  source: string;
}

/** GET /mkt/cdsx — CDS index levels from DTCC trades. */
export interface CdsxResponse {
  date: string;
  rows: {
    name: string;
    maturity: string;
    quote: string;
    level: number;
    trades: number;
    notional: number;
    coupon_bp: number | null;
    index: string;
    change_1d: number | null;
    change_period: number | null;
    since: string;
    widening: boolean;
    history: { date: string; level: number }[];
    spread_equiv_bp?: number;
  }[];
  note: string;
  source: string;
}

/** GET /mkt/cdsa — single-name CDS activity. */
export interface CdsaResponse {
  from: string;
  to: string;
  sessions: number;
  rows: {
    issuer_code: string;
    isin: string | null;
    name: string;
    ticker: string | null;
    sovereign: boolean;
    trades: number;
    notional: number;
    days_traded: number;
    spread_5y_bp: number | null;
    spread_prints: number;
    spread_history: { date: string; spread_bp: number }[];
  }[];
  total_trades: number;
  entities: number;
  with_spreads: number;
  note: string;
  source: string;
}

export interface ExthMover {
  symbol: string;
  name: string | null;
  price: number;
  change: number | null;
  change_pct: number;
  volume: number | null;
  avg_volume: number | null;
  previous_close: number | null;
  market_cap: number | null;
  sector: string | null;
}
/** GET /mkt/exth — extended-hours gainers and losers. */
export interface ExthResponse {
  session: string;
  from: string | null;
  to: string | null;
  gainers: ExthMover[];
  losers: ExthMover[];
  min_market_cap: number;
  note: string;
  source?: string;
}

export interface TranscriptCall {
  id: number;
  date: string;
  fiscal_year: number | null;
  fiscal_quarter: number | null;
  paragraphs: { speaker: string; text: string }[];
  speakers: { speaker: string; chars: number }[];
}
/** GET /mkt/tran/{symbol} — the list of earnings calls and the latest one. */
export interface TranResponse {
  symbol: string;
  calls: { id: number; date: string; fiscal_year: number | null; fiscal_quarter: number | null; paragraphs: number }[];
  latest: TranscriptCall;
  source: string;
}
/** GET /mkt/tran/{symbol}/call/{id} — one call's full text by speaker. */
export type TranCallResponse = TranscriptCall & { symbol: string };
/** GET /mkt/tran/{symbol}/search — matching passages across the calls. */
export interface TranSearchResponse {
  symbol: string;
  query: string;
  terms: string[];
  hits: { date: string; quarter: string; call_id: number; speaker: string; text: string; score: number }[];
  matches: number;
}

/** GET /mkt/bond — corporate-bond breadth from FINRA TRACE. */
export interface BondResponse {
  date: string;
  categories: {
    category: string;
    date: string;
    advances: number;
    declines: number;
    unchanged: number;
    highs_52w: number;
    lows_52w: number;
    trades: number;
    volume: number;
    ad_ratio: number | null;
    history: { date: string; net_advances: number; highs_minus_lows: number }[];
  }[];
  note: string;
  source: string;
}
