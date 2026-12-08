// Identical GETs in flight at the same moment share one request (the fetch wrapper in AuthContext); writes and
// cancellable requests never do.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const sent: string[] = [];
beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); sent.length = 0;
  sessionStorage.setItem('macro_session', JSON.stringify({ token: 'not-a-jwt', user: { username: 'ana', role: 'analyst' } }));
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    sent.push(`${init?.method ?? 'GET'} ${input}`);
    await new Promise((r) => setTimeout(r, 5));
    return new Response(JSON.stringify({ n: sent.length }), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); sessionStorage.clear(); });

async function signedIn() {
  const { AuthProvider } = await import('./AuthContext');           // installs the wrapper around the stubbed fetch
  await act(async () => root.render(<AuthProvider><div /></AuthProvider>));
}

it('two identical reads at once make one request; each caller reads its own copy', async () => {
  await signedIn();
  const [a, b] = await Promise.all([window.fetch('/api/v1/desk/account'), window.fetch('/api/v1/desk/account')]);
  expect(sent).toEqual(['GET /api/v1/desk/account']);
  expect(await a.json()).toEqual({ n: 1 });
  expect(await b.json()).toEqual({ n: 1 });                        // both bodies readable
  await window.fetch('/api/v1/desk/account');                       // a later read is a new request
  expect(sent).toHaveLength(2);
});

it('writes, cancellable reads and different URLs are never shared', async () => {
  await signedIn();
  await Promise.all([window.fetch('/api/v1/x', { method: 'POST' }), window.fetch('/api/v1/x', { method: 'POST' })]);
  const c = new AbortController();
  await Promise.all([window.fetch('/api/v1/y', { signal: c.signal }), window.fetch('/api/v1/y')]);
  await Promise.all([window.fetch('/api/v1/z?a=1'), window.fetch('/api/v1/z?a=2')]);
  expect(sent).toEqual(['POST /api/v1/x', 'POST /api/v1/x', 'GET /api/v1/y', 'GET /api/v1/y', 'GET /api/v1/z?a=1', 'GET /api/v1/z?a=2']);
});
