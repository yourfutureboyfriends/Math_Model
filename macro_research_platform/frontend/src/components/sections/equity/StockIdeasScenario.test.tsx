import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { StockIdeasSection } from './StockIdeasSection';

it('switches between estimated and observed moves and preserves a genuine zero return', async () => {
  const replay = { worst: { week: '2026-11-06', proxy_pct: -5, market_pct: -1, stock_pct: 0 } };
  const factors = { USO: { beta: -2, market_beta: 1, correlation: -0.8, weeks: 52, replay } };
  const snapshot = { available: true, macro_candidates: [{ symbol: 'AAA', name: 'Example', factors }] };
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => snapshot }));
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    root.render(<StockIdeasSection />);
    const select = await vi.waitFor(() => {
      const field = host.querySelector<HTMLSelectElement>('[aria-label="Analysis"]');
      expect(field).toBeTruthy();
      return field!;
    });
    const choose = (mode: string) => {
      select.value = mode;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    };
    choose('custom');
    await vi.waitFor(() => expect(host.textContent).toContain('-2.00%'));
    choose('worst');
    await vi.waitFor(() => expect(host.textContent).toContain('Week ending 2026-11-06'));
    expect(host.textContent).toContain('0.00%');
  } finally {
    root.unmount();
    vi.unstubAllGlobals();
  }
});
