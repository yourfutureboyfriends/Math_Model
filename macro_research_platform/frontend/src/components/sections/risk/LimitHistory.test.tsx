import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const apiCall = vi.fn((..._a: unknown[]) => Promise.resolve({ events: [
  { id: 2, metric: 'var95_1d', label: 'VaR 95% 1-day', from_status: 'WARN', to_status: 'BREACH', value: 0.025, soft: 0.015, hard: 0.02,
    unit: '% NAV', nav: 1e6, source: 't', at: '2026-11-23T10:00:00+00:00', ack_by: null, ack_at: null, ack_note: null },
] }));
vi.mock('@/lib/http', () => ({ apiCall: (...a: unknown[]) => apiCall(...a) }));
let role = 'risk';
vi.mock('@/context/AuthContext.lib', () => ({ useAuth: () => ({ user: { username: 'r', role } }) }));

import { LimitHistory } from './LimitHistory';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); root = createRoot(host); apiCall.mockClear(); });
afterEach(() => { act(() => root.unmount()); vi.unstubAllGlobals(); });

it('lists transitions and lets a risk user acknowledge an open breach', async () => {
  await act(async () => { root.render(<LimitHistory />); });
  expect(host.textContent).toContain('WARN → BREACH');
  const b = Array.from(host.querySelectorAll('button')).find((x) => x.textContent === 'acknowledge');
  await act(async () => { b?.click(); });
  expect(apiCall).toHaveBeenCalledWith('/api/v1/risk/limits/events/2/ack', 'POST', { note: null });
});

it('shows an open breach without an acknowledge button for other roles', async () => {
  role = 'pm';
  await act(async () => { root.render(<LimitHistory />); });
  expect(host.textContent).toContain('open');
  expect(Array.from(host.querySelectorAll('button')).some((x) => x.textContent === 'acknowledge')).toBe(false);
});
