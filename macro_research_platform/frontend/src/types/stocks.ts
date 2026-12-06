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
  /** Factor profile from the fundamental screener (0–100 within the sector); null when the stock isn't covered. */
  profile?: { value: number | null; quality: number | null; growth: number | null; momentum: number | null; low_vol: number | null } | null;
}

export interface BreadthGroup { key: string; name: string; names: number; above_200d: number; strong: number; avg_setup: number }

export interface StockIdeasResponse {
  available: boolean;
  /** Ideas set aside for a quality score below the floor (bottom of their sector). */
  quality_set_aside?: { symbol: string; name: string; verdict: string; quality: number }[];
  quality_floor?: number;
  profile_coverage?: number | null;
  reason?: string;
  as_of?: string;
  date?: string;
  universe?: string;
  universe_size?: number;
  screened?: number;
  stage2?: number;
  build_seconds?: number;
  market?: { ok: boolean; spx_above_200d?: boolean; index_above_200d?: boolean; index?: string; vix?: number | null; evidence: string };
  macro_candidates?: Array<Pick<StockIdea, 'symbol' | 'name' | 'country' | 'sector' | 'region' | 'market_class'> & { factors: Record<string, { correlation: number; beta: number; market_beta?: number; replay?: Record<string, { week: string; proxy_pct: number; market_pct: number; stock_pct: number | null }>; weeks: number; through: string }> }>;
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

// ── Stock timing (GET /api/v1/stock/timing?symbol=…, /stock/screen, /stock/search) ──
/** One evidence block of the set-up score (trend, momentum, 52-week high, earnings, analysts, quality). */
export interface TimingComponent { score: number | null; evidence: string; [detail: string]: string | number | null }
export interface StockTimingResponse {
  available: boolean;
  reason?: string;
  symbol: string;
  name: string;
  sector: string | null;
  currency: string;
  exchange?: string;
  asset_type?: string;
  country?: string;
  country_name?: string;
  listing_country?: string;
  market_class?: string;
  region?: string;
  benchmark?: string;
  home_currency?: string;
  px_to_usd?: number | null;
  price: number;
  as_of: string;
  setup_score: number;
  timing?: { score: number | null; rsi14?: number; atr14?: number; sma20?: number; atr_from_sma20?: number; state: string; evidence: string };
  market?: { ok: boolean; spx_above_200d?: boolean; index_above_200d?: boolean; index?: string; vix?: number | null; evidence: string };
  verdict?: { code: string; label: string; detail: string };
  components?: Record<string, TimingComponent | undefined> & {
    analysts?: TimingComponent & {
      recommendation_mean?: number | null; target_mean?: number | null; target_high?: number | null; target_low?: number | null;
      upside?: number | null; analysts?: number; upgrades?: number; downgrades?: number; target_raises?: number; target_cuts?: number;
    };
  };
  weights?: Record<string, number>;
  levels?: {
    entry_low: number; entry_high: number; entry: number; stop: number; target: number; target_basis: string; high_52w?: number;
    reward_risk: number | null; stop_basis: string; shares: number; notional: number; notional_local?: number; px_to_usd?: number;
    pct_nav: number; risk_usd: number; sizing_basis: string;
  } | null;
  revisions: { date: string; firm: string; to_grade: string; from_grade: string; action: string; target: number | null; prior_target: number | null; target_change: number | null }[];
  earnings?: { date: string; estimate: number | null; reported: number | null; surprise_pct: number | null }[];
  next_earnings?: { next_date: string | null; days: number | null; applied: string | null } | null;
  valuation?: Record<string, number | null>;
  backtest?: { period: string; rules: string } & Partial<Record<'21d' | '63d', { signals: number; avg_return: number | null; hit_rate: number | null; base_avg_return: number | null; base_hit_rate: number | null }>> | null;
  chart: { date: string; close: number; sma50: number | null; sma200: number | null; buy: boolean }[];
  methodology?: string;
  overlays: {
    news?: { available: boolean; items?: { time?: string; title: string; publisher: string; url?: string; sentiment: number }[]; count: number; avg_tone: number | null; window_days: number };
    insiders?: { available: boolean; open_market_buys_6m?: number; open_market_sales_6m?: number; buyers_6m?: number; sellers_6m?: number };
  };
}
/** GET /api/v1/stock/screen: the timing verdict for the watchlist / universe. */
export interface StockScreenResponse {
  available: boolean;
  as_of?: string;
  rows?: { symbol: string; name: string; status?: string; verdict: string; verdict_label: string; setup_score: number | null; timing_state: string; momentum?: number | null; upside?: number | null; reward_risk?: number | null; available?: boolean }[];
  unavailable?: string[];
  counts?: Record<string, number>;
}
/** One hit on GET /api/v1/stock/search?q=…. */
export interface StockSearchResult { symbol: string; name: string; exchange?: string; type?: string; asset_type?: string; country?: string; country_name?: string; sector?: string | null; in_universe?: boolean }

// ── Pre-trade assessment (POST /api/v1/trading/pretrade-assessment) ──
type CostLine = { value: number | null; basis?: string } | null;
export interface PretradeAssessment {
  symbol: string;
  side: string;
  base_currency?: string;
  generated_at: string;
  disclaimer: string;
  security: { name: string; exchange: string; market_cap: number | null; msci_world_membership?: string | null };
  price: { last: number | null; bid: number | null; ask: number | null; currency?: string; quote_time: string; delay_minutes: number | null; market_state?: string | null };
  size: { quantity: number; notional_local: number | null; notional_base: number | null; weight_before: number | null; weight_after: number | null; sector: string | null; sector_weight_after: number | null; cash_weight_after: number | null };
  liquidity: {
    available: boolean; adv20_shares: number | null; adv30_shares: number | null; adtv20_base: number | null; adtv30_base: number | null;
    order_pct_adv20: number | null; participation_cap: number; sessions_at_cap: number | null;
  };
  costs: {
    commission_bps?: CostLine; half_spread_bps?: CostLine; fx_conversion_bps?: CostLine; taxes_bps?: CostLine;
    impact_bps: { single_session: number | null; staged_at_cap: number | null };
    total_bps: number | null; total_base: number | null; note: string;
  };
  technicals: {
    available?: boolean; reason?: string; benchmark?: string; trend: string; rsi14: number | null; atr14_pct: number | null;
    vol20: number | null; vol60: number | null; vs_sma20: number | null; vs_sma50: number | null; vs_sma200: number | null;
    from_52w_high: number | null; max_drawdown_1y: number | null; max_drawdown_5y: number | null; /** Volume vs its 60-day average, as a fraction. */
    volume_trend: number | null; volume_z: number | null;
    bollinger?: { pct_b: number | null } | null; macd?: { state: string } | null; levels?: { high52w?: number | null; low52w?: number | null } | null;
    /** Window ("3m", "1y" …) → relative return vs the benchmark. */
    relative_strength_vs_benchmark?: Record<string, number | null> | null;
  };
  events: {
    window_end: string;
    next_earnings?: { date: string | null } | null;
    ex_dividend?: { upcoming?: boolean; date: string | null } | null;
    central_banks?: { bank: string; date: string | null; consensus?: string | null }[];
    macro_releases?: { currency: string; title: string; date?: string; impact: string }[];
    exchange?: { mic?: string; status?: string; note?: string; holidays_in_window?: { date: string; name?: string }[] } | null;
  };
  mandate?: { checks?: { rule: string; passed: boolean; detail: string }[] } | null;
  pitch?: {
    id: number; version: number; status: string; analyst: string; decided_by?: string | null; decided_at?: string | null;
    target_weight: number | null; horizon_years: number | null; entry_range: { low: number | null; high: number | null };
    valuation: { bull: number | null; base: number | null; bear: number | null; expected_value: number | null; expected_return: number | null; annualised_expected_return: number | null; reward_to_risk: number | null; in_entry_range: boolean | null };
    kill_criteria?: { type: string; description: string; status: string; observed?: string | number | null }[];
  } | null;
  flags: { level: string; area: string; message: string }[];
  assessment: { verdict: string; blocking: boolean; suggested_execution: string[] };
}

// ── Stock entry backtest (GET /api/v1/stock/backtest) and book attribution (GET /api/v1/portfolio/attribution) ──
export interface TradeGroupStats {
  group?: string;
  trades: number; hit_rate: number | null; avg_r: number | null; median_r?: number | null; t_stat: number | null; avg_return: number | null;
  avg_win_r?: number | null; avg_loss_r?: number | null; profit_factor: number | null; avg_days?: number | null;
  exit_mix?: Partial<Record<'target' | 'stop' | 'time', number>>;
}
export interface PortfolioStats { cagr: number | null; vol?: number | null; sharpe: number | null; max_drawdown: number | null; total_return?: number | null; avg_gross?: number | null; years?: Record<string, number> }
export interface StockBacktestResponse {
  available: boolean;
  reason?: string;
  as_of?: string;
  build_seconds?: number;
  sample?: { stocks: number; markets: number; by_class?: Record<string, number>; start: string; end: string; years: number };
  rules?: { setup?: number; timing?: number; stop_atr: number; target_r: number; max_hold: number; costs?: Record<string, number>; risk_per_trade?: number; max_position?: number };
  /** Variant (model, regime_gate, setup_only, control) → trade stats and the portfolio built from them. */
  variants?: Record<string, { trades: TradeGroupStats; portfolio?: PortfolioStats }>;
  equal_weight?: PortfolioStats;
  tests?: Record<string, { diff_r: number; t_stat: number }>;
  /** Grouping (label, market_class, region …) → stats per group. */
  breakdown?: Record<string, TradeGroupStats[]>;
  curve?: ({ date: string } & Record<string, number | string>)[];
  data_quality?: { excluded_jump_trades: number; rule: string };
  findings?: { tone: string; title: string; text: string }[];
  status?: { running: boolean; stage?: string | null; error?: string | null; running_for_s?: number | null };
}

export interface BookAttributionResponse {
  available: boolean;
  reason?: string;
  contribution?: {
    total_unrealized_pnl: number;
    by_book: { book: string; pnl: number; value: number; positions: number }[];
    by_position?: { symbol: string; book: string; pnl: number; pct_of_pnl: number | null }[];
  } | null;
  factor?: { available: boolean; window?: string | number; portfolio_return: number; systematic_return: number; idiosyncratic_return: number; by_factor: Record<string, number> } | null;
}

// ── Investment pitches (api/routers/pitches.py: /api/v1/pitches …) ──
export interface PitchKillCriterion { type: string; description?: string; level?: number | null; threshold?: number | null; metric?: string; date?: string; status?: string; observed?: string | number | null }
export interface PitchBody {
  thesis: string;
  horizon_years: number;
  valuation_method?: string | null;
  scenarios: Record<'bear' | 'base' | 'bull', { value: number; probability: number }>;
  entry_range?: { low: number; high: number } | null;
  target_weight?: number | null;
  kill_criteria?: PitchKillCriterion[];
  catalysts: { event: string; expected_date: string | null; date_confidence: string }[];
}
export interface PitchSummary { id: number; symbol: string; title: string; analyst: string; status: string; current_version: number; expected_value: number | null; updated_at: string }
export interface PitchListResponse { pitches: PitchSummary[]; kill_types?: string[]; metrics?: string[] }
export interface PitchDetail extends PitchSummary {
  current: PitchBody;
  decided_by?: string | null;
  decided_at?: string | null;
  decision_notes?: string | null;
  quote?: { price: number | null; currency?: string } | null;
  valuation: { bear: number | null; base: number | null; bull: number | null; expected_return: number | null; annualised_expected_return: number | null; reward_to_risk: number | null; in_entry_range: boolean | null };
  kill_criteria_status?: PitchKillCriterion[];
  versions: { version: number; author: string; created_at: string; note?: string | null }[];
}

// ── Portfolios: my portfolio review, the auto (stock entry) book, its replay and the optimiser ──
/** GET /api/v1/portfolio/model-review: each holding with the model's current view. */
export interface ModelReviewResponse {
  available?: boolean;
  reason?: string;
  total_usd?: number | null;
  gross_usd?: number | null;
  /** Action code → number of holdings. */
  counts?: Record<string, number | undefined>;
  holdings?: {
    symbol: string; name: string; side: string; country?: string; weight: number | null; market_value_usd: number | null; pnl_pct: number | null;
    setup_score: number | null; trend?: string; verdict_label?: string; action_label: string; tone: string; reason?: string;
    trailing_stop?: number | null; stop_distance_pct?: number | null;
  }[];
}

export interface AutoPosition {
  id: number; symbol: string; sector?: string; country?: string; shares: number; entry_date: string; entry_price: number; last?: number | null;
  stop?: number | null; target?: number | null; market_value_usd?: number | null; unrealized_usd?: number | null; open_r?: number | null; days_held?: number;
  exit_date?: string; exit_price?: number | null; exit_reason?: string; pnl_usd?: number | null; r_multiple?: number | null;
}
export interface AutoBookSettings {
  enabled?: boolean; capital?: number; risk_per_trade?: number | null; max_positions?: number | null; max_position?: number | null; max_gross?: number | null;
  max_per_sector?: number | null; max_hold?: number; target_r?: number; vol_target?: number | null; max_drawdown?: number | null; exclude_frontier?: boolean;
}
/** GET /api/v1/auto/status: the paper auto book. */
export interface AutoBookStatus {
  settings?: AutoBookSettings;
  equity: number;
  cash: number;
  gross: number;
  paused?: boolean | string | null;
  last_run?: string | null;
  ideas?: { fresh?: boolean } | null;
  stats?: { total_return?: number | null; drawdown?: number | null; hit_rate?: number | null; avg_r?: number | null; closed_trades?: number };
  risk?: { scale?: number | null; effective_risk_per_trade?: number | null };
  positions: AutoPosition[];
  pending: { id: number; symbol: string; setup?: number | null; signal_price?: number | null; signal_stop?: number | null }[];
  closed: AutoPosition[];
  nav?: { date: string; equity: number }[];
  log?: { ts: string; level: string; message?: string }[];
}

export interface AutoVariant {
  key: string;
  label: string;
  avg_gross?: number | null;
  avg_risk_scale?: number | null;
  performance: { cagr: number | null; sharpe: number | null; sortino?: number | null; max_drawdown: number | null; calmar?: number | null; years?: Record<string, number> };
  trades: { trades?: number; avg_r: number | null; hit_rate: number | null; per_year?: number | null; profit_factor: number | null; exit_mix?: Record<string, number> };
}
/** GET /api/v1/auto/backtest: the auto book's rules replayed, with the live record against it. */
export interface AutoBacktestResponse {
  available: boolean;
  reason?: string;
  sample?: { stocks?: number; start?: string; end?: string; years?: number };
  variants?: AutoVariant[];
  curve?: ({ date: string } & Record<string, number | string>)[];
  deflated_sharpe?: { dsr?: number | null; trials?: number; skew?: number | null; kurtosis?: number | null };
  /** cagr_range: [low, high] the backtest implies for the live period. */
  expectation?: { cagr_range?: [number, number] } | null;
  live_vs_backtest?: {
    status?: string; where?: string; days?: number; live_return?: number | null; backtest_range?: Partial<Record<'p5' | 'p50' | 'p95', number>> | null;
    trades?: { live_trades: number; live_avg_r: number | null; live_hit_rate: number | null; backtest_avg_r: number | null; backtest_hit_rate: number | null; z: number | null } | null;
  };
  rules_changed?: boolean | string | null;
  findings?: { tone: string; title: string; text: string }[];
  status?: { running: boolean; stage?: string | null; error?: string | null };
}

/** One weighting method in GET /api/v1/portfolio/optimize. */
export interface OptimiserMethod {
  method: string; label: string; citation?: string; weights: Record<string, number>; vol: number | null; effective_n: number | null; diversification_ratio: number | null;
  walk_forward?: { cagr: number | null; sharpe: number | null; max_drawdown: number | null; turnover_annual: number | null } | null;
}
export interface OptimiserResponse {
  available: boolean;
  reason?: string;
  symbols: string[];
  dropped?: string[];
  methods?: OptimiserMethod[];
  best_out_of_sample?: string | null;
  beats_equal_weight?: string[];
  current: { weights: Record<string, number>; vol: number | null; effective_n: number | null; diversification_ratio: number | null };
  rebalance_to_best: { symbol: string; trade_usd: number }[];
  setup_scores?: Record<string, number | null>;
  curve?: ({ date: string } & Record<string, number | string>)[];
  cap_note?: string;
  notes?: string[];
}
