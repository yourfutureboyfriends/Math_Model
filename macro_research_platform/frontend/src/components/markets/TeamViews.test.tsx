import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { DeskView, TeamThreads } from './TeamViews';
import { insertMention, mentionQuery, splitMentions, targetHash } from './TeamViews.lib';

const note = (o: object) => ({ target: 'AAPL', parent_id: null, author: 'pm', text: '', created_at: '2026-11-24T10:00:00+00:00', edited_at: null,
  deleted: false, resolved_at: null, resolved_by: null, mine: false, edits: 0, ...o });
const calls: { url: string; method: string; body?: unknown }[] = [];
let routes: Record<string, unknown> = {};

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); calls.length = 0;
  routes = {
    '/api/v1/team/members': { members: ['analyst', 'pm', 'risk'] },
    '/api/v1/team/notes?target=AAPL': { threads: [
      { ...note({ id: 1, author: 'analyst', text: 'Margins look stretched @pm', mine: true, edited_at: '2026-11-24T10:05:00+00:00', edits: 1 }),
        replies: [note({ id: 2, parent_id: 1, text: 'Agree — check the 10-Q' })] },
      { ...note({ id: 3, text: 'Old question', resolved_at: '2026-11-23T10:00:00+00:00', resolved_by: 'risk' }), replies: [] }] },
    '/api/v1/team/inbox': { unread: 1, items: [{ id: 9, kind: 'mention', created_at: '2026-11-24T10:00:00+00:00', read_at: null, note_id: 4,
      target: 'mkt:BRV', parent_id: null, author: 'analyst', text: 'Check the old 2036 bond @pm' }] },
    '/api/v1/team/feed?limit=60': { notes: [note({ id: 4, target: 'mkt:BRV', author: 'analyst', text: 'Check the old 2036 bond @pm' })] },
    '/api/v1/team/notes?target=desk': { threads: [] },
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(init.body as string) : undefined });
    return { ok: true, status: 200, json: async () => routes[url] ?? { ok: true } };
  }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it('mention helpers', () => {
  expect(splitMentions('ask @pm and @nobody', ['pm'])).toEqual([{ text: 'ask ', mention: false }, { text: '@pm', mention: true }, { text: ' and @nobody', mention: false }]);
  expect(mentionQuery('hello @an', 9)).toBe('an');
  expect(mentionQuery('email a@b', 9)).toBeNull();
  expect(insertMention('hi @an there', 6, 'analyst')).toEqual({ text: 'hi @analyst  there', cursor: 12 });
  expect(targetHash('AAPL')).toBe('#mkt/des/AAPL');
  expect(targetHash('mkt:BRV')).toBe('#mkt/brv');
  expect(targetHash('desk')).toBeNull();
});

it('threads show replies, mentions, edits and hide resolved threads until asked; a reply posts with its parent', async () => {
  await act(async () => root.render(<TeamThreads target="AAPL" />));
  await flush();
  expect(host.textContent).toContain('Margins look stretched');
  expect(host.querySelector('span.text-bloomberg.font-semibold')?.textContent).toBe('@pm');
  expect(host.textContent).toContain('(edited)');
  expect(host.textContent).toContain('Agree — check the 10-Q');
  expect(host.textContent).not.toContain('Old question');
  await act(async () => { Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Show 1 resolved')!.click(); });
  expect(host.textContent).toContain('resolved by risk');
  await act(async () => { Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Reply')!.click(); });
  const box = host.querySelector('textarea[aria-label="Reply to analyst…"]') as HTMLTextAreaElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, 'Will do');
    box.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => { (box.form!.querySelector('button:not([type])') as HTMLButtonElement).click(); });
  await flush();
  expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ target: 'AAPL', text: 'Will do', parent_id: 1 });
  expect(host.querySelectorAll('button[aria-label="Edit note"]')).toHaveLength(1);     // only my own note
});

it('the desk shows the inbox with a link to where the mention was, and marks it read', async () => {
  await act(async () => root.render(<DeskView />));
  await flush();
  expect(host.textContent).toContain('Inbox · 1 unread');
  const link = host.querySelector('a[href="#mkt/brv"]');
  expect(link?.textContent).toBe('BRV screen');
  await act(async () => { Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Mark read')!.click(); });
  expect(calls.find((c) => c.url === '/api/v1/team/inbox/read')?.body).toEqual({ ids: [9] });
});
