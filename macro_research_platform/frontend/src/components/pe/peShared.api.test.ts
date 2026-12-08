import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError, PE_TIMEOUT_MS, api } from './peShared.lib';
const res = (status: number, body: string) => ({ ok: status < 400, status, text: async () => body }) as unknown as Response;
const hang = () => vi.fn((_u: string, init: RequestInit) => new Promise((_r, rej) => init.signal!.addEventListener('abort', () => rej(new DOMException('a', 'AbortError')))));
beforeEach(() => { vi.useFakeTimers(); }); afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it('a write that times out is reported as uncertain, not as failed, and is not retried', async () => {
  const f = hang(); vi.stubGlobal('fetch', f);
  const p = api('/api/v1/pe/opportunities', { name: 'x' }); const done = expect(p).rejects.toMatchObject({ uncertain: true, code: 'uncertain' });
  await vi.advanceTimersByTimeAsync(PE_TIMEOUT_MS + 10); await done; expect(f).toHaveBeenCalledTimes(1);
});
it('reads retry a bounded number of times on 5xx, then report the server reason', async () => {
  const f = vi.fn().mockResolvedValue(res(503, '{"detail":"busy"}')); vi.stubGlobal('fetch', f);
  const p = api('/api/v1/pe/registry/coverage'); const done = expect(p).rejects.toThrow('busy');
  await vi.advanceTimersByTimeAsync(5000); await done; expect(f).toHaveBeenCalledTimes(3);
});
it('a malformed success body is an error, never an empty object', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res(200, '<html>')));
  await expect(api('/x')).rejects.toMatchObject({ code: 'malformed_response' });
});
it('401, 403 and a provider refusal are final with useful messages', async () => {
  const f = vi.fn().mockResolvedValueOnce(res(401, '{"detail":"Authentication required"}')).mockResolvedValueOnce(res(403, '{"detail":"Role risk cannot do this"}'))
    .mockResolvedValueOnce(res(424, '{"detail":"Companies House refused the API key (401).","code":"credentials_rejected"}'));
  vi.stubGlobal('fetch', f);
  await expect(api('/a')).rejects.toThrow(/sign in again/);
  await expect(api('/b')).rejects.toThrow(/Your role cannot do this: Role risk/);
  const e = await api('/c').catch(x => x) as ApiError; expect(e.code).toBe('credentials_rejected'); expect(e.status).toBe(424);
  expect(f).toHaveBeenCalledTimes(3);
});
it('navigating away cancels the request without an error message', async () => {
  vi.stubGlobal('fetch', hang()); const ctl = new AbortController();
  const p = api('/slow', undefined, 'GET', { signal: ctl.signal }); ctl.abort();
  await expect(p).rejects.toMatchObject({ name: 'AbortError' });
});
