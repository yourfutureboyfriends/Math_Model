import { describe, expect, it } from 'vitest';
import { LEGACY_BACKUP, LEGACY_KEY, dismissLegacy, draftKey, importLegacy, isUnsaved, legacyOffer, loadDraft, saveDraft, scopeKey } from './drafts.lib';
import { JobWaitError, waitForJob } from './jobs.lib';

function mem() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k), m };
}

describe('account-scoped drafts', () => {
  it('never assigns the legacy shared draft automatically; import is explicit and per account', () => {
    const s = mem();
    s.setItem(LEGACY_KEY, JSON.stringify({ code: 'print(1)', name: 'Old', id: 4 }));
    expect(loadDraft(scopeKey('alice'), s).draft).toBeNull();                   // not silently given to alice
    expect(legacyOffer(scopeKey('alice'), s)).toEqual({ key: LEGACY_KEY, name: 'Old', chars: 8 });
    dismissLegacy(scopeKey('bob'), s);                                         // bob: not mine
    expect(legacyOffer(scopeKey('bob'), s)).toBeNull();
    const d = importLegacy(scopeKey('alice'), LEGACY_KEY, s);
    expect(d?.code).toBe('print(1)');
    expect(loadDraft(scopeKey('alice'), s).draft?.code).toBe('print(1)');
    expect(s.getItem(LEGACY_KEY)).not.toBeNull();                               // the legacy copy is preserved
    expect(legacyOffer(scopeKey('alice'), s)).toBeNull();
    expect(loadDraft(scopeKey('carol'), s).draft).toBeNull();
    expect(legacyOffer(scopeKey('carol'), s)?.name).toBe('Old');                // still offered, not imported
  });

  it('offers a backup left by the earlier automatic migration', () => {
    const s = mem();
    s.setItem(LEGACY_BACKUP, JSON.stringify({ code: 'x=1', name: 'Backup' }));
    expect(legacyOffer(scopeKey('dave'), s)?.key).toBe(LEGACY_BACKUP);
  });

  it('logout and account switching keep each account to its own draft', () => {
    const s = mem();
    saveDraft(scopeKey('alice'), { code: 'alice code', name: 'A', id: null }, s);
    // alice logs out, bob signs in on the same browser
    expect(loadDraft(scopeKey('bob'), s).draft).toBeNull();
    saveDraft(scopeKey('bob'), { code: 'bob code', name: 'B', id: null }, s);
    expect(loadDraft(scopeKey('alice'), s).draft?.code).toBe('alice code');     // preserved for alice
    expect(loadDraft(scopeKey('bob'), s).draft?.code).toBe('bob code');
    expect(loadDraft(scopeKey(null), s).draft).toBeNull();                      // signed out
  });

  it('keeps accounts and funds apart', () => {
    const s = mem();
    saveDraft(scopeKey('alice', 'main'), { code: 'a', name: 'A', id: null }, s);
    saveDraft(scopeKey('alice', 'bifs'), { code: 'b', name: 'B', id: null }, s);
    expect(loadDraft(scopeKey('alice', 'main'), s).draft?.code).toBe('a');
    expect(loadDraft(scopeKey('alice', 'bifs'), s).draft?.code).toBe('b');
    expect(s.m.has(draftKey(scopeKey('alice', 'main')))).toBe(true);
  });

  it('reports unavailable storage instead of pretending to save', () => {
    const broken = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('quota'); }, removeItem: () => {} };
    expect(saveDraft('x', { code: 'c', name: '', id: null }, broken)).toBe(false);
    expect(loadDraft('x', broken).draft).toBeNull();
  });

  it('tracks unsaved changes against the last saved code', () => {
    expect(isUnsaved({ code: 'x', savedCode: 'x' })).toBe(false);
    expect(isUnsaved({ code: 'y', savedCode: 'x' })).toBe(true);
    expect(isUnsaved({ code: 'y', savedCode: null })).toBe(true);
  });
});

describe('waitForJob', () => {
  it('retries transient failures and returns the finished job', async () => {
    let n = 0;
    const j = await waitForJob('a', async () => { n += 1; if (n === 1) throw new Error('net'); return n < 3 ? { id: 'a', state: 'running' } : { id: 'a', state: 'done', result: 1 }; }, { intervalMs: 1 });
    expect(j.result).toBe(1);
  });

  it('gives up after repeated failures with an actionable message', async () => {
    await expect(waitForJob('a', async () => { throw new Error('down'); }, { intervalMs: 1, maxConsecutiveErrors: 2 }))
      .rejects.toMatchObject({ kind: 'unreachable' });
  });

  it('is bounded and abortable', async () => {
    let t = 0;
    await expect(waitForJob('a', async () => ({ id: 'a', state: 'running' }), { intervalMs: 1, timeoutMs: 5, now: () => (t += 10) }))
      .rejects.toMatchObject({ kind: 'timeout' });
    const ac = new AbortController();
    const p = waitForJob('a', async () => ({ id: 'a', state: 'running' }), { intervalMs: 1000, signal: ac.signal });
    ac.abort();
    await expect(p).rejects.toBeInstanceOf(JobWaitError);
  });

  it('distinguishes cancelled and interrupted jobs', async () => {
    await expect(waitForJob('a', async () => ({ id: 'a', state: 'cancelled' }))).rejects.toMatchObject({ kind: 'cancelled' });
    await expect(waitForJob('a', async () => ({ id: 'a', state: 'interrupted', message: 'worker stopped' }))).rejects.toMatchObject({ kind: 'interrupted' });
  });
});
