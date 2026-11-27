import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PricingExceptionsSection } from './PricingExceptionsSection';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let replies: Record<string, unknown> = {};
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    const key = Object.keys(replies).sort((a, b) => b.length - a.length).find((k) => u.startsWith(k));
    return new Response(JSON.stringify(key ? replies[key] : {}), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;
const type = (sel: string, v: string) => {
  const el = host.querySelector(sel) as HTMLInputElement;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};
const OPEN = { id: 5, date: '2026-11-27', symbol: 'DDD', kind: 'jump', detail: '+30.0% in a day', price_used: 130, market_value: 1300,
  status: 'open', proposed_price: null, source: null, reason: null, proposed_by: null, decided_by: null, note: null, nav_adjustment: null };

it('shows open exceptions and proposes an override', async () => {
  replies = { '/api/v1/fund/pricing/5/propose': { ...OPEN, status: 'proposed' }, '/api/v1/fund/pricing': { exceptions: [OPEN], adjustments: [] } };
  await act(async () => root.render(<PricingExceptionsSection />));
  await flush();
  expect(calls[0][0]).toBe('/api/v1/fund/pricing?open_only=true');
  expect(host.textContent).toContain('+30.0% in a day');
  expect(btn('Accept').disabled).toBe(true);                                      // a reason first
  type('input[aria-label="Override price for DDD"]', '100');
  type('input[aria-label="Source for DDD"]', 'exchange close');
  type('input[aria-label="Reason for DDD"]', 'split applied late');
  await act(async () => { btn('Propose override').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/fund/pricing/5/propose')?.[2]).toEqual({ price: 100, source: 'exchange close', reason: 'split applied late' });
  expect(host.textContent).toContain('a second person approves it');
});

it('approves a proposed override and reports the NAV correction', async () => {
  const proposed = { ...OPEN, status: 'proposed', proposed_price: 100, source: 'exchange close', reason: 'late split', proposed_by: 'pm1' };
  replies = { '/api/v1/fund/pricing/5/approve': { ...proposed, status: 'overridden', nav_adjustment: -300 },
    '/api/v1/fund/pricing': { exceptions: [proposed], adjustments: [] } };
  await act(async () => root.render(<PricingExceptionsSection />));
  await flush();
  expect(host.textContent).toContain('Proposed 100 by pm1');
  await act(async () => { btn('Approve override').click(); });
  await flush();
  expect(host.textContent).toContain('NAV corrected by −300');
});
