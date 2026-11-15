import { describe, expect, it } from 'vitest';
import { type RunInput, compareRuns, compatibilityWarnings, irregularIntervals, periodsPerYear, rolling, toCsv } from './compare.lib';

// Fixtures: A trades weekdays (one holiday absent, one session with an unknown return); B trades every calendar day.
const iso = (d: Date) => d.toISOString().slice(0, 10);
function days(from: string, to: string, weekdaysOnly: boolean): string[] {
  const out: string[] = [];
  for (let t = Date.parse(`${from}T00:00:00Z`); t <= Date.parse(`${to}T00:00:00Z`); t += 864e5) {
    const d = new Date(t), w = d.getUTCDay();
    if (!weekdaysOnly || (w !== 0 && w !== 6)) out.push(iso(d));
  }
  return out;
}
const aDates = days('2024-01-01', '2024-03-29', true).filter((d) => d !== '2024-01-15');      // holiday: absent
const aRets = aDates.map((d, i) => (d === '2024-02-07' ? null : i % 2 ? -0.004 : 0.006));    // a missing observation
const bDates = days('2024-01-10', '2024-04-30', false);
const bRets = bDates.map(() => 0.001);
const A: RunInput = { id: 1, label: 'A', dates: aDates, returns: aRets, currency: 'USD', benchmarkLabel: 'SPY', benchmark: aDates.map(() => 0.0005) };
const B: RunInput = { id: 2, label: 'B', dates: bDates, returns: bRets, currency: 'USD', benchmarkLabel: 'SPY', benchmark: bDates.map(() => 0.0005) };

describe('common-period comparison', () => {
  const c = compareRuns([A, B], 'common');

  it('starts at the latest first date and ends at the earliest last date', () => {
    expect(c.start).toBe('2024-01-10');
    expect(c.end).toBe('2024-03-29');
    expect(c.status).toBe('ok');
  });

  it('computes each run over the window from its own observations (independent check)', () => {
    const bWin = bDates.filter((d) => d > '2024-01-10' && d <= '2024-03-29');
    expect(c.stats[1].observations).toBe(bWin.length);
    expect(c.stats[1].totalReturn!).toBeCloseTo(1.001 ** bWin.length - 1, 12);
    expect(c.stats[1].missing).toBe(0);
  });

  it('treats an unknown return as unknown, not zero', () => {
    const s = c.stats[0];
    expect(s.missing).toBe(1);
    expect(s.incomplete).toBe(true);
    expect(s.totalReturn).toBeNull();
    expect(s.cagr).toBeNull();
    const obs = aDates.map((d, i) => [d, aRets[i]] as const).filter(([d, v]) => d > '2024-01-10' && d <= '2024-03-29' && v != null);
    expect(s.chainedObservedReturn!).toBeCloseTo(obs.reduce((g, [, v]) => g * (1 + (v as number)), 1) - 1, 12);
    expect(s.observations).toBe(obs.length);
  });

  it('counts calendar differences separately from missing observations', () => {
    const win = bDates.filter((d) => d > '2024-01-10' && d <= '2024-03-29');
    const aWin = new Set(aDates.filter((d) => d > '2024-01-10' && d <= '2024-03-29'));
    expect(c.stats[0].calendarDifferences).toBe(win.filter((d) => !aWin.has(d)).length);   // weekends + the holiday
    expect(c.stats[1].calendarDifferences).toBe(0);
  });

  it('aligns returns over intervals between joint dates (weekend and holiday days are carried, not dropped)', () => {
    const k = c.jointDates.indexOf('2024-01-16');           // Tuesday after the Monday holiday
    expect(c.alignedReturns[1][k]!).toBeCloseTo(1.001 ** 4 - 1, 12);     // Sat, Sun, Mon (holiday), Tue
    const m = c.jointDates.indexOf('2024-02-07');           // A's missing session
    expect(c.alignedReturns[0][m]).toBeNull();
  });

  it('chart and table describe the same window', () => {
    const last = c.chart[c.chart.length - 1];
    expect(last.date).toBe(c.end);
    expect(last.r1 as number).toBeCloseTo(1 + c.stats[1].totalReturn!, 10);
    expect(c.chart[0].date).toBe(c.start);
  });

  it('benchmark figures use the same window', () => {
    const n = aDates.filter((d) => d > '2024-01-10' && d <= '2024-03-29').length;
    expect(c.stats[0].benchmark!.totalReturn!).toBeCloseTo(1.0005 ** n - 1, 12);
  });

  it('exports compared observations with NA for unknown and blank for calendar differences', () => {
    const csv = toCsv([A, B], c);
    expect(csv).toMatch(/^# Common period/m);
    expect(csv).toContain('2024-02-07,NA,');
    expect(csv).toMatch(/2024-01-13,,,0\.001,/);             // Saturday: absent from A's calendar
    expect(csv).not.toContain('2024-01-10,');                // the start close is the anchor, not a return
    expect(csv).not.toContain('2024-04-01');                 // after the common end
  });
});

describe('edge cases', () => {
  it('reports no overlap', () => {
    const early: RunInput = { ...A, dates: ['2020-01-02', '2020-01-03'], returns: [0.01, 0.01] };
    const c = compareRuns([early, B], 'common');
    expect(c.status).toBe('no_overlap');
    expect(c.reason).toMatch(/No common period/);
  });

  it('reports too few observations', () => {
    const short: RunInput = { ...B, dates: ['2024-03-27', '2024-03-28', '2024-03-29'], returns: [0.01, 0.01, 0.01] };
    const c = compareRuns([A, short], 'common');
    expect(c.status).toBe('insufficient');
  });

  it('native mode keeps each run on its own period', () => {
    const c = compareRuns([A, B], 'native');
    expect(c.stats[1].observations).toBe(bDates.length);
    expect(c.stats[1].totalReturn!).toBeCloseTo(1.001 ** bDates.length - 1, 12);
    expect(c.chart.find((r) => r.date === '2024-01-02')!.r1).toBeNull();   // before B exists: no value, not 1
  });

  it('warns about mismatched currencies, calendars and benchmarks', () => {
    const w = compatibilityWarnings([A, { ...B, currency: 'EUR', benchmarkLabel: 'EFA' }]);
    expect(w.some((x) => x.includes('currencies'))).toBe(true);
    expect(w.some((x) => x.includes('Calendars differ'))).toBe(true);
    expect(w.some((x) => x.includes('Benchmarks differ'))).toBe(true);
  });

  it('annualises by the calendar', () => {
    expect(periodsPerYear(bDates)).toBeGreaterThan(330);
    expect(periodsPerYear(days('2020-01-01', '2021-12-31', true))).toBe(252);
  });
});

describe('sub-period, drawdown, rolling and benchmark alignment', () => {
  it('a selected sub-period drives stats, chart and export together', () => {
    const c = compareRuns([A, B], 'common', { from: '2024-02-01', to: '2024-02-29' });
    expect(c.start).toBe('2024-02-01');
    expect(c.end! <= '2024-02-29').toBe(true);
    const n = bDates.filter((d) => d > '2024-02-01' && d <= c.end!).length;
    expect(c.stats[1].totalReturn!).toBeCloseTo(1.001 ** n - 1, 12);
    expect((c.chart[c.chart.length - 1].r1 as number)).toBeCloseTo(1.001 ** n, 10);
    expect(toCsv([A, B], c)).not.toContain('2024-03-04');
  });

  it('drawdown becomes unknown after a gap instead of resetting', () => {
    const c = compareRuns([A, B], 'common');
    const k = c.chart.findIndex((r) => r.date === '2024-02-07');
    expect(c.chart[k].dd0).toBeNull();
    expect(c.chart[k + 1].dd0).toBeNull();
    expect(c.chart[k - 1].dd0).not.toBeNull();
    expect(c.chart[c.chart.length - 1].dd1).toBe(0);                 // B only rises
  });

  it('rolling windows need every interval known and report the window', () => {
    const c = compareRuns([A, B], 'common');
    const rows = rolling(c, 20);
    expect(rows[0].n).toBe(20);
    const after = rows.find((r) => r.date === '2024-02-12');            // its window contains the missing 2024-02-07
    expect(after!.vol0).toBeNull();
    expect(rows[rows.length - 1].vol0).not.toBeNull();
    expect(rows[rows.length - 1].vol1 as number).toBeGreaterThan(0);  // B's daily returns are constant, but its aligned intervals span weekends
  });

  it('benchmark excess is unknown when the benchmark has a missing day in the window', () => {
    const Bm = { ...B, benchmark: bDates.map((d) => (d === '2024-02-10' ? null : 0.0005)) };
    const c = compareRuns([A, Bm], 'common');
    expect(c.stats[1].benchmark!.totalReturn).toBeNull();
    expect(c.stats[1].benchmark!.excess).toBeNull();
  });

  it('flags multi-period returns in irregular series', () => {
    expect(irregularIntervals(['2024-01-01', '2024-01-02', '2024-01-03', '2024-01-12', '2024-01-15'])).toBe(1);
    const w = compatibilityWarnings([A, { ...B, dates: ['2024-01-01', '2024-01-02', '2024-01-03', '2024-01-12'], returns: [0, 0, 0, 0] }]);
    expect(w.some((x) => x.includes('multi-period'))).toBe(true);
  });
});
