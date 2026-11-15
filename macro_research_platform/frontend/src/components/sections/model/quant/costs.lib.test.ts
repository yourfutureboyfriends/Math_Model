import { describe, expect, it } from 'vitest';
import { costSensitivity } from './costs.lib';

describe('cost sensitivity (approximation)', () => {
  const dates = Array.from({ length: 253 }, (_, i) => new Date(Date.UTC(2023, 0, 2) + i * 864e5 * 365.25 / 252).toISOString().slice(0, 10));
  const gross = dates.map(() => 0.001);
  const net = dates.map(() => 0.0008);

  it('scales the realised cost drag linearly and matches an independent calculation', () => {
    const rows = costSensitivity(dates, gross, net);
    const years = (Date.parse(dates[252]) - Date.parse(dates[0])) / 864e5 / 365.25;
    expect(rows.find((r) => r.multiple === 1)!.cagr!).toBeCloseTo((1.0008 ** 253) ** (1 / years) - 1, 10);
    expect(rows.find((r) => r.multiple === 0)!.cagr!).toBeCloseTo((1.001 ** 253) ** (1 / years) - 1, 10);
    expect(rows.find((r) => r.multiple === 3)!.cagr!).toBeCloseTo((1.0004 ** 253) ** (1 / years) - 1, 10);
  });

  it('keeps unknown days unknown and needs a gross series', () => {
    const rows = costSensitivity(dates, gross.map((g, i) => (i === 10 ? null : g)), net);
    expect(rows[0].incomplete).toBe(true);
    expect(rows[0].cagr).toBeNull();
    expect(costSensitivity(dates, null, net)).toEqual([]);
  });
});
