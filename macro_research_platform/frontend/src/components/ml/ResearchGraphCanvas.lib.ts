/** The evidence pipeline, left to right (or top to bottom on a narrow pane). */

import { type ResearchNode } from '@/components/ml/researchGraph';


export const STAGES: { label: string; kinds: string[]; }[] = [
  { label: 'Sources', kinds: ['source'] }, { label: 'Factors', kinds: ['factor', 'feature', 'paper'] }, { label: 'Specialists', kinds: ['module', 'method'] },
  { label: 'Shared model', kinds: ['model'] }, { label: 'Forecasts', kinds: ['forecast'] }, { label: 'Saved outputs', kinds: ['observation'] },
];
export const stageOf = (kind: string) => Math.max(0, STAGES.findIndex(s => s.kinds.includes(kind)));
export type Placed = ResearchNode & { x: number; y: number; anchor: 'start' | 'middle'; chars: number; };
export type Band = { label: string; x: number; y: number; w: number; h: number; };
/** Below this width the stages stack vertically so labels stay readable instead of being clipped or shrunk. */

export const WIDE = 980;
/** Lay the nodes out for the pane's width: columns when wide, wrapped bands when narrow. */

export function sceneLayout(nodes: ResearchNode[], width: number) {
  const groups = new Map<number, ResearchNode[]>();
  nodes.forEach(n => { const s = stageOf(n.kind); groups.set(s, [...(groups.get(s) ?? []), n]); });
  const used = [...groups.keys()].sort((a, b) => a - b);
  const placed: Placed[] = [], bands: Band[] = [];
  if (width >= WIDE) {
    const label = 170, gap = (width - 40 - label) / Math.max(1, used.length - 1), tallest = Math.max(1, ...[...groups.values()].map(g => g.length));
    const height = Math.max(520, tallest * 38 + 90);
    used.forEach((s, i) => {
      const rows = groups.get(s)!, x = 24 + i * gap; bands.push({ label: STAGES[s].label, x: x - 14, y: 0, w: Math.min(gap, label + 28), h: height });
      rows.forEach((n, k) => placed.push({ ...n, x, y: rows.length < 2 ? height / 2 : 62 + k * (height - 100) / (rows.length - 1), anchor: 'start', chars: Math.max(10, Math.floor((Math.min(gap, label + 20) - 26) / 7.4)) }));
    });
    return { width, height, placed, bands, vertical: false };
  }
  const cols = Math.max(2, Math.floor((width - 24) / 132)), cell = (width - 24) / cols, row = 50; let y = 0;
  used.forEach(s => {
    const rows = groups.get(s)!, c = Math.min(cols, rows.length), w = (width - 24) / c, lines = Math.ceil(rows.length / c), h = 34 + lines * row + 8;
    bands.push({ label: STAGES[s].label, x: 6, y, w: width - 12, h });
    rows.forEach((n, k) => placed.push({ ...n, x: 12 + w * ((k % c) + .5), y: y + 40 + Math.floor(k / c) * row, anchor: 'middle', chars: Math.max(8, Math.floor((Math.min(w, cell * 1.6) - 10) / 6.6)) }));
    y += h + 10;
  });
  return { width, height: Math.max(320, y), placed, bands, vertical: true };
}
