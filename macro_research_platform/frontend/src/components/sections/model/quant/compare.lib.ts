import type { PerfMetrics } from '@/types/quant/codelab';
/**
 * Run comparison — pure functions behind Runs & compare (docs/QUANT_UPGRADE_AUDIT.md Q1, docs/QUANT_STATISTICS.md).
 *
 * Two explicit modes:
 *  - native:  each run over its own period, with the statistics stored with it. Periods differ, so the numbers
 *             are not comparable with each other; the chart shows each run only where it has data.
 *  - common:  the common period runs from the LATEST first date to the EARLIEST last date. Every statistic, the
 *             chart and the benchmark figures are recomputed from the observations inside that window.
 *
 * Calendar and missing-observation policy (no universal calendar is invented):
 *  - a run's calendar is its own list of dates. A date another run has but this run does not is a CALENDAR
 *    DIFFERENCE (a holiday, a weekend on a 7-day calendar, a different exchange) — not a missing return;
 *  - a date that IS in the run's own list but whose return is null / non-finite is a MISSING OBSERVATION;
 *  - neither becomes a 0% return. Cross-run alignment uses the dates every run observes ("joint dates"): each run's
 *    return between two joint dates compounds its OWN returns in that interval, so a holiday in one market moves
 *    that day's return into the next joint interval instead of dropping it. An interval containing a missing
 *    observation has an unknown aligned return (null);
 *  - compounded figures (total return, CAGR, drawdown) over a window that contains a missing observation are
 *    unknown: they are reported as null with `incomplete`, and the chained value of the observed days is kept
 *    separately (labelled) for the export. Dispersion statistics use the observed returns and say how many.
 */

export type Mode = 'native' | 'common';

export interface RunInput {
  id: number | string;
  label: string;
  dates: string[];
  returns: (number | null)[];
  benchmark?: (number | null)[] | null;
  benchmarkLabel?: string | null;
  currency?: string | null;
  priceBasis?: string | null;
  engine?: string | null;
  costs?: Record<string, unknown> | null;
  storedMetrics?: PerfMetrics | Record<string, number | null> | null;
  recordType?: string | null;
}

export interface RunStats {
  observations: number;          // finite returns used
  missing: number;               // own-calendar dates with unknown returns inside the window
  calendarDifferences: number;   // dates other runs have that this run's calendar does not (inside the window)
  first: string | null;
  last: string | null;
  periodsPerYear: number | null;
  totalReturn: number | null;    // null when incomplete
  cagr: number | null;
  maxDrawdown: number | null;
  vol: number | null;
  returnToVol: number | null;    // annualised mean ÷ annualised vol, raw (no cash-rate deduction)
  chainedObservedReturn: number | null;   // compounding of observed days only (export, labelled)
  incomplete: boolean;
  reason: string | null;
  benchmark: { totalReturn: number | null; excess: number | null; observations: number; incomplete: boolean } | null;
}

export interface Comparison {
  mode: Mode;
  status: 'ok' | 'no_overlap' | 'insufficient';
  reason: string | null;
  start: string | null;
  end: string | null;
  jointDates: string[];
  stats: RunStats[];
  alignedReturns: (number | null)[][];    // per run, per joint date (interval since the previous joint date)
  correlation: (number | null)[][];       // on aligned interval returns, pairwise complete
  chart: Record<string, string | number | null>[];
  warnings: string[];
  methodology: string[];
}

export const MIN_OBS = 20;
const TRADING_DAYS = 252;

const fin = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

function yearsBetween(a: string, b: string): number {
  const d = (Date.parse(`${b.slice(0, 10)}T00:00:00Z`) - Date.parse(`${a.slice(0, 10)}T00:00:00Z`)) / 864e5;
  return Math.max(d / 365.25, 1 / 365.25);
}

/** Observations a year from a run's own dates: 252 unless the calendar differs from it by more than 5% (the same
 *  rule as the server, api/quant/robust.periods_per_year). */
export function periodsPerYear(dates: string[]): number {
  if (dates.length < 2) return TRADING_DAYS;
  const actual = (dates.length - 1) / yearsBetween(dates[0], dates[dates.length - 1]);
  return Math.abs(actual / TRADING_DAYS - 1) > 0.05 ? actual : TRADING_DAYS;
}

/** Return frequency from the median gap between dates. */
export function inferFrequency(dates: string[]): 'daily' | 'weekly' | 'monthly' | 'irregular' | 'unknown' {
  if (dates.length < 3) return 'unknown';
  const gaps: number[] = [];
  for (let i = 1; i < dates.length; i++) gaps.push((Date.parse(dates[i]) - Date.parse(dates[i - 1])) / 864e5);
  gaps.sort((a, b) => a - b);
  const m = gaps[Math.floor(gaps.length / 2)];
  return m <= 4 ? 'daily' : m <= 9 ? 'weekly' : m >= 25 && m <= 35 ? 'monthly' : 'irregular';
}

function weekendShare(dates: string[]): number {
  if (!dates.length) return 0;
  return dates.filter((d) => { const w = new Date(`${d.slice(0, 10)}T00:00:00Z`).getUTCDay(); return w === 0 || w === 6; }).length / dates.length;
}

/** The fields of a stored Code Lab run (GET /api/v1/quant/code/runs/{id}) the comparison reads. */
export interface StoredRun {
  id: number | string; label?: string; capabilities?: { engine?: { id?: string } } | null;
  result?: {
    dates?: string[]; returns?: unknown[]; benchmark?: unknown[] | null; benchmark_label?: string | null; account_currency?: string;
    engine?: string; metrics?: PerfMetrics | Record<string, number | null> | null;
    provenance?: { account_currency?: string; adjustment?: string; engine_version?: string; costs?: Record<string, unknown>; record_type?: string };
  };
}

/** A stored Code Lab run as comparison input. */
export function fromStoredRun(run: StoredRun): RunInput {
  const r = run.result ?? {};
  const prov = r.provenance ?? {};
  return {
    id: run.id, label: run.label ?? `#${run.id}`, dates: (r.dates ?? []).map((d) => String(d).slice(0, 10)),
    returns: (r.returns ?? []).map((v) => (fin(v) ? v : null)),
    benchmark: Array.isArray(r.benchmark) ? r.benchmark.map((v) => (fin(v) ? v : null)) : null,
    benchmarkLabel: r.benchmark_label ?? null,
    currency: r.account_currency ?? prov.account_currency ?? 'USD',
    priceBasis: prov.adjustment ?? null,
    engine: run.capabilities?.engine?.id ?? (r.engine === 'lean' ? 'lean' : prov.engine_version ? `native ${prov.engine_version}` : null),
    costs: prov.costs ?? null,
    storedMetrics: r.metrics ?? null,
    recordType: prov.record_type ?? null,
  };
}

/** Compound returns; null if any is unknown. */
function compound(xs: (number | null)[]): number | null {
  let g = 1;
  for (const x of xs) { if (!fin(x)) return null; g *= 1 + x; }
  return g - 1;
}

function statsFor(dates: string[], rets: (number | null)[], bench: (number | null)[] | null, calDiff: number): RunStats {
  const obs: number[] = [], obsDates: string[] = [];
  let missing = 0;
  rets.forEach((v, i) => { if (fin(v)) { obs.push(v); obsDates.push(dates[i]); } else missing++; });
  const first = dates[0] ?? null, last = dates[dates.length - 1] ?? null;
  const base: RunStats = { observations: obs.length, missing, calendarDifferences: calDiff, first, last, periodsPerYear: null,
    totalReturn: null, cagr: null, maxDrawdown: null, vol: null, returnToVol: null, chainedObservedReturn: null,
    incomplete: missing > 0, reason: null, benchmark: null };
  if (obs.length < 2) return { ...base, reason: 'fewer than two observed returns in the period' };
  const ppy = periodsPerYear(dates);
  let g = 1, peak = 1, mdd = 0;
  for (const x of obs) { g *= 1 + x; peak = Math.max(peak, g); mdd = Math.min(mdd, g / peak - 1); }
  base.periodsPerYear = ppy;
  base.chainedObservedReturn = g - 1;
  if (missing === 0) {
    base.totalReturn = g - 1;
    base.cagr = g > 0 ? g ** (1 / yearsBetween(first!, last!)) - 1 : -1;
    base.maxDrawdown = mdd;
  } else {
    base.reason = `${missing} unknown return${missing === 1 ? '' : 's'} in the period — compounded figures are unknown`;
  }
  if (obs.length >= MIN_OBS) {
    const mean = obs.reduce((a, b) => a + b, 0) / obs.length;
    const sd = Math.sqrt(obs.reduce((a, b) => a + (b - mean) ** 2, 0) / (obs.length - 1));
    base.vol = sd * Math.sqrt(ppy);
    base.returnToVol = sd > 1e-12 ? (mean * ppy) / (sd * Math.sqrt(ppy)) : null;
  } else if (!base.reason) {
    base.reason = `${obs.length} observations — at least ${MIN_OBS} are needed for volatility`;
  }
  if (bench) {
    const bt = compound(bench);
    const bObs = bench.filter(fin).length;
    base.benchmark = { totalReturn: bt, excess: bt != null && base.totalReturn != null ? base.totalReturn - bt : null,
      observations: bObs, incomplete: bt == null };
  }
  return base;
}

function corr(a: (number | null)[], b: (number | null)[]): number | null {
  const x: number[] = [], y: number[] = [];
  a.forEach((v, i) => { const w = b[i]; if (fin(v) && fin(w)) { x.push(v); y.push(w); } });
  if (x.length < MIN_OBS) return null;
  const mx = x.reduce((s, v) => s + v, 0) / x.length, my = y.reduce((s, v) => s + v, 0) / y.length;
  let sxy = 0, sxx = 0, syy = 0;
  x.forEach((v, i) => { sxy += (v - mx) * (y[i] - my); sxx += (v - mx) ** 2; syy += (y[i] - my) ** 2; });
  return sxx > 0 && syy > 0 ? sxy / Math.sqrt(sxx * syy) : null;
}

/** Warnings about runs that should not be compared like for like. */
export function compatibilityWarnings(runs: RunInput[]): string[] {
  const w: string[] = [];
  const distinct = (f: (r: RunInput) => unknown) => new Set(runs.map((r) => JSON.stringify(f(r) ?? null)));
  if (distinct((r) => r.currency).size > 1) w.push(`Account currencies differ (${runs.map((r) => r.currency ?? '?').join(' / ')}): returns are in different currencies and include different FX effects.`);
  const freqs = runs.map((r) => inferFrequency(r.dates));
  if (new Set(freqs).size > 1) w.push(`Return frequencies differ (${freqs.join(' / ')}): the common period aligns them to the dates all runs share.`);
  const cal = runs.map((r) => (weekendShare(r.dates) > 0.1 ? '7-day' : '5-day'));
  if (new Set(cal).size > 1) w.push(`Calendars differ (${cal.join(' / ')}): days missing from one calendar are calendar differences, not zero returns.`);
  if (distinct((r) => r.priceBasis).size > 1) w.push('Price bases differ (adjustment method / data source) — total-return and price-return series are not comparable.');
  if (distinct((r) => r.benchmarkLabel).size > 1) w.push(`Benchmarks differ (${runs.map((r) => r.benchmarkLabel ?? 'none').join(' / ')}).`);
  if (distinct((r) => r.engine).size > 1) w.push(`Engines differ (${runs.map((r) => r.engine ?? 'unknown').join(' / ')}): fill, fee and scheduling models are not the same.`);
  if (distinct((r) => r.costs).size > 1) w.push('Cost and execution assumptions differ (see the amber rows).');
  const irregular = runs.filter((r) => irregularIntervals(r.dates) > 0);
  if (irregular.length) w.push(`${irregular.map((r) => r.label).join(', ')}: some returns span unusually long intervals (multi-period returns treated as one observation).`);
  if (distinct((r) => (r.recordType ?? '').startsWith('walk-forward')).size > 1) w.push('One run is walk-forward (selection out of sample) and another is a single full-history backtest.');
  return w;
}

export interface Range { from?: string | null; to?: string | null }

/** Compare runs in one of the two modes; `range` narrows the common period (the export, chart and table follow it). */
export function compareRuns(runs: RunInput[], mode: Mode, range: Range = {}): Comparison {
  const methodology = [
    mode === 'common'
      ? 'Common period: growth of 1 from the close of the latest first date to the last date every run observes (on or before the earliest last date); every statistic, the chart and the benchmark use only returns inside it.'
      : 'Native periods: each run over its own dates with the statistics stored with it — the periods differ, so the figures are not comparable.',
    'A date absent from a run\'s own calendar is a calendar difference; a date in its calendar with no return is a missing observation. Neither is treated as a 0% return.',
    'Cross-run correlation uses dates every run observes; each run\'s return between two such dates compounds its own returns in that interval.',
    'Compounded figures over a period containing a missing observation are reported as unknown; the chained return of the observed days is exported separately.',
    'Return ÷ volatility is raw (no cash-rate deduction); the stored Sharpe ratios deduct each account currency\'s cash rate over each run\'s own period.',
    `Annualisation uses each run's own calendar (252 unless it differs by more than 5%). Volatility needs at least ${MIN_OBS} observations.`,
    'Drawdown is shown only up to the first unknown interval; after a gap the running peak is unknown.',
    'Benchmark figures compound the benchmark over the same dates as the run; an unknown benchmark or run return makes the excess unknown.',
    'Aligned interval returns can span several days when calendars differ; rolling statistics on them are labelled as interval-based.',
  ];
  const warnings = compatibilityWarnings(runs);
  const empty: Comparison = { mode, status: 'ok', reason: null, start: null, end: null, jointDates: [], stats: [], alignedReturns: [],
    correlation: [], chart: [], warnings, methodology };
  if (runs.length < 2) return { ...empty, status: 'insufficient', reason: 'Select at least two runs.' };
  if (runs.some((r) => r.dates.length === 0)) return { ...empty, status: 'insufficient', reason: 'A selected run has no dates.' };

  if (mode === 'native') {
    const stats = runs.map((r) => statsFor(r.dates, r.returns, r.benchmark ?? null, 0));
    const all = Array.from(new Set(runs.flatMap((r) => r.dates))).sort();
    const g = runs.map(() => 1);
    const maps = runs.map((r) => new Map(r.dates.map((d, i) => [d, r.returns[i]] as const)));
    const chart = all.map((d) => {
      const row: Record<string, string | number | null> = { date: d };
      maps.forEach((m, k) => {
        if (!m.has(d)) { row[`r${k}`] = null; return; }
        const v = m.get(d);
        if (fin(v)) { g[k] *= 1 + v; row[`r${k}`] = g[k]; } else row[`r${k}`] = null;   // unknown return: a visible gap
      });
      return row;
    });
    return { ...empty, start: all[0], end: all[all.length - 1], stats, chart: thin(chart) };
  }

  let start = runs.map((r) => r.dates[0]).sort().slice(-1)[0];
  let lastCommon = runs.map((r) => r.dates[r.dates.length - 1]).sort()[0];
  if (range.from && range.from > start) start = range.from;            // a sub-period inside the common period
  if (range.to && range.to < lastCommon) lastCommon = range.to;
  if (start >= lastCommon) {
    return { ...empty, status: 'no_overlap', start, end: lastCommon,
      reason: `No common period: the latest start (${start}) is not before the earliest end (${lastCommon}).` };
  }
  // window = returns dated after the common start's close, up to the last date every run observes (≤ earliest end):
  // growth of 1 starts at the common start, and the chart and the table end on the same date
  const after = runs.map((r) => r.dates.filter((d) => d > start && d <= lastCommon));
  const sets = after.map((ds) => new Set(ds));
  const union = Array.from(new Set(after.flat())).sort();
  const joint = union.filter((d) => sets.every((s) => s.has(d)));
  if (!joint.length) {
    return { ...empty, status: 'no_overlap', start, end: lastCommon, reason: 'The runs share no observed date inside the common period.' };
  }
  const end = joint[joint.length - 1];
  const windowed = runs.map((r) => {
    const idx = r.dates.map((d, i) => [d, i] as const).filter(([d]) => d > start && d <= end);
    return { dates: idx.map(([d]) => d), rets: idx.map(([, i]) => r.returns[i]),
      bench: r.benchmark ? idx.map(([, i]) => r.benchmark![i] ?? null) : null };
  });
  const inWindow = union.filter((d) => d <= end);
  const stats = windowed.map((w, k) => statsFor(w.dates, w.rets, w.bench, inWindow.filter((d) => !sets[k].has(d)).length));

  // aligned interval returns: each run's own returns compounded over (previous joint date, joint date]
  const jset = new Set(joint);
  const aligned = windowed.map((w) => {
    const out: (number | null)[] = [];
    let acc = 1, unknown = false;
    w.dates.forEach((d, i) => {
      const v = w.rets[i];
      if (fin(v)) acc *= 1 + v; else unknown = true;
      if (jset.has(d)) { out.push(unknown ? null : acc - 1); acc = 1; unknown = false; }
    });
    return out;
  });
  const correlation = aligned.map((a) => aligned.map((b) => corr(a, b)));

  const minObs = Math.min(...stats.map((s) => s.observations));
  const status: Comparison['status'] = minObs < MIN_OBS ? 'insufficient' : 'ok';
  const reason = minObs < 2 ? `Too few observations in the common period (${minObs}).`
    : minObs < MIN_OBS ? `Only ${minObs} observations in the common period — volatility and correlation need at least ${MIN_OBS}.` : null;

  // chart: growth of 1 from the common start at every joint date; an interval with an unknown return is a gap and
  // the level after it chains the observed intervals only (stated in the legend)
  const chart: Record<string, string | number | null>[] = [{ date: start, ...Object.fromEntries(runs.map((_, k) => [`r${k}`, 1])) }];
  runs.forEach((_, k) => { chart[0][`dd${k}`] = 0; });
  const g = runs.map(() => 1), peak = runs.map(() => 1), broken = runs.map(() => false);
  joint.forEach((d, i) => {
    const row: Record<string, string | number | null> = { date: d };
    aligned.forEach((a, k) => {
      const v = a[i];
      if (fin(v)) { g[k] *= 1 + v; row[`r${k}`] = g[k]; } else { row[`r${k}`] = null; broken[k] = true; }
      // drawdown is only known while every earlier interval is known: after a gap it is shown as unknown
      if (fin(v) && !broken[k]) { peak[k] = Math.max(peak[k], g[k]); row[`dd${k}`] = g[k] / peak[k] - 1; } else row[`dd${k}`] = null;
    });
    chart.push(row);
  });
  return { ...empty, status, reason, start, end, jointDates: joint, stats, alignedReturns: aligned, correlation, chart: thin(chart) };
}

function thin<T>(rows: T[], max = 900): T[] {
  if (rows.length <= max) return rows;
  const step = Math.ceil(rows.length / max);
  return rows.filter((_, i) => i % step === 0 || i === rows.length - 1);
}

/** CSV of the compared observations, with the methodology as leading comment lines. Absent dates are blank,
 *  missing observations are "NA" — never 0. */
export function toCsv(runs: RunInput[], cmp: Comparison): string {
  const lines = cmp.methodology.map((m) => `# ${m}`);
  lines.push(`# mode=${cmp.mode} start=${cmp.start ?? ''} end=${cmp.end ?? ''} status=${cmp.status}`);
  cmp.warnings.forEach((w) => lines.push(`# warning: ${w}`));
  const within = (d: string) => cmp.mode === 'native' || (cmp.start != null && cmp.end != null && d > cmp.start && d <= cmp.end);
  const dates = Array.from(new Set(runs.flatMap((r) => r.dates.filter(within)))).sort();
  const esc = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);
  lines.push(['date', ...runs.flatMap((r) => [`${r.label} return`, `${r.label} benchmark`]), 'joint'].map(esc).join(','));
  const maps = runs.map((r) => new Map(r.dates.map((d, i) => [d, i] as const)));
  const joint = new Set(cmp.jointDates);
  for (const d of dates) {
    const cells: string[] = [d];
    runs.forEach((r, k) => {
      const i = maps[k].get(d);
      if (i === undefined) { cells.push('', ''); return; }
      const v = r.returns[i], b = r.benchmark?.[i];
      cells.push(fin(v) ? String(v) : 'NA', r.benchmark ? (fin(b) ? String(b) : 'NA') : '');
    });
    cells.push(joint.has(d) ? '1' : '0');
    lines.push(cells.join(','));
  }
  return lines.join('\n');
}

/** JSON export: the methodology, warnings, statistics and the compared observations. */
export function toJson(runs: RunInput[], cmp: Comparison): string {
  return JSON.stringify({
    mode: cmp.mode, status: cmp.status, reason: cmp.reason, start: cmp.start, end: cmp.end, methodology: cmp.methodology,
    warnings: cmp.warnings,
    runs: runs.map((r, k) => ({ id: r.id, label: r.label, currency: r.currency, engine: r.engine, stats: cmp.stats[k],
      observations: r.dates.map((d, i) => ({ date: d, return: fin(r.returns[i]) ? r.returns[i] : null,
        benchmark: r.benchmark ? (fin(r.benchmark[i]) ? r.benchmark[i] : null) : undefined }))
        .filter((o) => cmp.mode === 'native' || (cmp.start != null && cmp.end != null && o.date > cmp.start && o.date <= cmp.end)) })),
    joint_dates: cmp.jointDates, aligned_returns: cmp.alignedReturns, correlation: cmp.correlation,
  }, null, 1);
}

/** Returns spanning more than 2.5× the median gap and more than 4 calendar days (the server's rule). */
export function irregularIntervals(dates: string[]): number {
  if (dates.length < 3) return 0;
  const gaps: number[] = [];
  for (let i = 1; i < dates.length; i++) gaps.push((Date.parse(dates[i]) - Date.parse(dates[i - 1])) / 864e5);
  const med = [...gaps].sort((a, b) => a - b)[Math.floor(gaps.length / 2)];
  return gaps.filter((x) => x > 2.5 * med && x > 4).length;
}

/** Rolling annualised volatility and return ÷ vol of each run's aligned interval returns over the last `window`
 *  joint intervals. A point is shown only when all `window` intervals are known; `n` is the observation count. */
export function rolling(cmp: Comparison, window: number): Record<string, string | number | null>[] {
  if (cmp.mode !== 'common' || cmp.jointDates.length < window) return [];
  const ppy = periodsPerYear(cmp.jointDates);
  const out: Record<string, string | number | null>[] = [];
  for (let i = window - 1; i < cmp.jointDates.length; i++) {
    const row: Record<string, string | number | null> = { date: cmp.jointDates[i], n: window };
    cmp.alignedReturns.forEach((a, k) => {
      const xs = a.slice(i - window + 1, i + 1);
      if (!xs.every(fin)) { row[`vol${k}`] = null; row[`rv${k}`] = null; return; }
      const v = xs as number[];
      const mean = v.reduce((x, y) => x + y, 0) / v.length;
      const sd = Math.sqrt(v.reduce((x, y) => x + (y - mean) ** 2, 0) / (v.length - 1));
      row[`vol${k}`] = sd * Math.sqrt(ppy);
      row[`rv${k}`] = sd > 1e-12 ? (mean * ppy) / (sd * Math.sqrt(ppy)) : null;
    });
    out.push(row);
  }
  return thin(out);
}
