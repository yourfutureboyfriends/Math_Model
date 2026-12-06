import { describe, expect, it } from 'vitest';
import { type TripMetric, describeTrip, levelProblem, toInput, toStored, unitHint } from './Tripwires.lib';

describe('Tripwires.lib', () => {
  it('converts typed levels to stored values and back', () => {
    expect(toStored('42', 'pct')).toBeCloseTo(0.42);
    expect(toStored('42.5%', 'pct')).toBeCloseTo(0.425);
    expect(toStored('3x', 'x')).toBe(3);
    expect(toStored('1,500', 'usd')).toBe(1.5e9);
    expect(toStored('', 'pct')).toBeNull();
    expect(toStored('abc', 'x')).toBeNull();
    expect(toInput(0.441, 'pct')).toBe('44.1');
    expect(toInput(2.5e9, 'usd')).toBe('2500');
    expect(toInput(3.24, 'x')).toBe('3.24');
    expect(unitHint('pct')).toBe('%');
  });

  it('refuses levels that are already crossed', () => {
    expect(levelProblem('field_below', 0.5, 0.44)).toMatch(/already at or below/i);
    expect(levelProblem('field_above', 3, 1)).toBeNull();
    expect(levelProblem('field_above', null, 1)).toMatch(/Enter a level/);
    expect(levelProblem('field_changes', null, null)).toBeNull();
  });

  it('describes a tripwire', () => {
    const metrics = [{ key: 'gross_margin', label: 'Gross margin' } as TripMetric];
    const base = { id: 1, symbol: 'fund:ACME:gross_margin', metric: 'gross_margin', value: 0.42, value_text: '42.0%', current_text: '44.0%', active: 1, triggered_at: null, created_at: null };
    expect(describeTrip({ ...base, kind: 'field_below' }, metrics)).toBe('Gross margin falls below 42.0%');
    expect(describeTrip({ ...base, metric: 'filed', kind: 'field_changes' }, metrics)).toMatch(/next 10-Q/);
  });
});
