import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { FactorRiskSection } from './FactorRiskSection';
import { biasWords, shortFactor } from './FactorRisk.lib';

const resp = {
  available: true, book: 'Firm', base_currency: 'USD', nav: 10_000_000,
  forecast: { daily_sd: 80_000, annual_vol: 1_270_000, annual_vol_pct_nav: 0.127, var95_1d: 131_592, var95_1d_pct_nav: 0.0132, factor_share: 0.72, specific_share: 0.28 },
  bias: { stat: 1.08, days: 60, reading: 'Realised ÷ forecast.' },
  factors: [{ factor: 'equity', label: 'Equity Beta', proxy: 'SPY', exposure: 6e6, exposure_pct_nav: 0.6, vol_annual: 0.16, contribution: 0.61, stress_alone: -120_000, stress_correlated: -150_000, stress_move: 0.02 },
    { factor: 'sector:XLK', label: 'Sector: XLK over SPY', proxy: 'XLK-SPY', exposure: 1e6, exposure_pct_nav: 0.1, vol_annual: 0.08, contribution: 0.11, stress_alone: -10_000, stress_correlated: -20_000, stress_move: 0.01 }],
  positions: [{ symbol: 'NVDA', books: ['Equity L/S'], market_value: 4e6, sector_factor: 'XLK', r2: 0.55, specific_vol: 0.3, total_vol: 0.45, contribution: 0.7,
    loadings: { equity: 1.7, 'sector:XLK': 0.9, momentum: 0.2 } }],
  not_modelled: [{ symbol: 'NEW', market_value: 5e4, reason: 'only 40 days of history' }],
  correlation: { factors: ['equity', 'sector:XLK'], matrix: [[1, 0.3], [0.3, 1]] }, observations: 500, halflife_days: 63, method: 'EWMA.',
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(resp), { status: 200 })));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('helpers', () => {
  expect([biasWords(1.5), biasWords(0.5), biasWords(1.0), biasWords(null)]).toEqual(['the model has been under-forecasting risk',
    'the model has been over-forecasting risk', 'the forecast has been about right', 'not enough history to check']);
  expect([shortFactor('sector:XLK'), shortFactor('momentum')]).toEqual(['XLK', 'Momentum']);
});

it('shows the forecast, factors with stress, positions and what was not modelled', async () => {
  await act(async () => root.render(<FactorRiskSection />));
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const t = host.textContent ?? '';
  expect(t).toContain('12.7%');
  expect(t).toContain('1.32%');
  expect(t).toContain('72% / 28%');
  expect(t).toContain('the forecast has been about right');
  expect(t).toContain('Sector: XLK over SPY');
  expect(t).toContain('−150,000');
  expect(t).toContain('Equity 1.70 · XLK 0.90 · Momentum 0.20');
  expect(t).toContain('Not modelled: NEW (only 40 days of history)');
});
