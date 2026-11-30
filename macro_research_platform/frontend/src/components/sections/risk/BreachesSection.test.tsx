import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let role = 'risk';
let username = 'cco';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username, role } }) }));
const { BreachesSection } = await import('./BreachesSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
const B = { id: 3, kind: 'fund_documents', kind_label: 'Fund documents or investment restrictions', title: 'Unapproved instrument bought',
  description: 'Leveraged ETF outside the offering terms', occurred_on: '2026-11-10', discovered_on: '2026-11-12', impact: null, cost: 1200, cause: null,
  limit_event_id: null, status: 'recorded', recorded_by: 'pm1', severity: null, reportable: null, reportable_basis: null, remediation: null,
  remediation_due: null, assessed_by: null, notified_on: null, notification_ref: null, closing_note: null, flags: ['not assessed within 5 business days'] };
let OV: unknown;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0; role = 'risk'; username = 'cco';
  OV = { breaches: [B, { ...B, id: 4, title: 'Reportable one', status: 'assessed', severity: 'significant', reportable: true, reportable_basis: 'SUP 15.3',
    remediation: 'Sell', remediation_due: '2026-12-15', assessed_by: 'cco2', flags: ['reportable: notify the regulator'] }],
    kinds: { fund_documents: 'Fund documents or investment restrictions', internal_policy: 'Internal policy or procedure' },
    severities: ['minor', 'material', 'significant'], compliance: true,
    suggestions: [{ id: 7, label: 'Largest single name', at: '2026-11-20T10:00:00', value: 0.17, hard: 0.15, unit: '% NAV' }],
    summary: { open: 2, awaiting_assessment: 1, flagged: 2, reportable_ytd: 1, count_ytd: 2 } };
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify(u === '/api/v1/compliance/breaches' && (o?.method ?? 'GET') === 'GET' ? OV : { id: 9 }), { status: 200 });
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

it('suggests unrecorded limit breaches and lets compliance assess, notify and close', async () => {
  await act(async () => root.render(<BreachesSection />));
  await flush();
  expect(host.textContent).toContain('Hard-limit breaches not yet recorded');
  expect(host.textContent).toContain('17.0% vs 15.0%');
  expect(host.textContent).toContain('not assessed within 5 business days');
  act(() => { btn('Record it').click(); });
  expect((host.querySelector('[aria-label="Breach title"]') as HTMLInputElement).value).toBe('Largest single name over its hard limit');
  type('Reportability basis for breach 3', 'Breach of investment restrictions affecting investors');
  type('Remediation for breach 3', 'Sell the position');
  await act(async () => { btn('Assess').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/breaches/3/assess')?.[2]).toMatchObject({ severity: 'minor', reportable: false, remediation: 'Sell the position' });
  type('Closing note for breach 4', 'Sold');
  expect(btn('Close').disabled).toBe(true);                                     // reportable: notify first
  type('Notification reference for breach 4', 'FCA-123');
  await act(async () => { btn('Record notification').click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/breaches/4/notify')?.[2]).toMatchObject({ reference: 'FCA-123' });
});

it('lets staff record a breach but not assess', async () => {
  role = 'analyst'; username = 'an1';
  OV = { ...(OV as object), compliance: false };
  await act(async () => root.render(<BreachesSection />));
  await flush();
  expect(btn('Assess')).toBeUndefined();
  type('Breach title', 'Late report'); type('Breach description', 'Filed a day late'); type('Breach occurred on', '2026-11-25'); type('Breach discovered on', '2026-11-26');
  await act(async () => { btn('Record breach').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/compliance/breaches' && m === 'POST')?.[2]).toMatchObject({ title: 'Late report', limit_event_id: null });
});

it('re-assesses an open, assessed breach with its current assessment filled in', async () => {
  await act(async () => root.render(<BreachesSection />));
  await flush();
  act(() => { btn('Re-assess').click(); });
  const basis = host.querySelector('[aria-label="Reportability basis for breach 4"]') as HTMLInputElement;
  expect(basis.value).toBe('SUP 15.3');
  type('Remediation for breach 4', 'Sell and add an ETF check');
  const form = (host.querySelector('[aria-label="Remediation for breach 4"]') as HTMLInputElement).parentElement as HTMLElement;
  await act(async () => { (Array.from(form.querySelectorAll('button')).find((b) => b.textContent === 'Assess') as HTMLButtonElement).click(); });
  await flush();
  expect(calls.find(([u]) => u === '/api/v1/compliance/breaches/4/assess')?.[2]).toMatchObject({ severity: 'significant', reportable: true, remediation: 'Sell and add an ETF check' });
});
