import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { RegimeEvidence } from './RegimeEvidence';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); vi.unstubAllGlobals(); });

it('shows the moved inputs and the per-call hit rate, flagging sub-50% records', () => {
  act(() => root.render(<RegimeEvidence current="Reflation"
    drivers={{ since: '2026-10-24', days: 21, inputs: [{ input: 'growth', now: 0.65, then: 0.45, change: 0.2, crossed: [0.5, 0.6] }] }}
    record={{ horizon_days: 63, window: ['2023-11-01', '2026-11-20'], rule: 'r', by_regime: {
      Reflation: { days_scored: 300, episodes: 4, hit_rate: 0.62, mean_forward_return: 0.031, side: 'growth up' },
      Slowdown: { days_scored: 120, episodes: 3, hit_rate: 0.41, mean_forward_return: 0.02, side: 'growth down' } } }} />));
  expect(host.textContent).toContain('crossed 0.5, 0.6');
  const slow = Array.from(host.querySelectorAll('tr')).find((tr) => tr.textContent?.includes('Slowdown'));
  expect(slow?.querySelector('.text-red')).toBeTruthy();
  expect(host.textContent).toContain('300 / 4');
});

it('renders nothing without evidence', () => {
  act(() => root.render(<RegimeEvidence current="x" />));
  expect(host.innerHTML).toBe('');
});
