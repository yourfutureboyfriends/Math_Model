import { type ResearchContext, validResearchContext } from '@/components/markets/ResearchContext.lib';
import { findFunction } from '@/components/markets/functions';
import { goMarkets } from '@/lib/marketsRoute';


// ── LP: multi-window launchpad ───────────────────────────────────────────────
export type Link = 'red' | 'green' | 'blue' | 'yellow';
export type Pane = { fn: string; symbol?: string; link?: Link | null; };
export const LP_KEY = 'mkt_lp_v2';
export const LAYOUTS: Record<string, { n: number; cls: string; h: string; }> = {
  '1x1': { n: 1, cls: 'grid-cols-1', h: 'h-[calc(100vh-230px)]' }, '2x1': { n: 2, cls: 'grid-cols-1 xl:grid-cols-2', h: 'h-[calc(100vh-230px)]' },
  '2x2': { n: 4, cls: 'grid-cols-1 xl:grid-cols-2', h: 'h-[calc((100vh-240px)/2)]' }, '3x2': { n: 6, cls: 'grid-cols-1 lg:grid-cols-2 2xl:grid-cols-3', h: 'h-[calc((100vh-240px)/2)]' },
};
export const LINKS: (Link | null)[] = [null, 'red', 'green', 'blue', 'yellow'];
export const DEFAULT_LP = {
  layout: '2x2', panes: [{ fn: 'W', link: 'red' }, { fn: 'GP', symbol: 'AAPL', link: 'red' }, { fn: 'DES', symbol: 'AAPL', link: 'red' },
  { fn: 'WIRP' }, { fn: 'N' }, { fn: 'WEI' }] as Pane[]
};
export function loadLP(): { layout: string; panes: Pane[]; context?: ResearchContext; } {
  try { const j = JSON.parse(localStorage.getItem(LP_KEY) || ''); if (Array.isArray(j?.panes) && j.panes.length && LAYOUTS[j.layout]) { const panes = (j.panes as Partial<Pane>[]).filter((p): p is Pane => !!(p && typeof p.fn === 'string' && findFunction(p.fn) && (!p.symbol || typeof p.symbol === 'string'))).slice(0, 6).map((p: Pane) => ({ ...p, link: LINKS.includes(p.link ?? null) ? p.link : null })); if (panes.length) return { layout: j.layout, panes, ...(validResearchContext(j.context)?{context:j.context}:{}) }; } } catch { /* first run */ }
  return DEFAULT_LP;
}
export function saveLP(v: { layout: string; panes: Pane[]; context?: ResearchContext; }) { try { localStorage.setItem(LP_KEY, JSON.stringify(v)); } catch { /* storage unavailable */ } }
/** Put a function into the first launchpad window and open the launchpad ("pop out"). */
export function popOutToLaunchpad(fn: string, symbol?: string) {
  const st = loadLP();
  const panes = [{ fn, symbol }, ...st.panes].slice(0, 6);
  saveLP({ ...st, panes });
  goMarkets('LP');
}
