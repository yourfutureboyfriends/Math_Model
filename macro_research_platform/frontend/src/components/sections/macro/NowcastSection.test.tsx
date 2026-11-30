import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it } from 'vitest';
import type { NowcastData } from '@/types';
import { NowcastSection } from './NowcastSection';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; });

const render = async (data: NowcastData) => {
  host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => { root.render(<NowcastSection data={data} />); });
  return host.textContent ?? '';
};

const base = { available: true, gdpNowcast: 2.9, nowcastQoQ: 2.9, quarter: '2026Q4', models: [], components: [], revisionHistory: [] } as unknown as NowcastData;

describe('NowcastSection error band', () => {
  it('shows the bias-adjusted centre when the band is measured at this point in the quarter', async () => {
    const text = await render({ ...base, errorBand: { low: -0.12, high: 3.94, centre: 1.91, level: 'bias-adjusted ±1 RMSE at this point in the quarter (≈68%; 77% out of sample)',
      rmse_pp: 2.03, mae_pp: 1.6, bias_pp: 0.99, quarters: 38, from: '2016Q2', to: '2026Q3', basis: 'x', target: 'BEA advance estimate',
      days_to_release: 60, days_window: 10, estimates: 154 } } as NowcastData);
    expect(text).toContain('-0.1 to 3.9%');
    expect(text).toContain('Centre 1.9%');
    expect(text).toContain('run 1.0pp high on average');
  });

  it('falls back to the quarter-end RMSE wording without vintage history', async () => {
    const text = await render({ ...base, errorBand: { low: 1.26, high: 4.54, level: '±1 RMSE (≈68%)', rmse_pp: 1.64, mae_pp: 1.3, bias_pp: -0.28,
      quarters: 58, from: '2011Q3', to: '2026Q3', basis: 'x' } } as NowcastData);
    expect(text).toContain('RMSE 1.64pp at quarter end');
    expect(text).not.toContain('Centre');
  });
});
