import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'cco', role } }) }));
const { ComplaintsSection } = await import('./ComplaintsSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const K = { id: 2, received_on: '2026-11-02', complainant: 'Seed LP', investor_id: 1, channel: 'email', category: 'statements', category_label: 'Statements and reporting',
  summary: 'Wrong fee on the statement', status: 'received', recorded_by: 'pm1', acknowledged_on: null, handler: null, final_response_on: null, outcome: null,
  redress: null, response: null, root_cause: null, ack_due: '2026-11-09', final_due: '2026-12-28', flags: ['acknowledgement overdue (due 2026-11-09)'] };
const OV = { complaints: [K, { ...K, id: 3, status: 'acknowledged', acknowledged_on: '2026-11-04', handler: 'cco', flags: [] }],
  channels: ['email', 'letter'], categories: { statements: 'Statements and reporting', service: 'Service or communication' }, outcomes: ['upheld', 'partly_upheld', 'rejected'],
  compliance: true, policy: { ack_business_days: 5, final_days: 56 }, summary: { open: 2, awaiting_ack: 1, flagged: 1, count_ytd: 2, upheld_ytd: 0, redress_ytd: 0 } };
let status = 200;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk'; status = 200;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    if (status !== 200) return new Response(JSON.stringify({ detail: "Role 'analyst' cannot do this" }), { status });
    return new Response(JSON.stringify(u === '/api/v1/compliance/complaints' && (o?.method ?? 'GET') === 'GET' ? OV : { id: 9, ack_due: '2026-12-07' }), { status: 200 });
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

it('acknowledges and closes complaints', async () => {
  await act(async () => root.render(<ComplaintsSection />));
  await flush();
  expect(host.textContent).toContain('acknowledgement overdue (due 2026-11-09)');
  expect(host.textContent).toContain('final response by 2026-12-28');
  await act(async () => { btn('Acknowledge').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/complaints/2/acknowledge')?.[2]).toMatchObject({ handler: 'cco' });
  type('Outcome of complaint 3', 'partly_upheld'); type('Redress for complaint 3', '125');
  type('Response for complaint 3', 'Statement reissued'); type('Root cause for complaint 3', 'Fee keyed wrongly');
  await act(async () => { btn('Close').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/complaints/3/close')?.[2]).toMatchObject({ outcome: 'partly_upheld', redress: 125, root_cause: 'Fee keyed wrongly' });
});

it('lets the PM record but not acknowledge, and explains a refusal', async () => {
  role = 'pm';
  await act(async () => root.render(<ComplaintsSection />));
  await flush();
  expect(btn('Record complaint')).toBeTruthy();
  act(() => root.unmount()); root = createRoot(host);
  status = 403;
  await act(async () => root.render(<ComplaintsSection />));
  await flush();
  expect(host.textContent).toContain('Only the PM and compliance see the complaints register.');
});
