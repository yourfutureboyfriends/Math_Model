// A failure in one data source must not blank an unrelated panel, and a failed load is never an empty table.
import { act } from 'react';
import { type Root, createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useMacroStore } from '@/store/macroStore';
import { CommoditiesDashboardSection } from './CommoditiesDashboardSection';
import { FixedIncomeDashboardSection } from './FixedIncomeDashboardSection';

let host: HTMLDivElement, root: Root;
const res = (data: unknown, status = 200) => ({ ok: status < 400, status, statusText: '', json: async () => data });
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('commodities keep their own data when the shared dashboard store has failed', async () => {
  useMacroStore.setState((s) => ({ meta: { ...s.meta, dataStatus: 'error' } }));
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res({
    commodities: { energy: [{ symbol: 'CL', name: 'WTI crude', spot: 81.2, change1d: 0.01 }], metals: [], agriculture: [] },
    lastUpdated: new Date().toISOString(),
  })));
  await act(async () => root.render(<CommoditiesDashboardSection />));
  expect(host.textContent).toContain('WTI crude');
  expect(host.textContent).not.toContain('Store data unavailable');
});

it('fixed income shows the reason and a retry, not empty tables, when the load fails', async () => {
  useMacroStore.setState((s) => ({ meta: { ...s.meta, dataStatus: 'live' } }));
  const f = vi.fn().mockResolvedValueOnce(res({ detail: 'Not allowed' }, 403)).mockResolvedValue(res({ ratesTable: [{ instrument: 'UST 10Y', yield: 4.1 }], creditSpreads: [] }));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<FixedIncomeDashboardSection />));
  expect(host.textContent).toMatch(/403|Not allowed|permission/i);
  const retry = Array.from(host.querySelectorAll('button')).find((b) => /retry|try again/i.test(b.textContent ?? ''));
  expect(retry).toBeTruthy();
  await act(async () => { retry!.click(); });
  expect(host.textContent).toContain('UST 10Y');
});
