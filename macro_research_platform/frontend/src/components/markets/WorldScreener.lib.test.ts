import { describe, expect, it } from 'vitest';
import { type WsMetric, type WsRow, columnsFor, fromFilters, reportsInOtherCurrency, toCsv, toFilters } from './WorldScreener.lib';

const M: WsMetric[] = [
  { key: 'roe', label: 'ROE', group: 'Quality', unit: 'pct', better: 'high', desc: '' },
  { key: 'market_cap_usd', label: 'Market cap (USD)', group: 'Size', unit: 'usd', better: null, desc: '' },
  { key: 'trailing_pe', label: 'P/E', group: 'Valuation', unit: 'x', better: 'low', desc: '' },
];

describe('WorldScreener.lib', () => {
  it('turns form rows into filters in stored units', () => {
    const { filters } = toFilters([
      { metric: 'roe', mode: 'value', min: '15', max: '' },
      { metric: 'market_cap_usd', mode: 'value', min: '10000', max: '' },
      { metric: 'trailing_pe', mode: 'market', min: '', max: '30' },
      { metric: 'factor_quality', mode: 'value', min: '80', max: '' },
    ], M);
    expect(filters).toEqual([{ metric: 'roe', min: 0.15 }, { metric: 'market_cap_usd', min: 1e10 },
      { metric: 'trailing_pe', basis: 'market', pct_max: 30 }, { metric: 'factor_quality', min: 80 }]);
  });

  it('rejects incomplete or out-of-range rows', () => {
    expect(toFilters([{ metric: 'roe', mode: 'value', min: '', max: '' }], M).error).toMatch(/minimum or a maximum/);
    expect(toFilters([{ metric: 'roe', mode: 'sector', min: '120', max: '' }], M).error).toMatch(/0–100/);
    expect(toFilters([{ metric: 'nope', mode: 'value', min: '1', max: '' }], M).error).toMatch(/Pick a metric/);
  });

  it('round-trips presets back into the form', () => {
    expect(fromFilters([{ metric: 'roe', pct_min: 80 }, { metric: 'roe', min: 0.15 }, { metric: 'trailing_pe', basis: 'market', pct_max: 30 }], M))
      .toEqual([{ metric: 'roe', mode: 'sector', min: '80', max: '' }, { metric: 'roe', mode: 'value', min: '15', max: '' },
        { metric: 'trailing_pe', mode: 'market', min: '', max: '30' }]);
  });

  it('adds filtered and sorted metrics as columns once', () => {
    const c = columnsFor({ filters: [{ metric: 'dividend_yield', min: 0.04 }, { metric: 'roe', min: 0.1 }], sort: 'dividend_yield' });
    expect(c.filter((k) => k === 'dividend_yield')).toHaveLength(1);
    expect(c).toContain('roe');
  });

  it('writes CSV with escaped names', () => {
    const rows = [{ symbol: 'A', name: 'Acme, Inc', country: 'US', sector: 'Tech', currency: 'USD', fin_currency: 'USD', region: 'Americas',
      pct_sector: {}, pct_country: {}, roe: 0.2 } as WsRow];
    expect(toCsv(rows, ['roe'], M).split('\n')[1]).toMatch(/^A,"Acme, Inc",US,Tech,USD,0.2,/);
  });

  it('spots a reporting currency that differs from the trading currency', () => {
    expect(reportsInOtherCurrency('USD', 'GBp')).toBe(true);           // Shell: reports in dollars, trades in pence
    expect(reportsInOtherCurrency('GBP', 'GBp')).toBe(false);          // pence are pounds
    expect(reportsInOtherCurrency('JPY', 'JPY')).toBe(false);
    expect(reportsInOtherCurrency(null, 'JPY')).toBe(false);
  });
});
