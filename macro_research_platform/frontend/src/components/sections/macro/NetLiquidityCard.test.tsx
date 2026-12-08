import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NetLiquidityCard } from './NetLiquidityCard';
import { type NetLiquidity, bnChange, bnLabel } from './NetLiquidityCard.lib';

vi.mock('@/components/ui/Sparkline', () => ({ Sparkline: () => <div data-spark /> }));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement | null = null;
afterEach(() => { host?.remove(); host = null; });
const render = async (d: NetLiquidity | null) => {
  host = document.createElement('div'); document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => { root.render(<NetLiquidityCard data={d} />); });
  return host.textContent ?? '';
};

const base: NetLiquidity = {
  available: true, asOf: '2026-12-02', unit: '$bn', net: 5774.6, assets: 6737.8, tga: 962.7, rrp: 0.5, reserves: 2905.4,
  change4w: -60.2, change13w: -130.4, change52w: 12.0, reservesChange13w: -80.0, trend: 'Contracting',
  history: [{ date: '2026-11-25', net: 5829.1, reserves: 2963.7 }, { date: '2026-12-02', net: 5774.6, reserves: 2905.4 }],
  formula: 'f', trendRule: '13-week change above +$100bn = expanding', source: 'Federal Reserve H.4.1 via FRED',
};

describe('NetLiquidityCard', () => {
  it('formats billions and trillions with signed changes', () => {
    expect(bnLabel(5774.6)).toBe('$5.77tn');
    expect(bnLabel(0.5)).toBe('$1bn');
    expect(bnChange(-130.4)).toBe('−$130bn');
    expect(bnChange(12)).toBe('+$12bn');
    expect(bnChange(0.2)).toBe('$0bn');
    expect(bnChange(null)).toBe('—');
  });

  it('shows level, trend, changes and components', async () => {
    const text = await render(base);
    expect(text).toContain('$5.77tn');
    expect(text).toContain('Contracting');
    expect(text).toContain('−$130bn');
    expect(text).toContain('Bank reserves$2.91tn');
    expect(text).toContain('week of 2026-12-02');
  });

  it('says when the series are missing', async () => {
    expect(await render(null)).toContain('US net liquidity unavailable');
  });
});
