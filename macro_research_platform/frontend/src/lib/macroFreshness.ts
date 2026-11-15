/**
 * Macro data health — three independent questions, never collapsed into one "live" flag:
 *
 *   connection  Is the price WebSocket connected?          connecting | connected | disconnected | unavailable
 *   request     Did the last dashboard request succeed?    idle | loading | ok | failed | timeout
 *   freshness   Are the economic observations current?    current | delayed | stale | unavailable | retained
 *
 * A connected socket says nothing about whether the latest CPI print is in; a successful request can still return a
 * server-side snapshot the backend itself marks stale. Economic freshness comes from the server's release-calendar
 * grading (api/release_calendar.py: CURRENT / DUE / LATE / MISSING_PERIODS / UNAVAILABLE), which is frequency-aware —
 * a monthly series one month old is current, a daily series one week old is not.
 */
export type ConnectionHealth = 'connecting' | 'connected' | 'disconnected' | 'unavailable';
export type RequestHealth = 'idle' | 'loading' | 'ok' | 'failed' | 'timeout';
export type DataFreshness = 'current' | 'delayed' | 'stale' | 'unavailable' | 'retained';

export const FRESHNESS_LABEL: Record<DataFreshness, string> = {
  current: 'Current', delayed: 'Due (within release window)', stale: 'Stale', unavailable: 'Unavailable',
  retained: 'Retained last-good',
};
/** Non-colour glyphs so state never depends on colour alone. */
export const FRESHNESS_GLYPH: Record<DataFreshness, string> = {
  current: '●', delayed: '◐', stale: '▲', unavailable: '○', retained: '⟲',
};

/** A finite number or null. Zero is a valid value and is kept; NaN, ±Infinity, booleans and non-numeric strings are not. */
export function finiteOrNull(v: unknown): number | null {
  if (v === null || v === undefined || typeof v === 'boolean') return null;
  if (typeof v === 'string' && v.trim() === '') return null;
  const n = typeof v === 'number' ? v : Number(String(v).replace(/^\+/, ''));
  return Number.isFinite(n) ? n : null;
}

/** Release-calendar state (server) → display freshness. */
export function seriesFreshness(state: string | null | undefined): DataFreshness {
  switch ((state ?? '').toUpperCase()) {
    case 'CURRENT': return 'current';
    case 'DUE': return 'delayed';
    case 'LATE': case 'MISSING_PERIODS': return 'stale';
    default: return 'unavailable';
  }
}

/** The dashboard response's own status: the server marks a warming-up snapshot or a failing refresh 'stale'. */
export function serverFreshness(meta: { dataStatus?: string | null } | null | undefined): DataFreshness {
  const s = (meta?.dataStatus ?? '').toLowerCase();
  if (s === 'current' || s === 'live' || s === 'fresh') return 'current';
  if (s === 'stale') return 'stale';
  return 'unavailable';
}

/** Worst-of roll-up (stale beats delayed beats current). */
export function rollup(states: DataFreshness[]): DataFreshness {
  const order: DataFreshness[] = ['unavailable', 'stale', 'retained', 'delayed', 'current'];
  if (!states.length) return 'unavailable';
  return order.find((s) => states.includes(s)) ?? 'current';
}

export interface FieldStamp { asOf: string | null; retained: boolean; source: 'response' | 'stream' | 'retained' }

/**
 * Take a field from the new response when it is a finite number; otherwise keep the previous value but mark it
 * retained with its ORIGINAL timestamp. Never silently blends two snapshots.
 */
export function takeOrRetain(
  next: unknown, prev: number | null, prevStamp: FieldStamp | undefined, snapshotAt: string | null,
): { value: number | null; stamp: FieldStamp } {
  const v = finiteOrNull(next);
  if (v !== null) return { value: v, stamp: { asOf: snapshotAt, retained: false, source: 'response' } };
  if (prev !== null && prev !== undefined) {
    return { value: prev, stamp: { asOf: prevStamp?.asOf ?? null, retained: true, source: 'retained' } };
  }
  return { value: null, stamp: { asOf: null, retained: false, source: 'response' } };
}

/** Parse a signed change string ("+0.2", "-0.0", "0") or number; keeps 0. */
export function parseChange(v: unknown): number | null {
  return finiteOrNull(typeof v === 'string' ? v.replace('+', '') : v);
}
