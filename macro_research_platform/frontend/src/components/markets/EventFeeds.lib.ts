// Event-driven idea feeds (EVNT): types and pure helpers for the view.
import { fixedDp } from '@/lib/format';

export type FeedKey = 'insiders' | 'activists' | 'red_flags' | 'earnings' | 'funds' | 'revisions' | 'announcements';
export type Profile = Record<string, number | null>;

export interface Company {
  symbol: string | null; cik: number | null; name: string | null;
  sector?: string | null; market_cap?: number | null; profile?: Profile;
}
export interface Buyer {
  name: string; role: string; value: number; shares: number; first: string | null; last: string | null;
  owned_after: number | null; holding_increase: number | null; ten_pct_only: boolean; url: string;
}
export interface InsiderRow extends Company {
  kind: 'cluster' | 'large'; buyers: number; ten_pct_buyers: number; value: number; value_to_market_cap: number | null;
  senior_buyer: boolean; first_date: string; last_date: string; sales_same_window: number; detail: Buyer[]; id: string;
}
export interface StakeRow extends Company { filer: string | null; filed: string; accepted: string | null; url: string; id: string }
export interface FlagRow extends Company { items: string[]; labels: string[]; severity: number; filed: string; accepted: string | null; url: string; id: string }
export interface EarningsRow extends Company {
  filed: string; accepted: string | null; reaction_day: string; window_complete: boolean; excess_return_3d: number;
  drift_since: number | null; volume_ratio: number | null; price: number; url: string; id: string;
}
export interface FundRow extends Company {
  funds: { name: string; weight: number; period: string; filed: string; certainly_new: boolean }[]; n_funds: number; max_weight: number; id: string;
}
export interface RevisionRow extends Company {
  revision_pct: number; eps_next_fy: number | null; eps_30d_ago: number | null; analysts_up_30d: number | null; analysts_down_30d: number | null;
}
export interface TestedResult { name: string; family: string | null; verdict: 'alpha' | 'promising' | 'beta' | 'no edge'; alpha: number | null; t: number | null; basis: string | null }
export interface FeedEvidence { research: string; tested: TestedResult[]; tested_here: boolean }

export interface EventFeedsResponse {
  available: boolean; reason?: string; source: string; method?: string; built_at?: string;
  status: { state: string; days_todo?: number; days_done?: number; filings_read?: number; error?: string | null; snapshot_at: string | null };
  coverage?: { window_days: number; business_days: number; days_read: number; missing_days: string[]; first: string | null; last: string | null;
    form4_filings: number; eightk_filings: number; d13_filings: number };
  feeds?: {
    insiders: InsiderRow[]; activists: StakeRow[]; red_flags: FlagRow[];
    earnings: { up: EarningsRow[]; down: EarningsRow[]; count?: number; releases?: number; price_date?: string | null; error?: string };
    funds: { names: FundRow[]; funds?: { name: string; period: string; filed: string; new: number }[]; panel_built?: string; note?: string; error?: string };
    revisions: { up: RevisionRow[]; down: RevisionRow[]; count?: number; computed_at?: string; error?: string };
  };
  evidence?: Record<FeedKey, FeedEvidence>;
}

export const FEEDS: { key: FeedKey; label: string; desc: string }[] = [
  { key: 'insiders', label: 'Insider buying (US)', desc: 'Two or more officers or directors buying their own company’s shares in the open market, or one buying $500k or more (Form 4).' },
  { key: 'activists', label: 'New 13D stakes (US)', desc: 'Someone crossed 5% of a company and kept the right to influence it (Schedule 13D, first filings only).' },
  { key: 'red_flags', label: '8-K red flags (US)', desc: 'Restatements, auditor changes, bankruptcies, delisting notices, debt acceleration, impairments, restructuring and cyber incidents.' },
  { key: 'earnings', label: 'Earnings', desc: 'US: every 8-K earnings release in the last 15 sessions, the 3-day move against SPY and the drift since. Worldwide: reactions against each home index, the latest EPS surprises and who reports in the next two weeks.' },
  { key: 'funds', label: 'New fund positions (US)', desc: 'Names new in the latest 13F of concentrated fundamental funds (Berkshire, Viking, Lone Pine, Pershing Square …).' },
  { key: 'announcements', label: 'Announcements (world)', desc: 'What companies outside the US told their exchange — results, guidance, M&A, capital raising, director dealings, buybacks, board changes and risks — from the disclosure services of Japan, Hong Kong, China, Australia, the UK, the Nordics, Norway and Korea, with the price reaction to notable ones.' },
  { key: 'revisions', label: 'Estimate revisions', desc: 'The largest stocks in 49 markets whose consensus EPS for this fiscal year rose or fell most in 30 days, with breadth by market.' },
];

/** $1.2M, $850k, $3.4B */
export function fmtUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v), s = v < 0 ? '-' : '';
  if (a >= 1e9) return `${s}$${fixedDp(a / 1e9, 1)}B`;
  if (a >= 1e6) return `${s}$${fixedDp(a / 1e6, 1)}M`;
  if (a >= 1e3) return `${s}$${fixedDp(a / 1e3, 0)}k`;
  return `${s}$${fixedDp(a, 0)}`;
}

/** A fraction as a signed percent: 0.0412 → "+4.1%". */
export function fmtSignedPct(v: number | null | undefined, dp = 1): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`;
}

/** Basis points of market cap, for small fractions: 0.00012 → "1.2 bp". */
export function fmtBp(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${fixedDp(v * 1e4, v * 1e4 < 10 ? 1 : 0)} bp`;
}

/** The evidence line for a feed: the platform's own test if there is one, else "not tested here". */
export function evidenceSummary(e: FeedEvidence | undefined): { tone: 'good' | 'mixed' | 'none' | 'untested'; text: string } {
  if (!e) return { tone: 'untested', text: 'Evidence unavailable' };
  if (!e.tested_here || !e.tested.length) return { tone: 'untested', text: 'Not tested by the platform — published research only' };
  const best = e.tested.reduce((a, b) => ((b.t ?? -9) > (a.t ?? -9) ? b : a));
  const parts = e.tested.map((x) => `${x.name}${x.family ? ` (${x.family})` : ''}: ${x.verdict}${x.t != null ? `, t ${fixedDp(x.t, 1)}` : ''}`);
  const tone = best.verdict === 'alpha' ? 'good' : best.verdict === 'promising' ? 'mixed' : 'none';
  return { tone, text: `Platform test — ${parts.join(' · ')}` };
}

/** Number of rows each feed holds (for the tab badges). */
export function feedCounts(f: EventFeedsResponse['feeds']): Record<FeedKey, number> {
  return {
    insiders: f?.insiders.length ?? 0, activists: f?.activists.length ?? 0, red_flags: f?.red_flags.length ?? 0,
    earnings: (f?.earnings.up.length ?? 0) + (f?.earnings.down.length ?? 0), funds: f?.funds.names.length ?? 0,
    revisions: (f?.revisions.up.length ?? 0) + (f?.revisions.down.length ?? 0), announcements: 0,
  };
}

/** Keep rows whose sector is in `sectors` (all when empty) and, if asked, only those the fundamental table covers. */
export function filterRows<T extends Company>(rows: T[], opts: { sectors: string[]; coveredOnly: boolean; query: string }): T[] {
  const q = opts.query.trim().toUpperCase();
  return rows.filter((r) => (!opts.sectors.length || (r.sector != null && opts.sectors.includes(r.sector)))
    && (!opts.coveredOnly || !!r.profile)
    && (!q || (r.symbol ?? '').includes(q) || (r.name ?? '').toUpperCase().includes(q)));
}

/** Days between an ISO date and today (or a given date), floored at 0. */
export function daysAgo(iso: string | null | undefined, today = new Date()): number | null {
  if (!iso) return null;
  const t = Date.parse(iso.slice(0, 10));
  if (!Number.isFinite(t)) return null;
  return Math.max(0, Math.floor((Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()) - t) / 86400000));
}

/** Short chip labels for 8-K red-flag items (the full wording is the chip's tooltip). */
export const FLAG_SHORT: Record<string, string> = {
  '4.02': 'Restatement', '1.03': 'Bankruptcy', '3.01': 'Listing notice', '4.01': 'Auditor change',
  '2.04': 'Debt acceleration', '1.05': 'Cyber incident', '2.06': 'Impairment', '2.05': 'Restructuring',
};

/** Drop filings whose only red flag is a listing-rule notice (item 3.01). */
export function withoutListingOnly<T extends { items: string[] }>(rows: T[]): T[] {
  return rows.filter((r) => r.items.some((c) => c !== '3.01'));
}
