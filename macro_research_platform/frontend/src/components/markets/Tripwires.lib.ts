// KPI tripwires: types and pure helpers for the stock-page panel.
import { fixedDp } from '@/lib/format';

export type TripKind = 'field_above' | 'field_below' | 'field_changes';
export interface TripMetric {
  key: string; label: string; unit: 'pct' | 'x' | 'usd' | 'num' | 'score' | 'text'; group: string; better: 'high' | 'low' | null; desc: string;
  value: number | null; value_text: string | null; sector_pct: number | null;
}
export interface Tripwire {
  id: number; symbol: string; metric: string; kind: TripKind; value: number; value_text?: string | null; current_text: string | null;
  active: number; triggered_at: string | null; triggered_text?: string | null; baseline?: string | null; created_at: string | null;
}
export interface TripPanel {
  symbol: string; available: boolean; reason?: string; name?: string; sector?: string; period_end?: string | null; filed?: string | null; table_built?: string;
  basis?: { source: 'sec' | 'world'; label: string };
  metrics: TripMetric[]; suggestions: { metric: string; kind: TripKind; value: number; text: string }[]; tripwires: Tripwire[]; note?: string;
}

/** The level a person types (percent for percentage figures, $ millions for money) → the stored value. */
export function toStored(input: string, unit: TripMetric['unit']): number | null {
  const s = input.trim().replace(/[%×x,$]/gi, '');
  if (s === '') return null;
  const v = Number(s);
  if (!Number.isFinite(v)) return null;
  return unit === 'pct' ? v / 100 : unit === 'usd' ? v * 1e6 : v;
}

/** The stored value → what to show in the input box. */
export function toInput(v: number | null | undefined, unit: TripMetric['unit']): string {
  if (v == null || !Number.isFinite(v)) return '';
  if (unit === 'pct') return fixedDp(v * 100, 1);
  if (unit === 'usd') return fixedDp(v / 1e6, 0);
  return fixedDp(v, Math.abs(v) < 10 ? 2 : 1);
}

export function unitHint(unit: TripMetric['unit']): string {
  return unit === 'pct' ? '%' : unit === 'usd' ? '$m' : unit === 'x' ? '×' : '';
}

/** A short reason a tripwire level would be refused before sending it (the server checks too). */
export function levelProblem(kind: TripKind, level: number | null, current: number | null): string | null {
  if (kind === 'field_changes') return null;
  if (level == null) return 'Enter a level.';
  if (current == null) return null;
  if (kind === 'field_above' && current >= level) return 'Already at or above that level — it would fire straight away.';
  if (kind === 'field_below' && current <= level) return 'Already at or below that level — it would fire straight away.';
  return null;
}

export function describeTrip(t: Tripwire, metrics: TripMetric[]): string {
  const m = metrics.find((x) => x.key === t.metric);
  const name = m?.label ?? (t.metric === 'filed' ? 'New periodic filing' : t.metric);
  if (t.kind === 'field_changes') return `${name} — fires when the next 10-Q / 10-K is processed`;
  return `${name} ${t.kind === 'field_above' ? 'rises above' : 'falls below'} ${t.value_text ?? t.value}`;
}
