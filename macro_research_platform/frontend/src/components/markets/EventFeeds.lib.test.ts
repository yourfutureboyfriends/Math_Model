import { describe, expect, it } from 'vitest';
import { daysAgo, evidenceSummary, feedCounts, filterRows, fmtBp, fmtSignedPct, fmtUsd, withoutListingOnly } from './EventFeeds.lib';

describe('EventFeeds.lib', () => {
  it('formats money, signed percents and basis points', () => {
    expect(fmtUsd(1_234_567)).toBe('$1.2M');
    expect(fmtUsd(850_000)).toBe('$850k');
    expect(fmtUsd(3.4e9)).toBe('$3.4B');
    expect(fmtUsd(null)).toBe('—');
    expect(fmtSignedPct(0.0412)).toBe('+4.1%');
    expect(fmtSignedPct(-0.15, 0)).toBe('-15%');
    expect(fmtBp(0.00012)).toBe('1.2 bp');
    expect(fmtBp(0.0025)).toBe('25 bp');
  });

  it('summarises evidence: own test first, otherwise research only', () => {
    expect(evidenceSummary({ research: 'x', tested: [], tested_here: false }).tone).toBe('untested');
    const e = evidenceSummary({ research: 'x', tested_here: true, tested: [
      { name: 'Earnings surprise', family: 'S&P 500', verdict: 'no edge', alpha: 0.01, t: 0.3, basis: null },
      { name: 'Earnings surprise', family: 'S&P 1000', verdict: 'promising', alpha: 0.03, t: 1.4, basis: null },
    ] });
    expect(e.tone).toBe('mixed');
    expect(e.text).toContain('t 1.4');
  });

  it('counts rows per feed', () => {
    const c = feedCounts({ insiders: [], activists: [], red_flags: [],
      earnings: { up: [{} as never, {} as never], down: [{} as never] }, funds: { names: [] }, revisions: { up: [], down: [] } });
    expect(c.earnings).toBe(3);
    expect(feedCounts(undefined).insiders).toBe(0);
  });

  it('filters by sector, coverage and text', () => {
    const rows = [
      { symbol: 'AAA', cik: 1, name: 'Alpha', sector: 'Technology', profile: { factor_value: 50 } },
      { symbol: 'BBB', cik: 2, name: 'Beta Bank', sector: 'Financials' },
      { symbol: null, cik: 3, name: 'Private Co' },
    ];
    expect(filterRows(rows, { sectors: ['Technology'], coveredOnly: false, query: '' }).map((r) => r.symbol)).toEqual(['AAA']);
    expect(filterRows(rows, { sectors: [], coveredOnly: true, query: '' })).toHaveLength(1);
    expect(filterRows(rows, { sectors: [], coveredOnly: false, query: 'bank' }).map((r) => r.symbol)).toEqual(['BBB']);
  });

  it('counts days since a date', () => {
    expect(daysAgo('2026-12-01', new Date('2026-12-06T10:00:00Z'))).toBe(5);
    expect(daysAgo(null)).toBeNull();
  });

  it('hides filings whose only flag is a listing notice', () => {
    const rows = [{ items: ['3.01'] }, { items: ['3.01', '4.02'] }, { items: ['2.06'] }];
    expect(withoutListingOnly(rows)).toHaveLength(2);
  });
});
