// World fundamental screener (WSCR): types and pure helpers.
import { type MetricUnit, fmtMetric, unitScale } from './FundamentalScreener.lib';

export type Basis = 'sector' | 'market';
export interface WsMetric { key: string; label: string; group: string; unit: MetricUnit; better: 'high' | 'low' | null; desc: string }
export interface WsFilter { metric: string; min?: number; max?: number; pct_min?: number; pct_max?: number; basis?: Basis }
export interface WsSpec { filters: WsFilter[]; regions?: string[]; countries?: string[]; sectors?: string[]; exclude_financials?: boolean; sort?: string; desc?: boolean }
export interface WsMeta {
  available: boolean; reason?: string; date?: string; stocks?: number; metrics: WsMetric[];
  factors: { key: string; label: string; parts?: string[] }[];
  presets: { id: string; name: string; desc: string; spec: Partial<WsSpec> }[];
  sectors?: string[]; regions?: Record<string, [string, number][]>; coverage?: Record<string, number>; source: string; method?: string;
}
export type WsRow = Record<string, unknown> & {
  symbol: string; name: string | null; country: string | null; region: string | null; sector: string; currency: string | null; fin_currency: string | null;
  pct_sector: Record<string, number>; pct_country: Record<string, number>;
};
export interface WsResult { date: string; matched: number; total: number; rows: WsRow[]; countries: [string, number][]; source: string }
export interface FormRow { metric: string; mode: 'value' | 'sector' | 'market'; min: string; max: string }

/** Form rows → API filters. Values are typed in display units (%, $m); percentiles are 0–100 within sector or market. */
export function toFilters(rows: FormRow[], metrics: WsMetric[]): { filters?: WsFilter[]; error?: string } {
  const byKey = new Map(metrics.map((m) => [m.key, m]));
  const out: WsFilter[] = [];
  for (const r of rows) {
    const m = byKey.get(r.metric) ?? (r.metric.startsWith('factor_') ? { key: r.metric, label: r.metric, unit: 'score' as MetricUnit } : undefined);
    if (!m) return { error: 'Pick a metric for every filter row.' };
    const num = (s: string) => (s.trim() === '' ? undefined : Number(s));
    const lo = num(r.min), hi = num(r.max);
    if ((lo !== undefined && !Number.isFinite(lo)) || (hi !== undefined && !Number.isFinite(hi))) return { error: `${m.label}: use numbers.` };
    if (lo === undefined && hi === undefined) return { error: `${m.label}: give a minimum or a maximum.` };
    if (r.mode === 'value') {
      const k = unitScale(m.unit);
      out.push({ metric: m.key, ...(lo !== undefined ? { min: lo * k } : {}), ...(hi !== undefined ? { max: hi * k } : {}) });
    } else {
      if ((lo !== undefined && (lo < 0 || lo > 100)) || (hi !== undefined && (hi < 0 || hi > 100))) return { error: `${m.label}: percentiles run 0–100.` };
      out.push({ metric: m.key, basis: r.mode, ...(lo !== undefined ? { pct_min: lo } : {}), ...(hi !== undefined ? { pct_max: hi } : {}) });
    }
  }
  return { filters: out };
}

/** API filters → form rows (for presets and saved specs). */
export function fromFilters(filters: WsFilter[] | undefined, metrics: WsMetric[]): FormRow[] {
  const byKey = new Map(metrics.map((m) => [m.key, m]));
  return (filters ?? []).map((f) => {
    const m = byKey.get(f.metric);
    const k = m ? unitScale(m.unit) : 1;
    const pct = f.pct_min !== undefined || f.pct_max !== undefined;
    const s = (v: number | undefined, scale: number) => (v === undefined ? '' : String(Math.round((v / scale) * 1e6) / 1e6));
    return pct ? { metric: f.metric, mode: f.basis === 'market' ? 'market' : 'sector', min: s(f.pct_min, 1), max: s(f.pct_max, 1) }
      : { metric: f.metric, mode: 'value', min: s(f.min, k), max: s(f.max, k) };
  });
}

export const DEFAULT_COLS = ['market_cap_usd', 'trailing_pe', 'fcf_yield', 'roe', 'operating_margin', 'revenue_growth', 'change_52w', 'target_upside'];

/** Columns: the defaults plus any filtered or sorted metric not already shown. */
export function columnsFor(spec: WsSpec | null): string[] {
  const extra = [...(spec?.filters ?? []).map((f) => f.metric), ...(spec?.sort ? [spec.sort] : [])].filter((k) => !k.startsWith('factor_'));
  return [...DEFAULT_COLS, ...extra.filter((k, i) => !DEFAULT_COLS.includes(k) && extra.indexOf(k) === i)];
}

export function cell(row: WsRow, key: string, metrics: WsMetric[]): string {
  const m = metrics.find((x) => x.key === key);
  return fmtMetric(row[key], m?.unit ?? 'num');
}

/** CSV of the visible rows (raw values; percentages as fractions). */
export function toCsv(rows: WsRow[], cols: string[], metrics: WsMetric[]): string {
  const label = (k: string) => metrics.find((m) => m.key === k)?.label ?? k;
  const esc = (v: unknown) => { const t = v == null ? '' : String(v); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
  const head = ['symbol', 'name', 'country', 'sector', 'currency', ...cols.map(label), 'value', 'quality', 'growth', 'momentum', 'low volatility'];
  const lines = rows.map((r) => [r.symbol, r.name, r.country, r.sector, r.currency, ...cols.map((c) => r[c]),
    r.factor_value, r.factor_quality, r.factor_growth, r.factor_momentum, r.factor_low_vol].map(esc).join(','));
  return [head.map(esc).join(','), ...lines].join('\n');
}

const MINOR: Record<string, string> = { GBp: 'GBP', GBX: 'GBP', ZAc: 'ZAR', ZAC: 'ZAR', ILA: 'ILS' };
/** Whether a company reports in a different currency from the one its shares trade in (pence count as pounds). */
export function reportsInOtherCurrency(fin: string | null | undefined, quote: string | null | undefined): boolean {
  return !!fin && !!quote && fin !== (MINOR[quote] ?? quote);
}
