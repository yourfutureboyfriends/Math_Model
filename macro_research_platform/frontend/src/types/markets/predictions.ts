/**
 * Prediction-market payloads (api/marketdata/predmarkets.py, predarb.py → /api/v1/mkt/pred/…):
 * Kalshi and Polymarket events, history, order books, movers, cross-venue pairs, arbitrage and the macro board.
 */

export interface PredOutcome { name: string; price: number; token?: string }

/** One market (question) inside an event, as listed in the catalog. */
export interface PredMarketSummary {
  id: string;
  series?: string | null;
  label: string;
  yes: number;
  bid: number | null;
  ask: number | null;
  chg_1d: number | null;
  volume_24h: number;
  end: string | null;
  binary: boolean;
  outcomes: PredOutcome[];
  spread: number | null;
  thin: boolean;
}
/** A market with its detail fields (event pages and the macro board). */
export interface PredMarket extends PredMarketSummary {
  question: string;
  last: number | null;
  chg_1w: number | null;
  volume: number;
  liquidity: number;
  open_interest?: number;
  rules: string;
}

interface PredEventBase {
  venue: string;
  id: string;
  slug?: string;
  series?: string;
  title: string;
  subtitle?: string;
  category: string;
  tags: string[];
  volume_24h: number;
  volume: number;
  liquidity: number;
  open_interest: number;
  end: string | null;
}
/** An event in the catalog (browse, related). */
export interface PredEventSummary extends PredEventBase {
  n_markets: number;
  markets: PredMarketSummary[];
}
/** GET /mkt/pred/event/{venue}/{id} — one event with full market detail. */
export interface PredEvent extends PredEventBase {
  description: string;
  markets: PredMarket[];
}

export interface VenueTotals { events: number; markets: number; volume_24h: number }
/** GET /mkt/pred/browse — the catalog across both venues. */
export interface PredBrowseResponse {
  total: number;
  offset: number;
  events: PredEventSummary[];
  /** [category, count] pairs. */
  categories: [string, number][];
  venues: Record<string, VenueTotals>;
  as_of: string;
  note: string;
  source: string;
}

/** GET /mkt/pred/history/{venue}/{id} — implied probability over time. */
export interface PredHistoryResponse {
  venue: string;
  id: string;
  span: string;
  rows: { date: string; p: number }[];
}

export interface BookLevel { price: number; size: number }
/** GET /mkt/pred/book/{venue}/{id} — the live order book. */
export interface PredBookResponse {
  venue: string;
  id: string;
  bids: BookLevel[];
  asks: BookLevel[];
  best_bid: number | null;
  best_ask: number | null;
  unit: string;
}

/** GET /mkt/pred/movers — today's biggest probability moves. */
export interface PredMoversResponse {
  rows: {
    venue: string;
    event_id: string;
    event: string;
    category: string;
    label: string;
    market_id: string;
    series: string | null;
    yes: number;
    chg_1d: number;
    volume_24h: number;
    end: string | null;
  }[];
  note: string;
}

export interface CrossVenueSide { id: string; title: string; volume_24h: number; end: string | null }
/** GET /mkt/pred/cross — the same question on both venues. */
export interface PredCrossResponse {
  pairs: {
    poly: CrossVenueSide;
    kalshi: CrossVenueSide;
    match: number;
    category: string;
    outcomes: { label: string; poly: number; kalshi: number; gap: number; kalshi_label: string }[];
    max_gap: number | null;
  }[];
  note: string;
}

/** The size available at a positive edge after walking both books. */
export interface ArbExecutable {
  contracts: number;
  outlay?: number;
  fees?: number;
  profit?: number;
  edge_per_contract?: number;
  error?: string;
}
export type ArbDirection = 'poly_yes_kalshi_no' | 'kalshi_yes_poly_no';
/** One direction of a cross-venue trade at the touch. */
export interface ArbQuote {
  dir: ArbDirection;
  yes_venue: string;
  yes_price: number;
  no_venue: string;
  no_price: number;
  cost: number;
  edge: number;
  executable?: ArbExecutable;
}
export interface ArbRow extends ArbQuote {
  poly_event: string;
  poly_question: string;
  poly_slug: string | null;
  poly_token: string;
  kalshi_event: string;
  kalshi_question: string;
  kalshi_ticker: string;
  kalshi_series: string | null;
  poly_yes: number;
  kalshi_yes: number;
  gap: number;
  match: number;
  match_how: string;
  end: string | null;
  days: number | null;
  annualized: number | null;
  treasury_yield: number | null;
  flags: string[];
  poly_rules: string;
  kalshi_rules: string;
}
/** GET /mkt/pred/arb — Polymarket ↔ Kalshi arbitrage scan. */
export interface PredArbResponse {
  rows: ArbRow[];
  matched_questions: number;
  arbs: number;
  fees: { kalshi_rate: number; poly_fee: number };
  as_of: string;
  note: string;
}
export interface ArbLeg { question: string | null; yes: number | null; bid: number | null; ask: number | null; end: string | null; rules: string | null }
/** GET /mkt/pred/arb/check — one user-chosen pair. */
export interface PredArbCheckResponse {
  poly: ArbLeg;
  kalshi: ArbLeg;
  directions: ArbQuote[];
  fees: { kalshi_rate: number; poly_fee: number };
}

/** GET /mkt/pred/macro — macro events by group, and the Fed path on both venues vs futures. */
export interface PredMacroResponse {
  groups: Record<string, PredEvent[]>;
  fed: {
    rows: { move_bp: number; polymarket?: number | null; kalshi?: number | null; futures?: number | null }[];
    polymarket_event: string | null;
    kalshi_event: string | null;
    kalshi_thresholds: { above: number; p: number }[];
    kalshi_note: string;
    futures: { meeting: string; probabilities: Record<string, number>; change_bp: number; target_upper: number; target_lower: number } | null;
  };
  note: string;
}

/** GET /mkt/pred/related — events matching a free-text query. */
export interface PredRelatedResponse {
  terms: string[];
  events: PredEventSummary[];
}
