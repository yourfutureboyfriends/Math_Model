// Thematic filing search (THEME): types and pure helpers.
import type { Profile } from './EventFeeds.lib';

export type FormSet = 'periodic' | '8k' | 'all';
export interface ThemeMeta {
  presets: { name: string; q: string }[]; forms: Record<FormSet, string>; windows: number[]; max_documents: number; source: string; syntax: string;
}
export interface ThemeCompany {
  cik: number; name: string; symbol: string | null; tickers: string[]; sic: string | null; filings: number; documents: number;
  forms: string[]; first: string; latest: string; latest_url: string; latest_form: string | null; new: boolean;
  sector?: string | null; market_cap?: number | null; profile?: Profile;
}
export interface ThemeResult {
  query: string; forms: FormSet; forms_searched: string; days: number; window: { start: string; end: string };
  previous_window: { start: string; end: string }; documents: number; documents_read: number; complete: boolean;
  previous_documents: number; previous_complete: boolean; companies: ThemeCompany[]; company_count: number; new_count: number;
  previous_company_count: number; sectors: [string, number][]; source: string; note: string;
}
export interface ThemeTrend {
  query: string; quarters: { quarter: string; documents: number; documents_capped: boolean; yardstick: number; per_1000: number | null; partial: boolean }[];
  yardstick: string; source: string; note: string;
}

export const FORM_LABEL: Record<FormSet, string> = { periodic: 'Annual & quarterly reports', '8k': 'Current reports (8-K / 6-K)', all: 'All main forms' };

/** Client-side check matching the server's, so obvious mistakes never leave the browser. */
export function queryProblem(q: string): string | null {
  const t = q.trim().replace(/\s+/g, ' ');
  if (t.length < 3) return 'Enter a word or phrase of at least 3 characters.';
  if (t.length > 200) return 'Keep the query under 200 characters.';
  if ((t.match(/"/g) ?? []).length % 2) return 'A quoted phrase is missing its closing quote.';
  return null;
}

/** Positive terms of a query (phrases and words, without OR / AND / -exclusions), for highlighting. */
export function queryTerms(q: string): string[] {
  const phrases = [...q.matchAll(/"([^"]+)"/g)].map((m) => m[1].trim()).filter(Boolean);
  const words = q.replace(/"[^"]*"/g, ' ').split(/\s+/).filter((w) => w.length > 1 && !/^(OR|AND)$/i.test(w) && !w.startsWith('-'));
  return [...phrases, ...words];
}

/** Split text into plain and highlighted parts for the query's terms (case-insensitive). */
export function highlight(text: string, terms: string[]): { text: string; hit: boolean }[] {
  const t = terms.filter(Boolean).sort((a, b) => b.length - a.length);
  if (!t.length) return [{ text, hit: false }];
  const re = new RegExp(`(${t.map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
  return text.split(re).filter((s) => s !== '').map((s) => ({ text: s, hit: t.some((x) => x.toLowerCase() === s.toLowerCase()) }));
}

/** The change in mentions per 1,000 filings: the latest full quarter against the same quarter a year earlier. */
export function yearOnYear(tr: ThemeTrend | null | undefined): { quarter: string; change: number } | null {
  const qs = (tr?.quarters ?? []).filter((q) => !q.partial && q.per_1000 != null);
  if (qs.length < 5) return null;
  const last = qs[qs.length - 1], prior = qs[qs.length - 5];
  if (!prior.per_1000) return null;
  return { quarter: last.quarter, change: last.per_1000! / prior.per_1000 - 1 };
}

export type SortKey = 'filings' | 'latest' | 'first' | 'market_cap' | 'name';
export function sortCompanies(rows: ThemeCompany[], key: SortKey, newOnly: boolean): ThemeCompany[] {
  const r = newOnly ? rows.filter((x) => x.new) : [...rows];
  const cmp: Record<SortKey, (a: ThemeCompany, b: ThemeCompany) => number> = {
    filings: (a, b) => b.filings - a.filings || b.documents - a.documents,
    latest: (a, b) => b.latest.localeCompare(a.latest),
    first: (a, b) => b.first.localeCompare(a.first),
    market_cap: (a, b) => (b.market_cap ?? -1) - (a.market_cap ?? -1),
    name: (a, b) => a.name.localeCompare(b.name),
  };
  return r.sort(cmp[key]);
}
