/**
 * Payloads of the Terminal+ functions (api/routers/marketdata.py → /api/v1/mkt/…):
 * CHART (g), DATA (bdp/bdh), OVDV, CDR, ILBE, YAS/TSY, FXCA, CACS, MGMT, PGEO, DDIS, MRGR (ma), MEMB, FSRC.
 */

/** A chart row: the date plus one value per series key. */
export type SeriesRow = { date: string } & Record<string, number | string | null>;

export interface FormulaLine {
  key: string;
  expr: string;
  last: number;
  date: string;
  m1: number | null;
  y1: number | null;
  min: number;
  max: number;
  percentile: number;
  inputs: string[];
}
/** GET /mkt/g — formula chart. */
export interface FormulaChartResponse {
  lines: FormulaLine[];
  rows: SeriesRow[];
  period: string;
  functions: string[];
  note: string;
  source: string;
}

export interface FieldDef { key: string; label: string }
/** One BDP row: the symbol, the requested fields, or an error. */
export type BdpRow = { symbol: string; error?: string } & Record<string, string | number | boolean | null | undefined>;
/** GET /mkt/bdp — current data for many instruments. */
export interface BdpResponse {
  fields: FieldDef[];
  rows: BdpRow[];
  catalogue: FieldDef[];
  source: string;
}
/** GET /mkt/bdh — one field's history for many instruments; each row is keyed by symbol. */
export interface BdhResponse {
  symbols: string[];
  missing: string[];
  field: string;
  rows: SeriesRow[];
  note: string;
  source: string;
}

/** GET /mkt/ovdv/{symbol} — option-implied vol surface. */
export interface OvdvResponse {
  symbol: string;
  option_root: string;
  spot: number;
  iv30: number | null;
  skew30: number | null;
  rv20: number | null;
  rv60: number | null;
  vrp: number | null;
  term: { expiry: string; dte: number; atm: number | null; skew: number | null; put_wing: number | null; call_wing: number | null }[];
  /** One row per expiry; moneyness keys ("0.950", "1.000", …) hold the implied vol. */
  surface: ({ expiry: string; dte: number } & Record<string, number | string | null>)[];
  moneyness: string[];
  smiles: { expiry: string; dte: number; points: { m: number; iv: number }[] }[];
  contango: number | null;
  history: { date: string; iv30: number; skew30: number | null; rv20: number }[];
  iv_rank: number | null;
  iv_percentile: number | null;
  history_days: number;
  note: string;
  source: string;
}

export interface ExchangeStatus {
  code: string;
  name: string;
  city: string;
  tz: string;
  local_time: string;
  sessions: string[];
  status: string;
  closes_in_min: number | null;
  next_open_utc: string | null;
  opens_in_min: number | null;
  holidays: { date: string; name: string }[];
  utc_offset_h: number;
  holiday_calendar: boolean;
}
/** GET /mkt/cdr — exchange hours and holidays. */
export interface CdrResponse {
  now_utc: string;
  exchanges: ExchangeStatus[];
  note: string;
  source: string;
}

/** GET /mkt/ilbe — breakevens and real yields. */
export interface IlbeResponse {
  series: {
    id: string;
    name: string;
    kind: string;
    last: number;
    date: string;
    chg_1m_bp: number | null;
    chg_1y_bp: number | null;
    percentile_10y: number;
    min_10y: number;
    max_10y: number;
  }[];
  history: SeriesRow[];
  signals: string[];
  note: string;
  source: string;
}

/** GET /mkt/yas — fixed-coupon bond calculator. */
export interface YasResponse {
  ytm: number;
  clean: number;
  dirty: number;
  accrued: number;
  macaulay: number;
  modified: number;
  convexity: number;
  dv01: number;
  next_coupon: string;
  previous_coupon: string;
  coupons_left: number;
  current_yield: number;
  years: number;
  settle: string;
  maturity: string;
  coupon: number;
  frequency: number;
  price_up: number;
  price_down: number;
  shock_bp: number;
  grid: { shift_bp: number; yield: number; price: number; change: number; duration_convexity_estimate: number }[];
  note: string;
}

export interface CurvePoint { years: number; ytm: number }
export interface TreasurySecurity {
  cusip: string;
  type: string;
  coupon: number;
  maturity: string;
  price: number;
  years: number;
  ytm?: number;
  modified?: number;
  dv01?: number;
  convexity?: number;
  accrued?: number;
}
/** GET /mkt/tsy — every Treasury priced from TreasuryDirect. */
export interface TsyResponse {
  price_date: string;
  settle: string;
  securities: TreasurySecurity[];
  curve: { nominal?: CurvePoint[]; real?: CurvePoint[] };
  counts: Record<string, number>;
  note: string;
  source: string;
}

/** GET /mkt/fxca — FX carry ranking. */
export interface FxcaResponse {
  usd_rate: number;
  rows: {
    ccy: string;
    country: string;
    policy_rate: number;
    carry: number;
    vol_3m: number | null;
    carry_to_vol: number | null;
    spot_usd: number | null;
    spot_1y: number | null;
    carry_trade_1y: number | null;
    forward_3m: number | null;
    forward_points_3m: number | null;
    spot_3m: number | null;
  }[];
  basket: { long: string[]; short: string[]; carry: number; spot_1y: number | null };
  note: string;
  source: string;
}

/** GET /mkt/cacs/{symbol} — one company's dividends and splits. */
export interface CacsSymbolResponse {
  symbol: string;
  name: string;
  currency: string;
  dividend_rate: number | null;
  yield: number | null;
  payout_ratio: number | null;
  frequency: string | null;
  growth_5y: number | null;
  raise_streak_years: number | null;
  annual: { year: string; total: number }[];
  dividends: { ex_date: string; amount: number }[];
  splits: { date: string; ratio: number; label: string }[];
  upcoming: { event: string; date: string; past: boolean; detail?: string }[];
  source: string;
}
/** GET /mkt/cacs — the market-wide dividend and split calendars. */
export interface CacsCalendarResponse {
  dividends: { date: string; symbol: string; name: string; amount: number | null; annual: number | null; pay_date: string | null; announced: string | null }[];
  splits: { symbol: string; name: string; ratio: string; date: string; announced: string | null }[];
  from: string;
  to: string;
  source: string;
}

export interface InsiderTrade {
  accession: string;
  row: number;
  form: string;
  amendment: boolean;
  filed: string;
  date: string | null;
  insider: string;
  owner_cik: string;
  role: string;
  security: string | null;
  code: string;
  shares: number;
  price: number | null;
  value: number | null;
  direction: 'buy' | 'sell' | null;
  owned_after: number | null;
  ownership: string | null;
  plan_10b5_1: boolean | null;
  plan_basis: string;
  footnotes: string[];
  url: string;
  type?: string;
}
/** GET /mkt/mgmt/{symbol} — officers, pay, governance risk and insider trades. */
export interface MgmtResponse {
  symbol: string;
  name: string;
  employees: number | null;
  people: { name: string; title: string; age: number | null; born: number | null; pay: number | null; exercised: number | null; fiscal_year: number | null }[];
  total_disclosed_pay: number | null;
  pay_currency: string;
  risk: Record<string, number | null>;
  risk_as_of: string | null;
  insiders: { summary: unknown; rows: InsiderTrade[] };
  held_by_insiders: number | null;
  held_by_institutions: number | null;
  note: string;
  source: string;
}

export interface SegmentRow {
  member: string;
  name: string;
  revenue: Record<string, number | null>;
  operating_income: Record<string, number | null>;
  growth: number | null;
  margin: number | null;
  share: number | null;
}
/** GET /mkt/pgeo/{symbol} — revenue by segment, product and region from the annual report. */
export interface PgeoResponse {
  symbol: string;
  form: string;
  filed: string;
  period_end: string;
  years: string[];
  total_revenue: Record<string, number | null>;
  breakdowns: Record<string, SegmentRow[]>;
  url: string;
  note: string;
  source: string;
}

/** GET /mkt/ddis/{symbol} — debt maturity ladder. */
export interface DdisResponse {
  symbol: string;
  as_of: string;
  ladder: { bucket: string; amount: number; as_of: string }[];
  total_scheduled: number;
  cash: number | null;
  ebitda: number | null;
  interest_expense: number | null;
  interest_cover: number | null;
  due_2y: number | null;
  cash_covers_2y: number | null;
  net_debt_to_ebitda: number | null;
  note: string;
  source: string;
}

export interface MergerDeal {
  cik: string;
  name: string;
  ticker: string;
  filed: string;
  adsh: string;
  doc: string;
  completed: boolean;
  url: string;
  is_target: boolean;
  target_name: string | null;
  target_ticker: string | null;
  cash_per_share: number | null;
  stock_ratio: number | null;
  stock_of: string | null;
  counterparty: string | null;
  expected_close: string | null;
  cvr: boolean;
  price: number | null;
  spread: number | null;
  status: string;
  annualized?: number | null;
}
/** GET /mkt/ma — merger arbitrage from EDGAR merger agreements. */
export interface MaResponse {
  deals: MergerDeal[];
  from: string;
  scanned: number;
  note: string;
  source: string;
}

/** GET /mkt/memb/{code} — index constituents. */
export interface MembResponse {
  code: string;
  name: string;
  count: number;
  members: { symbol: string; name: string; sector: string | null; weight: number | null; yf: string }[];
  sectors: { sector: string; weight: number }[];
  top10_weight: number | null;
  effective_n: number | null;
  indices: { code: string; name: string }[];
  note: string | null;
  source: string;
}

export interface EtfFund {
  symbol: string;
  name: string;
  group: string;
  category: string | null;
  family: string | null;
  expense: number | null;
  aum: number | null;
  aum_currency: string | null;
  yield: number | null;
  ytd: number | null;
  r3y: number | null;
  r5y: number | null;
  beta3y: number | null;
  price: number | null;
  volume: number | null;
  inception: number | null;
  full_holdings: boolean;
}
/** GET /mkt/fsrc — ETF screener. */
export interface FsrcResponse {
  funds: EtfFund[];
  groups: string[];
  count: number;
  note: string;
  source: string;
}
export type EtfFacts = Pick<EtfFund, 'name' | 'expense' | 'aum' | 'aum_currency' | 'yield' | 'ytd' | 'r3y' | 'r5y' | 'category'>;
/** GET /mkt/fsrc/compare — two funds' holdings overlap. */
export interface FsrcCompareResponse {
  a: string;
  b: string;
  fa: EtfFacts;
  fb: EtfFacts;
  coverage_a: string;
  coverage_b: string;
  overlap_weight: number;
  common_count: number;
  count_a: number;
  count_b: number;
  common: { symbol: string; weight_a: number; weight_b: number }[];
  only_a: [string, number][];
  only_b: [string, number][];
  sectors: { sector: string; a: number | null; b: number | null }[];
  sector_overlap: number | null;
  note: string;
  source: string;
}
