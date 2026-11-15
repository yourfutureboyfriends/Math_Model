// Failure states of the ML workspace's loaders (useTask / useJSON over getJSON).
import { act } from 'react';
import { type Root, createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ML_REQUEST_TIMEOUT_MS, getJSON, useJSON, useTask } from './mlShared';

let host: HTMLDivElement, root: Root;
const res = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data });
const tick = async (ms: number) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };
beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.useRealTimers(); vi.unstubAllGlobals(); });

let task: ReturnType<typeof useTask>; let json: ReturnType<typeof useJSON>;
function TaskProbe() { task = useTask('recession_12m'); return null; }
function JsonProbe() { json = useJSON('/api/v1/ml/x'); return null; }

it('a denied task request is final and explains itself at once', async () => {
  const f = vi.fn().mockResolvedValue(res({ detail: 'Authentication required' }, 401));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<TaskProbe />));
  expect(task.d).toEqual({ available: false, reason: 'Authentication required — sign in again' });
  await tick(60_000);
  expect(f).toHaveBeenCalledTimes(1);
});

it('a server error retries a bounded number of times, then says why', async () => {
  const f = vi.fn().mockResolvedValue(res({ detail: 'busy' }, 503));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<TaskProbe />));
  expect(task.d).toBeUndefined();
  await tick(7 * 5000);
  expect(f).toHaveBeenCalledTimes(7);
  expect(task.d).toEqual({ available: false, reason: 'busy' });
});

it('a 403 on any ML endpoint is final', async () => {
  const f = vi.fn().mockResolvedValue(res({ detail: 'Role cannot do this' }, 403));
  vi.stubGlobal('fetch', f);
  await act(async () => root.render(<JsonProbe />));
  expect(json).toEqual({ error: 'Role cannot do this' });
  await tick(30_000);
  expect(f).toHaveBeenCalledTimes(1);
});

it('a hung request ends with a timeout reason', async () => {
  vi.stubGlobal('fetch', vi.fn((_u: string, init: RequestInit) => new Promise((_r, reject) => {
    init.signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
  })));
  const p = getJSON('/slow');
  const settled = expect(p).rejects.toThrow(`No answer from the server after ${ML_REQUEST_TIMEOUT_MS / 1000}s`);
  await vi.advanceTimersByTimeAsync(ML_REQUEST_TIMEOUT_MS);
  await settled;
});

it('a malformed body is final and never treated as data', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => { throw new SyntaxError('bad'); } }));
  await expect(getJSON('/x')).rejects.toMatchObject({ final: true, message: expect.stringMatching(/not JSON/) });
});
