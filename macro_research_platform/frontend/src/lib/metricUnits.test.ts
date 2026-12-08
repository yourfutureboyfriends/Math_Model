import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, it } from 'vitest';
import { METRIC_UNITS, formatMetric, unitTitle } from './metricUnits';

it('every key-metric unit names a field the backend schema actually defines', () => {
  const schema = readFileSync(resolve(process.cwd(), '../api/schemas/models.py'), 'utf8');
  const km = schema.slice(schema.indexOf('class KeyMetrics'), schema.indexOf('class ', schema.indexOf('class KeyMetrics') + 10));
  const fields = ['spxLevel', 'spxChangePct', 'ndxLevel', 'ndxChangePct', 'tenYearYield', 'tenYearChange', 'twoYearYield', 'fedRate',
                  'dxy', 'dxyChangePct', 'eurusd', 'eurusdChangePct', 'gold', 'goldChangePct', 'oil', 'oilChangePct', 'vix', 'vixChange'];
  for (const f of fields) {
    expect(km).toContain(`${f}:`);
    expect(METRIC_UNITS[f]).toBeDefined();
  }
  // tenYearChange is documented in the schema as basis points.
  expect(km).toMatch(/tenYearChange.*basis points/);
});

it('formats fractions as percent, bp as bp, keeps zero and rejects non-finite', () => {
  expect(formatMetric('spxChangePct', 0.0123)).toBe('+1.23%');
  expect(formatMetric('vixChange', -0.05)).toBe('-5.00%');          // a percent change, not index points
  expect(formatMetric('tenYearChange', 0, 1)).toBe('0.0 bp');
  expect(formatMetric('tenYearYield', 4.15)).toBe('4.15%');
  expect(formatMetric('gold', NaN)).toBe('—');
  expect(formatMetric('oil', null)).toBe('—');
});

it('explains definitions in tooltips', () => {
  expect(unitTitle('nowcast')).toContain('q/q saar');
  expect(unitTitle('nowcast')).toContain('real');
  expect(unitTitle('gold')).toContain('GC=F');
  expect(unitTitle('compositeScore')).toContain('not a probability');
});
