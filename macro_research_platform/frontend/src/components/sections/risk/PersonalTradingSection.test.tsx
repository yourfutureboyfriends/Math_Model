import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

// the signed-in role: compliance-only data is requested only for risk/admin (§110)
const auth = vi.hoisted(() => ({ role: 'pm' }));
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'ana', role: auth.role } }) }));
import { PersonalTradingSection } from './PersonalTradingSection';
import { SanctionsBox } from './SanctionsBox';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let replies: Record<string, [number, unknown]> = {};
beforeEach(() => {
  auth.role = 'pm';
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    const key = Object.keys(replies).sort((a, b) => b.length - a.length).find((k) => u.startsWith(k));
    const [status, body] = key ? replies[key] : [200, {}];
    return new Response(JSON.stringify(body), { status });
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
const REQ = { id: 3, username: 'ana', symbol: 'NVDA', side: 'BUY', quantity: 20, account: null, reason: null, requested_at: '2026-11-27T10:00:00',
  status: 'pending', flags: ['the fund holds the name (300)'], decided_by: null, decision_note: null, valid_until: null, executed_qty: null,
  executed_price: null, executed_on: null, late: null };

it('a member asks and sees their requests, not the queue or the watch list', async () => {
  replies = { '/api/v1/compliance/personal/mine': [200, { requests: [REQ] }], '/api/v1/compliance/personal/queue': [403, { detail: 'no' }],
    '/api/v1/compliance/personal': [200, { ...REQ, id: 4, status: 'denied', decision_note: "the name is on the fund's restricted list" }] };
  await act(async () => root.render(<PersonalTradingSection />));
  await flush();
  expect(host.textContent).toContain('the fund holds the name (300)');
  expect(host.textContent).not.toContain('Compliance queue');
  expect(calls.some(([u]) => u.startsWith('/api/v1/compliance/personal/queue'))).toBe(false);   // not even asked
  type('input[aria-label="Symbol"]', 'xom'); type('input[aria-label="Quantity"]', '10');
  await act(async () => { btn('Ask').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/compliance/personal' && m === 'POST')?.[2]).toMatchObject({ symbol: 'xom', side: 'BUY', quantity: 10 });
  expect(host.textContent).toContain("Denied: the name is on the fund's restricted list");
});

it('compliance sees the flags, the watch list and decides', async () => {
  auth.role = 'risk';
  const pending = { ...REQ, username: 'bob', compliance_flags: ["on the fund's watch list"] };
  replies = { '/api/v1/compliance/personal/mine': [200, { requests: [] }], '/api/v1/compliance/personal/queue': [200, { requests: [pending] }],
    '/api/v1/compliance/personal/3/decide': [200, { ...pending, status: 'approved' }] };
  await act(async () => root.render(<PersonalTradingSection />));
  await flush();
  expect(host.textContent).toContain('Compliance queue (1 pending)');
  expect(host.textContent).toContain("on the fund's watch list");
  expect(btn('Deny').disabled).toBe(true);                                        // a denial needs a note
  await act(async () => { btn('Approve').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/personal/3/decide')?.[2]).toEqual({ approve: true, note: '' });
});

it('the sanctions box screens a symbol and lets compliance clear a name match', async () => {
  const screened = { symbol: 'BBH.L', decision: 'BLOCK', loaded: true, name_checked: 'BadBank Holdings plc',
    reasons: ['sanctions: possible match — compliance must clear it before trading'],
    matches: [{ kind: 'name', entity: 'SDN:100', name: 'BAD BANK PJSC', program: 'RUSSIA-EO14024', list: 'SDN', decision: 'BLOCK' }] };
  replies = { '/api/v1/compliance/sanctions/check': [200, screened], '/api/v1/compliance/sanctions/clear': [200, {}],
    '/api/v1/compliance/sanctions': [200, { loaded: true, published: '2026-11-20', entities: 10512, clearances: [] }] };
  await act(async () => root.render(<SanctionsBox compliance />));
  await flush();
  expect(host.textContent).toContain('list published 2026-11-20');
  type('input[aria-label="Symbol to screen"]', 'BBH.L');
  await act(async () => { btn('Screen').click(); });
  await flush();
  expect(host.textContent).toContain('BBH.L: blocked');
  expect(host.textContent).toContain('the name "BadBank Holdings plc"');
  type('input[aria-label="Why BBH.L is not BAD BANK PJSC"]', 'UK retail bank, different LEI');
  await act(async () => { btn('Clear for 90 days').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/sanctions/clear')?.[2]).toEqual({ symbol: 'BBH.L', entity: 'SDN:100', note: 'UK retail bank, different LEI' });
});
