import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { headlines } from './ComplianceReport.lib';

let role = 'risk';
let username = 'cco';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username, role } }) }));
const { ComplianceReportSection } = await import('./ComplianceReportSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const SECTIONS = { breaches: { label: 'Breaches', count: 2, reportable: 1, open: 0 }, trade_errors: { label: 'Trade errors', count: 1, losses: 420, open: 0 },
  pricing: { label: 'Pricing exceptions', unavailable: 'OperationalError: locked' }, open_now: { label: 'Open items today', items: [{}, {}] } };
const OV = { current: { year: 2026, partial: true, compiled_at: 'x', sections: SECTIONS },
  reports: [{ year: 2025, status: 'draft', prepared_by: 'cco', prepared_at: '2026-01-10', acknowledged_by: null }] };
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk'; username = 'cco';
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify(u === '/api/v1/compliance/annual-report' ? OV : { status: 'draft' }), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

it('builds one headline per section and says when one could not be read', () => {
  const h = Object.fromEntries(headlines(SECTIONS as never));
  expect(h.Breaches).toBe('2 breach(es), 1 reportable, 0 open');
  expect(h['Trade errors']).toBe('1 error(s), losses 420, 0 open');
  expect(h['Pricing exceptions']).toContain("couldn't be read");
  expect(h['Open items today']).toBe('2 item(s) overdue or due');
});

it('lets compliance prepare a year', async () => {
  await act(async () => root.render(<ComplianceReportSection />));
  await flush();
  expect(host.textContent).toContain('2026 to date');
  expect(btn('Acknowledge')).toBeUndefined();                                    // compliance prepared it: the PM acknowledges
  const ta = host.querySelector('[aria-label="Report conclusions"]') as HTMLTextAreaElement;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(ta, 'Worked well; one reportable breach.');
    ta.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { btn('Prepare').click(); });
  await flush();
  expect(calls.find(([u]) => u.endsWith('/prepare'))?.[2]).toEqual({ conclusions: 'Worked well; one reportable breach.' });
});

it('lets the PM acknowledge a past year', async () => {
  role = 'pm'; username = 'pm1';
  await act(async () => root.render(<ComplianceReportSection />));
  await flush();
  expect(btn('Prepare')).toBeUndefined();
  await act(async () => { btn('Acknowledge').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/annual-report/2025/acknowledge')?.[1]).toBe('POST');
});
