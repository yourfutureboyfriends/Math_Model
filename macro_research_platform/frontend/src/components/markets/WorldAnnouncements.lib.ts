// Company announcements outside the US (EVNT, Announcements tab): types and pure helpers.

export interface WAReaction { excess_return: number; reaction_day: string; benchmark: string; window_complete: boolean; drift_since: number | null }
export interface WARow {
  source: string; id: string; symbol: string; day: string; ts: string | null; title: string; category: string; kind: string;
  kind_label: string; direction: 'buy' | 'sell' | null; sensitive: boolean; url: string | null; lang: string;
  name: string | null; country: string | null; region: string | null; sector: string | null; reaction: WAReaction | null;
}
export interface WACoverage {
  source: string; label: string; markets: string; stocks: number; announcements: number; companies: number;
  newest: string | null; read_at: string | null;
}
export interface WAResponse {
  count: number; rows: WARow[]; days: number; kinds: Record<string, string>; kind_counts: Record<string, number>;
  by_market: [string, number][]; biggest_moves: WARow[]; coverage: WACoverage[]; last_run: string | null; source: string; note: string;
}

/** Types that tend to move prices first, routine last — the order of the type chips. */
export const KIND_ORDER = ['guidance', 'm_and_a', 'capital', 'risk', 'insider', 'management', 'results', 'contract',
  'holdings', 'buyback', 'dividend', 'meeting', 'other', 'routine'];

export function annQuery(o: { kind: string; region: string; country: string; days: number; all: boolean }): string {
  const p = new URLSearchParams({ days: String(o.days), limit: '1000' });
  if (o.kind) p.set('kind', o.kind);
  if (o.region) p.set('region', o.region);
  if (o.country.trim().length === 2) p.set('country', o.country.trim().toUpperCase());
  if (o.all) p.set('notable', 'false');
  return p.toString();
}

/** Tailwind tone for an event type badge. */
export function kindTone(kind: string, direction: string | null = null): string {
  if (kind === 'risk') return 'border-red/60 text-red';
  if (kind === 'guidance' || kind === 'm_and_a') return 'border-amber/60 text-amber';
  if (kind === 'insider') return direction === 'buy' ? 'border-green/60 text-green' : direction === 'sell' ? 'border-red/50 text-red' : 'border-border text-text-secondary';
  if (kind === 'capital') return 'border-amber/40 text-amber';
  if (kind === 'routine' || kind === 'other' || kind === 'meeting') return 'border-border-subtle text-text-tertiary';
  return 'border-border text-text-secondary';
}

/** Badge text: the type, with the direction of a director dealing when the headline says it. */
export function kindText(r: Pick<WARow, 'kind' | 'kind_label' | 'direction'>): string {
  return r.kind === 'insider' && r.direction ? `${r.kind_label} · ${r.direction}` : r.kind_label;
}

/** Client-side text filter on symbol, company name or headline. */
export function matches(r: WARow, q: string): boolean {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  return r.symbol.toLowerCase().includes(t) || (r.name ?? '').toLowerCase().includes(t) || r.title.toLowerCase().includes(t);
}

/** "2026-12-04 18:30 JST" → "12-04 18:30 JST"; a date alone stays a date. */
export function shortTime(ts: string | null, day: string): string {
  return (ts ?? day).replace(/^\d{4}-/, '');
}
