import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it } from 'vitest';
import type { StreetView as Street } from '@/types/markets/valuation';
import { StreetView } from './StreetView';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; });

const street: Street = {
  target: 631.9, agreement: 'strong', low: 440, high: 870, analysts: 54, rating: 'strong_buy', rating_mean: 1.34,
  rating_mix: { buy: 50, hold: 4, sell: 0, label: 'Buy', source: 'FMP' },
  votes: [{ source: 'Yahoo mean target', value: 636.18, analysts: 54, weight: 7.35, note: '', kept: true },
          { source: 'FMP targets set last quarter', value: 628.03, analysts: 39, weight: 6.24, note: '', kept: true }],
  recent_changes: [{ date: '2026-11-20', firm: 'RBC Capital', from: 'Outperform', to: 'Outperform', action: 'maintain' }],
  upside_to_target: 0.294, model_vs_target: -0.137, model_position: 'within the analysts\' range', note: 'context, not a check',
  revisions: { direction: 'rising', basis: 'x', next_year: { eps: 24.26, change_30d: 0.0234, change_90d: 0.0291, up_30d: 25, down_30d: 3, breadth_30d: 0.786 } },
};

describe('StreetView', () => {
  it('shows the voted target, each vote, the rating mix and where the model sits', async () => {
    host = document.createElement('div');
    document.body.appendChild(host);
    await act(async () => { createRoot(host!).render(<StreetView street={street} ccy="USD" />); });
    const t = host.textContent ?? '';
    expect(t).toContain('Street view');
    expect(t).toContain('Yahoo mean target');
    expect(t).toContain('FMP targets set last quarter');
    expect(t).toContain('50 buy / 4 hold / 0 sell');
    expect(t).toContain("within the analysts' range");
    expect(t).toContain('RBC Capital');
    expect(t).toContain('Estimate revisions: rising');
    expect(t).toContain('25 analysts up / 3 down');
  });
});
