// The tiles behind the Quant "At a glance" strip: what the research has established (the strategy scorecard's
// verdicts and its multiple-testing count), whether live signals are holding up, and how frozen strategies are doing
// out of sample. Values come from /api/v1/quant/proof and /api/v1/quant/decay; nothing is estimated here.
import type { GlanceTile } from '@/components/ui/GlanceStrip';

export type Proof = {
  counts?: { alpha?: number; promising?: number; beta?: number; 'no edge'?: number };
  n_trials?: number | null;
  rows?: unknown[];
  forward?: { excess?: number | null; days?: number | null }[];
};
export type Decay = { counts?: Record<string, number>; signals?: unknown[] };
export type QuantTile = Omit<GlanceTile, 'open'> & { target: 'PROOF' | 'ALPHA' };

const n = (v?: number | null) => (v == null ? '—' : String(v));

export function quantTiles(p: Proof | null | undefined, d: Decay | null | undefined): QuantTile[] {
  const c = p?.counts, tested = p?.rows?.length ?? null;
  const dc = d?.counts ?? {}, total = d?.signals?.length ?? null;
  const fading = (dc['fading'] ?? 0) + (dc['fading fast'] ?? 0), gone = (dc['gone'] ?? 0) + (dc['never worked'] ?? 0);
  const fwd = (p?.forward ?? []).filter((f) => f.excess != null && (f.days ?? 0) > 0);
  const ahead = fwd.filter((f) => (f.excess ?? 0) > 0).length;
  return [
    { key: 'alpha', label: 'Historical alpha', value: n(c?.alpha), target: 'PROOF',
      sub: tested == null ? 'strategies meeting the bar' : `of ${tested} tested strategies`, tone: c?.alpha ? 'good' : 'neutral' },
    { key: 'promising', label: 'Promising', value: n(c?.promising), target: 'PROOF', sub: 't ≥ 1.2, not yet proven', tone: 'neutral' },
    { key: 'beta', label: 'Beta or no edge', value: c ? String((c.beta ?? 0) + (c['no edge'] ?? 0)) : '—', target: 'PROOF',
      sub: c ? `${c.beta ?? 0} mostly beta · ${c['no edge'] ?? 0} no edge` : 'mostly market exposure', tone: 'neutral' },
    { key: 'trials', label: 'Trials counted', value: n(p?.n_trials), target: 'PROOF',
      sub: 'deflated Sharpe adjusts for these', tone: 'neutral' },
    { key: 'signals', label: 'Signals holding up', value: total == null ? '—' : `${dc['holding up'] ?? 0}/${total}`, target: 'ALPHA',
      sub: total == null ? 'information-coefficient decay' : `${fading} fading · ${gone} gone`, tone: gone > 0 ? 'warn' : total ? 'good' : 'neutral' },
    { key: 'forward', label: 'Post-freeze (retrospective)', value: fwd.length ? `${ahead}/${fwd.length}` : '—', target: 'PROOF',
      sub: fwd.length ? 'ahead of benchmark in re-runs, not a track record' : 'no post-freeze data yet', tone: !fwd.length ? 'neutral' : ahead * 2 >= fwd.length ? 'good' : 'warn' },
  ];
}
