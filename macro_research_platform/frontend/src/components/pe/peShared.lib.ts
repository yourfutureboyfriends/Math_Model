import { fixedDp } from '@/lib/format';
import { useEffect, useState } from 'react';

export type PeTab = 'companies' | 'funds' | 'real-estate' | 'workbench' | 'pipeline' | 'precedents' | 'waterfall' | 'performance';
export const PE_TABS: { id: PeTab; label: string; desc: string; }[] = [
  { id: 'companies', label: 'Company opportunities', desc: 'Source businesses and screen direct equity investments' },
  { id: 'funds', label: 'Fund finder', desc: 'Compare listed PE vehicles and private fund commitments' },
  { id: 'real-estate', label: 'Real estate', desc: 'Find and screen houses, land, commercial assets and developments' },
  { id: 'workbench', label: 'LBO workbench', desc: 'Model a buyout: financing, cases, returns, credit' },
  { id: 'pipeline', label: 'Deal pipeline', desc: 'Saved deals by stage, with their activity' },
  { id: 'precedents', label: 'Precedents', desc: 'The fund’s book of precedent transactions, each multiple sourced' },
  { id: 'waterfall', label: 'Carry waterfall', desc: 'LP / GP split: hurdle, catch-up, carry' },
  { id: 'performance', label: 'Fund performance', desc: 'IRR, TVPI, DPI and public-market equivalents' },
];
export const TAB_KEY = 'pe_tab';
export function getPeTab(): PeTab {
  try { const t = localStorage.getItem(TAB_KEY); if (PE_TABS.some((x) => x.id === t)) return t as PeTab; } catch { /* storage unavailable */ }
  return 'companies';
}
export const TAB_EVT = 'pe-tab';
export function setPeTab(t: PeTab) {
  try { localStorage.setItem(TAB_KEY, t); } catch { /* storage unavailable */ }
  window.dispatchEvent(new CustomEvent(TAB_EVT, { detail: t }));
}
export function usePeTab(): PeTab {
  const [t, setT] = useState<PeTab>(getPeTab);
  useEffect(() => {
    const h = (e: Event) => setT((e as CustomEvent).detail as PeTab);
    window.addEventListener(TAB_EVT, h);
    return () => window.removeEventListener(TAB_EVT, h);
  }, []);
  return t;
}
export const OPEN_EVT = 'pe-open-deal';
/** Open a saved deal in the workbench (the pipeline's "Open"). */

export function openDeal(id: number) { setPeTab('workbench'); setTimeout(() => window.dispatchEvent(new CustomEvent(OPEN_EVT, { detail: id })), 0); }
export const PENDING_KEY = 'pe_pending_symbol';
/** Open a listed company in the LBO workbench from anywhere (Markets' "LBO" button): the workbench loads it on mount. */

export function openLbo(symbol: string) {
  try { sessionStorage.setItem(PENDING_KEY, symbol.toUpperCase()); } catch { /* storage unavailable */ }
  setPeTab('workbench');
}
/** The symbol waiting to be loaded (taken once). */

export function takePendingSymbol(): string | null {
  try { const s = sessionStorage.getItem(PENDING_KEY); sessionStorage.removeItem(PENDING_KEY); return s; } catch { return null; }
}
export function onOpenDeal(fn: (id: number) => void) {
  const h = (e: Event) => fn(Number((e as CustomEvent).detail));
  window.addEventListener(OPEN_EVT, h);
  return () => window.removeEventListener(OPEN_EVT, h);
}
export async function api<T = unknown>(url: string, body?: unknown, method = body === undefined ? 'GET' : 'POST'): Promise<T> {
  const r = await fetch(url, {
    method, headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : `HTTP ${r.status}`);
  return j as T;
}
/** POST and save the response as a file (the Excel model). */

export async function download(url: string, body: unknown, filename: string) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
// ── Formats ──────────────────────────────────────────────────────────────────────────────────────────────────────

export const pct = (v?: number | null, d = 1) => (v == null || !isFinite(v) ? '—' : `${fixedDp((v * 100), d)}%`);
export const spct = (v?: number | null, d = 1) => (v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${fixedDp((v * 100), d)}%`);
export const xx = (v?: number | null, d = 2) => (v == null || !isFinite(v) ? '—' : `${fixedDp(v, d)}×`);
/** Amounts: millions when large (the deal's currency). */

export function amt(v?: number | null, ccy?: string | null, unit = 1e6): string {
  if (v == null || !isFinite(v)) return '—';
  const x = v / unit;
  const s = Math.abs(x) >= 100 ? x.toLocaleString('en-US', { maximumFractionDigits: 0 }) : x.toLocaleString('en-US', { maximumFractionDigits: 1 });
  return `${x < 0 ? '(' : ''}${s.replace('-', '')}${x < 0 ? ')' : ''}${ccy ? '' : ''}`;
}
/** A unit that suits the deal size: millions for real companies, units for small illustrative ones. */

export const unitFor = (ebitda?: number | null) => (ebitda && Math.abs(ebitda) >= 1e5 ? 1e6 : 1);
export const irrTone = (v?: number | null, hurdle = 0.2) => v == null ? 'text-text-tertiary' : v >= hurdle ? 'text-green' : v >= hurdle * 0.6 ? 'text-amber' : 'text-red';
