// Daily consensus snapshots (CONS): types and pure helpers.
import { fixedDp } from '@/lib/format';

export type Period = '0q' | '+1q' | '0y' | '+1y';
export type Basis = 'yahoo_30d' | 'own_30d' | 'own_90d';
export const PERIOD_LABEL: Record<Period, string> = { '0q': 'This quarter', '+1q': 'Next quarter', '0y': 'This fiscal year', '+1y': 'Next fiscal year' };
export const BASIS_LABEL: Record<Basis, string> = { yahoo_30d: 'vs 30 days ago (Yahoo)', own_30d: 'vs 30 days ago (our snapshots)', own_90d: 'vs 90 days ago (our snapshots)' };

export interface CountryCoverage {
  country: string; region: string | null; market_class: string | null; universe: number; with_estimates: number; with_targets: number;
  share: number | null; avg_analysts: number | null;
}
export interface ConsensusOverview {
  available: boolean; reason?: string; days_recorded?: number; first_day?: string | null; source: string; method?: string;
  latest?: { date: string; finished: string; universe: number; fetched: number; with_estimates: number; failed: number; note: string | null } | null;
  countries?: CountryCoverage[];
  status: { state: string; day?: string; todo?: number; done?: number; failed?: number; error?: string | null };
}
export interface RevisionRow {
  symbol: string; name: string | null; country: string; region: string | null; sector: string | null; currency: string | null; end_date: string | null;
  eps_now: number; eps_before: number; change: number; analysts: number | null; up_30d: number | null; down_30d: number | null; unconfirmed: boolean;
}
export interface RevisionsResult {
  date: string; period: Period; basis: Basis; compare_date: string | null; count: number; excluded_inconsistent: string[]; excluded_large: string[];
  up: RevisionRow[]; down: RevisionRow[]; breadth: { country: string; region: string | null; up: number; down: number; n: number; breadth: number | null }[];
  source: string; note: string;
}
export interface HistoryPoint { date: string; end_date: string | null; currency: string | null; eps_avg: number | null; eps_n: number | null; rev_avg: number | null }
export interface ConsensusHistory {
  symbol: string; name: string | null; country: string | null; region: string | null; sector: string | null; currency: string | null; days: number;
  estimates: Record<Period, HistoryPoint[]>;
  targets: { date: string; price: number | null; target_mean: number | null; rec_mean: number | null; n_opinions: number | null; strong_buy: number | null; buy: number | null; hold: number | null; sell: number | null; strong_sell: number | null }[];
}

/** Coverage rows grouped by region, regions in a fixed order, countries by universe size. */
export function byRegion(rows: CountryCoverage[]): [string, CountryCoverage[]][] {
  const order = ['Americas', 'Europe', 'Asia-Pacific', 'Middle East & Africa'];
  const m = new Map<string, CountryCoverage[]>();
  for (const r of rows) {
    const k = r.region ?? 'Other';
    m.set(k, [...(m.get(k) ?? []), r]);
  }
  return [...m.entries()].sort((a, b) => (order.indexOf(a[0]) + 99) % 99 - (order.indexOf(b[0]) + 99) % 99)
    .map(([k, v]) => [k, [...v].sort((a, b) => b.universe - a.universe)]);
}

/** Totals across countries. */
export function totals(rows: CountryCoverage[]): { universe: number; with_estimates: number; countries: number } {
  return rows.reduce((t, r) => ({ universe: t.universe + r.universe, with_estimates: t.with_estimates + r.with_estimates, countries: t.countries + (r.universe > 0 ? 1 : 0) }),
    { universe: 0, with_estimates: 0, countries: 0 });
}

/** Large numbers in their own currency, compactly: 54.2T, 3.1B, 12.4M. */
export function compact(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  if (a >= 1e12) return `${fixedDp(v / 1e12, 1)}T`;
  if (a >= 1e9) return `${fixedDp(v / 1e9, 1)}B`;
  if (a >= 1e6) return `${fixedDp(v / 1e6, 1)}M`;
  return fixedDp(v, a < 10 ? 2 : 1);
}

/** The estimate series for a period, for a chart: [date, value] with gaps dropped. */
export function series(points: HistoryPoint[] | undefined): { date: string; value: number }[] {
  return (points ?? []).filter((p) => p.eps_avg != null).map((p) => ({ date: p.date, value: p.eps_avg as number }));
}
