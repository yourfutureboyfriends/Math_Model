import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { useNarrowViewport } from './useNarrowViewport';

afterEach(() => { vi.unstubAllGlobals(); });

it('follows a window resize even when the media query fires no change event', () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  let width = 1024;
  vi.stubGlobal('matchMedia', (q: string) => ({ get matches() { return width <= 767; }, media: q,
    addEventListener: () => {}, removeEventListener: () => {} }));
  const seen: boolean[] = [];
  const onChange = vi.fn();
  function Probe() { seen.push(useNarrowViewport(onChange)); return null; }
  const host = document.createElement('div');
  const root = createRoot(host);
  act(() => root.render(<Probe />));
  expect(seen[seen.length - 1]).toBe(false);
  act(() => { width = 375; window.dispatchEvent(new Event('resize')); });
  expect(seen[seen.length - 1]).toBe(true);
  expect(onChange).toHaveBeenCalledWith(true);
  act(() => { width = 1280; window.dispatchEvent(new Event('resize')); });
  expect(seen[seen.length - 1]).toBe(false);
  act(() => root.unmount());
});
