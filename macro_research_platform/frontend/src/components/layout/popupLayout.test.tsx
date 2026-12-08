import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { isEditable, overlaps } from './popupLayout.lib';
import { refreshTeamUnread, setTeamUnread, useTeamUnread } from '@/lib/teamUnread';

it('overlap with a margin, and which elements count as typing', () => {
  const stack = { left: 600, top: 500, right: 940, bottom: 800 };
  expect(overlaps({ left: 100, top: 700, right: 595, bottom: 760 }, stack)).toBe(true);       // within 8px
  expect(overlaps({ left: 100, top: 700, right: 580, bottom: 760 }, stack)).toBe(false);
  expect(overlaps({ left: 700, top: 100, right: 900, bottom: 300 }, stack)).toBe(false);
  const el = (h: string) => { const d = document.createElement('div'); d.innerHTML = h; return d.firstElementChild; };
  expect(isEditable(el('<textarea></textarea>'))).toBe(true);
  expect(isEditable(el('<input type="text">'))).toBe(true);
  expect(isEditable(el('<input type="checkbox">'))).toBe(false);
  expect(isEditable(el('<button>Reply</button>'))).toBe(false);
  expect(isEditable(null)).toBe(false);
});

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); setTeamUnread(0); });

function Badge() { return <span>{useTeamUnread()}</span>; }

it('the team unread count is shared, refreshed on demand, and 0 when signed out', async () => {
  let unread = 3, status = 200;
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ unread }), { status })));
  await act(async () => root.render(<><Badge /><Badge /></>));
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(host.textContent).toBe('33');
  expect((fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.length).toBe(1);          // one poll for both badges
  unread = 0;
  await act(async () => { await refreshTeamUnread(); });
  expect(host.textContent).toBe('00');
  unread = 5; status = 401;
  await act(async () => { await refreshTeamUnread(); });
  expect(host.textContent).toBe('00');
  await act(async () => { setTeamUnread(2); });
  expect(host.textContent).toBe('22');
});
