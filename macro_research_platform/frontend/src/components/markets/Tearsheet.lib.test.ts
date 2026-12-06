import { describe, expect, it } from 'vitest';
import { type TearMetric, type Tearsheet, benchName, linePath, metricText, missing, pct, pctTone, ratingChange, targetMove } from './Tearsheet.lib';

const m = (over: Partial<TearMetric>): TearMetric => ({ key: 'k', label: 'K', unit: 'pct', better: 'high', value: 0.2, sector_pct: 50, ...over });

describe('Tearsheet.lib', () => {
  it('formats percents and metrics', () => {
    expect(pct(0.0412, true)).toBe('+4.1%');
    expect(pct(-0.5, true, 0)).toBe('-50%');
    expect(pct(null)).toBe('—');
    expect(metricText(m({ value: 0.25 }))).toBe('25%');
    expect(metricText(m({ value: 0.05 }))).toBe('5.0%');
    expect(metricText(m({ unit: 'x', value: 23.4 }))).toBe('23×');
    expect(metricText(m({ unit: 'score', value: 7 }))).toBe('7');
  });

  it('colours percentiles by the better end', () => {
    expect(pctTone(m({ sector_pct: 90 }))).toBe('good');
    expect(pctTone(m({ better: 'low', sector_pct: 90 }))).toBe('bad');
    expect(pctTone(m({ better: null, sector_pct: 99 }))).toBe('mid');
  });

  it('draws a scaled line', () => {
    expect(linePath([1, 3, 2], 100, 10)).toBe('M0.0,10.0 L50.0,0.0 L100.0,5.0');
    expect(linePath([5], 100, 10)).toBe('');
    expect(linePath([2, 2], 10, 10)).toBe('M0.0,10.0 L10.0,10.0');           // flat series doesn't divide by zero
  });

  it('computes the target move and lists missing sections', () => {
    expect(targetMove(15, 10)).toBeCloseTo(0.5);
    expect(targetMove(null, 10)).toBeNull();
    const t = { sections: { company: { ok: true, source: '' }, analysts: { ok: false, reason: 'No coverage', source: '' } } } as unknown as Tearsheet;
    expect(missing(t)).toEqual([{ key: 'analysts', reason: 'No coverage' }]);
  });

  it('describes rating changes', () => {
    expect(ratingChange({ FromGrade: 'Hold', ToGrade: 'Buy' })).toBe('Hold \u2192 Buy');
    expect(ratingChange({ FromGrade: 'Sell', ToGrade: 'Sell' })).toBe('Sell (reiterated)');
    expect(ratingChange({ ToGrade: 'Buy' })).toBe('Buy');
  });

  it('names the benchmark index', () => {
    expect(benchName('^N225')).toBe('Nikkei 225');
    expect(benchName('SPY')).toBe('SPY');
    expect(benchName('^XYZ')).toBe('^XYZ');
    expect(benchName(null)).toBe('its index');
  });
});
