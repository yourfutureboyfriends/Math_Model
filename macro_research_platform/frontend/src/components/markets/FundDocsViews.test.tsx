import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { FundDocsPanel } from './FundDocsViews';
import { fileProblem, sizeText } from './FundDocsViews.lib';

it('file checks and sizes', () => {
  const types = ['.pdf', '.docx', '.txt'];
  expect(fileProblem({ name: 'memo.PDF', size: 10 }, types, 15)).toBeNull();
  expect(fileProblem({ name: 'a.exe', size: 10 }, types, 15)).toMatch('not .exe');
  expect(fileProblem({ name: 'big.pdf', size: 16 * 1024 * 1024 }, types, 15)).toMatch('15 MB');
  expect(fileProblem({ name: 'e.txt', size: 0 }, types, 15)).toMatch('empty');
  expect([sizeText(900), sizeText(2048), sizeText(3.25 * 1024 * 1024)]).toEqual(['900 B', '2 KB', '3.3 MB']);
});

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: { url: string; method: string; body?: unknown }[] = [];
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('confirm', () => true);
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push({ url, method, body: init?.body });
    const json = method === 'POST' ? { id: 2, name: 'memo.pdf', passages: 14, empty_pages: 1 }
      : url.includes('/search') ? { passages: [{ document: 'IC memo.pdf', doc_id: 1, page: 3, uploaded_by: 'pm', uploaded: '2026-11-24', text: 'Toyota margins recover.' }] }
        : method === 'DELETE' ? { deleted: 1 }
          : { documents: [{ id: 1, name: 'IC memo.pdf', kind: 'pdf', bytes: 2048, pages: 12, words: 4000, uploaded_by: 'pm', uploaded_at: '2026-11-24T10:00:00+00:00', note: '', empty_pages: 0, passages: 30 }],
            max_mb: 15, types: ['.pdf', '.docx', '.txt'] };
    return new Response(JSON.stringify(json), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('lists, uploads as a form, searches and deletes', async () => {
  await act(async () => root.render(<FundDocsPanel />));
  await flush();
  expect(host.textContent).toContain('IC memo.pdf');
  expect(host.textContent).toContain('12 pp · 2 KB · pm · 2026-11-24');
  const input = host.querySelector('input[type="file"]') as HTMLInputElement;
  const f = new File(['%PDF-1.4'], 'memo.pdf', { type: 'application/pdf' });
  Object.defineProperty(input, 'files', { value: [f] });
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
  await flush();
  const post = calls.find((c) => c.method === 'POST')!;
  expect(post.url).toBe('/api/v1/fund-docs');
  expect((post.body as FormData).get('file')).toBeInstanceOf(File);
  expect(host.textContent).toContain('Added memo.pdf: 14 passages (1 pages had no text — scans need OCR).');
  const box = host.querySelector('input[aria-label="Search the fund\'s documents"]') as HTMLInputElement;
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(box, 'toyota'); box.dispatchEvent(new Event('input', { bubbles: true })); });
  await act(async () => { (box.form!.querySelector('button[type="submit"]') as HTMLButtonElement).click(); });
  await flush();
  expect(host.textContent).toContain('IC memo.pdf, p. 3');
  await act(async () => { (host.querySelector('button[aria-label="Delete IC memo.pdf"]') as HTMLButtonElement).click(); });
  await flush();
  expect(calls.some((c) => c.method === 'DELETE' && c.url === '/api/v1/fund-docs/1')).toBe(true);
});
