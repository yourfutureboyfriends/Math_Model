// Chart drawings anchored to TIME and PRICE (not pixels or bar indexes), so they survive zoom, interval and period
// changes: a drawing made on daily bars lands on the nearest bar at or after its time on any other interval.
// History is a plain undo/redo stack; persistence is per symbol in this browser (a per-viewer convenience).

export interface Anchor { t: string; p: number }
export type DrawingKind = 'hline' | 'trend' | 'note';
export interface Drawing { id: string; kind: DrawingKind; a: Anchor; b?: Anchor; text?: string }
export interface History { past: Drawing[][]; present: Drawing[]; future: Drawing[][] }

export type DrawAction =
  | { type: 'add'; d: Drawing }
  | { type: 'remove'; id: string }
  | { type: 'clear' }
  | { type: 'undo' }
  | { type: 'redo' }
  | { type: 'load'; drawings: Drawing[] };

const LIMIT = 100;

export const emptyHistory = (present: Drawing[] = []): History => ({ past: [], present, future: [] });

export function drawingsReducer(h: History, a: DrawAction): History {
  const push = (next: Drawing[]): History => ({ past: [...h.past, h.present].slice(-LIMIT), present: next, future: [] });
  switch (a.type) {
    case 'add': return push([...h.present, a.d]);
    case 'remove': return h.present.some((d) => d.id === a.id) ? push(h.present.filter((d) => d.id !== a.id)) : h;
    case 'clear': return h.present.length ? push([]) : h;
    case 'undo':
      if (!h.past.length) return h;
      return { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] };
    case 'redo':
      if (!h.future.length) return h;
      return { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) };
    case 'load': return emptyHistory(a.drawings);
    default: return h;
  }
}

const tms = (t: string) => new Date(t.length === 10 ? `${t}T00:00:00Z` : t).getTime();

/** Index of the first category at or after time `t` (the last one when `t` is later than all), −1 when empty. */
export function nearestIndex(cats: string[], t: string): number {
  if (!cats.length) return -1;
  const x = tms(t);
  let lo = 0, hi = cats.length - 1;
  if (x > tms(cats[hi])) return -1;                 // drawn after the visible data: not placed
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (tms(cats[mid]) < x) lo = mid + 1; else hi = mid;
  }
  return lo;
}

/** Index of the last category at or before time `t`; −1 when `t` precedes all of them. */
export function lastIndexAtOrBefore(cats: string[], t: string): number {
  const x = tms(t);
  let lo = 0, hi = cats.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (tms(cats[mid]) <= x) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

/** Time-linked charts: the visible window and the crosshair are shared as TIMESTAMPS and mapped onto each chart's own
 * bars, so charts with different intervals or trading calendars show the same dates (not the same bar positions). */
export interface ChartLink {
  id: string;
  range: { start: string; end: string; src: string } | null;
  hover: { t: string; src: string } | null;
  onRange: (start: string, end: string) => void;
  onHover: (t: string | null) => void;
}

const KEY = (symbol: string) => `chart.drawings.${symbol.toUpperCase()}`;

export function loadDrawings(symbol: string): Drawing[] {
  try {
    const v = JSON.parse(localStorage.getItem(KEY(symbol)) || '[]');
    return Array.isArray(v) ? v.filter((d: Partial<Drawing> | null) => !!d?.id && Number.isFinite(d.a?.p)) : [];
  } catch { return []; }
}

export function saveDrawings(symbol: string, d: Drawing[]): void {
  try { localStorage.setItem(KEY(symbol), JSON.stringify(d)); } catch { /* not persisted in this browser */ }
}

export const newId = () => `d${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
