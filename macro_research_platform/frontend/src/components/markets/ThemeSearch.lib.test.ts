import { describe, expect, it } from 'vitest';
import { type ThemeCompany, highlight, queryProblem, queryTerms, sortCompanies, yearOnYear } from './ThemeSearch.lib';

describe('ThemeSearch.lib', () => {
  it('checks queries like the server', () => {
    expect(queryProblem('ab')).toMatch(/3 characters/);
    expect(queryProblem('"open phrase')).toMatch(/closing quote/);
    expect(queryProblem('tariff OR tariffs')).toBeNull();
  });

  it('extracts terms and highlights them', () => {
    expect(queryTerms('"data center" power OR -crypto AND ai')).toEqual(['data center', 'power', 'ai']);
    const parts = highlight('New Data Center power demand', ['data center', 'power']);
    expect(parts.filter((p) => p.hit).map((p) => p.text)).toEqual(['Data Center', 'power']);
    expect(highlight('x (y)', ['(y)']).some((p) => p.hit)).toBe(true);     // regex characters are escaped
  });

  it('compares the latest full quarter with a year earlier', () => {
    const q = (quarter: string, per: number, partial = false) => ({ quarter, documents: 1, documents_capped: false, yardstick: 1, per_1000: per, partial });
    const tr = { query: 'x', yardstick: '', source: '', note: '', quarters: [q('25Q2', 10), q('25Q3', 10), q('25Q4', 10), q('26Q1', 10), q('26Q2', 15), q('26Q3', 9), q('26Q4', 99, true)] };
    const y = yearOnYear(tr);
    expect(y?.quarter).toBe('26Q3');
    expect(y?.change).toBeCloseTo(-0.1);
    expect(yearOnYear({ ...tr, quarters: tr.quarters.slice(0, 3) })).toBeNull();
  });

  it('sorts and filters to new companies', () => {
    const c = (name: string, filings: number, latest: string, isNew: boolean, market_cap?: number) =>
      ({ cik: 1, name, symbol: name, tickers: [], sic: null, filings, documents: filings, forms: [], first: latest, latest, latest_url: '', latest_form: null, new: isNew, market_cap }) as ThemeCompany;
    const rows = [c('A', 1, '2026-01-01', false, 5), c('B', 3, '2026-03-01', true), c('C', 2, '2026-02-01', true, 9)];
    expect(sortCompanies(rows, 'filings', false).map((r) => r.name)).toEqual(['B', 'C', 'A']);
    expect(sortCompanies(rows, 'market_cap', true).map((r) => r.name)).toEqual(['C', 'B']);
    expect(rows.map((r) => r.name)).toEqual(['A', 'B', 'C']);                 // input left untouched
  });
});
