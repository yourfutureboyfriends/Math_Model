// Stock tearsheet (TEAR): types and pure helpers.
import { fixedDp } from '@/lib/format';

export type Tone = 'positive' | 'negative' | 'neutral';
export interface Section<T> { ok: boolean; data?: T; reason?: string; source: string }
export interface Rel { stock: number | null; vs_bench: number | null }
export interface TearMetric { key: string; label: string; unit: 'pct' | 'x' | 'score'; better: 'high' | 'low' | null; value: number | null; sector_pct: number | null }

export interface Tearsheet {
  symbol: string; name: string; generated_at: string; disclaimer: string;
  highlights: { tone: Tone; text: string }[];
  sections: {
    company: Section<{ name: string; type: string; exchange: string | null; currency: string | null; sector: string | null; industry: string | null;
      country: string | null; website: string | null; employees: number | null; description: string;
      valuation: Record<string, number | null>; analyst_snapshot: Record<string, unknown> }>;
    price: Section<{ last: number; as_of: string; high_52w: number; low_52w: number; off_high: number; source: string; benchmark: string | null;
      returns: Record<string, Rel>; chart: { date: string; close: number }[];
      quote?: { price: number | null; change: number | null; change_pct: number | null; time: string | null; currency: string | null } }>;
    fundamentals: Section<{ sector: string | null; industry: string | null; market_cap: number | null; enterprise_value: number | null;
      period_end: string | null; filed: string | null; currency: string | null; metrics: TearMetric[];
      factors: { key: string; label: string; score: number | null; verdict: string }[]; peers: number | null; basis?: 'world'; as_of?: string | null }>;
    estimates: Section<{ days: number; periods: Record<string, { end_date: string | null; currency: string | null; eps: number | null; eps_30d_ago: number | null;
      change_30d: number | null; analysts: number | null; up_30d: number | null; down_30d: number | null; revenue: number | null; recorded_since: string;
      eps_first_recorded: number | null }> }>;
    positioning: Section<{ long: number | null; short: number | null; label: string | null; rank_group: string;
      long_top: { label: string; rank: number }[]; short_top: { label: string; rank: number }[] }>;
    earnings: Section<{ next: { date: string; eps_estimate: number | null } | null;
      history: { date: string; eps_estimate: number | null; eps_reported: number | null; surprise_pct: number | null }[];
      beat_rate: number | null; avg_surprise_pct: number | null; sample: number | null }>;
    analysts: Section<{ recommendation: string | null; analysts: number | null; target_mean: number | null; target_low: number | null;
      target_high: number | null; target_median: number | null;
      changes: { date: string; Firm?: string; ToGrade?: string; FromGrade?: string; Action?: string }[] }>;
    short_side: Section<{ score: number | null; rank: number | null; of: number | null; parts: Record<string, number | null>;
      short: { shares_short?: number; pct_shares: number | null; days_to_cover: number | null; change_pct?: number | null; below_threshold?: number | null } | null;
      borrow: { fee: number | null; tier: string | null; available_label?: string | null } | null;
      short_interest_date: string | null; borrow_as_of: string | null }>;
    ownership: Section<{ funds: { name: string; style: string; weight: number; period: string }[]; funds_note?: string;
      institutions_pct: number | null; insiders_pct: number | null;
      insiders: { open_market_buys_6m: number | null; open_market_sales_6m: number | null; buyers_6m: number | null; sellers_6m: number | null;
        latest: { date: string; insider: string; role: string; code: string; value: number | null; plan_10b5_1: boolean | null }[] } | null }>;
    events: Section<{ insiders: { buyers: number; value: number; last_date: string }[]; activists: { filer: string | null; filed: string; url: string }[];
      red_flags: { labels: string[]; filed: string; url: string }[]; earnings: { excess_return_3d: number; drift_since: number | null; reaction_day: string; url: string }[];
      fund_adds: { funds: { name: string }[] }[]; revision: { revision_pct: number; analysts_up_30d: number | null; analysts_down_30d: number | null } | null;
      coverage: { first: string | null; last: string | null; days_read: number | null; business_days: number | null };
      announcements?: TearAnnouncement[]; announcements_total?: number; routine_left_out?: number }>;
  };
}

export interface TearAnnouncement {
  day: string; title: string; kind: string; kind_label: string; direction: string | null; sensitive: boolean; url: string | null; lang: string; repeats?: number;
  reaction: { excess_return: number; reaction_day: string; benchmark: string; window_complete: boolean; drift_since: number | null } | null;
}

/** 0.0412 → "+4.1%" (signed) or "4.1%". */
export function pct(v: number | null | undefined, signed = false, dp = 1): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${signed && v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`;
}

export function metricText(m: TearMetric): string {
  if (m.value == null) return '—';
  if (m.unit === 'pct') return pct(m.value, false, Math.abs(m.value) < 0.1 ? 1 : 0);
  if (m.unit === 'score') return String(Math.round(m.value));
  return `${fixedDp(m.value, Math.abs(m.value) < 10 ? 1 : 0)}×`;
}

/** Whether a sector percentile is at the good (green) or bad (red) end for this metric. */
export function pctTone(m: TearMetric): 'good' | 'bad' | 'mid' {
  if (m.sector_pct == null || !m.better) return 'mid';
  const p = m.better === 'high' ? m.sector_pct : 100 - m.sector_pct;
  return p >= 80 ? 'good' : p <= 20 ? 'bad' : 'mid';
}

/** SVG path for a line through `values`, scaled into a w×h box (empty for fewer than two points). */
export function linePath(values: number[], w: number, h: number): string {
  const v = values.filter((x) => Number.isFinite(x));
  if (v.length < 2) return '';
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  return v.map((x, i) => `${i ? 'L' : 'M'}${fixedDp((i / (v.length - 1)) * w, 1)},${fixedDp(h - ((x - lo) / span) * h, 1)}`).join(' ');
}

/** Implied move to the average analyst target. */
export function targetMove(target: number | null | undefined, last: number | null | undefined): number | null {
  return target && last ? target / last - 1 : null;
}

/** Sections that failed, for the "missing" note at the foot of the page. */
export function missing(t: Tearsheet): { key: string; reason: string }[] {
  return Object.entries(t.sections).filter(([, s]) => !s.ok).map(([key, s]) => ({ key, reason: s.reason ?? 'Unavailable' }));
}

/** "Hold → Buy", or "Sell (reiterated)" when the grade didn't change. */
export function ratingChange(c: { FromGrade?: string; ToGrade?: string }): string {
  if (!c.ToGrade) return c.FromGrade ?? '—';
  if (!c.FromGrade || c.FromGrade === c.ToGrade) return `${c.ToGrade}${c.FromGrade ? ' (reiterated)' : ''}`;
  return `${c.FromGrade} \u2192 ${c.ToGrade}`;
}

const INDEX_NAMES: Record<string, string> = {
  SPY: 'SPY', '^GSPC': 'S&P 500', '^N225': 'Nikkei 225', '^GDAXI': 'DAX', '^FTSE': 'FTSE 100', '^HSI': 'Hang Seng', '^FCHI': 'CAC 40',
  '^STOXX50E': 'Euro Stoxx 50', '^AXJO': 'ASX 200', '^GSPTSE': 'TSX', '^KS11': 'KOSPI', '^TWII': 'TAIEX', '^NSEI': 'Nifty 50',
  '^BVSP': 'Ibovespa', '000001.SS': 'Shanghai Composite', '^SSMI': 'SMI', '^AEX': 'AEX', '^IBEX': 'IBEX 35',
};
/** A readable name for the benchmark index a stock is compared with. */
export function benchName(sym: string | null | undefined): string {
  return sym ? INDEX_NAMES[sym] ?? sym : 'its index';
}
