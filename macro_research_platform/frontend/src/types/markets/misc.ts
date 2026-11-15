/**
 * Remaining market payloads: statements, overview, screener metadata, analyst actions, Futu market depth,
 * the per-instrument context strip and the AI assistant status.
 */

export interface StatementTable {
  periods: string[];
  rows: { item: string; values: (number | null)[] }[];
  /** The first `key_lines` rows are the headline lines. */
  key_lines: number;
}
/** Yahoo statements for companies outside SEC coverage, keyed by table (income, balance, cashflow, and `_q` quarterly). */
export interface YahooStatements {
  ticker: string;
  provider: 'yahoo';
  tables: Record<string, StatementTable | undefined>;
  ratios: Record<string, number | null> | null;
  currency: string | null;
  source: string;
}
/** SEC XBRL statements: one record per fiscal period. */
export interface SecStatements {
  ticker: string;
  provider: 'sec';
  currency?: undefined;
  tables?: undefined;
  cik: number;
  name: string;
  /** One row per fiscal period: `period_end` plus each statement line. */
  annual: ({ period_end: string } & Record<string, string | number | null>)[];
  quarterly: ({ period_end: string } & Record<string, string | number | null>)[];
  ttm: Record<string, number | string | null> | null;
  ratios: Record<string, number | null> | null;
  shares_outstanding: { end: string; val: number; filed: string } | null;
  tags: Record<string, string>;
  labels: Record<string, string>;
  balance: Record<string, number | null> | null;
  balance_as_of: string | null;
  filings: { accession: string; filed: string; form: string; url: string }[];
  source: string;
}
/** GET /mkt/statements/{symbol} — SEC filings for US filers, Yahoo tables elsewhere. */
export type StatementsResponse = SecStatements | YahooStatements;

/** GET /mkt/meta — screener regions, sectors and sorts. */
export interface MarketMetaResponse {
  regions: { id: string; name: string; currency: string }[];
  sectors: string[];
  sorts: string[];
  overview_groups: string[];
}

export interface OverviewRow {
  symbol: string;
  name: string;
  price: number;
  date: string;
  change_1d?: number | null;
  change_1m?: number | null;
  change_ytd?: number | null;
  spark: number[];
  is_yield?: boolean;
  change_1d_bp?: number | null;
  change_1m_bp?: number | null;
  change_ytd_bp?: number | null;
  live?: boolean;
}
export interface OverviewGroup { group: string; rows: OverviewRow[]; is_yield: boolean }
/** GET /mkt/overview — the cross-asset board. */
export interface OverviewResponse { groups: OverviewGroup[]; as_of: string; source: string }

/** GET /mkt/actions — analyst rating changes and company guidance (Benzinga). */
export interface ActionsResponse {
  ratings: {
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
  }[];
  guidance: {
    date: string;
    ticker: string;
    name: string;
    period: string;
    eps_low: number | null;
    eps_high: number | null;
    eps_prior_low: number | null;
    eps_prior_high: number | null;
    eps_consensus: number | null;
    revenue_low: number | null;
    revenue_high: number | null;
    direction: string | null;
    notes: string;
    importance: number;
  }[];
  days: number;
  counts: Record<string, number>;
  source: string;
}

// ── Futu (api/providers/futu_provider.py) ────────────────────────────────────

export interface FutuStatusResponse {
  connected: boolean;
  reason?: string;
  logged_in?: boolean;
  trade_logged_in?: boolean;
  markets?: Record<string, string | null>;
  /** Quote rights and quotas, e.g. hk_qot_right: 'LV2'. */
  entitlements?: Record<string, string | number | null>;
  server_version?: string | number | null;
}
export interface FutuLevel { price: number; volume: number; orders: number }
export interface FutuBookResponse { symbol: string; code: string; bids: FutuLevel[]; asks: FutuLevel[]; time: string | null; source: string }
export interface FutuTicksResponse {
  symbol: string;
  code: string;
  ticks: { time: string; price: number; volume: number; turnover: number | null; side: number }[];
  buy_volume: number;
  sell_volume: number;
  buy_share: number | null;
  source: string;
}
export interface FutuFlowResponse {
  symbol: string;
  code: string;
  intraday: { time: string; net_inflow: number | null; main_inflow: number | null }[];
  by_order_size: Record<string, { in: number | null; out: number | null; net: number }>;
  update_time: string | null;
  note: string;
  source: string;
}
export interface FutuBroker { broker: string; broker_id: number | string; level: number }
export interface FutuBrokersResponse { symbol: string; code: string; bid: FutuBroker[]; ask: FutuBroker[]; source: string }

/** GET /mkt/context/{symbol} — what the platform knows about this instrument (api/context.py). */
export interface RegimeStance { regime?: string | null; stance?: string | null; rationale?: string; confidence?: number | null; economy?: string | null; probability?: number | null; as_of?: string | null; unavailable?: string }
export interface InstrumentContextResponse {
  symbol: string;
  name: string | null;
  quote_type: string | null;
  /** Unix seconds. */
  earnings_date?: number | null;
  macro?: { sector: string | null; industry: string | null; sector_etf: string | null; country: string | null; signal: RegimeStance; model: RegimeStance } | null;
  book?: {
    fund?: { quantity: number | string | null; avg_cost: number | null; book: string | null; entry_date: string | null }[];
    futu?: { quantity: number | string | null; market_value: number | null; unrealized_pl: number | null; currency: string | null }[];
    futu_unavailable?: boolean;
    unavailable?: string;
  } | null;
  valuation?: { per_share: number | null; price: number | null; upside: number | null; model: string | null; currency: string | null; unavailable?: string } | null;
  yours?: {
    alerts: { kind: string; value: number; active: boolean }[];
    journal: { date: string; side: string; status: string; return_pct: number | null }[];
    journal_count: number;
    notes: { author: string; text: string; at: string | null }[];
    notes_count: number;
    unavailable?: string;
  } | null;
  pe?: { deals: { id: number; name: string; stage: string; irr: number | null }[] } | null;
}

/** GET /api/v1/ai/status — the research assistant's model and tools. */
export interface AiStatusResponse { provider: string; model: string; available: boolean; models: string[]; note: string; tools: string[] }
