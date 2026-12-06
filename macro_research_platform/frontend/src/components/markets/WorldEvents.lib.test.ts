import { describe, expect, it } from 'vitest';
import { type WCalRow, beatRecord, byDay, signedPct, worldQuery } from './WorldEvents.lib';

describe('WorldEvents.lib', () => {
  it('builds queries without empty filters', () => {
    expect(worldQuery('surprises', '', '')).toBe('kind=surprises');
    expect(new URLSearchParams(worldQuery('calendar', 'Europe', ' de ', { days: '14' })).toString()).toBe('kind=calendar&days=14&region=Europe&country=DE');
  });

  it('formats percents and beat records', () => {
    expect(signedPct(0.158)).toBe('+15.8%');
    expect(signedPct(-0.164, 0)).toBe('-16%');
    expect(signedPct(null)).toBe('—');
    expect(beatRecord(3, 4)).toBe('3 of 4');
    expect(beatRecord(null, 4)).toBe('—');
  });

  it('groups the calendar by day', () => {
    const r = (symbol: string, next_date: string) => ({ symbol, next_date } as WCalRow);
    expect(byDay([r('B', '2026-12-10'), r('A', '2026-12-09'), r('C', '2026-12-10')]).map(([d, rs]) => [d, rs.map((x) => x.symbol)]))
      .toEqual([['2026-12-09', ['A']], ['2026-12-10', ['B', 'C']]]);
  });
});
