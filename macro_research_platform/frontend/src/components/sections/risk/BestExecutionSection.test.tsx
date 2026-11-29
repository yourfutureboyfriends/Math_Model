import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'cco', role } }) }));
const { BestExecutionSection } = await import('./BestExecutionSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const S = { orders: 2, mean_slippage_arrival_bps: 6, median_slippage_arrival_bps: 6, mean_slippage_decision_bps: 9.5, mean_fees_bps: 2.5,
  fill_rate: 0.75, mean_delay_seconds: 2 };
const draft = (unexplained: number[]) => ({ period: '2026-Q4', status: 'draft', prepared_by: 'pm1', prepared_at: '2027-01-05', conclusion: null,
  signed_by: null, signed_at: null, unexplained, explanations: unexplained.length ? {} : { 3: { text: 'gap open', by: 'pm1' } },
  data: { orders: 2, overall: S, by_venue: [{ ...S, venue: 'ibkr', order_type: 'limit' }], simulated_share: 0.5,
    outliers: [{ order_id: 3, date: '2026-12-01', symbol: 'ISF.L', side: 'BUY', venue: 'local', reasons: ['slippage 75 bps against arrival (limit 50)'] }] } });
let OV: unknown;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk';
  OV = { due: '2026-Q4', thresholds: { slippage_bps: 50, fees_bps: 30 }, reviews: [draft([3])] };
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify(u === '/api/v1/best-execution' ? OV : draft([])), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;
const type = (label: string, v: string) => act(() => {
  const el = host.querySelector(`[aria-label="${label}"]`) as HTMLInputElement;
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value')!.set!.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
});

it('shows the quarter, the paper note and blocks sign-off until outliers are explained', async () => {
  await act(async () => root.render(<BestExecutionSection />));
  await flush();
  expect(host.textContent).toContain('2026-Q4 review is due');
  expect(host.textContent).toContain('ibkr · limit');
  expect(host.textContent).toContain('50% of fills were simulated');
  expect(host.textContent).toContain('Outlier: order #3');
  type('Conclusion for 2026-Q4', 'Consistent with policy');
  expect(btn('Sign off').disabled).toBe(true);
  type('Explanation for order 3', 'Gap open after results');
  await act(async () => { btn('Explain').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/best-execution/2026-Q4/explain')?.[2]).toEqual({ order_id: 3, text: 'Gap open after results' });
});

it('lets compliance sign once everything is explained', async () => {
  OV = { due: null, thresholds: { slippage_bps: 50, fees_bps: 30 }, reviews: [draft([])] };
  await act(async () => root.render(<BestExecutionSection />));
  await flush();
  expect(host.textContent).toContain('Explained by pm1: gap open');
  type('Conclusion for 2026-Q4', 'Consistent with policy');
  await act(async () => { btn('Sign off').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/best-execution/2026-Q4/sign')?.[2]).toEqual({ conclusion: 'Consistent with policy' });
});

it('hides signing from non-compliance', async () => {
  role = 'analyst';
  await act(async () => root.render(<BestExecutionSection />));
  await flush();
  expect(btn('Sign off')).toBeUndefined();
  expect(btn('Prepare')).toBeUndefined();
  expect(host.textContent).toContain('waiting for compliance to sign');
});
