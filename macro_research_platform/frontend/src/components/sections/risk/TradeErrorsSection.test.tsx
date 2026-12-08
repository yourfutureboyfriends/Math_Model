import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'cco', role } }) }));
const { TradeErrorsSection } = await import('./TradeErrorsSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const base = { trade_date: '2026-11-20', symbol: 'ISF.L', order_id: 12, kind: 'wrong_side', kind_label: 'Wrong side (buy/sell)', cause: 'human',
  cause_label: 'Human (keying, judgement)', description: 'Sold instead of bought', correction: 'Bought back', cost: 412.5, confirmed_cost: null,
  reviewed_by: null, bearer: null, bearer_label: null, review_note: null, reimbursed: null, owed_to_fund: null, outstanding: null,
  late: false, overdue: false, open_days: 2 };
const OV = { kinds: { wrong_side: 'Wrong side (buy/sell)', duplicate: 'Duplicate order' }, causes: { human: 'Human', broker: 'Broker' },
  bearers: { manager: 'Manager (reimburses the fund)', broker: 'Broker (pays the fund)', fund: 'Fund (terms allow)' }, policy: { report_days: 1, open_days: 30 },
  summary: { open: 2, awaiting_review: 1, overdue: 0, late_reports: 1, count_ytd: 2, losses_ytd: 832.5, gains_ytd: 0, owed_to_fund: 420 },
  errors: [{ ...base, id: 1, status: 'reported', reported_by: 'pm1' },
    { ...base, id: 2, status: 'reviewed', reported_by: 'pm1', reviewed_by: 'cco', bearer: 'manager', bearer_label: 'Manager (reimburses the fund)',
      review_note: 'keying', confirmed_cost: 420, owed_to_fund: 420, outstanding: 420, late: true }] };
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk';
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify(u === '/api/v1/trade-errors' && (o?.method ?? 'GET') === 'GET' ? OV : { id: 3 }), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;
const type = (label: string, v: string) => act(() => {
  const el = host.querySelector(`[aria-label="${label}"]`) as HTMLInputElement;
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value')!.set!.call(el, v);
  el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
});

it('shows the summary and lets compliance review and record payment', async () => {
  await act(async () => root.render(<TradeErrorsSection />));
  await flush();
  expect(host.textContent).toContain('owed to the fund 420.00');
  expect(host.textContent).toContain('gains kept by the fund');
  expect(host.textContent).toContain('reported late');
  type('Review note for error 1', 'keying error');
  await act(async () => { btn('Review').click(); });
  await flush();
  const r = calls.find(([u]) => u === '/api/v1/trade-errors/1/review');
  expect(r?.[2]).toMatchObject({ bearer: 'manager', note: 'keying error', confirmed_cost: null });
  type('Payment reference for error 2', 'MGMT-1');
  await act(async () => { btn('Record payment').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/trade-errors/2/reimbursement')?.[2]).toMatchObject({ amount: 420, reference: 'MGMT-1' });
  expect(btn('Close')).toBeUndefined();                                       // still owed: no close button
});

it('lets anyone report and hides review from non-compliance', async () => {
  role = 'analyst';
  await act(async () => root.render(<TradeErrorsSection />));
  await flush();
  expect(host.textContent).toContain('Waiting for compliance to review');
  expect(btn('Review')).toBeUndefined();
  type('Trade date', '2026-11-21'); type('What happened', 'Duplicate rebalance order'); type('Error cost', '-50');
  await act(async () => { btn('Report error').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/trade-errors' && m === 'POST')?.[2]).toMatchObject({ trade_date: '2026-11-21', cost: -50, order_id: null });
});
