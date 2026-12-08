// Short-side screen (SHRT): types and pure helpers.
import { fixedDp } from '@/lib/format';
import type { Profile } from './EventFeeds.lib';
import type { FactorTest, FactorVerdict } from './FundamentalScreener.lib';

export type PartKey = 'deteriorating' | 'balance_sheet' | 'expensive' | 'trend';
export type SortKey = 'score' | PartKey | 'short_pct' | 'borrow_fee' | 'market_cap';
export const PART_KEYS: PartKey[] = ['deteriorating', 'balance_sheet', 'expensive', 'trend'];

export interface ShortRow {
  symbol: string; name: string; sector: string | null; industry: string | null; cik: number | null; price: number | null; market_cap: number | null;
  country: string | null; region: string | null; basis: 'sec' | 'world'; currency: string | null;
  adv: number | null; foreign: boolean; score: number; parts: Record<PartKey, number | null>; profile: Profile;
  metrics: Record<string, number | null>; period_end: string | null;
  short: { shares_short?: number; pct_shares: number | null; days_to_cover: number | null; change_pct?: number | null; settlement?: string;
    below_threshold?: number | null; market?: string | null } | null;
  borrow: { fee: number | null; available: number | null; available_label: string | null; tier: string | null } | null;
  insider_selling: { value: number; unplanned_value: number; sellers: number; url: string; last: string } | null;
  red_flags: { items: string[]; labels: string[]; filed: string; url: string }[];
}
export interface ShortResult {
  rows: ShortRow[]; matched: number; total: number; sectors: string[]; parts: Record<PartKey, { label: string; desc: string; desc_world: string }>;
  markets: Record<string, [string, number][]>; world_date: string | null; built_at: string | null; price_date: string | null; short_interest_date: string | null; borrow_as_of: string | null; notes: string[];
  evidence: {
    parts: Record<PartKey, { lab_factor: string; verdict: FactorVerdict; tests: FactorTest[] }>;
    short_interest: string; borrow: string; composite: string;
  };
  source: string; method: string;
}
export interface ShortFilters {
  minCap: number; maxFee: string; sectors: string[]; exFin: boolean; eventsOnly: boolean; minShortPct: string; sort: SortKey;
  regions: string[]; countries: string[];
}

export const DEFAULT_FILTERS: ShortFilters = { minCap: 1e9, maxFee: '', sectors: [], exFin: false, eventsOnly: false, minShortPct: '', sort: 'score', regions: [], countries: [] };
export const CAP_OPTIONS: [number, string][] = [[3e8, '$300M+'], [1e9, '$1B+'], [1e10, '$10B+'], [5e10, '$50B+']];

/** Query string for the API. Blank or invalid number fields are left out (the server then doesn't filter on them). */
export function toQuery(f: ShortFilters, offset = 0, limit = 100): string {
  const p = new URLSearchParams({ min_cap: String(f.minCap), sort: f.sort, limit: String(limit), offset: String(offset) });
  const fee = Number(f.maxFee);
  if (f.maxFee.trim() !== '' && Number.isFinite(fee) && fee >= 0) p.set('max_fee', String(fee));
  const sp = Number(f.minShortPct);
  if (f.minShortPct.trim() !== '' && Number.isFinite(sp) && sp >= 0) p.set('min_short_pct', String(sp / 100));
  if (f.sectors.length) p.set('sectors', f.sectors.join(','));
  if (f.exFin) p.set('exclude_financials', 'true');
  if (f.eventsOnly) p.set('events_only', 'true');
  if (f.regions.length) p.set('regions', f.regions.join(','));
  if (f.countries.length) p.set('countries', f.countries.join(','));
  return p.toString();
}

/** Score colour band: the short-side end is red. */
export function scoreTone(v: number | null | undefined): string {
  if (v == null) return 'text-text-tertiary';
  return v >= 75 ? 'text-red' : v >= 60 ? 'text-amber' : 'text-text-secondary';
}

/** Borrow fee as text, e.g. "0.3%", "42%", "not at IBKR". */
export function feeText(b: ShortRow['borrow']): string {
  if (!b) return 'not at IBKR';
  if (b.fee == null) return '—';
  return `${fixedDp(b.fee, b.fee < 10 ? 1 : 0)}%`;
}

/** Warnings that should stop or slow a short: costly borrow, little lendable stock, crowding, a very small company. */
export function cautions(r: ShortRow): string[] {
  const out: string[] = [];
  if (!r.borrow) out.push('Not in IBKR’s loan file — may not be borrowable');
  else {
    if ((r.borrow.fee ?? 0) >= 5) out.push(`Borrow costs ${feeText(r.borrow)} a year`);
    if (r.borrow.available != null && r.borrow.available < 50_000) out.push('Little stock available to borrow');
  }
  if ((r.short?.pct_shares ?? 0) >= 0.2) out.push('Over 20% of shares already sold short — squeeze risk');
  if ((r.short?.days_to_cover ?? 0) >= 10) out.push(`${fixedDp(r.short!.days_to_cover!, 0)} days to cover`);
  return out;
}

/** Short interest as text: a percentage, "<0.5%" where a regulator only publishes positions above a threshold, or "—". */
export function shortText(s: ShortRow['short']): string {
  if (!s) return '\u2014';
  if (s.below_threshold != null) return `<${fixedDp(s.below_threshold * 100, 1)}%`;
  return s.pct_shares == null ? '\u2014' : `${fixedDp(s.pct_shares * 100, 1)}%`;
}
