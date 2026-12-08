// Global Macro comparison rules, kept pure so they are testable.
//
// "Latest available" shows each economy's newest value, whatever its period. "Common period" shows, for each
// indicator, only values for the same reference period across the compared economies — the latest period every one of
// them has. Quarterly and monthly series are never put on a common period together (Australia/New Zealand CPI is
// quarterly); a value that cannot be placed on the common period is shown as unavailable with the reason, never moved.
export type UnitDesc = { units: string; transformation: string; adjustment: string; basis: string; measure: string | null; label: string };
export type Cell = { value: number | null; period: string | null; source: string; state: string; status: string;
                     next_expected_release?: string | null; qoq?: number | null; unit?: UnitDesc;
                     /** Set when the value is older than `period` (its change can't be computed for `period`); `note` says why. */
                     value_period?: string | null; note?: string | null;
                     retained?: { source: string; source_status: string; fetched_at: number | null; reason?: string | null } };
export type Point = { period: string; value: number };
export type Row = { code: string; name: string; region: string; cpi: Cell; core_cpi: Cell; unemployment: Cell; wages?: Cell; gdp: Cell; ten_year: Cell; three_month: Cell;
                    history?: Partial<Record<Field | 'policy', Point[]>> };
export type Mode = 'latest' | 'common';
export type Field = 'cpi' | 'core_cpi' | 'unemployment' | 'wages' | 'gdp' | 'ten_year' | 'three_month';

/**
 * Outcome of the common-period search — four different situations, never collapsed into "no shared period":
 *   found                  a period every compared economy has a value for (from bounded history or latest values)
 *   none_in_history        every economy's history was searched and they share no period
 *   insufficient_history   at least one economy has no history beyond its latest value, so absence cannot be concluded
 *   no_data                none of the compared economies has the indicator
 * `latestDiffer` says whether the economies' LATEST observations refer to different periods (true even when an
 * earlier common period was found).
 */
export type CommonStatus = 'found' | 'none_in_history' | 'insufficient_history' | 'no_data';
export type Common = { period: string | null; frequency: 'M' | 'Q' | null; excluded: string[]; status: CommonStatus;
                       latestDiffer: boolean; latest?: string; withoutHistory: string[] };

const freq = (p: string | null | undefined) => (!p ? null : p.includes('-Q') ? 'Q' : 'M');

/** Every period a row has for a field: its bounded history plus its latest cell. */
function periods(row: Row, field: Field): Map<string, number> {
  const m = new Map<string, number>();
  for (const p of row.history?.[field] ?? []) if (Number.isFinite(p.value)) m.set(p.period, p.value);
  const c = row[field];
  if (c?.period && c.value != null && Number.isFinite(c.value)) m.set(c.period, c.value);
  return m;
}

/** The latest period every row (of the dominant frequency) has a value for, with how that was established. */
export function commonPeriod(rows: Row[], field: Field): Common {
  const withData = rows.filter((r) => r[field]?.value != null);
  if (!withData.length) return { period: null, frequency: null, excluded: [], status: 'no_data', latestDiffer: false, withoutHistory: [] };
  const monthly = withData.filter((r) => freq(r[field]!.period) === 'M');
  const quarterly = withData.filter((r) => freq(r[field]!.period) === 'Q');
  const [use, f, other] = monthly.length >= quarterly.length ? [monthly, 'M' as const, quarterly] : [quarterly, 'Q' as const, monthly];
  const sets = use.map((r) => periods(r, field));
  const candidates = [...sets[0].keys()].filter((p) => freq(p) === f && sets.every((s) => s.has(p))).sort();
  const period = candidates[candidates.length - 1] ?? null;
  const latestPeriods = new Set(use.map((r) => r[field]!.period));
  const withoutHistory = use.filter((_, i) => [...sets[i].keys()].filter((p) => freq(p) === f).length < 2).map((r) => r.code);
  const status: CommonStatus = period ? 'found' : withoutHistory.length ? 'insufficient_history' : 'none_in_history';
  return { period, frequency: f, excluded: other.map((r) => r.code), status, latestDiffer: latestPeriods.size > 1, withoutHistory,
           latest: use.map((r) => `${r.code} ${r[field]!.period}`).join(', ') };
}

/** One sentence for the UI and exports describing how the common period was (or was not) established. */
export function commonStatusText(c: Common): string {
  switch (c.status) {
    case 'found': return c.latestDiffer ? `${c.period} (latest observations differ: ${c.latest}; earlier shared period used)` : `${c.period}`;
    case 'none_in_history': return `none — available history was searched and no period is shared (latest: ${c.latest})`;
    case 'insufficient_history': return `undetermined — history insufficient for ${c.withoutHistory.join(', ')}; latest observations ${c.latestDiffer ? 'refer to different periods' : 'match'} (${c.latest})`;
    default: return 'no data';
  }
}

/** What to display for one row in a mode: the value, its period, and why it is blank when it is. */
export function display(row: Row, field: Field, mode: Mode, common: Common):
  { value: number | null; period: string | null; reason: string | null } {
  const c = row[field];
  if (c?.value == null) return { value: null, period: null, reason: 'Not available for this economy' };
  if (mode === 'latest') return { value: c.value, period: c.period, reason: null };
  if (common.excluded.includes(row.code)) return { value: null, period: c.period, reason: `Published ${freq(c.period) === 'Q' ? 'quarterly' : 'monthly'}; not comparable on a ${common.frequency === 'Q' ? 'quarterly' : 'monthly'} common period` };
  if (!common.period) {
    return { value: null, period: c.period, reason: common.status === 'insufficient_history'
      ? `Common period undetermined: no history beyond the latest value for ${common.withoutHistory.join(', ')} (latest ${c.period})`
      : `No shared period in the available history (latest ${c.period})` };
  }
  const v = periods(row, field).get(common.period);
  return v == null ? { value: null, period: c.period, reason: `No value for ${common.period} in this payload (latest ${c.period})` }
                   : { value: v, period: common.period, reason: null };
}

/** CSV rows carrying units, measure, period, source and freshness state for every exported value. */
export function exportTable(rows: Row[], fields: Field[], mode: Mode): { columns: string[]; rows: (string | number | null)[][] } {
  const columns = ['economy', 'code', 'region', 'indicator', 'value', 'units', 'transformation', 'seasonal_adjustment', 'measure',
                   'reference_period', 'comparison_mode', 'common_period_status', 'definitions_note', 'source', 'source_status', 'retrieved_at', 'release_state', 'note'];
  const out: (string | number | null)[][] = [];
  for (const f of fields) {
    const common = commonPeriod(rows, f);
    const defs = definitionNotes(rows, f);
    const defNote = defs.length ? `Different definitions compared: ${defs.join('; ')}` : null;
    for (const r of rows) {
      const d = display(r, f, mode, common), c = r[f];
      out.push([r.name, r.code, r.region, f, d.value, c?.unit?.label ?? null, c?.unit?.transformation ?? null, c?.unit?.adjustment ?? null,
                c?.unit?.measure ?? null, d.period, mode, mode === 'common' ? `${common.status}: ${commonStatusText(common)}` : null,
                defNote, c?.source ?? null, c?.retained ? `${c.retained.source_status} (retained copy)` : (c?.value != null ? 'ok' : null),
                c?.retained?.fetched_at ? new Date(c.retained.fetched_at * 1000).toISOString() : null, c?.state ?? null, d.reason]);
    }
  }
  return { columns, rows: out };
}

/** Definition differences between the compared economies' cells for a field (e.g. HICP vs national CPI). */
export function definitionNotes(rows: Row[], field: Field): string[] {
  const measures = new Map<string, string[]>();
  for (const r of rows) {
    const m = r[field]?.unit?.measure;
    if (m && r[field]?.value != null) measures.set(m, [...(measures.get(m) ?? []), r.code]);
  }
  return measures.size > 1 ? [...measures].map(([m, codes]) => `${m}: ${codes.join(', ')}`) : [];
}
