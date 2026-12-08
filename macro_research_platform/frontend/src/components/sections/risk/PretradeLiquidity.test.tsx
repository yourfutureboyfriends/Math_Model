import { act } from 'react';
import { type Root, createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { PretradeLiquidity } from './PretradeLiquidity';
import type { PretradeCheck } from '@/types/fund';

const base: PretradeCheck = {
  decision: 'WARN', reasons: [],
  liquidity: { symbol: 'ISF.L', avg_daily_volume: 100000, held: 0, after: 15000, participation: 0.2, source: 'Yahoo' },
  checks: [{ metric: 'order_pct_adv', after: 0.15 }, { metric: 'liquidity_days', after: 0.75 }],
};
let host: HTMLDivElement;
let root: Root;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); });
const show = (c: PretradeCheck) => act(() => root.render(<PretradeLiquidity check={c} />));

describe('PretradeLiquidity', () => {
  it('shows volume, the order share and days to exit', () => {
    show(base);
    expect(host.textContent).toMatch(/Avg daily volume 100,000/);
    expect(host.textContent).toMatch(/order 15\.0% of it/);
    expect(host.textContent).toMatch(/0\.8 days to exit 15,000 shares/);
  });
  it('says the order is blocked without volume data', () => {
    show({ ...base, liquidity: { ...base.liquidity!, avg_daily_volume: null } });
    expect(host.textContent).toMatch(/No volume data for ISF\.L.*blocked/);
  });
  it('renders nothing for FX pairs and indices', () => {
    show({ decision: 'PASS', reasons: [] });
    expect(host.textContent).toBe('');
  });
});
