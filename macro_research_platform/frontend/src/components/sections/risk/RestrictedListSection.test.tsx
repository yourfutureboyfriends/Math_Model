import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { RestrictedListSection } from './RestrictedListSection';
import { splitSymbols } from './RestrictedList.lib';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const calls: [string, string, unknown][] = [];
let replies: Record<string, unknown> = {};
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string, o?: RequestInit) => {
    calls.push([u, o?.method ?? 'GET', o?.body ? JSON.parse(String(o.body)) : null]);
    const key = Object.keys(replies).find((k) => u.startsWith(k));
    return new Response(JSON.stringify(key ? replies[key] : {}), { status: 200 });
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;
const type = (el: HTMLInputElement | HTMLTextAreaElement, v: string) => {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, 'value')?.set?.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};

it('splits alias lists', () => {
  expect(splitSymbols('goog, brk.a ; GOOG  x')).toEqual(['GOOG', 'BRK.A', 'X']);
});

it('a member sees the restricted names without reasons, no watch list, and can check a symbol', async () => {
  replies = { '/api/v1/compliance/lists': { version: 4, compliance: false, restricted: [{ symbol: 'XOM', aliases: ['XOM.L'], since: '2026-11-20T10:00:00+00:00', expires_on: null }] },
    '/api/v1/compliance/check': { symbol: 'XOM', version: 4, restricted: true } };
  await act(async () => root.render(<RestrictedListSection />));
  await flush();
  const t = host.textContent ?? '';
  expect(t).toContain('list version 4');
  expect(t).toContain('XOM');
  expect(t).toContain('also XOM.L');
  expect(t).not.toContain('Watch list');
  expect(t).not.toContain('Add a name');
  type(host.querySelector('input[aria-label="Symbol to check"]') as HTMLInputElement, 'xom');
  await act(async () => { btn('Check').click(); });
  await flush();
  expect(calls.some(([u]) => u === '/api/v1/compliance/check?symbol=xom')).toBe(true);
  expect(host.textContent).toContain('XOM is restricted — no trading.');
});

it('compliance sees reasons and the watch list, adds a name, signs off a review', async () => {
  replies = { '/api/v1/compliance/lists': { version: 2, compliance: true, open_watch_reviews: 1, entries: [
    { id: 1, list: 'restricted', symbol: 'XOM', aliases: [], reason: 'wall-crossed', added_by: 'cco', added_at: '2026-11-20', expires_on: null, removed_at: null, active: true, held: 300 },
    { id: 2, list: 'watch', symbol: 'AAPL', aliases: [], reason: 'unusual flow', added_by: 'cco', added_at: '2026-11-21', expires_on: '2026-12-31', removed_at: null, active: true }] },
    '/api/v1/compliance/watch-reviews': { items: [{ id: 9, at: '2026-11-25T09:00:00', symbol: 'AAPL', order_id: 41, stage: 'created', quantity: 10, user: 'analyst', list_version: 2, listed: 'AAPL', reason: 'unusual flow' }] } };
  await act(async () => root.render(<RestrictedListSection />));
  await flush();
  const t = host.textContent ?? '';
  expect(t).toContain('wall-crossed');
  expect(t).toContain('held 300 (frozen)');
  expect(t).toContain('Watch list — confidential (1)');
  expect(t).toContain('order #41 created · buy 10 · analyst');
  type(host.querySelector('input[aria-label="Symbol"]') as HTMLInputElement, 'tsla');
  type(host.querySelector('textarea[aria-label="Reason"]') as HTMLTextAreaElement, 'MNPI');
  replies['/api/v1/compliance/lists'] = { ...(replies['/api/v1/compliance/lists'] as object) };
  await act(async () => { btn('Add to the restricted list').click(); });
  await flush();
  const post = calls.find(([u, m]) => u === '/api/v1/compliance/lists' && m === 'POST');
  expect(post?.[2]).toEqual({ list: 'restricted', symbol: 'tsla', reason: 'MNPI', aliases: [], expires_on: null });
  type(host.querySelector('input[aria-label="Review note for order 41"]') as HTMLInputElement, 'fine');
  await act(async () => { btn('Sign off').click(); });
  await flush();
  expect(calls.find(([u, m]) => u === '/api/v1/compliance/watch-reviews/9' && m === 'POST')?.[2]).toEqual({ note: 'fine' });
});
