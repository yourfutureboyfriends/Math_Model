import { describe, expect, it } from 'vitest';
import { type MoveComparison, moveSentence, ppText, waterfall } from './movesLib';

const d = (label: string, pp: number) => ({ key: label, label, unit: null, before: 0, after: 1, logit: pp / 10, pp });
const cmp = (drivers: ReturnType<typeof d>[], before = 0.07, after = 0.09): MoveComparison => ({
  from_inputs: '2026-09', to_inputs: '2026-10', requested_from: '2026-09', from_forecast_month: '2026-11', to_forecast_month: '2026-12',
  p_before: before, p_after: after, change_pp: (after - before) * 100, drivers, published_before: null, refit_effect_pp: null });

describe('forecast moves helpers', () => {
  it('formats signed percentage points', () => {
    expect(ppText(2.44)).toBe('+2.4 pp');
    expect(ppText(-0.36)).toBe('−0.4 pp');
    expect(ppText(0.01)).toBe('0.0 pp');
    expect(ppText(null)).toBe('—');
  });

  it('builds a waterfall that walks from the earlier to the latest probability', () => {
    const w = waterfall(cmp([d('Credit', 3), d('Curve', -1)]));
    expect(w.start).toBeCloseTo(7) && expect(w.end).toBeCloseTo(9);
    expect(w.bars[0]).toMatchObject({ label: 'Credit', up: true });
    expect(w.bars[0].base).toBeCloseTo(7) && expect(w.bars[0].size).toBeCloseTo(3);
    expect(w.bars[1].base).toBeCloseTo(9) && expect(w.bars[1].up).toBe(false);
    const many = waterfall(cmp(['a', 'b', 'c'].map((k, i) => d(k, i + 1)), 0.1, 0.16), 2);
    expect(many.bars.map((b) => b.label)).toEqual(['a', 'b', '1 other inputs']);
  });

  it('writes one plain sentence naming the main drivers', () => {
    expect(moveSentence(cmp([d('Excess bond premium', 1.6), d('10Y–3M spread', 0.4)]), 'Recession risk'))
      .toBe('Recession risk rose 2.0 pp between inputs of 2026-09 and 2026-10, mostly from Excess bond premium (+1.6 pp) and 10Y–3M spread (+0.4 pp).');
    expect(moveSentence(cmp([d('x', 0.01)], 0.1, 0.1), 'Oil')).toBe('Oil was unchanged between inputs of 2026-09 and 2026-10.');
    expect(moveSentence(cmp([d('S&P 500, 6-month return', -0.5)], 0.1, 0.095), 'Recession')).toContain('S&P 500, 6-month return (−0.5 pp)');   // acronyms kept
  });
});
