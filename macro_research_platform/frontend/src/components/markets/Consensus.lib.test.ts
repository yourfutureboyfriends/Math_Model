import { describe, expect, it } from 'vitest';
import { type CountryCoverage, byRegion, compact, series, totals } from './Consensus.lib';

const c = (country: string, region: string | null, universe: number, with_estimates: number): CountryCoverage =>
  ({ country, region, market_class: null, universe, with_estimates, with_targets: with_estimates, share: with_estimates / universe, avg_analysts: null });

describe('Consensus.lib', () => {
  it('groups coverage by region in a fixed order, largest markets first', () => {
    const g = byRegion([c('JP', 'Asia-Pacific', 250, 240), c('US', 'Americas', 700, 690), c('DE', 'Europe', 100, 98), c('CA', 'Americas', 150, 140), c('XX', null, 1, 0)]);
    expect(g.map(([r]) => r)).toEqual(['Americas', 'Europe', 'Asia-Pacific', 'Other']);
    expect(g[0][1].map((x) => x.country)).toEqual(['US', 'CA']);
  });

  it('totals coverage', () => {
    expect(totals([c('US', 'Americas', 700, 690), c('EE', 'Europe', 5, 0)])).toEqual({ universe: 705, with_estimates: 690, countries: 2 });
  });

  it('formats large local-currency numbers', () => {
    expect(compact(54.2e12)).toBe('54.2T');
    expect(compact(3.14e9)).toBe('3.1B');
    expect(compact(316.3)).toBe('316.3');
    expect(compact(2.5)).toBe('2.50');
    expect(compact(null)).toBe('—');
  });

  it('builds a series without gaps', () => {
    const pts = [{ date: 'a', end_date: null, currency: null, eps_avg: 1, eps_n: 1, rev_avg: null }, { date: 'b', end_date: null, currency: null, eps_avg: null, eps_n: 1, rev_avg: null }];
    expect(series(pts)).toEqual([{ date: 'a', value: 1 }]);
    expect(series(undefined)).toEqual([]);
  });
});
