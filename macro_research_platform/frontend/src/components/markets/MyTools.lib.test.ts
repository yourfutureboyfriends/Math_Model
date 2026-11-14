import { describe, expect, it } from 'vitest';
import { isQuoteStale, quoteAgeDays } from './MyTools.lib';

describe('watchlist quote freshness', () => {
  it('counts calendar days and tolerates missing dates', () => {
    expect(quoteAgeDays('2026-11-13', '2026-11-14')).toBe(1);
    expect(quoteAgeDays(undefined, '2026-11-14')).toBeNull();
  });
  it('a Friday close is current on Monday; a week-old close is stale', () => {
    expect(isQuoteStale('SPY', '2026-11-13', '2026-11-16')).toBe(false);
    expect(isQuoteStale('SPY', '2026-11-06', '2026-11-16')).toBe(true);
  });
  it('crypto, which trades daily, goes stale sooner', () => {
    expect(isQuoteStale('BTC-USD', '2026-11-12', '2026-11-16')).toBe(true);
    expect(isQuoteStale('BTC-USD', '2026-11-15', '2026-11-16')).toBe(false);
  });
  it('no date is not called stale (it is shown as missing instead)', () => {
    expect(isQuoteStale('SPY', null, '2026-11-16')).toBe(false);
  });
});
