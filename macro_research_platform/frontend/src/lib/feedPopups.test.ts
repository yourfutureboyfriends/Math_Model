import {expect, it} from 'vitest';
import {feedPopupFor} from './feedPopups';
import type {OpsEvent} from '@/types/macro';

const ev = (time: string, source: string, from: string, to: string, severity: string): OpsEvent =>
  ({time, kind: 'feed', source, from, to, severity, detail: ''});

it('says "are" for plural feeds and keeps a lasting outage sticky', () => {
  const [q, f] = feedPopupFor([ev('2026-12-05T22:35:11+00:00', 'quote_freshness', 'live', 'down', 'critical'),
    ev('2026-12-05T22:35:11+00:00', 'fred', 'live', 'down', 'critical')]);
  expect(q.title).toBe('Yahoo quotes are down');
  expect(f.title).toBe('FRED (economic data) is down');
  expect(q.sticky && f.sticky).toBe(true);
});

it('turns a dip that already recovered into one passing note instead of an alert beside its all-clear', () => {
  const out = feedPopupFor([ev('2026-12-05T22:35:11+00:00', 'fred', 'live', 'down', 'critical'),
    ev('2026-12-05T22:37:16+00:00', 'fred', 'down', 'live', 'resolved'),
    ev('2026-12-05T22:37:16+00:00', 'market_data', 'degraded', 'live', 'resolved')]);
  expect(out.map((p) => [p.title, p.sticky, p.tone])).toEqual([
    ['FRED (economic data) was down briefly', false, 'up'],
    ['Market prices are back (live)', false, 'up']]);
  expect(out[0].body).toContain('since 22:37 UTC');
});
