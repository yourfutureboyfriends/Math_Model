import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ExcelView } from './ExcelViews';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: { url: string; method: string }[] = [];
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('confirm', () => true);
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push({ url, method });
    const json = method === 'POST' ? { id: 2, key: 'mt_secret_shown_once', fund: 'main', name: 'Excel on my Mac' }
      : method === 'DELETE' ? { revoked: 1 }
        : { keys: [{ id: 1, fund: 'main', name: 'Old', shown: 'mt_abc123…', created_at: '2026-11-01T00:00:00+00:00', last_used_at: null, revoked_at: null }] };
    return new Response(JSON.stringify(json), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('creates a key shown once, lists keys, revokes, and shows the setup', async () => {
  await act(async () => root.render(<ExcelView />));
  await flush();
  expect(host.textContent).toContain('mt_abc123…');
  expect(host.textContent).toContain('office-addin-dev-certs install');
  await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Create key')) as HTMLButtonElement).click(); });
  await flush();
  expect(host.textContent).toContain('mt_secret_shown_once');
  expect(host.textContent).toContain("Copy this key now");
  await act(async () => { (host.querySelector('button[aria-label="Revoke Old"]') as HTMLButtonElement).click(); });
  await flush();
  expect(calls.some((c) => c.method === 'DELETE' && c.url === '/api/v1/xl-keys/1')).toBe(true);
});
