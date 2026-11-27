import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'cco', role } }) }));
const { CapitalAccountsSection } = await import('./CapitalAccountsSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let status = 200;
const T = { management: 0.015, performance: 0.2, hurdle: 0.06 };
const OV = { issued: [{ month: '2026-09', issued_by: 'cco', issued_at: '2026-10-02T09:00:00' }], next_to_issue: '2026-10', investors: [{ id: 1, name: 'Seed LP', reference: 'S-1', terms: T, balance: 1015200, since: '2026-09', itd_net_return: 0.0152, share: 1 }],
  pending: [{ id: 7, investor_id: 1, investor: 'Seed LP', kind: 'redemption', month: '2026-11', amount: null, note: null, status: 'pending', recorded_by: 'pm1', decided_by: null }],
  recent: [], through: '2026-10', stopped: null, problems: [], fund_terms: T, total: 1015200, fund_nav: 100000, gap: 915200, paper: true };
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; status = 200; role = 'risk';
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify(status === 200 ? OV : { detail: 'Forbidden' }), { status });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

it('shows balances, the paper note and approves a pending redemption', async () => {
  await act(async () => root.render(<CapitalAccountsSection />));
  await flush();
  expect(host.textContent).toContain('Seed LP');
  expect(host.textContent).toContain('Paper phase');
  expect(host.textContent).toContain('whole account');
  expect(host.textContent).toContain('1.50% mgmt · 20% perf over 6.0% hurdle');
  await act(async () => { btn('Approve').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/capital/flows/7/approve')?.[1]).toBe('POST');
  expect(host.textContent).toContain('Statements issued to 2026-09 (by cco)');
  await act(async () => { btn('Issue 2026-10').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/capital/issue')?.[2]).toEqual({ month: '2026-10' });
});

it('hides approval from the PM and explains a refusal to others', async () => {
  role = 'pm';
  await act(async () => root.render(<CapitalAccountsSection />));
  await flush();
  expect(btn('Approve')).toBeUndefined();
  expect(btn('Issue')).toBeUndefined();
  expect(host.textContent).toContain('2026-10 is ready for compliance to issue');
  act(() => root.unmount()); root = createRoot(host);
  status = 403;
  await act(async () => root.render(<CapitalAccountsSection />));
  await flush();
  expect(host.textContent).toContain('Only the PM and compliance see the investor register.');
});
