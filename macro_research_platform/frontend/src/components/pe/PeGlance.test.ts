import { expect, it } from 'vitest';
import { peTiles } from './PeGlance.lib';

it('summarises the open pipeline and links the best case to its deal', () => {
  const t = peTiles([
    { id: 3, name: 'Acme', stage: 'Due diligence', updated_at: '2026-11-09T10:00:00', summary: { irr: 0.24, entry_multiple: 9.5 } },
    { id: 2, name: 'Beta', stage: 'Signed', updated_at: '2026-11-01T10:00:00', summary: { irr: 0.18, entry_multiple: 8 } },
    { id: 1, name: 'Gone', stage: 'Passed', updated_at: '2026-10-01T10:00:00', summary: { irr: 0.5, entry_multiple: 4 } },
  ], [{}, {}]);
  const by = Object.fromEntries(t.map((x) => [x.key, x]));
  expect(by.active.value).toBe('2');                                  // a passed deal is not active
  expect(by.late.value).toBe('1');
  expect(by.irr.value).toBe('24.0%');
  expect(by.irr.target).toEqual({ deal: 3 });                         // the best *active* case, not the passed one
  expect(by.multiple.value).toBe('8.0×');
  expect(by.latest.value).toBe('2026-11-09');
  expect(by.precedents.value).toBe('2');
});

it('shows dashes before the pipeline has loaded', () => {
  expect(peTiles(undefined, undefined).filter((x) => x.value !== '—')).toEqual([]);
});
