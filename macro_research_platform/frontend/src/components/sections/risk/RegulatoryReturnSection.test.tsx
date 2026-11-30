import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'cco', role } }) }));
const { RegulatoryReturnSection } = await import('./RegulatoryReturnSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const DRAFT = { period: '2026-Q3', period_end: '2026-09-30', compiled_at: '2026-11-30',
  identification: { fund: 'Moriah', base_currency: 'GBP', nav: 1000000, aum: 900000, positions: 5 },
  instruments: [{ asset_class: 'Equity', value: 600000, pct_nav: 0.6 }], principal_exposures: [{ symbol: 'AAPL', position: 'long', value: 400000, pct_nav: 0.4 }],
  geography: [{ region: 'North America', pct_nav: 0.4 }], investors: { count: 6, top5_share: 0.98 },
  portfolio_liquidity: [{ period: '≤ 1 day', pct: 0.85 }, { period: '2–7 days', pct: 0.15 }],
  investor_liquidity: [{ period: '≤ 1 day', pct: 0 }, { period: '2–7 days', pct: 0 }],
  leverage: { gross: 0.9, commitment: 0.9 }, gaps: ['Some positions have no asset class: set one on each position.'] };
let OV: unknown;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk';
  OV = { returns: [{ period: '2026-Q3', status: 'draft', prepared_by: 'pm1', prepared_at: '2026-11-30', approved_by: null, note: null }], preview: DRAFT };
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    if (u === '/api/v1/regulatory/annex-iv') return new Response(JSON.stringify(OV), { status: 200 });
    return new Response(JSON.stringify({ period: '2026-Q3', status: 'draft', data: DRAFT }), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

it('shows the preview and lets compliance approve a prepared return', async () => {
  await act(async () => root.render(<RegulatoryReturnSection />));
  await flush();
  expect(host.textContent).toContain('Preview from today');
  expect(host.textContent).toContain('assets under management 900,000');
  expect(host.textContent).toContain('leverage gross 90%');
  expect(host.textContent).toContain('the five largest hold 98%');
  expect(host.textContent).toContain('Gaps to resolve before filing');
  await act(async () => { btn('2026-Q3').click(); });
  await flush();
  expect(calls.some(([u]) => u === '/api/v1/regulatory/annex-iv/2026-Q3')).toBe(true);
  const input = host.querySelector('[aria-label="Approval note"]') as HTMLInputElement;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'Checked against the FCA form');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { btn('Approve for filing').click(); });
  await flush();
  expect(calls.find(([u]) => u.endsWith('/approve'))?.[2]).toEqual({ note: 'Checked against the FCA form' });
});

it('lets the PM prepare but not approve', async () => {
  role = 'pm';
  await act(async () => root.render(<RegulatoryReturnSection />));
  await flush();
  await act(async () => { btn('Prepare').click(); });
  await flush();
  expect(calls.find(([u, m]) => u.endsWith('/prepare') && m === 'POST')).toBeTruthy();
  expect(btn('Approve for filing')).toBeUndefined();
});

it('shows the approved state as soon as compliance approves', async () => {
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    if (u === '/api/v1/regulatory/annex-iv') return new Response(JSON.stringify(OV), { status: 200 });
    if (u.endsWith('/approve')) return new Response(JSON.stringify({ period: '2026-Q3', status: 'approved', data: DRAFT, approved_by: 'cco', note: 'Checked' }), { status: 200 });
    return new Response(JSON.stringify({ period: '2026-Q3', status: 'draft', data: DRAFT }), { status: 200 });
  }));
  await act(async () => root.render(<RegulatoryReturnSection />));
  await flush();
  await act(async () => { btn('2026-Q3').click(); });
  await flush();
  const input = host.querySelector('[aria-label="Approval note"]') as HTMLInputElement;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'Checked');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { btn('Approve for filing').click(); });
  await flush();
  expect(host.textContent).toContain('Approved for filing by cco: Checked — frozen.');
  expect(btn('Approve for filing')).toBeUndefined();
});
