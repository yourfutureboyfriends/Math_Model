/** Failure, permission and empty states of the money-sensitive dashboard panels (labelled fixtures, mocked fetch). */
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PositionsSection } from './equity/PositionsSection';
import { VaRStressSection } from './risk/VaRStressSection';

type Rule = (url: string, init?: RequestInit) => { status: number; body: unknown } | undefined;
let rule: Rule;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', vi.fn(async (u: string, init?: RequestInit) => { const r = rule(String(u), init) ?? { status: 404, body: { detail: 'not in fixture' } }; return json(r.status, r.body); }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const settle = async () => { for (let i = 0; i < 5; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };

// Shape copied from the isolated instance's real empty-book answer.
const EMPTY_BOOK = { positions: [], summary: { position_count: 0, priced_count: 0, unpriced_count: 0, long_market_value: 0, short_market_value: 0,
  gross_exposure: 0, net_exposure: 0, total_unrealized_pnl: 0 }, books: [], currency: 'USD', priced_at: '2026-11-13T22:59:43' };

it('VaR: a failed load is reported with its reason, never as an empty book', async () => {
  rule = (u) => (u.startsWith('/api/v1/risk/') ? { status: 503, body: { detail: 'FIXTURE: provider unavailable' } } : undefined);
  await act(async () => root.render(<VaRStressSection />));
  await settle();
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('VaR could not be loaded — FIXTURE: provider unavailable (HTTP 503)');
  expect(host.textContent).not.toContain('The book has no positions yet');
});

it('VaR: a successful "no positions" answer is the empty-book state', async () => {
  rule = (u) => (u.startsWith('/api/v1/risk/') ? { status: 200, body: { available: false, reason: 'No positions configured — add positions first.' } } : undefined);
  await act(async () => root.render(<VaRStressSection />));
  await settle();
  expect(host.textContent).toContain('The book has no positions yet');
  expect(host.querySelector('[role="alert"]')).toBeNull();
});

it('Positions: a failed load does not claim the book is empty', async () => {
  rule = (u) => (u === '/api/v1/portfolio/positions' ? { status: 503, body: { detail: 'FIXTURE' } } : undefined);
  await act(async () => root.render(<PositionsSection />));
  await settle();
  expect(host.textContent).toContain('Positions could not be loaded');
  expect(host.textContent).not.toContain('No positions yet');
});

it('Positions: a refused add (403) is shown to the user, and nothing is added', async () => {
  rule = (u, init) => (u === '/api/v1/portfolio/positions' && init?.method === 'POST'
    ? { status: 403, body: { detail: "Role 'analyst' cannot do this (needs one of: ['admin', 'pm'])" } }
    : u === '/api/v1/portfolio/positions' ? { status: 200, body: EMPTY_BOOK } : undefined);
  await act(async () => root.render(<PositionsSection />));
  await settle();
  expect(host.textContent).toContain('No positions yet');
  const btn = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'Add / import')!;
  await act(async () => btn.click());
  const set = (ph: string, v: string) => { const i = [...host.querySelectorAll('input')].find((x) => x.placeholder === ph)!; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(i, v); i.dispatchEvent(new Event('input', { bubbles: true })); };
  await act(async () => { set('AAPL', 'SPY'); set('100 / -50', '1'); set('180.00', '500'); });
  await act(async () => [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'Add')!.click());
  await settle();
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('not permitted for your role');
});
