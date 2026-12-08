// Weekly activity trackers panel — payload types and pure helpers. Data: GET /api/v1/macro/activity-trackers.
import { fixedDp } from '@/lib/format';

export interface Tracker {
  code: string; name: string; tracker: string; unit: string; source: string; definition: string;
  available: boolean; reason?: string;
  value?: number; week?: string; weeks_old?: number; status?: 'FRESH' | 'LAGGING' | 'STALE';
  change_4w?: number | null; change_13w?: number | null;
  history?: { date: string; value: number }[];
}
export interface TrackersResponse {
  available: boolean; checked: string; trackers: Tracker[]; freshness_rule: string; note: string; not_included: string;
}

/** "+0.27" / "−0.58" / "—". */
export function signedChange(v: number | null | undefined, dp = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  const s = fixedDp(Math.abs(v), dp);
  if (Number(s) === 0) return s;
  return v > 0 ? `+${s}` : `−${s}`;
}

/** Polyline points for a sparkline whose scale always includes 0, plus the y of the zero line. */
export function zeroSpark(values: number[], width: number, height: number): { points: string; zero: number | null } {
  if (values.length < 2) return { points: '', zero: null };
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values);
  const span = hi - lo || 1;
  const r1 = (x: number) => Math.round(x * 10) / 10;
  const y = (v: number) => r1(height - ((v - lo) / span) * height);
  const step = width / (values.length - 1);
  return { points: values.map((v, i) => `${r1(i * step)},${y(v)}`).join(' '), zero: y(0) };
}
