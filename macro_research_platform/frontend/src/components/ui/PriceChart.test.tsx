// Drawings belong to one symbol: switching the chart's symbol must never write the previous symbol's drawings under the
// new one (an earlier version saved the old history under the new key for one render before the load landed).
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { PriceChart } from './PriceChart';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); localStorage.clear(); });

it('keeps drawings per symbol across a symbol switch', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));                   // bars never arrive: drawings only
  localStorage.setItem('chart.drawings.AAPL', JSON.stringify([{ id: 'a', kind: 'hline', a: { t: '2026-11-13', p: 100 } }]));
  const writes: [string, string][] = [];
  const orig = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, k: string, v: string) { writes.push([k, v]); orig.call(this, k, v); });
  const host = document.createElement('div');
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(<PriceChart symbol="AAPL" />));
  await act(async () => root.render(<PriceChart symbol="SPY" />));
  await act(async () => root.render(<PriceChart symbol="AAPL" />));
  expect(writes.filter(([k, v]) => k === 'chart.drawings.SPY' && v.includes('"a"'))).toEqual([]);
  expect(JSON.parse(localStorage.getItem('chart.drawings.AAPL') ?? '[]')).toHaveLength(1);
  expect(JSON.parse(localStorage.getItem('chart.drawings.SPY') ?? '[]')).toEqual([]);
  act(() => root.unmount());
  host.remove();
});
