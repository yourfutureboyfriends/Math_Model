import { describe, expect, it } from 'vitest';
import { easeOutCubic, formatLike, splitNumber } from './countUp';

describe('animated text helpers', () => {
  it('finds the first number and keeps its style', () => {
    expect(splitNumber('7.9%')).toEqual({ before: '', value: 7.9, decimals: 1, signed: false, after: '%' });
    expect(splitNumber('+0.270')).toMatchObject({ value: 0.27, decimals: 3, signed: true });
    expect(splitNumber('−4.1 pp')).toMatchObject({ value: -4.1, decimals: 1, after: ' pp' });
    expect(splitNumber('11 of 11')).toMatchObject({ value: 11, decimals: 0, after: ' of 11' });
    expect(splitNumber('1,234.5 bn')).toMatchObject({ value: 1234.5 });
    expect(splitNumber('awaiting data')).toBeNull();
  });

  it('re-formats a tweened value like the target', () => {
    const p = splitNumber('+0.270')!;
    expect(formatLike(p, 0.1349, '-')).toBe('+0.135');
    expect(formatLike(splitNumber('−4.1 pp')!, -2.04, '−')).toBe('−2.0 pp');
    expect(formatLike(splitNumber('7.9%')!, 3.25, '-')).toBe('3.3%');
    expect(formatLike(splitNumber('11 of 11')!, 6.6, '-')).toBe('7 of 11');
  });

  it('eases out', () => {
    expect(easeOutCubic(0)).toBe(0) && expect(easeOutCubic(1)).toBe(1);
    expect(easeOutCubic(0.5)).toBeGreaterThan(0.5);
  });
});
