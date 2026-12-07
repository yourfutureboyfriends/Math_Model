import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { YieldCurveSection } from './YieldCurveSection';

vi.mock('@/components/charts/EChart', () => ({ EChart: ({ ariaLabel }: { ariaLabel: string }) => <div role="img" aria-label={ariaLabel} /> }));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const pts = (ys: [number, number][]) => ys.map(([tenor, y]) => ({ tenor, yield: y }));
const payload = {
  lastUpdated: '2026-12-07T10:00:00',
  realYieldSignal: 'positive',
  creditSpreads: [],
  yieldCurves: {
    US: { country: 'US', points: pts([[2, 4.86], [10, 5.08]]), spread2s10s: 22, shape: 'flat', source: 'FRED constant-maturity yields' },
    UK: { country: 'UK', points: pts([[5, 4.1], [10, 4.6], [20, 5.1]]), shape: 'normal', spreadShort10y: 88, shortRate: 'SONIA',
      basis: 'official daily curve', source: 'Bank of England nominal zero-coupon gilt curve', asOf: { curve: '2026-12-02' } },
    AU: { country: 'AU', points: pts([[0.25, 4.0], [10, 4.4]]), shape: 'flat', spread3m10y: 40,
      basis: 'monthly OECD averages (official daily curve unavailable)', source: 'FRED / OECD MEI' },
    EA: { country: 'EA', points: [], shape: null, basis: 'unavailable — ECB timed out' },
  },
};

let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; vi.unstubAllGlobals(); });

describe('YieldCurveSection', () => {
  it('offers the euro-area curve and says whether each curve is official daily or the monthly fallback', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(payload), { status: 200, headers: { 'content-type': 'application/json' } })));
    host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => { root.render(<YieldCurveSection />); });
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    const tab = (code: string) => [...host!.querySelectorAll('button')].find((b) => b.textContent === code)!;
    expect(tab('EA')).toBeTruthy();
    await act(async () => { tab('UK').click(); });
    expect(host.textContent).toContain('official daily curve · Bank of England');
    expect(host.textContent).toContain('SONIA-10Y Spread');
    await act(async () => { tab('AU').click(); });
    expect(host.textContent).toContain('monthly OECD averages (official daily curve unavailable)');
    await act(async () => { tab('EA').click(); });
    expect(host.textContent).toContain('No curve data for EA');
    expect(host.querySelector('.text-amber')?.textContent).toContain('unavailable — ECB timed out');
    await act(async () => { root.unmount(); });
  });
});
