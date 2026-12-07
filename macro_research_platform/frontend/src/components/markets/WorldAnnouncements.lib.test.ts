import { describe, expect, it } from 'vitest';
import { type WARow, annQuery, kindText, kindTone, matches, shortTime } from './WorldAnnouncements.lib';

const row = (o: Partial<WARow>) => ({ symbol: '7203.T', name: 'Toyota Motor', title: '業績予想の修正に関するお知らせ', ...o } as WARow);

describe('WorldAnnouncements.lib', () => {
  it('builds the query, leaving out empty filters and a half-typed market', () => {
    expect(annQuery({ kind: '', region: '', country: '', days: 7, all: false })).toBe('days=7&limit=1000');
    expect(annQuery({ kind: 'guidance', region: 'Europe', country: 'g', days: 14, all: true })).toBe('days=14&limit=1000&kind=guidance&region=Europe&notable=false');
    expect(new URLSearchParams(annQuery({ kind: '', region: '', country: ' gb', days: 3, all: false })).get('country')).toBe('GB');
  });

  it('labels and colours types', () => {
    expect(kindText({ kind: 'insider', kind_label: 'Director dealings', direction: 'buy' })).toBe('Director dealings · buy');
    expect(kindText({ kind: 'results', kind_label: 'Results', direction: null })).toBe('Results');
    expect(kindTone('risk')).toContain('text-red');
    expect(kindTone('insider', 'buy')).toContain('text-green');
    expect(kindTone('routine')).toContain('text-text-tertiary');
  });

  it('filters on symbol, name or headline', () => {
    expect(matches(row({}), '')).toBe(true);
    expect(matches(row({}), 'toyota')).toBe(true);
    expect(matches(row({}), '7203')).toBe(true);
    expect(matches(row({}), '業績予想')).toBe(true);
    expect(matches(row({}), 'sony')).toBe(false);
  });

  it('shortens times', () => {
    expect(shortTime('2026-12-04 18:30 JST', '2026-12-04')).toBe('12-04 18:30 JST');
    expect(shortTime(null, '2026-12-04')).toBe('12-04');
  });
});
