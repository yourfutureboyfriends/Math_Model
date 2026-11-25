import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PnlExplainSection } from './PnlExplainSection';
import { bps, money, waterfall } from './PnlExplain.lib';

const resp = {
  positions: 2, as_of: '2026-11-25T15:00:00+00:00', base_currency: 'USD', nav: 1_000_000, nav_basis: 'last recorded NAV', spy_move: 0.02,
  total: 9500, total_bps: 95, components: { market: 3000, sector: 1200, specific: 5300, fx: 0, unexplained: 0 },
  by_book: { Macro: -500, Equity: 10000 }, by_asset_class: { Bond: -500, Equity: 10000 }, by_sector: { 'Fund / other': -500, Technology: 10000 },
  contributors: ['NVDA'], detractors: ['TLT'], unpriced: [],
  rows: [{ symbol: 'NVDA', book: 'Equity', asset_class: 'Equity', sector_etf: 'XLK', quantity: 1000, priced: true, move: 0.1, pnl: 10000, price_pnl: 10000, fx_pnl: 0,
    market: 3000, sector: 1200, specific: 5800, beta_market: 1.5, beta_sector: 0.8, pnl_bps: 100 },
    { symbol: 'TLT', book: 'Macro', asset_class: 'Bond', quantity: 500, priced: true, move: -0.011, pnl: -500, price_pnl: -500, fx_pnl: 0, market: null, sector: null,
      specific: null, pnl_bps: -5, backup_price: true, quote_source: 'Massive daily close' }],
  notes: ['Some prices come from a backup source because Yahoo is unavailable — see each position.'], method: 'Price P&L since the previous close…',
};
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(resp), { status: 200 })));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('formats money, bp and the waterfall', () => {
  expect([money(12345.6), money(-500), money(0), money(null)]).toEqual(['+12,346', '−500', '0', '—']);
  expect([bps(95), bps(-5.04), bps(null)]).toEqual(['+95 bp', '−5 bp', '—']);
  expect(waterfall({ market: 3, sector: 1, specific: 5, fx: -1, unexplained: 0 }).map((l) => [l.label, l.to])).toEqual([['Market', 3], ['Sector', 4], ['Specific', 9], ['Currency', 8]]);
  expect(waterfall({ market: 0, sector: 0, specific: 0, fx: 0, unexplained: 40 }).at(-1)?.label).toBe('Not split (no history)');
});

it('shows the total, its sources, the breakdowns and each position', async () => {
  await act(async () => root.render(<PnlExplainSection />));
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const t = host.textContent ?? '';
  expect(t).toContain('+9,500');
  expect(t).toContain('+95 bp of NAV');
  expect(t).toContain('Helped: NVDA');
  expect(t).toContain('Hurt: TLT');
  expect(t).toContain('Market+3,000+30 bp');
  expect(t).toContain('backup price');
  expect(t).toContain('1.50 / 0.80');
  expect(t).toContain('Some prices come from a backup source');
});
