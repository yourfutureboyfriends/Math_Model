import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { usePollWhile } from './usePollWhile';

function Probe({ active, running, load }: { active: boolean; running: boolean; load: () => void }) { usePollWhile(active, running, load, 1000, 4000); return null; }
let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); host = document.createElement('div'); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); vi.useRealTimers(); vi.unstubAllGlobals(); });

it('polls steadily while running and backs off while only waiting for data', () => {
  const load = vi.fn();
  act(() => root.render(<Probe active running load={load} />));
  act(() => { vi.advanceTimersByTime(5000); });
  expect(load).toHaveBeenCalledTimes(5);                       // every second while a run is in progress
  load.mockClear();
  act(() => root.render(<Probe active running={false} load={load} />));
  act(() => { vi.advanceTimersByTime(20000); });
  expect(load.mock.calls.length).toBeLessThanOrEqual(6);       // 1 s, 1.6 s, 2.6 s, then capped at 4 s
  load.mockClear();
  act(() => root.render(<Probe active={false} running={false} load={load} />));
  act(() => { vi.advanceTimersByTime(20000); });
  expect(load).not.toHaveBeenCalled();
});
