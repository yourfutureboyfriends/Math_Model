// Crowding (CRWD): types and pure helpers.
import { fixedDp } from '@/lib/format';

export type Side = 'long' | 'short' | 'contested';
export type CrowdLabel = 'Crowded long' | 'Crowded short' | 'Contested' | null;
export interface CrowdInputs {
  buy_share: number | null; change_52w: number | null; stretch: number | null; held_institutions: number | null;
  short_pct: number | null; days_to_cover: number | null; borrow_fee: number | null; ratings: number | null; short_market: string | null;
}
export interface CrowdRow {
  symbol: string; name: string | null; country: string | null; region: string | null; sector: string | null; currency: string | null;
  market_cap: number | null; rank_group: string; long: number | null; short: number | null; label: CrowdLabel;
  long_parts: Record<string, number | null>; short_parts: Record<string, number | null>; inputs: CrowdInputs;
}
export interface CrowdMarket { country: string | null; region: string | null; stocks: number; long_scored: number; short_scored: number; crowded_long: number; crowded_short: number }
export interface CrowdResult {
  date: string; side: Side; matched: number; rows: CrowdRow[]; markets: CrowdMarket[];
  short_sources: Record<string, { source: string; as_of: string | null; ok: boolean; error?: string | null; stocks: number }>;
  long_parts: Record<string, string>; short_parts: Record<string, string>; source: string; method: string; evidence: string;
}

export function pctText(v: number | null | undefined, dp = 0, signed = false): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${signed && v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`;
}

/** Score colour: the crowded end is amber/red. */
export function scoreTone(v: number | null | undefined): string {
  if (v == null) return 'text-text-tertiary';
  return v >= 80 ? 'text-red' : v >= 65 ? 'text-amber' : 'text-text-secondary';
}

export function labelTone(l: CrowdLabel): string {
  return l === 'Crowded long' ? 'border-amber/60 text-amber' : l === 'Crowded short' ? 'border-red/60 text-red' : l === 'Contested' ? 'border-bloomberg/60 text-bloomberg' : '';
}

/** The parts behind a score, strongest first, as "Analysts on buy 96". */
export function topParts(parts: Record<string, number | null>, labels: Record<string, string>, n = 3): string[] {
  return Object.entries(parts).filter(([, v]) => v != null).sort((a, b) => (b[1] as number) - (a[1] as number)).slice(0, n)
    .map(([k, v]) => `${labels[k] ?? k} ${Math.round(v as number)}`);
}

/** Markets grouped by region (fixed order), for the market picker and coverage table. */
export function marketsByRegion(m: CrowdMarket[]): [string, CrowdMarket[]][] {
  const order = ['Americas', 'Europe', 'Asia-Pacific', 'Middle East & Africa'];
  const g = new Map<string, CrowdMarket[]>();
  for (const x of m) g.set(x.region ?? 'Other', [...(g.get(x.region ?? 'Other') ?? []), x]);
  return [...g.entries()].sort((a, b) => (order.indexOf(a[0]) + 99) % 99 - (order.indexOf(b[0]) + 99) % 99);
}
