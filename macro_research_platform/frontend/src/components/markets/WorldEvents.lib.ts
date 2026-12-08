// Worldwide event feeds (EVNT tabs): types and pure helpers.
import { fixedDp } from '@/lib/format';

export interface WSurprise {
  symbol: string; name: string | null; country: string | null; region: string | null; sector: string | null; last_quarter: string;
  eps_actual: number; eps_estimate: number; surprise: number; beats_4: number | null; quarters: number | null;
}
export interface WSurprises { date: string; count: number; beat_share: number | null; excluded_large: string[]; beats: WSurprise[]; misses: WSurprise[]; note: string; source: string }
export interface WCalRow {
  symbol: string; next_date: string; name: string | null; country: string | null; region: string | null; sector: string | null;
  eps_estimate: number | null; analysts: number | null; currency: string | null; beats_4: number | null; quarters: number | null;
}
export interface WCalendar { date: string; days: number; count: number; rows: WCalRow[]; by_day: [string, number][]; note: string; source: string }
export interface WReaction {
  symbol: string; name: string | null; country: string | null; region: string | null; sector: string | null; report_day: string;
  benchmark: string; reaction_day: string; window_complete: boolean; excess_return: number; drift_since: number | null;
}
export interface WReactions { count: number; up: WReaction[]; down: WReaction[]; since: string; recording_since: string | null; note: string; source: string }
export interface WRevision {
  symbol: string; name: string | null; country: string; region: string | null; currency: string | null; eps_now: number; eps_before: number;
  change: number; analysts: number | null; up_30d: number | null; down_30d: number | null; unconfirmed: boolean;
}
export interface WRevisions {
  date: string; count: number; up: WRevision[]; down: WRevision[]; excluded_inconsistent: string[]; excluded_large: string[];
  breadth: { country: string; up: number; down: number; n: number; breadth: number | null }[]; note: string; source: string;
}

export const REGIONS = ['', 'Americas', 'Europe', 'Asia-Pacific', 'Middle East & Africa'];

/** Query string for a worldwide feed (empty filters left out). */
export function worldQuery(kind: string, region: string, country: string, extra: Record<string, string> = {}): string {
  const p = new URLSearchParams({ kind, ...extra });
  if (region) p.set('region', region);
  if (country.trim()) p.set('country', country.trim().toUpperCase());
  return p.toString();
}

export function signedPct(v: number | null | undefined, dp = 1): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`;
}

/** "3 of 4" beat record, or an em dash. */
export function beatRecord(beats: number | null | undefined, quarters: number | null | undefined): string {
  return beats == null || !quarters ? '—' : `${beats} of ${quarters}`;
}

/** Group calendar rows by report day, in date order. */
export function byDay(rows: WCalRow[]): [string, WCalRow[]][] {
  const m = new Map<string, WCalRow[]>();
  for (const r of rows) m.set(r.next_date, [...(m.get(r.next_date) ?? []), r]);
  return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]));
}
