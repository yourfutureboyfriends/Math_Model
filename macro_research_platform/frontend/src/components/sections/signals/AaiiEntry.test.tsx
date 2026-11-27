import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AaiiEntry } from './AaiiEntry';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, unknown][] = [];
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.body ? JSON.parse(String(o.body)) : null]);
    return new Response(JSON.stringify({ saved: 1, weeks: 3 }), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

it('says the download is blocked and saves pasted weeks', async () => {
  await act(async () => root.render(<AaiiEntry blocked />));
  expect(host.textContent).toContain('aaii.com blocks automated downloads');
  await act(async () => { btn('Enter AAII weeks by hand').click(); });
  const ta = host.querySelector('textarea[aria-label="AAII weeks"]') as HTMLTextAreaElement;
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(ta, '11/26/2026 38.2% 30.1% 31.7%');
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  await act(async () => { btn('Save weeks').click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(calls[0]).toEqual(['/api/v1/sentiment/aaii/weeks', { paste: '11/26/2026 38.2% 30.1% 31.7%' }]);
  expect(host.textContent).toContain('Saved 1 week(s); 3 held.');
});
