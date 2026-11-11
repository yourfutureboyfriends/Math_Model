/**
 * Stock idea screens (api/stock_ideas.py → GET /api/v1/stock/ideas): global set-up / timing screen, breadth by
 * market class, region and country, and the track record of past buy lists.
 */

export interface StockIdea {
  symbol: string;
  name: string;
  sector: string;
  country: string;
  country_name: string;
  market_class: string;
  region: string;
  currency: string;
  exchange: string;
  mcap_usd: number | null;
  price: number;
  px_to_usd: number | null;
  setup_score: number;
  timing_score: number;
  timing_state: string;
  verdict: string;
  verdict_label: string;
  market_ok: boolean;
  rationale: string[];
  risks: string[];
  watchlist: boolean;
  entry_low: number | null;
  entry_high: number | null;
  stop: number | null;
  target: number | null;
  target_basis: string;
  reward_risk: number | null;
  shares: number | null;
  pct_nav: number | null;
  notional_usd: number | null;
  upside: number | null;
}

export interface BreadthGroup { key: string; name: string; names: number; above_200d: number; strong: number; avg_setup: number }

export interface StockIdeasResponse {
  available: boolean;
  reason?: string;
  as_of?: string;
  date?: string;
  universe?: string;
  universe_size?: number;
  screened?: number;
  stage2?: number;
  build_seconds?: number;
  market?: { ok: boolean; spx_above_200d?: boolean; index_above_200d?: boolean; index?: string; vix?: number | null; evidence: string };
  stage2_verdicts?: Record<string, number>;
  fundamentals_coverage?: number;
  buy?: StockIdea[];
  pullback?: StockIdea[];
  watchlist?: { symbol: string; verdict: string }[];
  by_class?: BreadthGroup[];
  by_region?: BreadthGroup[];
  by_country?: BreadthGroup[];
  sector_counts?: { sector: string; names: number; strong: number; avg_setup: number }[];
  breadth_above_200d?: number;
  previous_buy?: string[];
  previous_date?: string;
  changes?: { new: string[]; dropped: string[] };
  track_record?: {
    ideas: number; avg_return: number | null; avg_excess: number | null; beat_spx: number | null; since: string;
    /** Why there is no record yet. */
    message?: string;
    recent?: { date: string; symbol: string; return: number | null; spx_return: number | null; excess: number | null }[];
  } | null;
  status?: { running: boolean; running_for_s?: number | null; error?: string | null };
  stale?: boolean;
}

// ── Position manager (api/stock_manage.py: /api/v1/stock/positions/manage, /stock/manage, /stock/entry-check,
//    /stock/exit-evidence; the Futu account via /api/v1/futu/positions/manage) ──
export interface ExitSignal { action: string; evidence: string; source?: string }
/** One held position with the model's action (EXIT / TRIM / TIGHTEN / ADD / HOLD) and the evidence for it. */
export interface ManagedPosition {
  available?: boolean;
  reason?: string;
  symbol: string;
  name?: string;
  side: string;
  action: string;
  label: string;
  status?: string;
  entry_price: number | null;
  entry_date: string | null;
  entry_date_assumed?: boolean;
  price: number | null;
  currency?: string;
  stop: number | null;
  stop_basis?: string;
  stop_distance_pct: number | null;
  r_multiple: number | null;
  stops?: { sma200?: number | null };
  money_at_risk?: number | null;
  shares?: number | null;
  target?: number | null;
  signals?: ExitSignal[];
  news?: { available?: boolean; reason?: string; window_days?: number; avg_tone?: number | null; items?: { sentiment: number; title: string; url?: string }[] };
  insiders?: { available?: boolean; reason?: string; buyers_6m?: number; open_market_buys_6m?: number; open_market_sales_6m?: number };
  entry_model?: { verdict?: { label: string; detail?: string } } | null;
  /** The Futu position behind this row, when the source is the Futu account. */
  futu?: { currency?: string; market_value?: number | null; unrealized_pl?: number | null } | null;
}
export interface PositionBook { source?: string; summary?: Partial<Record<'EXIT' | 'TRIM' | 'TIGHTEN' | 'ADD' | 'HOLD', number>>; positions: ManagedPosition[] }

/** GET /api/v1/stock/exit-evidence: exit rules compared on past trades (a background job). */
export interface ExitEvidence {
  running?: boolean;
  error?: string | null;
  result?: {
    rules: {
      rule: string; label: string; trades: number; win_rate: number | null; avg_return: number | null; profit_factor: number | null;
      return_per_year_held: number | null; worst: number | null; first_half?: { profit_factor: number | null }; second_half?: { profit_factor: number | null };
    }[];
    caveat: string;
    computed_at: string;
    cost_round_trip: number;
    period: string;
    universe?: string[];
  } | null;
}

/** POST /api/v1/stock/entry-check: the model's buy zone, and a grade of the price entered. */
export interface EntryCheckResponse {
  symbol: string;
  side: string;
  recommended?: {
    verdict?: { label: string; detail?: string };
    entry_low: number | null; entry_high: number | null; price: number | null; currency?: string; stop: number | null;
    target: number | null; target_basis?: string; reward_risk: number | null; shares?: number | null;
    fill_probability_at_zone_top?: number | null; note?: string;
  };
  your_price?: { price: number; grade: string; label: string; reasons: string[]; stop: number | null; target: number | null; reward_risk: number | null } | null;
  at_entry_date?: { verdict?: string } | null;
}
