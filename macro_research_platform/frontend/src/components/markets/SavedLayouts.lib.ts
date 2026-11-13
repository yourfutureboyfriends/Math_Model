import { type ResearchContext, validResearchContext } from './ResearchContext.lib';
import { findFunction } from '@/components/markets/functions';


export type ResearchLayout = { layout: string; context?: ResearchContext; panes: { fn: string; symbol?: string; link?: 'red' | 'green' | 'blue' | 'yellow' | null; }[]; };
export function validResearchLayout(value: any): value is ResearchLayout {
  return !!value && (value.context===undefined||validResearchContext(value.context)) && ['1x1', '2x1', '2x2', '3x2'].includes(value.layout) && Array.isArray(value.panes) && value.panes.length > 0 && value.panes.length <= 6 && value.panes.every((p: any) => p && typeof p.fn === 'string' && !!findFunction(p.fn) && p.fn !== 'LP' && (p.symbol === undefined || typeof p.symbol === 'string' && p.symbol.length <= 128) && [undefined, null, 'red', 'green', 'blue', 'yellow'].includes(p.link));
}
export type Saved = { name: string; value: ResearchLayout; };
export const KEY = 'mkt.savedResearchLayouts.v1';
export function readSavedLayouts(): Saved[] {
  try { const rows = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(rows) ? rows.filter((r: any) => typeof r?.name === 'string' && r.name.trim().length > 0 && r.name.length <= 48 && validResearchLayout(r.value)).slice(0, 12) : []; } catch { return []; }
}
