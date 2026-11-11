// The tiles behind the PE "Deals at a glance" strip: where the pipeline stands, the best base case being worked on,
// the latest activity and the size of the precedent book. From /api/v1/pe/deals and /api/v1/pe/precedents.
import type { GlanceTile } from '@/components/ui/GlanceStrip';
import { fixedDp, pct } from '@/lib/format';

export type Deal = { id: number; name?: string; stage?: string; updated_at?: string | number | null;
  summary?: { irr?: number | null; moic?: number | null; entry_multiple?: number | null } | null };
export type PeTarget = { tab: 'pipeline' | 'precedents' } | { deal: number };
export type PeTile = Omit<GlanceTile, 'open'> & { target: PeTarget };

const DONE = new Set(['Closed', 'Passed']);
const LATE = new Set(['Final bid / IC', 'Signed']);
const when = (v?: string | number | null) => {
  if (v == null) return null;
  const d = typeof v === 'number' ? new Date(v * (v < 1e12 ? 1000 : 1)) : new Date(v);
  return Number.isNaN(d.getTime()) ? null : d.toISOString().slice(0, 10);
};

export function peTiles(deals: Deal[] | null | undefined, precedents: unknown[] | null | undefined): PeTile[] {
  const all = deals ?? [], active = all.filter((d) => !DONE.has(d.stage ?? ''));
  const byStage = new Map<string, number>(); for (const d of active) byStage.set(d.stage ?? 'Unstaged', (byStage.get(d.stage ?? 'Unstaged') ?? 0) + 1);
  const busiest = [...byStage.entries()].sort((a, b) => b[1] - a[1])[0];
  const late = active.filter((d) => LATE.has(d.stage ?? '')).length;
  const best = active.filter((d) => d.summary?.irr != null).sort((a, b) => (b.summary!.irr! - a.summary!.irr!))[0];
  const multiples = active.map((d) => d.summary?.entry_multiple).filter((v): v is number => v != null).sort((a, b) => a - b);
  const median = multiples.length ? multiples[Math.floor((multiples.length - 1) / 2)] : null;
  const latest = all[0];                                                     // the API lists newest update first
  const none = deals != null && !all.length;
  return [
    { key: 'active', label: 'Active deals', value: deals == null ? '—' : String(active.length), target: { tab: 'pipeline' },
      sub: none ? 'pipeline is empty — save a deal from the workbench' : busiest ? `most in ${busiest[0].toLowerCase()} (${busiest[1]})` : 'none open', tone: 'neutral' },
    { key: 'late', label: 'At IC or signed', value: deals == null ? '—' : String(late), target: { tab: 'pipeline' },
      sub: 'final bid, IC or signed', tone: late ? 'good' : 'neutral' },
    { key: 'irr', label: 'Best base-case IRR', value: best ? pct(best.summary!.irr, 1) : '—', target: best ? { deal: best.id } : { tab: 'pipeline' },
      sub: best ? (best.name ?? `deal ${best.id}`) : 'no modelled deal yet', tone: !best ? 'neutral' : best.summary!.irr! >= 0.2 ? 'good' : best.summary!.irr! < 0.12 ? 'warn' : 'neutral' },
    { key: 'multiple', label: 'Median entry multiple', value: median == null ? '—' : `${fixedDp(median, 1)}×`, target: { tab: 'pipeline' },
      sub: multiples.length ? `EV / EBITDA across ${multiples.length} modelled` : 'EV / EBITDA', tone: 'neutral' },
    { key: 'latest', label: 'Latest activity', value: when(latest?.updated_at) ?? '—', target: latest ? { deal: latest.id } : { tab: 'pipeline' },
      sub: latest ? `${latest.name ?? `deal ${latest.id}`} · ${latest.stage ?? 'unstaged'}` : 'no deals yet', tone: 'neutral' },
    { key: 'precedents', label: 'Precedents', value: precedents == null ? '—' : String(precedents.length), target: { tab: 'precedents' },
      sub: 'sourced transactions in the book', tone: 'neutral' },
  ];
}
