/**
 * Quotes, company profile and the per-user market tools (api/routers/marketdata.py, api/marketdata/usertools.py).
 */

/** GET /mkt/quote/{symbol} — one instrument's quote and key stats (fields a venue doesn't publish are null). */
export interface MarketQuote {
  /** Set when Yahoo was unavailable and a backup source answered (api/marketdata/price_fallback.py). */
  fallback?: { source: string; reason: string; note?: string };
  as_of?: string;
  symbol: string;
  name: string;
  type: string;
  exchange: string | null;
  currency: string | null;
  price: number;
  previous_close: number | null;
  change: number | null;
  change_pct: number | null;
  open?: number | null;
  day_high?: number | null;
  day_low?: number | null;
  volume?: number | null;
  avg_volume?: number | null;
  week52_high?: number | null;
  week52_low?: number | null;
  market_cap?: number | null;
  market_state?: string | null;
  exchange_timezone?: string | null;
  quote_time?: number | null;
  delay_minutes?: number | null;
  bid?: number | null;
  ask?: number | null;
  bid_size?: number | null;
  ask_size?: number | null;
  pre_market_price?: number | null;
  pre_market_change_pct?: number | null;
  post_market_price?: number | null;
  post_market_change_pct?: number | null;
  trailing_pe?: number | null;
  forward_pe?: number | null;
  price_to_book?: number | null;
  eps_ttm?: number | null;
  dividend_yield?: number | null;
  beta?: number | null;
  shares_outstanding?: number | null;
  float_shares?: number | null;
  turnover?: number | null;
  turnover_ratio?: number | null;
  amplitude?: number | null;
  avg_volume_10d?: number | null;
  volume_ratio?: number | null;
  source?: string;
  /** Set by lib/cryptoStream when the price comes from the live Coinbase stream. */
  streaming?: boolean;
}

/** A symbol with no history in the window comes back with only `symbol` and a null price. */
export interface QuoteSnapshot { symbol: string; price: number | null; date?: string; change_1d?: number | null; change_1m?: number | null; spark?: number[]; live?: boolean;
  /** Provenance (api/marketdata/usertools.quotes): a daily bar has a date but no trade time. */
  source?: string; feed?: string | null; price_time?: string | null; fetched_at?: string | null }
/** GET /mkt/quotes — snapshot quotes with a sparkline for many symbols. */
export interface QuotesResponse { quotes: QuoteSnapshot[]; retrieved_at?: string; source?: string; cache_seconds?: number; freshness_rule?: string }

/** GET /mkt/profile/{symbol} — what the company or fund is. */
export interface ProfileResponse {
  symbol: string;
  name: string;
  type: string;
  currency: string | null;
  exchange: string | null;
  description: string | null;
  sector?: string | null;
  industry?: string | null;
  country?: string | null;
  website?: string | null;
  employees?: number | null;
  valuation?: Record<string, number | null>;
  analysts?: { target_mean: number | null; target_low: number | null; target_high: number | null; recommendation: string | null; analysts: number | null };
  category?: string | null;
  fund_family?: string | null;
  expense_ratio?: number | null;
  total_assets?: number | null;
  yield?: number | null;
  inception?: number | null;
  ytd_return?: number | null;
  /** Options and futures: the underlying symbol and expiry. */
  underlying?: string | null;
  expiry?: number | string | null;
}

/** GET /mkt/news/{symbol} — company headlines and recent SEC filings. */
export interface CompanyNewsResponse {
  symbol: string;
  news: { title: string; publisher: string; time: string; url: string; summary: string | null }[];
  filings: { form: string; date: string; description: string; url: string }[];
}

/** GET /mkt/tape/{symbol} — today's prints, VWAP and volume profile. */
export interface TapeResponse {
  symbol: string;
  date: string;
  timezone: string;
  prints: { time: string; price: number; volume: number; side: number }[];
  bars: number;
  vwap: number | null;
  high: number;
  low: number;
  volume: number;
  up_volume: number;
  down_volume: number;
  flat_volume: number;
  profile: { price_low: number; price_high: number; volume: number }[];
  method: string;
}

// ── Per-user tools ───────────────────────────────────────────────────────────

/** A watchlist; colleagues' shared lists come back read-only. */
export interface Watchlist {
  id: number;
  owner: string;
  name: string;
  symbols: string[];
  created_at: string | null;
  updated_at: string | null;
  shared: boolean;
  read_only?: boolean;
  shared_by?: string;
}
/** GET /mkt/watchlists. */
export interface WatchlistsResponse { watchlists: Watchlist[] }

export interface PriceAlert {
  id: number;
  owner: string;
  symbol: string;
  kind: string;
  value: number;
  note: string | null;
  active: number;
  created_at: string | null;
  triggered_at: string | null;
  triggered_price: number | null;
  seen: number;
  baseline?: string | null;
  triggered_text?: string | null;
  label: string;
  field_label: string | null;
  /** The level as people read it ("42.0%", "3.0×") for tripwires on reported figures. */
  value_text?: string | null;
}
/** GET /mkt/alerts — the user's alerts and what they can watch. */
export interface AlertsResponse {
  alerts: PriceAlert[];
  kinds: Record<string, string>;
  fields: { fields: Record<string, { label: string; type: string }>; fred: string; news: string };
  delivery: Record<string, boolean>;
}
/** GET /mkt/alerts/triggered — alerts triggered and not yet seen. */
export interface TriggeredAlertsResponse { alerts: PriceAlert[] }

export interface JournalEntry {
  id: number;
  owner: string;
  date: string;
  symbol: string | null;
  side: 'long' | 'short' | 'idea';
  quantity: number | null;
  entry: number | null;
  exit: number | null;
  exit_date: string | null;
  thesis: string | null;
  outcome: string | null;
  tags: string[];
  status: string;
  premortem?: string | null;
  stop?: number | null;
  target?: number | null;
  confidence?: number | null;
  review_date?: string | null;
  created_at: string | null;
  updated_at: string | null;
  return_pct: number | null;
  pnl: number | null;
  reward_risk: number | null;
  review_due: boolean;
}
/** GET /mkt/journal — trade journal entries and their statistics. */
export interface JournalResponse {
  entries: JournalEntry[];
  stats: {
    entries: number;
    closed: number;
    open: number;
    win_rate: number | null;
    avg_return: number | null;
    avg_win: number | null;
    avg_loss: number | null;
    total_pnl: number | null;
    reviews_due: number;
    with_premortem: number;
    calibration: { confidence: number; trades: number; win_rate: number; avg_return: number }[];
  };
}

/** A team note on an instrument (GET /mkt/notes). */
export interface TeamNote { id: number; author: string; target: string; text: string; created_at: string | null }
