import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
let username = 'cco';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username, role } }) }));
const { ConflictsSection } = await import('./ConflictsSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const C = { id: 4, title: 'PM sits on an investee board', category: 'outside_interests', category_label: 'Outside business or directorships',
  parties: 'PM, fund', description: 'NED of ABC', status: 'open', controls: null, owner: null, next_review: null, raised_by: 'pm1',
  reviewed_by: null, closed_note: null, overdue: false };
const G = { id: 9, on_date: '2026-11-28', direction: 'received', kind: 'gift', counterparty: 'Broker B', description: 'Watch', value: 400,
  status: 'pending', reason: 'value 400.00 above 100', recorded_by: 'an1', decided_by: null, decision_note: null };
let OV: unknown;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk'; username = 'cco';
  OV = { conflicts: [C, { ...C, id: 5, title: 'Old one', status: 'managed', controls: 'Recused', owner: 'cco', next_review: '2026-06-01', overdue: true }],
    gifts: [G], compliance: true, categories: { outside_interests: 'Outside business or directorships', other: 'Other' },
    policy: { review_months: 12, approval_level: 100, annual_limit: 250 }, summary: { open: 1, managed: 1, overdue: 1, gifts_pending: 1 } };
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify(u === '/api/v1/compliance/conflicts' && (o?.method ?? 'GET') === 'GET' ? OV : { id: 1, status: 'recorded' }), { status: 200 });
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

it('lets compliance assess a conflict and decide a gift', async () => {
  await act(async () => root.render(<ConflictsSection />));
  await flush();
  expect(host.textContent).toContain('1 review(s) overdue');
  expect(host.textContent).toContain('review overdue (2026-06-01)');
  expect(host.textContent).toContain('value 400.00 above 100');
  type('Controls for conflict 4', 'ABC restricted; PM recused');
  await act(async () => { btn('Assess').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/conflicts/4/assess')?.[2]).toMatchObject({ controls: 'ABC restricted; PM recused', owner: 'cco' });
  expect(btn('Decline').disabled).toBe(true);                                  // a decline needs a reason
  type('Decision note for 9', 'Return it');
  await act(async () => { btn('Decline').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/gifts/9/decline')?.[2]).toEqual({ note: 'Return it' });
});

it('lets staff raise a conflict and log a gift, without deciding', async () => {
  role = 'analyst'; username = 'an1';
  OV = { ...(OV as object), compliance: false };
  await act(async () => root.render(<ConflictsSection />));
  await flush();
  expect(btn('Assess')).toBeUndefined();
  expect(btn('Approve')).toBeUndefined();
  type('Conflict title', 'Spouse at XYZ'); type('Parties involved', 'an1, XYZ'); type('Conflict description', 'Spouse is the CFO');
  await act(async () => { btn('Raise').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/compliance/conflicts' && m === 'POST')?.[2]).toMatchObject({ title: 'Spouse at XYZ', category: 'other' });
  type('Gift date', '2026-11-29'); type('Counterparty', 'Broker A'); type('Gift description', 'Lunch'); type('Gift value', '45');
  await act(async () => { btn('Log').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/gifts')?.[2]).toMatchObject({ value: 45, direction: 'received', kind: 'hospitality' });
});
