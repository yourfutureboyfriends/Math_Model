// Generic global-dataset panel — payload types and pure helpers. Data: GET /api/v1/macro/dataset/{id}
// (api/global_data.py): central-bank balance sheets, supply-chain pressure & policy uncertainty, job postings,
// real exchange rates, house prices, World Bank commodity prices — all in one table shape.
import { fixedDp } from '@/lib/format';

export type Status = 'FRESH' | 'LAGGING' | 'STALE' | 'UNKNOWN';
export interface DatasetColumn { key: string; label: string; unit: string }
export interface DatasetRow {
  code: string; name: string; period: string; status: Status;
  cells: Record<string, number | string | null>;
  history: { period: string; value: number }[];
}
export interface Dataset {
  id: string; available: boolean; reason?: string; title: string; description: string; source: string;
  columns: DatasetColumn[]; rows: DatasetRow[]; summary: { label: string; value: number | null; unit?: string }[];
  notes: string[]; as_of: string | null; errors?: Record<string, string>;
}

/** A cell value for display: numbers to 1 dp (2 below 10 in magnitude), with a % sign for % columns. */
export function cellText(v: number | string | null | undefined, unit: string): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'string') return v;
  if (!Number.isFinite(v)) return '—';
  const dp = Math.abs(v) < 10 ? 2 : 1;
  const s = fixedDp(Math.abs(v) >= 10000 ? Math.round(v) : v, Math.abs(v) >= 10000 ? 0 : dp);
  return unit === '%' ? `${s}%` : s;
}

/** Signed columns (changes, deviations) get a +/− and a tone; levels don't. */
export function isChange(key: string): boolean {
  return /^(chg_|vs_)|_yoy$|_prev$/.test(key);
}

export function sortRows(rows: DatasetRow[], key: string | null, desc: boolean): DatasetRow[] {
  if (!key) return rows;
  const val = (r: DatasetRow) => (key === 'name' ? r.name : r.cells[key]);
  return [...rows].sort((a, b) => {
    const va = val(a), vb = val(b);
    if (va === null || va === undefined) return 1;
    if (vb === null || vb === undefined) return -1;
    const c = typeof va === 'string' || typeof vb === 'string' ? String(va).localeCompare(String(vb)) : Number(va) - Number(vb);
    return desc ? -c : c;
  });
}

/** Min–max sparkline points (scale fits the series; flat series drawn mid-height). */
export function spark(values: number[], width: number, height: number): string {
  if (values.length < 2) return '';
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo;
  const r1 = (x: number) => Math.round(x * 10) / 10;
  const step = width / (values.length - 1);
  return values.map((v, i) => `${r1(i * step)},${r1(span ? height - ((v - lo) / span) * height : height / 2)}`).join(' ');
}

export function periodText(p: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(p) ? p : p.replace(/^(\d{4})-(\d{2})$/, (_, y, m) =>
    `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m) - 1]} ${y}`);
}
