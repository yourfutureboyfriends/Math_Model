import { expect, it } from 'vitest';
import { glanceTiles } from './MacroGlanceSection.lib';

it('reads the headline numbers, tones them and links each to its panel', () => {
  const t = glanceTiles({
    regime: { current: 'reflation', confidence: 'Low', duration: 0, alert: 'Signals have read Recovery for 4 of the 5 trading days needed.' },
    recession: { probability: 0.0495, level: 'Low' },
    ensemble: { score: 0.63, conviction: 'Medium', bullishPct: 66.7 },
    nowcast: { available: true, gdpNowcast: 3.48, quarter: '2026Q4' },
    keyMetrics: { tenYearYield: 4.983, tenYearChange: 11.9, vix: 19.95 },
  });
  const by = Object.fromEntries(t.map((x) => [x.key, x]));
  expect(by.regime.value).toBe('Reflation');
  expect(by.regime.sub).toBe('Low confidence · under 1 mo');
  expect(by.regime.tone).toBe('warn');                          // a pending switch is flagged
  expect(by.recession.value).toBe('5.0%');
  expect(by.recession.tone).toBe('good');
  expect(by.signal.value).toBe('0.63');
  expect(by.signal.sub).toBe('Medium · 67% bullish');
  expect(by.nowcast.value).toBe('3.5%');
  expect(by.yield.sub).toBe('+11.9 bp on the day');
  expect(by.vix.sub).toBe('calm (< 20)');
  expect(t.map((x) => x.panel)).toEqual(['regime', 'key-metrics', 'ensemble', 'nowcast', 'yield-curve', 'risk-indicators']);
});

it('shows dashes, never invented numbers, before the dashboard has loaded', () => {
  const t = glanceTiles(null);
  expect(t.every((x) => x.value === '—')).toBe(true);
  expect(t.every((x) => x.tone === 'neutral')).toBe(true);
});
