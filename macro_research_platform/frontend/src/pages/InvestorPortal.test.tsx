import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'lp1', role: 'investor', display_name: 'LP One' }, logout: vi.fn() }) }));
const { InvestorPortal } = await import('./InvestorPortal');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const P = { opening: 1000000, subscriptions: 0, redemptions: 0, gross_pnl: 20000, management_fee: 1000, performance_fee: 3800, closing: 1015200, net_return: 0.0152 };
let HOME: unknown;
const urls: string[] = [];
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0;
  HOME = { fund: 'Moriah', investor: 'Seed LP', months: [{ month: '2026-10', issued_at: '2026-11-03T09:00:00' }],
    latest: { month: '2026-10', currency: 'GBP', month_figures: P, ytd: P, itd: P } };
  vi.stubGlobal('fetch', vi.fn(async (u: string) => { urls.push(u); return new Response(JSON.stringify(HOME), { status: 200 }); }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('shows only the investor its own account and issued statements', async () => {
  await act(async () => root.render(<InvestorPortal />));
  await flush();
  expect(host.textContent).toContain('Moriah');
  expect(host.textContent).toContain('Seed LP');
  expect(host.textContent).toContain('Your account at 2026-10');
  expect(host.textContent).toContain('1,015,200.00');
  expect(host.textContent).toContain('1.52%');
  expect(host.textContent).toContain('Open statement');
  expect(urls.every((u) => u.startsWith('/api/v1/investor/'))).toBe(true);    // it asks for nothing else
});

it('says when nothing has been issued yet', async () => {
  HOME = { fund: 'Moriah', investor: 'Seed LP', months: [], latest: null };
  await act(async () => root.render(<InvestorPortal />));
  await flush();
  expect(host.textContent).toContain('No capital statement has been issued to you yet');
});
