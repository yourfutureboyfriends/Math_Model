import { describe, expect, it } from 'vitest';
import { type CrowdMarket, labelTone, marketsByRegion, pctText, scoreTone, topParts } from './Crowding.lib';

describe('Crowding.lib', () => {
  it('formats percents and tones', () => {
    expect(pctText(0.0612, 1)).toBe('6.1%');
    expect(pctText(0.5, 0, true)).toBe('+50%');
    expect(pctText(null)).toBe('—');
    expect(scoreTone(85)).toBe('text-red');
    expect(scoreTone(70)).toBe('text-amber');
    expect(scoreTone(null)).toBe('text-text-tertiary');
    expect(labelTone('Crowded short')).toContain('text-red');
    expect(labelTone(null)).toBe('');
  });

  it('lists the strongest parts first', () => {
    expect(topParts({ analysts: 96, momentum: 40, stretch: null, ownership: 88 }, { analysts: 'Analysts on buy', ownership: 'Institutional ownership' }, 2))
      .toEqual(['Analysts on buy 96', 'Institutional ownership 88']);
  });

  it('groups markets by region in a fixed order', () => {
    const m = (country: string, region: string | null): CrowdMarket => ({ country, region, stocks: 1, long_scored: 1, short_scored: 0, crowded_long: 0, crowded_short: 0 });
    expect(marketsByRegion([m('JP', 'Asia-Pacific'), m('US', 'Americas'), m('XX', null)]).map(([r]) => r)).toEqual(['Americas', 'Asia-Pacific', 'Other']);
  });
});
