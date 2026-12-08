import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { OvmlResponse, SwptResponse } from '@/types/markets/research';
import { OvmlView, SwptView } from './DerivViews';
import { ovmlUrl, swptUrl } from './DerivViews.lib';

const OVML: OvmlResponse = {
  pair: 'EUR/USD', spot: 1.09577, forward: 1.10016, strike: 1.10016, days: 90, expiry: '2027-02-22', type: 'call', notional: 1e6,
  notional_ccy: 'EUR', premium_ccy: 'USD', vol: 0.0451, vol_label: 'realised 3m vol of the pair',
  rates: { EUR: { rate: 0.02685, date: '2026-11-23', series: 'ECB curve' }, USD: { rate: 0.04299, date: '2026-11-23', series: '3-month T-bill', fallback: true } },
  premium: { pips: 97.3, per_unit: 0.00973, quote_ccy: 9730, pct_of_notional: 0.00888, base_ccy: 8880 },
  greeks: { delta_spot: 0.501, delta_forward: 0.504, delta_premium_adjusted: 0.492, delta_notional: 501000, gamma_per_1pct: 88000, vega_per_vol_point: 2150, theta_per_day: -54, prob_itm: 0.49 },
  breakeven_at_expiry: 1.10989, delta_strikes: { '25d call': 1.1222, '25d put': 1.0785 },
  vol_sources: { realised_1m: 0.0547, realised_3m: 0.0451, realised_1y: 0.0554, etf: { symbol: 'FXE', atm: 0.2439, dte: 115, usable: false, reason: 'too thin to trust' } },
  method: 'GK.', caveats: 'Model value.', source: 'Yahoo',
};
const SWPT: SwptResponse = {
  ccy: 'USD', curve_date: '2026-11-23', expiry_years: 1, tenor_years: 10, type: 'payer', notional: 1e7, forward: 0.04574, annuity: 7.564, strike: 0.04574,
  moneyness_bp: 0, vol_bp: 100.9, vol_label: 'MOVE index', vol_sources: { move: { bp: 100.9 }, ief: { bp: 108.2 }, tlt: { bp: 95.5 } },
  premium: { bp_upfront: 304.5, amount: 304500, bp_running: 40.3 }, greeks: { delta: 3.78e7, dv01: 3782, gamma_per_bp: 120, vega_per_bp: 3017, theta_per_day: -417, prob_itm: 0.5 },
  daily_breakeven_bp: 6.36, par_curve: [], extrapolated: false, curve_years: 30, grid_note: 'Flat-vol illustration.', method: 'Bachelier.', caveats: 'Model value.', source: 'DTCC',
  grid: [{ expiry: '1y', '2y': { forward: 0.045, straddle_bp: 144.2 }, '10y': { forward: 0.0457, straddle_bp: 609.1 }, '30y': { forward: 0.046, straddle_bp: 1100, extrapolated: true } }],
};
const urls: string[] = [];
vi.mock('./shared.lib', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./shared.lib')>()),
  useJSON: (url: string) => { urls.push(url); return { data: url.includes('/ovml') ? OVML : SWPT, error: null, loading: false }; },
}));

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0; host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('OVML shows the premium, the vol used, the rejected ETF vol and a fallback rate', async () => {
  await act(async () => root.render(<OvmlView />));
  expect(host.textContent).toContain('97.3 pips');
  expect(host.textContent).toContain('realised 3m vol of the pair');
  expect(host.textContent).toContain('too thin to trust');
  expect(host.querySelector('td.line-through')?.textContent).toBe('24.39%');
  expect(host.textContent).toContain('— fallback');
  expect(urls[0]).toBe('/api/v1/mkt/ovml?base=EUR&quote=USD&days=90&type=call&notional=1000000&vol_source=auto');
});

it('SWPT shows the premium, the cross-checks and the straddle grid with gaps beyond the curve', async () => {
  await act(async () => root.render(<SwptView />));
  expect(host.textContent).toContain('304.5 bp');
  expect(host.textContent).toContain('4.574%');
  const cells = Array.from(host.querySelectorAll('[aria-label="Scrollable swaption straddle grid"] tbody td')).map((c) => c.textContent);
  expect(cells).toEqual(['1y', '144', '609', '1100*']);
  expect(host.textContent).toContain('108.2');
});

it('URL helpers leave blank inputs out and convert percent inputs', () => {
  expect(ovmlUrl({ base: 'USD', quote: 'JPY', days: 30, type: 'put', notional: 5e6, vol: 0.09, src: 'etf' }))
    .toBe('/api/v1/mkt/ovml?base=USD&quote=JPY&days=30&type=put&notional=5000000&vol=0.09&vol_source=etf');
  expect(swptUrl({ ccy: 'USD', expiry: 0.25, tenor: 5, type: 'receiver', notional: 1e7, strike: 0.04 }))
    .toBe('/api/v1/mkt/swpt?ccy=USD&expiry=0.25&tenor=5&strike=0.04&type=receiver&notional=10000000');
});
