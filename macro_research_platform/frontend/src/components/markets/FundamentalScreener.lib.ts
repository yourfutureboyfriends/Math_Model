// Fundamental screener (FSCR): types and pure helpers shared by the view and its tests.
import { fixedDp } from '@/lib/format';

export type MetricUnit = 'usd' | 'pct' | 'x' | 'num' | 'score';
export interface FsMetric { key: string; label: string; group: string; unit: MetricUnit; better: 'high' | 'low' | null; desc: string }
export interface FsFilter { metric: string; min?: number; max?: number; pct_min?: number; pct_max?: number }
export interface FsSpec { filters: FsFilter[]; sectors: string[]; sort: string; desc: boolean; exclude_financials: boolean }
export interface FsPreset { id: string; name: string; desc: string; spec: Partial<FsSpec> }
export interface FsStatus {
  running: boolean; stage: string | null; done: number; todo: number; error: string | null;
  built_at: string | null; price_date: string | null; rows: number;
  sources: Record<string, number> | null; excluded: Record<string, number> | null; coverage: string | null;
}
export interface FsMeta { metrics: FsMetric[]; sectors: string[]; presets: FsPreset[]; status: FsStatus;
  factor_evidence?: { factors: Record<string, FactorEvidence>; note: string } }
export type FsRow = { symbol: string; name: string; sector: string; industry: string | null; filed: string; period_end: string;
  price: number | null; note?: string; currency?: string; foreign?: boolean; pct: Record<string, number> } & Record<string, unknown>;
export interface FsResult { total: number; matched: number; rows: FsRow[]; symbols: string[]; sectors: [string, number][];
  built_at: string | null; price_date: string | null }
export interface FsSaved { id: number; name: string; spec: FsSpec; alert: boolean; count: number; entered: string[]; exited: string[];
  evaluated_at: string | null; built_at: string | null }

/** Form rows: values typed in display units (% for pct, $m for usd); `mode` picks raw value or sector percentile. */
export interface FormFilter { metric: string; mode: 'value' | 'pct'; min: string; max: string }

export const DEFAULT_COLUMNS = ['market_cap', 'pe', 'ev_ebit', 'revenue_growth', 'operating_margin', 'roic', 'fcf_yield', 'ret_12_1'];

/** Display-unit multiplier: what one typed unit equals in the stored value. */
export function unitScale(unit: MetricUnit): number {
  return unit === 'pct' ? 0.01 : unit === 'usd' ? 1e6 : 1;
}

export function unitLabel(unit: MetricUnit): string {
  return unit === 'pct' ? '%' : unit === 'usd' ? '$m' : unit === 'x' ? '×' : '';
}

/** The API spec from the form, or an error message. */
export function toSpec(rows: FormFilter[], metrics: FsMetric[], rest: Omit<FsSpec, 'filters'>): { spec?: FsSpec; error?: string } {
  const byKey = new Map(metrics.map((m) => [m.key, m]));
  const filters: FsFilter[] = [];
  for (const r of rows) {
    const m = byKey.get(r.metric);
    if (!m) return { error: 'Pick a metric for every filter row.' };
    const parse = (s: string) => (s.trim() === '' ? undefined : Number(s));
    const lo = parse(r.min), hi = parse(r.max);
    if ((lo !== undefined && !Number.isFinite(lo)) || (hi !== undefined && !Number.isFinite(hi))) return { error: `${m.label}: use numbers.` };
    if (lo !== undefined && hi !== undefined && lo > hi) return { error: `${m.label}: the minimum exceeds the maximum.` };
    if (lo === undefined && hi === undefined) continue;                 // an empty row is ignored, not an error
    if (r.mode === 'pct') {
      if ((lo !== undefined && (lo < 0 || lo > 100)) || (hi !== undefined && (hi < 0 || hi > 100))) return { error: `${m.label}: sector percentiles run from 0 to 100.` };
      filters.push({ metric: m.key, ...(lo !== undefined && { pct_min: lo }), ...(hi !== undefined && { pct_max: hi }) });
    } else {
      const k = unitScale(m.unit);
      filters.push({ metric: m.key, ...(lo !== undefined && { min: lo * k }), ...(hi !== undefined && { max: hi * k }) });
    }
  }
  return { spec: { ...rest, filters } };
}

/** Form rows from a stored spec (inverse of toSpec). */
export function fromSpec(spec: Partial<FsSpec>, metrics: FsMetric[]): FormFilter[] {
  const byKey = new Map(metrics.map((m) => [m.key, m]));
  const fmt = (v: number | undefined, k: number) => (v === undefined ? '' : String(+(v / k).toPrecision(10)));
  return (spec.filters ?? []).map((f) => {
    const m = byKey.get(f.metric);
    const pct = f.pct_min !== undefined || f.pct_max !== undefined;
    const k = m ? unitScale(m.unit) : 1;
    return pct ? { metric: f.metric, mode: 'pct', min: fmt(f.pct_min, 1), max: fmt(f.pct_max, 1) }
      : { metric: f.metric, mode: 'value', min: fmt(f.min, k), max: fmt(f.max, k) };
  });
}

/** Columns for the results: the defaults, then every filtered or sorted metric not already shown. */
export function columnsFor(spec: FsSpec | null): string[] {
  const out = [...DEFAULT_COLUMNS];
  for (const k of [...(spec?.filters ?? []).map((f) => f.metric), spec?.sort ?? '']) if (k && !out.includes(k) && !['symbol', 'name', 'sector'].includes(k)) out.push(k);
  return out;
}

export function fmtMetric(v: unknown, unit: MetricUnit): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  if (unit === 'pct') return `${fixedDp(v * 100, Math.abs(v) < 0.1 ? 1 : 0)}%`;
  if (unit === 'usd') {
    const a = Math.abs(v);
    return a >= 1e12 ? `${fixedDp(v / 1e12, 2)}T` : a >= 1e9 ? `${fixedDp(v / 1e9, 1)}B` : a >= 1e6 ? `${fixedDp(v / 1e6, 0)}M` : fixedDp(v, 0);
  }
  if (unit === 'score') return String(Math.round(v));
  return `${fixedDp(v, Math.abs(v) < 10 ? 1 : 0)}${unit === 'x' ? '×' : ''}`;
}

/** CSV of rows with the given metric columns (raw values; percent metrics as fractions, labelled). */
export function toCsv(rows: FsRow[], cols: string[], metrics: FsMetric[]): string {
  const byKey = new Map(metrics.map((m) => [m.key, m]));
  const esc = (s: unknown) => { const t = s == null ? '' : String(s); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
  const head = ['symbol', 'name', 'sector', 'industry', 'period_end', 'filed', ...cols.map((c) => `${byKey.get(c)?.label ?? c}${byKey.get(c)?.unit === 'pct' ? ' (fraction)' : ''}`),
    ...cols.map((c) => `${byKey.get(c)?.label ?? c} sector pct`)];
  const lines = rows.map((r) => [r.symbol, r.name, r.sector, r.industry, r.period_end, r.filed, ...cols.map((c) => r[c]), ...cols.map((c) => r.pct?.[c])].map(esc).join(','));
  return [head.map(esc).join(','), ...lines].join('\n');
}

// ── Factor profile ──────────────────────────────────────────────────────────────────────────────────────────────────
export type FactorVerdict = 'supported' | 'weak' | 'no evidence' | 'not tested';
export interface FactorTest { universe: string | null; as_of: string | null; since: string | null; signal: string; ic: number | null; t: number | null; verdict: FactorVerdict }
export interface FactorEvidence { label: string; verdict: FactorVerdict; tests: FactorTest[] }
export interface FactorComponent { metric: string; label: string; direction: 'higher' | 'lower'; value: number | null; sector_pct: number | null }
export interface FactorScore { key: string; label: string; score: number | null; components: FactorComponent[]; evidence: FactorEvidence }
export interface FactorProfileResponse { symbol: string; available: boolean; reason?: string; name: string; sector: string; industry: string | null; peers: number;
  period_end: string; currency?: string; note?: string; factors: FactorScore[]; evidence_note: string; built_at: string | null;
  price_date: string | null; method: string }

/** Short labels for the five scores, in display order. */
export const FACTOR_SHORT: [string, string, string][] = [
  ['factor_value', 'V', 'Value'], ['factor_quality', 'Q', 'Quality'], ['factor_growth', 'G', 'Growth'],
  ['factor_momentum', 'M', 'Momentum'], ['factor_low_vol', 'L', 'Low volatility'],
];
/** Stock Ideas carries the same scores under short keys. */
export const IDEA_PROFILE_KEYS: Record<string, string> = { factor_value: 'value', factor_quality: 'quality', factor_growth: 'growth', factor_momentum: 'momentum', factor_low_vol: 'low_vol' };

export function verdictText(v: FactorVerdict): string {
  return v === 'supported' ? 'Lab: some evidence' : v === 'weak' ? 'Lab: weak evidence' : v === 'no evidence' ? 'Lab: no evidence' : 'Lab: not tested';
}

/** Plain summary of a factor's lab tests, e.g. "S&P 500 t 2.1 · S&P MidCap… t 1.6". */
export function testsSummary(tests: FactorTest[]): string {
  return tests.filter((x) => x.t != null).map((x) => `${x.universe ?? '?'} — ${x.signal}: t ${(x.t as number) >= 0 ? '' : '−'}${fixedDp(Math.abs(x.t as number), 1)}`).join('\n') || 'Not tested by the signal lab.';
}
