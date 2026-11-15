import { describe, expect, it } from 'vitest';
import { type Drawing, drawingsReducer, emptyHistory, lastIndexAtOrBefore, loadDrawings, nearestIndex, saveDrawings } from './chartDrawings';

const h1: Drawing = { id: 'a', kind: 'hline', a: { t: '2026-11-13', p: 100 } };
const tr: Drawing = { id: 'b', kind: 'trend', a: { t: '2026-11-10', p: 95 }, b: { t: '2026-11-13', p: 101 } };

describe('drawings history', () => {
  it('undoes and redoes adds and removes', () => {
    let h = emptyHistory();
    h = drawingsReducer(h, { type: 'add', d: h1 });
    h = drawingsReducer(h, { type: 'add', d: tr });
    h = drawingsReducer(h, { type: 'remove', id: 'a' });
    expect(h.present.map((d) => d.id)).toEqual(['b']);
    h = drawingsReducer(h, { type: 'undo' });
    expect(h.present.map((d) => d.id)).toEqual(['a', 'b']);
    h = drawingsReducer(h, { type: 'undo' });
    h = drawingsReducer(h, { type: 'redo' });
    expect(h.present.map((d) => d.id)).toEqual(['a', 'b']);
    h = drawingsReducer(h, { type: 'add', d: { ...h1, id: 'c' } });
    expect(h.future).toEqual([]);                       // a new action clears redo
    expect(drawingsReducer(emptyHistory(), { type: 'undo' }).present).toEqual([]);
  });
});

describe('anchors', () => {
  it('maps a time to the first bar at or after it, across intervals', () => {
    const daily = ['2026-11-10', '2026-11-11', '2026-11-13'];
    expect(nearestIndex(daily, '2026-11-12')).toBe(2);   // holiday: next bar
    expect(nearestIndex(daily, '2026-11-01')).toBe(0);
    expect(nearestIndex(daily, '2026-11-20')).toBe(-1);  // after the data: not placed
    const intraday = ['2026-11-13T14:30:00+00:00', '2026-11-13T15:30:00+00:00'];
    expect(nearestIndex(intraday, '2026-11-13')).toBe(0);
  });
  it('persists per symbol', () => {
    saveDrawings('aapl', [h1, tr]);
    expect(loadDrawings('AAPL').map((d) => d.id)).toEqual(['a', 'b']);
    expect(loadDrawings('MSFT')).toEqual([]);
  });
});

describe('time linking', () => {
  it('maps a shared time window onto charts with different intervals and calendars', () => {
    const daily = ['2026-11-09', '2026-11-10', '2026-11-11', '2026-11-12', '2026-11-13'];
    const weekly = ['2026-10-26', '2026-11-02', '2026-11-09'];
    const london = ['2026-11-09', '2026-11-10', '2026-11-12', '2026-11-13'];          // a holiday on the 11th
    expect([nearestIndex(daily, '2026-11-10'), lastIndexAtOrBefore(daily, '2026-11-12')]).toEqual([1, 3]);
    expect([nearestIndex(weekly, '2026-11-03'), lastIndexAtOrBefore(weekly, '2026-11-12')]).toEqual([2, 2]);
    expect([nearestIndex(london, '2026-11-11'), lastIndexAtOrBefore(london, '2026-11-11')]).toEqual([2, 1]);
    expect(lastIndexAtOrBefore(daily, '2026-01-01')).toBe(-1);
  });
});
