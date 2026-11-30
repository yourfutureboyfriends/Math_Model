import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const opened: string[] = [];
vi.mock('@/lib/commands', () => ({ openPanel: (id: string) => { opened.push(id); } }));
const { ComplianceCalendarSection } = await import('./ComplianceCalendarSection');

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const CAL = { as_of: '2026-11-30', paper: true, reminders: { recipients: ['cco', 'pm1'], last_sent: '2026-11-28', schedule: 'weekdays at 22:45 UTC' }, counts: { overdue: 1, due: 1, ok: 1, error: 0 }, items: [
  { area: 'Liquidity stress test', title: 'No run recorded yet', status: 'overdue', panel: 'liquidity-stress', detail: 'record a run at least once a year', due: null, count: null },
  { area: 'Code of ethics', title: '4 report(s) due', status: 'due', panel: 'code-of-ethics', detail: '', due: '2027-01-31', count: 4 },
  { area: 'Breaches', title: 'No breach needs action', status: 'ok', panel: 'breaches', detail: '', due: null, count: null }] };
let status = 200;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); opened.length = 0; status = 200;
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(status === 200 ? CAL : { detail: "Role 'analyst' cannot do this" }), { status })));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('lists what is overdue and due, hides what is up to date, and opens the screen', async () => {
  await act(async () => root.render(<ComplianceCalendarSection />));
  await flush();
  expect(host.textContent).toContain('Paper phase');
  expect(host.textContent).toContain('1 overdue');
  expect(host.textContent).toContain('No run recorded yet');
  expect(host.textContent).toContain('by 2027-01-31');
  expect(host.textContent).toContain('Reminders go to cco, pm1 weekdays at 22:45 UTC');
  expect(host.textContent).toContain('last sent 2026-11-28');
  expect(host.textContent).not.toContain('No breach needs action');
  const box = host.querySelector('input[type="checkbox"]') as HTMLInputElement;
  await act(async () => { box.click(); });
  expect(host.textContent).toContain('No breach needs action');
  const open = Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Open →') as HTMLButtonElement;
  act(() => { open.click(); });
  expect(opened).toEqual(['liquidity-stress']);
});

it('explains a refusal', async () => {
  status = 403;
  await act(async () => root.render(<ComplianceCalendarSection />));
  await flush();
  expect(host.textContent).toContain('Only the PM and compliance see the compliance calendar.');
});
