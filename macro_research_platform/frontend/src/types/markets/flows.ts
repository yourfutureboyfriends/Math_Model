import type { InsiderTrade } from './terminal';
/**
 * Capital flows, short interest, supply chain, economic surprise and tracking payloads
 * (api/routers/marketdata.py → /api/v1/mkt/flow/…, si, splc, ecst, ship/…, fly/…, tracking/…, quakes).
 */

export interface TicFlows { total: number; treasuries?: number; agency?: number; corp_bonds?: number; stocks?: number; govt_bonds?: number }
export interface TicCountryFlows { iso2: string; name: string; m1: TicFlows; m3: TicFlows; m12: TicFlows; holdings: number | null }
/** GET /mkt/flow/tic — Treasury TIC cross-border portfolio flows. */
export interface FlowTicResponse {
  latest: string;
  months: string[];
  into_us: TicCountryFlows[];
  out_of_us: TicCountryFlows[];
  total_into_us: TicFlows;
  total_out_of_us: TicFlows;
  units: string;
  source: string;
  as_of: string;
  note: string;
}
/** GET /mkt/flow/tic/{iso} — one country's TIC history. */
export interface TicCountryResponse {
  iso2: string;
  name: string;
  rows: TicCountryRow[];
  units: string;
  source: string;
}
export interface TicCountryRow {
  date: string;
  in_total: number | null;
  in_treasuries: number | null;
  in_agency: number | null;
  in_corp_bonds: number | null;
  in_stocks: number | null;
  holdings_us_securities: number | null;
  holdings_treasuries: number | null;
  out_total: number | null;
  out_govt_bonds: number | null;
  out_corp_bonds: number | null;
  out_stocks: number | null;
  us_holdings_there: number | null;
}
/** GET /mkt/flow/bis — BIS cross-border bank claims. */
export interface FlowBisResponse {
  quarter: string;
  quarters: string[];
  countries: { iso2: string; last_q: number | null; four_q: number | null; claims: number | null; pct_of_claims: number | null }[];
  units: string;
  source: string;
  note: string;
}
export interface EtfFlowEstimate {
  as_of?: string;
  aum_usd?: number;
  since?: string;
  quality: string;
  valuation_basis?: string;
  last_usd?: number;
  last_dates?: string[];
  week_usd?: number;
  week_start?: string;
  week_end?: string;
  week_days?: number;
  baseline_aum_usd?: number;
  week_pct_start_aum?: number;
  price_change_same_window?: number;
  price_window?: string[];
  note?: string;
}
/** An estimate with the weekly window filled in (quality 'estimated'). */
export type EstimatedEtfFlow = EtfFlowEstimate & Required<Pick<EtfFlowEstimate, 'week_usd' | 'week_pct_start_aum' | 'price_change_same_window'>>;
/** GET /mkt/flow/etf — ETF money flow by group. */
export interface FlowEtfResponse {
  rows: EtfFlowRow[];
  snapshots: number;
  first_snapshot: string;
  source: string;
  note: string;
  stale?: boolean;
  stale_age_s?: number;
}
export interface EtfFlowRow {
  symbol: string;
  group: string;
  label: string;
  iso2?: string;
  price: number;
  chg_1w: number | null;
  chg_1m: number;
  mf_1w: number | null;
  mf_1m: number | null;
  dollar_volume: number | null;
  volume_surge: number;
  flows: EtfFlowEstimate;
}
/** GET /mkt/flow/crypto — stablecoin supply by chain. */
export interface FlowCryptoResponse {
  total: number | null;
  chg_7d: number | null;
  chg_30d: number | null;
  chg_90d: number | null;
  history: { date: string; usd: number }[];
  chains: { chain: string; usd: number; chg_7d?: number | null; chg_30d?: number | null }[];
  source: string;
  note: string;
}
/** A type alias (not an interface) so chart rows accept it as a record. */
export type LiquidityRow = { date: string; net_liquidity: number; fed_balance_sheet: number; tga: number; reverse_repo: number };
/** GET /mkt/flow/liquidity — Fed net liquidity. */
export interface FlowLiquidityResponse {
  rows: LiquidityRow[];
  latest: LiquidityRow;
  chg_4w: number;
  chg_13w: number;
  units: string;
  source: string;
  note: string;
}

/** US short interest (FINRA) and daily short volume. */
export interface UsShortInterest {
  market?: undefined;
  symbol: string;
  official: { shares_short: number; prior: number | null; change: number | null; percent_of_float: number | null; percent_of_shares: number | null; days_to_cover: number | null; as_of: string } | null;
  daily: { date: string; short_volume: number; total_volume: number; ratio: number }[];
  ratio_latest: number;
  ratio_20d: number;
  ratio_prev_20d: number | null;
  ratio_zscore: number | null;
  note: string;
  source: string;
}

export interface SupplyChainLink { latest_form?: string; filings?: {date: string; form: string; terms: string[]; url: string}[]; name: string; ticker: string | null; cik: string; evidence: string[]; strength: number; confidence: string; latest_10k: string; filing_url: string }
/** GET /mkt/splc/{symbol} — suppliers and competitors named in 10-Ks. */
export interface SplcResponse {
  symbol: string;
  searched_as: string[];
  unavailable?: string[];
  suppliers: SupplyChainLink[];
  customers: SupplyChainLink[];
  competitors: SupplyChainLink[];
  method: string;
  source: string;
}

/** GET /mkt/ecst — the economic surprise index. */
export interface EcstResponse {
  series: { date: string; index: number }[];
  latest: number;
  recent: { date: string; series: string; z: number }[];
  components: Record<string, { transform: string; weight: number }>;
  method: string;
  source: string;
}

/** UK (FCA), Hong Kong (SFC) or Japan (JPX) disclosed short positions (api/marketdata/shorts_intl.py). */
export interface IntlShortInterest {
  symbol: string;
  market: 'UK' | 'HK' | 'JP';
  name: string | null;
  aggregate_pct: number | null;
  as_of: string | null;
  current: boolean;
  shares_short?: number | null;
  value_hkd?: number | null;
  change_pct_points?: number | null;
  history: { date: string; pct: number | null; shares?: number | null }[];
  holders: { holder: string; pct: number; shares: number | null; date: string }[];
  note: string;
  source?: string;
}
/** GET /mkt/si/{symbol} — short interest: US, or the local regulator's disclosures elsewhere. */
export type SiResponse = UsShortInterest | IntlShortInterest;

// ── Tracking ─────────────────────────────────────────────────────────────────

/** GET /mkt/ship/chokepoints — transits through the main chokepoints (PortWatch). */
export interface ChokepointsResponse {
  chokepoints: {
    name: string;
    lat: number;
    lon: number;
    why: string;
    date: string;
    transits_7d: number;
    vs_last_year: number;
    vs_1y_avg: number;
    tankers_7d: number;
    containers_7d: number;
    dry_bulk_7d: number;
    capacity_7d: number;
    series: { date: string; n: number; tankers: number; containers: number; dry_bulk: number }[];
  }[];
  as_of: string;
  source: string;
  note: string;
}

/** GET /mkt/quakes — recent earthquakes near ports and chokepoints. */
export interface QuakesResponse {
  quakes: {
    nearest_chokepoint: string;
    chokepoint_km: number;
    trade_risk: boolean;
    time: string;
    mag: number;
    place: string;
    lat: number;
    lon: number;
    depth_km: number;
    tsunami: boolean;
    alert: string | null;
    url: string;
    nearest_port: string;
    port_km: number;
  }[];
  source: string;
}

export interface TrackingProvider { id: string; kind: string; name: string; configured: boolean; enabled: boolean; active: boolean; daily_request_limit: number; status: string; last_success?: number | null }
/** GET /mkt/tracking/coverage — source readiness and regional coverage. */
export interface TrackingCoverageResponse {
  source: string;
  kind: string;
  as_of: number;
  regions: { id: string; name: string; lat: number; lon: number; radius_km: number; observed: number; median_age_s: number | null; p95_age_s: number | null; coverage: string }[];
  providers: TrackingProvider[];
  base_feed: { mode: string; configured?: boolean; credentials_complete?: boolean; authentication_succeeded?: boolean };
  sweep?: { provider: string; lat: number; lon: number; last_attempt: number | null; last_success: number | null; revisit_s: number; accepted: number | null; status: string }[];
  note: string;
}
/** GET /mkt/tracking/region — a bounded licensed sample around one port. */
export interface TrackingRegionResponse { region: string; vessels: unknown[]; providers: TrackingProvider[]; computed_at: number; scope: string }
/** GET /mkt/tracking/benchmark — 14 days of acquisition evidence (api/marketdata/global_tracking.py). */
export interface TrackingBenchmarkResponse {
  days: number;
  samples: { provider: string; region: string; samples: number; accepted_reports: number; rejected_reports: number; mean_sample_median_age_s: number | null; worst_sample_p95_age_s: number | null; failed_samples: number }[];
  note: string;
}
/** GET /mkt/tracking/trade — port calls and cargo for the China and global ports. */
export interface TrackingTradeResponse {
  as_of: string;
  ports: { port: string; as_of: string; reporting_terminals: number; imports_t_day: number | null; exports_t_day: number | null; calls_day: number | null; tonnes_day: number | null; tonnes_yoy: number | null; window_days: number; complete_window: boolean; note: string }[];
  partial: boolean;
  source: string;
  basis: string;
  comparison: string;
}

/** GET /mkt/flow/disclosures/{symbol} — Form 4 insider activity with plan and amendment flags. */
export interface DisclosuresResponse {
  symbol: string;
  company: string;
  insiders: {
    window_days: number;
    as_of: string;
    purchase_usd_known: number;
    sale_usd_known: number;
    purchase_transactions: number;
    sale_transactions: number;
    distinct_reporting_buyers: number;
    multiple_buyers: boolean;
    planned_transactions: number;
    unknown_plan_transactions: number;
    missing_value_transactions: number;
    excluded_rows: number;
    amendment_affected_groups: number;
    transactions: InsiderTrade[];
    coverage: string;
    filings_requested: number;
    filings_parsed: number;
    oldest_filing: string | null;
    latest_filing: string | null;
    note: string;
  } | null;
  filing_transactions: InsiderTrade[];
  failed_filings: unknown[];
  source: string;
  retrieved_at: string;
  assembled_at: string;
  delay: string;
}
