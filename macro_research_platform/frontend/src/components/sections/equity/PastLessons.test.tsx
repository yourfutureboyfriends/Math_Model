import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PastLessons } from './PastLessons';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
let reply: unknown = { post_mortems: [] };
const urls: string[] = [];
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); urls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (u: string) => { urls.push(u); return new Response(JSON.stringify(reply), { status: 200 }); }));
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.useRealTimers(); });
const settle = () => act(async () => { vi.advanceTimersByTime(500); await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });

it('shows earlier lessons on the name once typing stops', async () => {
  reply = { post_mortems: [{ pitch_id: 4, symbol: 'BRK.B', verdict_label: 'Right, for the wrong reasons (luck)', errors: ['catalyst'],
    lessons: ['Insurance float cycles matter more than buybacks'], author: 'ana', signed_off: '2026-11-20', signed_excess: 0.12 }] };
  await act(async () => root.render(<PastLessons symbol="brk-a" />));
  await settle();
  expect(urls).toEqual(['/api/v1/post-mortems/lessons?symbol=BRK-A']);
  const t = host.textContent ?? '';
  expect(t).toContain('Lessons from earlier pitches on BRK-A');
  expect(t).toContain('Insurance float cycles matter more than buybacks');
  expect(t).toContain('+12.0% against the benchmark');
});

it('shows nothing when there are none, and asks nothing for an empty symbol', async () => {
  reply = { post_mortems: [] };
  await act(async () => root.render(<PastLessons symbol="" />));
  await settle();
  expect(urls).toEqual([]);
  await act(async () => root.render(<PastLessons symbol="AAPL" />));
  await settle();
  expect(host.textContent).toBe('');
});
