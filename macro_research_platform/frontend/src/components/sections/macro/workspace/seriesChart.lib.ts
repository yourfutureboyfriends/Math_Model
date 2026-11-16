// Rules for Macro time-series charts, kept pure so they are testable.
//
// * Observations are placed at the START of their reference period ("2026-09" → 1 Sep 2026, "2026-Q3" → 1 Jul 2026)
//   and labelled as observation periods.
// * Release / revision markers are placed at their PUBLICATION time — never at the start of the reference period.
//   A date-only publication record ("2026-10-15") is shown at date precision (no invented time of day).
// * Charts are linked (shared cursor and zoom) only when indicator, frequency and units all match.
// * Missing observations stay gaps (null), never interpolated.
export type Point = { period: string; value: number | null };
export type Marker = { at: string; kind: 'release' | 'revision'; label: string; period?: string };
export type PlacedMarker = Marker & { time: number; precision: 'date' | 'time'; display: string };
export type Range = '6M' | '1Y' | '2Y' | 'ALL';

export function periodStart(period: string): number | null {
  const q = /^(\d{4})-Q([1-4])$/.exec(period);
  if (q) return Date.UTC(Number(q[1]), (Number(q[2]) - 1) * 3, 1);
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(period);
  if (m) return Date.UTC(Number(m[1]), Number(m[2]) - 1, m[3] ? Number(m[3]) : 1);
  return null;
}

export function frequencyOf(points: Point[]): 'M' | 'Q' | 'D' | 'mixed' | null {
  const f = new Set(points.map((p) => (/-Q\d$/.test(p.period) ? 'Q' : /^\d{4}-\d{2}-\d{2}$/.test(p.period) ? 'D' : 'M')));
  return f.size === 0 ? null : f.size > 1 ? 'mixed' : ([...f][0] as 'M' | 'Q' | 'D');
}

/** Keep points whose reference period starts within the range ending at `end` (default: the last point). */
export function inRange(points: Point[], range: Range, end?: number): Point[] {
  if (range === 'ALL' || !points.length) return points;
  const last = end ?? Math.max(...points.map((p) => periodStart(p.period) ?? -Infinity));
  const months = range === '6M' ? 6 : range === '1Y' ? 12 : 24;
  const d = new Date(last);
  const from = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - months + 1, 1);
  return points.filter((p) => (periodStart(p.period) ?? -Infinity) >= from);
}

/** Place markers at publication time; date-only records keep date precision. Unparseable times are dropped. */
export function placeMarkers(markers: Marker[]): PlacedMarker[] {
  const out: PlacedMarker[] = [];
  for (const m of markers) {
    const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(m.at);
    const t = dateOnly ? Date.UTC(Number(m.at.slice(0, 4)), Number(m.at.slice(5, 7)) - 1, Number(m.at.slice(8, 10))) : Date.parse(m.at);
    if (!Number.isFinite(t)) continue;
    out.push({ ...m, time: t, precision: dateOnly ? 'date' : 'time',
               display: dateOnly ? `${m.at} (date only)` : `${new Date(t).toISOString().slice(0, 16).replace('T', ' ')} UTC` });
  }
  return out.sort((a, b) => a.time - b.time);
}

/** A link group only for charts that can share an axis meaningfully; null = do not link. */
export function linkGroup(indicator: string, points: Point[], unitLabel: string): string | null {
  const f = frequencyOf(points);
  if (!f || f === 'mixed') return null;
  return `macro:${indicator}:${f}:${unitLabel}`;
}
