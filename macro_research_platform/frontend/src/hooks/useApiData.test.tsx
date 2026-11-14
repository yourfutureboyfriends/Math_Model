// Failure states of the dashboard's standard data hook (Macro / Trading / Quant panels).
import { act } from 'react';
import { type Root, createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useApiData } from './useApiData';

let host: HTMLDivElement, root: Root;
const res = (data: unknown, status = 200) => ({ ok: status < 400, status, statusText: '', json: async () => data });
const badJson = () => ({ ok: true, status: 200, statusText: '', json: async () => { throw new SyntaxError('Unexpected token <'); } });
let seen: ReturnType<typeof useApiData<{ v: number }>>;
function Probe({ url, refreshMs = 0 }: { url: string; refreshMs?: number }) {
  seen = useApiData<{ v: number }>(url, [], { refreshMs });
  return <output>{seen.loading ? 'loading' : seen.error ? `error:${seen.error.message}` : seen.data ? `v=${seen.data.v}` : 'empty'}</output>;
}
const out = () => host.querySelector('output')!.textContent;
const tick = async (ms: number) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.useRealTimers(); vi.unstubAllGlobals(); });

it('shows loading, then the data', async () => {
  let resolve!: (r: unknown) => void;
  vi.stubGlobal('fetch', vi.fn(() => new Promise((r) => { resolve = r; })));
  await act(async () => root.render(<Probe url="/a" />));
  expect(out()).toBe('loading');
  await act(async () => resolve(res({ v: 1 })));
  expect(out()).toBe('v=1');
  expect(seen.updatedAt).not.toBeNull();
});

it.each([[401, 'Authentication required'], [403, 'Role cannot do this'], [429, 'Too many requests']])(
  'HTTP %i is final: reported at once with the reason, never retried', async (status, detail) => {
    const f = vi.fn().mockResolvedValue(res({ detail }, status));
    vi.stubGlobal('fetch', f);
    await act(async () => root.render(<Probe url="/b" />));
    expect(out()).toBe(`error:HTTP ${status}: ${detail}`);
    await tick(120_000);
    expect(f).toHaveBeenCalledTimes(1);
  });

it('a 5xx retries with backoff, says why after the second failure, and recovers', async () => {
  const f = vi.fn()
    .mockResolvedValueOnce(res({ detail: 'busy' }, 503))
    .mockResolvedValueOnce(res({ detail: 'busy' }, 503))
    .mockResolvedValue(res({ v: 7 }));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<Probe url="/c" />));
  expect(out()).toBe('loading');                                 // the first failure retries quietly
  await tick(2000);
  expect(out()).toMatch(/^error:HTTP 503: busy — retrying automatically \(attempt 3 of 6\)$/);
  await tick(4000);
  expect(out()).toBe('v=7');
  expect(seen.error).toBeNull();
});

it('gives up after a bounded number of attempts and never spins forever', async () => {
  const f = vi.fn().mockResolvedValue(res({ detail: 'down' }, 502));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<Probe url="/d" />));
  await tick(2000 + 4000 + 8000 + 16000 + 30000);
  expect(f).toHaveBeenCalledTimes(6);
  expect(out()).toBe('error:HTTP 502: down');
  expect(seen.loading).toBe(false);
});

it('a malformed body is reported as invalid, not retried, and not shown as data', async () => {
  const f = vi.fn().mockResolvedValue(badJson());
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<Probe url="/e" />));
  expect(out()).toMatch(/Invalid response from the server \(HTTP 200, not JSON\)/);
  await tick(60_000);
  expect(f).toHaveBeenCalledTimes(1);
  expect(seen.data).toBeNull();
});

it('a hung request times out with a reason instead of an endless spinner', async () => {
  vi.stubGlobal('fetch', vi.fn((_u: string, init: RequestInit) => new Promise((_r, reject) => {
    init.signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
  })));
  await act(async () => root.render(<Probe url="/f" />));
  await tick(12_000 + 2000 + 12_000);
  expect(out()).toMatch(/Request timed out after 12s — retrying automatically/);
});

it('navigating away aborts the request and leaves no late update', async () => {
  let signal!: AbortSignal;
  vi.stubGlobal('fetch', vi.fn((_u: string, init: RequestInit) => { signal = init.signal!; return new Promise(() => {}); }));
  await act(async () => root.render(<Probe url="/g" />));
  act(() => root.unmount());
  expect(signal.aborted).toBe(true);
  root = createRoot(host);
});

it('a failed background refresh keeps the last good data and marks it stale', async () => {
  const f = vi.fn().mockResolvedValueOnce(res({ v: 1 })).mockResolvedValueOnce(res({ detail: 'x' }, 500)).mockResolvedValue(res({ v: 2 }));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<Probe url="/h" refreshMs={1000} />));
  await tick(1000);
  expect(out()).toBe('v=1');
  expect(seen.refreshError?.message).toBe('HTTP 500: x');
  await tick(1000);
  expect(out()).toBe('v=2');
  expect(seen.refreshError).toBeNull();
});
