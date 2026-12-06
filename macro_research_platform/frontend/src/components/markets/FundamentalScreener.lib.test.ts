import { describe, expect, it } from 'vitest';
import { type FsMetric, type FsRow, columnsFor, fmtMetric, fromSpec, toCsv, toSpec } from './FundamentalScreener.lib';

const M: FsMetric[] = [
  { key: 'market_cap', label: 'Market cap', group: 'Size', unit: 'usd', better: null, desc: '' },
  { key: 'roic', label: 'ROIC', group: 'Profitability', unit: 'pct', better: 'high', desc: '' },
  { key: 'pe', label: 'P/E', group: 'Valuation', unit: 'x', better: 'low', desc: '' },
];
const REST = { sectors: [], sort: 'market_cap', desc: true, exclude_financials: false };

describe('fundamental screener form ↔ spec', () => {
  it('converts display units: $m and % to stored values, percentiles untouched', () => {
    const { spec, error } = toSpec([
      { metric: 'market_cap', mode: 'value', min: '1000', max: '' },
      { metric: 'roic', mode: 'value', min: '15', max: '' },
      { metric: 'pe', mode: 'pct', min: '', max: '33' },
      { metric: 'roic', mode: 'value', min: '', max: '' },          // empty rows are dropped
    ], M, REST);
    expect(error).toBeUndefined();
    expect(spec!.filters).toEqual([{ metric: 'market_cap', min: 1e9 }, { metric: 'roic', min: 0.15 }, { metric: 'pe', pct_max: 33 }]);
  });
  it('rejects bad input with a readable message', () => {
    expect(toSpec([{ metric: 'roic', mode: 'value', min: 'abc', max: '' }], M, REST).error).toMatch(/ROIC/);
    expect(toSpec([{ metric: 'roic', mode: 'value', min: '5', max: '1' }], M, REST).error).toMatch(/minimum/);
    expect(toSpec([{ metric: 'pe', mode: 'pct', min: '120', max: '' }], M, REST).error).toMatch(/0 to 100/);
    expect(toSpec([{ metric: 'nope', mode: 'value', min: '1', max: '' }], M, REST).error).toBeTruthy();
  });
  it('round-trips a stored spec back to the form', () => {
    const { spec } = toSpec([{ metric: 'market_cap', mode: 'value', min: '2000', max: '50000' }, { metric: 'roic', mode: 'pct', min: '80', max: '' }], M, REST);
    expect(fromSpec(spec!, M)).toEqual([{ metric: 'market_cap', mode: 'value', min: '2000', max: '50000' }, { metric: 'roic', mode: 'pct', min: '80', max: '' }]);
  });
});

describe('fundamental screener display', () => {
  it('formats by unit and never invents a number', () => {
    expect(fmtMetric(0.153, 'pct')).toBe('15%');
    expect(fmtMetric(-0.042, 'pct')).toBe('-4.2%');
    expect(fmtMetric(2.5e12, 'usd')).toBe('2.50T');
    expect(fmtMetric(3.4e9, 'usd')).toBe('3.4B');
    expect(fmtMetric(12.34, 'x')).toBe('12×');
    expect(fmtMetric(null, 'x')).toBe('—');
    expect(fmtMetric(Number.NaN, 'pct')).toBe('—');
  });
  it('adds filtered and sorted metrics to the default columns once', () => {
    const cols = columnsFor({ filters: [{ metric: 'piotroski', min: 7 }, { metric: 'roic', min: 0.1 }], sectors: [], sort: 'accruals', desc: true, exclude_financials: false });
    expect(cols.slice(-2)).toEqual(['piotroski', 'accruals']);
    expect(cols.filter((c) => c === 'roic')).toHaveLength(1);
  });
  it('exports CSV with escaped text and percentile columns', () => {
    const rows = [{ symbol: 'ABC', name: 'Alpha, Beta "Co"', sector: 'Industrials', industry: null, filed: '2026-11-01', period_end: '2026-09-30',
      price: 10, pct: { roic: 91 }, roic: 0.2 }] as unknown as FsRow[];
    const csv = toCsv(rows, ['roic'], M).split('\n');
    expect(csv[0]).toContain('ROIC (fraction)');
    expect(csv[1]).toBe('ABC,"Alpha, Beta ""Co""",Industrials,,2026-09-30,2026-11-01,0.2,91');
  });
});
