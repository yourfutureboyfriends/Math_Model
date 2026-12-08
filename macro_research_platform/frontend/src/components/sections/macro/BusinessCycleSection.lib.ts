import { fixedDp } from '@/lib/format';

// Global Business Cycle panel — types and pure helpers (sorting, filtering, labels, sparkline geometry).
// Data: GET /api/v1/macro/business-cycle (api/business_cycle.py, OECD leading indicator and business/consumer surveys).

export type IndicatorKey = 'cli' | 'bci' | 'cci';
export type Freshness = 'FRESH' | 'LAGGING' | 'STALE';
export type Phase = 'expansion' | 'downturn' | 'slowdown' | 'recovery';

export interface IndicatorPoint { period: string; value: number }
export interface IndicatorReading {
  value: number;
  period: string;
  change_1m: number | null;
  change_3m: number | null;
  history: IndicatorPoint[];
  months_behind: number;
  status: Freshness;
  /** "OECD", or the national agency when a national leading index stands in for the CLI. */
  source?: string;
}
export interface NationalIndicator {
  label: string; unit: string; source: string; note?: string | null;
  value: number; period: string; change: number | null; change_label: string;
  months_behind: number; status: Freshness; history: IndicatorPoint[];
}
export interface NationalRow { code: string; name: string; indicators: NationalIndicator[] }
export interface CycleRow {
  code: string;
  oecd_code: string;
  name: string;
  region: string | null;
  cli: IndicatorReading | null;
  bci: IndicatorReading | null;
  cci: IndicatorReading | null;
  phase: Phase | null;
  phase_basis: string | null;
}
export interface DiffusionStat { pct: number | null; n: number; count: number }
export interface BusinessCycleResponse {
  available: boolean;
  reason?: string;
  as_of: string | null;
  checked: string;
  indicators: { key: IndicatorKey; label: string; short: string; what: string; oecd_measure: string }[];
  aggregates: CycleRow[];
  economies: CycleRow[];
  diffusion: {
    bci_rising_1m: DiffusionStat; bci_above_100: DiffusionStat; cci_above_100: DiffusionStat;
    cli_rising_1m: DiffusionStat; cli_above_100: DiffusionStat; basis: string;
  };
  phases: Partial<Record<Phase, number>>;
  coverage: { covered: number; national_only?: number; universe: number; uncovered: { code: string; name: string }[] };
  national?: NationalRow[];
  freshness_rule: string;
  phase_rule: string;
  source: string;
  note: string;
  unavailable_indicators?: IndicatorKey[];
}

export const PHASES: Phase[] = ['expansion', 'downturn', 'slowdown', 'recovery'];
export const PHASE_LABEL: Record<Phase, string> = {
  expansion: 'Expansion', downturn: 'Downturn', slowdown: 'Slowdown', recovery: 'Recovery',
};
export const PHASE_HINT: Record<Phase, string> = {
  expansion: 'above 100 and rising',
  downturn: 'above 100, falling',
  slowdown: 'below 100, falling',
  recovery: 'below 100, rising',
};
/** Tailwind text colour per phase (theme tokens used across the terminal). */
export const PHASE_TONE: Record<Phase, string> = {
  expansion: 'text-green', downturn: 'text-amber', slowdown: 'text-red', recovery: 'text-bloomberg',
};

export type SortKey = 'name' | 'region' | IndicatorKey | 'bci_change' | 'phase';

/** Value used to sort a row; missing values always sort last. */
export function sortValue(row: CycleRow, key: SortKey): number | string | null {
  switch (key) {
    case 'name': return row.name;
    case 'region': return row.region ?? null;
    case 'phase': return row.phase ? PHASES.indexOf(row.phase) : null;
    case 'bci_change': return row.bci?.change_1m ?? null;
    default: return row[key]?.value ?? null;
  }
}

export function sortRows(rows: CycleRow[], key: SortKey, desc: boolean): CycleRow[] {
  return [...rows].sort((a, b) => {
    const va = sortValue(a, key), vb = sortValue(b, key);
    if (va === null && vb === null) return a.name.localeCompare(b.name);
    if (va === null) return 1;
    if (vb === null) return -1;
    const c = typeof va === 'string' && typeof vb === 'string' ? va.localeCompare(vb) : Number(va) - Number(vb);
    return desc ? -c : c;
  });
}

export function filterRows(rows: CycleRow[], region: string, phase: Phase | 'all'): CycleRow[] {
  return rows.filter((r) => (region === 'all' || r.region === region) && (phase === 'all' || r.phase === phase));
}

export function regionsOf(rows: CycleRow[]): string[] {
  return [...new Set(rows.map((r) => r.region).filter((r): r is string => !!r))].sort();
}

/** "+0.12" / "−0.40" / "—" (true minus sign, two decimals). */
export function signed(v: number | null | undefined, dp = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  const s = fixedDp(Math.abs(v), dp);
  if (Number(s) === 0) return s;                       // −0.03 at one decimal reads "0.0", not "−0.0"
  return v > 0 ? `+${s}` : v < 0 ? `−${s}` : s;
}

/** SVG polyline points for a small sparkline with a dashed 100 reference line inside the same scale. */
export function sparkPoints(values: number[], width: number, height: number): { points: string; ref: number | null } {
  if (values.length < 2) return { points: '', ref: null };
  const lo = Math.min(100, ...values), hi = Math.max(100, ...values);
  const span = hi - lo || 1;
  const r1 = (x: number) => Math.round(x * 10) / 10;
  const y = (v: number) => r1(height - ((v - lo) / span) * height);
  const step = width / (values.length - 1);
  return { points: values.map((v, i) => `${r1(i * step)},${y(v)}`).join(' '), ref: y(100) };
}

/** "Oct 2026" from "2026-10". */
export function monthLabel(period: string | null | undefined): string {
  if (!period) return '—';
  const [y, m] = period.split('-').map(Number);
  const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return m >= 1 && m <= 12 ? `${names[m - 1]} ${y}` : period;
}
