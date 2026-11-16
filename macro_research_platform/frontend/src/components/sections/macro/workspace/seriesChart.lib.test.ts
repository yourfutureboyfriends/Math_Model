import { describe, expect, it } from 'vitest';
import { frequencyOf, inRange, linkGroup, periodStart, placeMarkers } from './seriesChart.lib';

describe('macro series chart rules', () => {
  it('places observations at the start of their reference period', () => {
    expect(new Date(periodStart('2026-09')!).toISOString()).toBe('2026-09-01T00:00:00.000Z');
    expect(new Date(periodStart('2026-Q3')!).toISOString()).toBe('2026-07-01T00:00:00.000Z');
    expect(periodStart('nonsense')).toBeNull();
  });

  it('places a release at its publication time, not at its reference period, and keeps date-only precision', () => {
    const [timed, dated] = placeMarkers([
      { at: '2026-10-15T12:30:00Z', kind: 'release', label: 'CPI Sep', period: '2026-09' },
      { at: '2026-11-13', kind: 'revision', label: 'CPI Sep revised', period: '2026-09' },
    ]);
    expect(timed.time).toBe(Date.parse('2026-10-15T12:30:00Z'));
    expect(timed.time).not.toBe(periodStart('2026-09'));
    expect(timed.precision).toBe('time');
    expect(dated.precision).toBe('date');
    expect(dated.display).toBe('2026-11-13 (date only)');
    expect(placeMarkers([{ at: 'not a date', kind: 'release', label: 'x' }])).toEqual([]);
  });

  it('filters by range and keeps gaps as null', () => {
    const pts = ['2024-11', '2025-06', '2026-01', '2026-06', '2026-10'].map((p, i) => ({ period: p, value: i === 2 ? null : i }));
    expect(inRange(pts, '6M').map((p) => p.period)).toEqual(['2026-06', '2026-10']);
    expect(inRange(pts, '1Y').map((p) => p.period)).toEqual(['2026-01', '2026-06', '2026-10']);
    expect(inRange(pts, '1Y')[0].value).toBeNull();
    expect(inRange(pts, 'ALL')).toHaveLength(5);
  });

  it('links only charts with the same indicator, frequency and units', () => {
    const m = [{ period: '2026-09', value: 1 }], q = [{ period: '2026-Q3', value: 1 }];
    expect(linkGroup('cpi', m, '% y/y')).toBe(linkGroup('cpi', [{ period: '2026-10', value: 2 }], '% y/y'));
    expect(linkGroup('cpi', m, '% y/y')).not.toBe(linkGroup('cpi', q, '% y/y'));
    expect(linkGroup('cpi', [...m, ...q], '% y/y')).toBeNull();
    expect(frequencyOf(q)).toBe('Q');
  });
});
