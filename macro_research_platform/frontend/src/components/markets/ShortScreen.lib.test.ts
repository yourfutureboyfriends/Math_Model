import { describe, expect, it } from 'vitest';
import { DEFAULT_FILTERS, type ShortRow, cautions, feeText, scoreTone, shortText, toQuery } from './ShortScreen.lib';

const base = (over: Partial<ShortRow> = {}): ShortRow => ({
  symbol: 'ACME', name: 'Acme', sector: 'Industrials', industry: null, cik: 1, price: 10, market_cap: 1e9, adv: 1e7, foreign: false,
  country: 'US', region: 'Americas', basis: 'sec', currency: 'USD',
  score: 70, parts: { deteriorating: 70, balance_sheet: null, expensive: 70, trend: 70 }, profile: {}, metrics: {}, period_end: null,
  short: null, borrow: { fee: 0.3, available: 1e7, available_label: '>10000000', tier: 'general collateral' }, insider_selling: null, red_flags: [],
  ...over,
});

describe('ShortScreen.lib', () => {
  it('builds the query, skipping blank and invalid numbers', () => {
    const q = new URLSearchParams(toQuery({ ...DEFAULT_FILTERS, maxFee: '5', minShortPct: '15', sectors: ['Energy', 'Utilities'], exFin: true }));
    expect(q.get('max_fee')).toBe('5');
    expect(q.get('min_short_pct')).toBe('0.15');
    expect(q.get('sectors')).toBe('Energy,Utilities');
    expect(q.get('exclude_financials')).toBe('true');
    const blank = new URLSearchParams(toQuery({ ...DEFAULT_FILTERS, maxFee: 'abc' }));
    expect(blank.has('max_fee')).toBe(false);
    expect(blank.has('events_only')).toBe(false);
  });

  it('formats fees and score tones', () => {
    expect(feeText(null)).toBe('not at IBKR');
    expect(feeText({ fee: 42.5, available: 1, available_label: '1', tier: null })).toBe('43%');
    expect(feeText({ fee: 0.25, available: 1, available_label: '1', tier: null })).toBe('0.3%');
    expect(scoreTone(80)).toBe('text-red');
    expect(scoreTone(null)).toBe('text-text-tertiary');
  });

  it('lists cautions for costly, scarce and crowded shorts', () => {
    expect(cautions(base())).toEqual([]);
    const c = cautions(base({ borrow: { fee: 25, available: 10_000, available_label: '10000', tier: 'hard to borrow' },
      short: { shares_short: 1, pct_shares: 0.31, days_to_cover: 12, change_pct: null, settlement: '' } }));
    expect(c).toHaveLength(4);
    expect(cautions(base({ borrow: null }))[0]).toMatch(/Not in IBKR/);
  });

  it('adds market filters and writes regulator short interest', () => {
    const q = new URLSearchParams(toQuery({ ...DEFAULT_FILTERS, regions: ['Asia-Pacific'], countries: ['JP', 'HK'] }));
    expect(q.get('regions')).toBe('Asia-Pacific');
    expect(q.get('countries')).toBe('JP,HK');
    expect(shortText({ pct_shares: 0, days_to_cover: null, below_threshold: 0.005 })).toBe('<0.5%');
    expect(shortText({ pct_shares: 0.0748, days_to_cover: null })).toBe('7.5%');
    expect(shortText(null)).toBe('\u2014');
  });
});
