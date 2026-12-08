import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { FactsheetSection } from './FactsheetSection';
import { recentMonths, withTheme } from './Factsheet.lib';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let replies: Record<string, unknown> = {};
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    if (u.startsWith('/api/v1/factsheet/page')) return new Response('<html lang="en"><body>PAGE</body></html>', { status: 200 });
    const key = Object.keys(replies).sort((a, b) => b.length - a.length).find((k) => u.startsWith(k));
    return new Response(JSON.stringify(key ? replies[key] : {}), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

const pair = (f: number, b: number) => ({ fund: f, benchmark: b, excess: f - b });
const DRAFT = { month: recentMonths(new Date())[0], month_end: '', month_complete: true, status: 'draft', fund: 'Moriah', currency: 'USD',
  label: 'Simulated / paper results — not a fund track record', months_of_record: 3,
  performance: { month: pair(0.012, 0.008), ytd: pair(0.03, 0.02), one_year: { fund: null, benchmark: null, excess: null }, since_inception: pair(0.03, 0.02) },
  benchmark: { code: 'SPY', label: 'S&P 500', error: null }, commentary: null, issued_months: [] };

it('sets the page theme, replacing any earlier one', () => {
  expect(withTheme('<!doctype html><html lang="en"><body>x</body></html>', 'dark')).toContain('<html lang="en" data-theme="dark">');
  expect(withTheme('<html lang="en" data-theme="dark"><body></body></html>', 'light')).toContain('<html lang="en" data-theme="light">');
  expect(withTheme('<html><body></body></html>', 'dark')).toContain('<html data-theme="dark">');
});

it('lists the last twelve months, newest first', () => {
  expect(recentMonths(new Date(Date.UTC(2026, 0, 15)), 3)).toEqual(['2025-12', '2025-11', '2025-10']);
});

it('shows the draft, its figures and the page; saving commentary then issuing', async () => {
  replies = { '/api/v1/factsheet': DRAFT };
  await act(async () => root.render(<FactsheetSection />));
  await flush();
  const t = host.textContent ?? '';
  expect(t).toContain('Draft — not approved, not for distribution');
  expect(t).toContain('+1.20%');
  expect(t).toContain('SPY +0.80%');
  expect(t).toContain('not a fund track record — printed on every factsheet');
  const doc = (host.querySelector('iframe') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
  expect(doc).toContain('PAGE');
  expect(doc).toMatch(/<html lang="en" data-theme="(light|dark)">/);            // the app's theme is passed in
  expect(btn('Approve and issue').disabled).toBe(true);                    // no commentary yet
  const ta = host.querySelector('textarea[aria-label="Commentary"]') as HTMLTextAreaElement;
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(ta, 'The fund gained on technology longs while the energy short cost a little.');
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  await act(async () => { btn('Save commentary').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/factsheet/commentary' && m === 'POST')?.[2]).toMatchObject({ month: DRAFT.month });
  replies = { '/api/v1/factsheet': { ...DRAFT, commentary: { month: DRAFT.month, text: 'x'.repeat(50), author: 'ana', updated_at: '2026-11-02', approved_by: null, approved_at: null } } };
  await act(async () => { root.render(<FactsheetSection key="2" />); });
  await flush();
  expect(btn('Approve and issue').disabled).toBe(false);
  await act(async () => { btn('Approve and issue').click(); });
  await flush();
  expect(calls.some(([u, m]) => u === '/api/v1/factsheet/issue' && m === 'POST')).toBe(true);
});

it('an issued factsheet is read-only', async () => {
  replies = { '/api/v1/factsheet': { ...DRAFT, status: 'issued', issued_at: '2026-11-03T10:00:00', issued_by: 'cco',
    commentary: { month: DRAFT.month, text: 'x'.repeat(50), author: 'ana', updated_at: '2026-11-02', approved_by: 'cco', approved_at: '2026-11-03' } } };
  await act(async () => root.render(<FactsheetSection />));
  await flush();
  expect(host.textContent).toContain('Issued 2026-11-03 by cco');
  expect((host.querySelector('textarea[aria-label="Commentary"]') as HTMLTextAreaElement).disabled).toBe(true);
  expect(btn('Approve and issue')).toBeUndefined();
  expect(btn('Save commentary')).toBeUndefined();
});
