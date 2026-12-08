import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { BookLimits } from './BookLimits';
import { fromDraft, splitByBook, toDraft } from './BookLimits.lib';

it('percent boxes round-trip, validate, and rows split into firm and books', () => {
  const d = toDraft({ gross_exposure: { soft: 0.5, hard: 0.7 } }, ['gross_exposure', 'top5']);
  expect(d).toEqual({ gross_exposure: { soft: '50', hard: '70' }, top5: { soft: '', hard: '' } });
  expect(fromDraft(d)).toEqual({ body: { gross_exposure: { soft: 0.5, hard: 0.7 } }, error: null });
  expect(fromDraft({ top5: { soft: '30', hard: '' } }).error).toMatch('both');
  expect(fromDraft({ top5: { soft: '40', hard: '30' } }).error).toMatch('soft ≤ hard');
  const s = splitByBook([{ metric: 'a' }, { metric: 'b', book: 'Macro' }, { metric: 'c', book: 'Credit' }]);
  expect(s.firm.map((r) => r.metric)).toEqual(['a']);
  expect(s.books.map(([b]) => b)).toEqual(['Credit', 'Macro']);
});

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: { url: string; method: string; body?: unknown }[] = [];
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push({ url, method, body: init?.body ? JSON.parse(init.body as string) : undefined });
    const json = method === 'PUT' ? { book: 'Equity L/S', limits: { single_name: { soft: 0.08, hard: 0.1 } } }
      : { limits: { Macro: { gross_exposure: { soft: 0.5, hard: 0.7 } } }, books: ['Equity L/S', 'Macro'], basis: 'Each book as % of NAV.',
        metrics: { gross_exposure: { label: 'Gross exposure', unit: '% NAV' }, single_name: { label: 'Largest single name', unit: '% NAV' } } };
    return new Response(JSON.stringify(json), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('edits one book and saves it as fractions of NAV', async () => {
  const saved = vi.fn();
  await act(async () => root.render(<BookLimits onSaved={saved} />));
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const sel = host.querySelector('select[aria-label="Book"]') as HTMLSelectElement;
  expect(Array.from(sel.options).map((o) => o.textContent)).toEqual(['Choose a book…', 'Equity L/S', 'Macro · limited']);
  await act(async () => { sel.value = 'Equity L/S'; sel.dispatchEvent(new Event('change', { bubbles: true })); });
  const set = async (label: string, v: string) => act(async () => {
    const el = host.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, v);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await set('Largest single name soft', '8'); await set('Largest single name hard', '10');
  await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Save Equity L/S') as HTMLButtonElement).click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const put = calls.find((c) => c.method === 'PUT')!;
  expect(put.url).toBe('/api/v1/risk/book-limits/Equity%20L%2FS');
  expect(put.body).toEqual({ single_name: { soft: 0.08, hard: 0.1 } });
  expect(host.textContent).toContain('Saved limits for Equity L/S.');
  expect(saved).toHaveBeenCalled();
});
