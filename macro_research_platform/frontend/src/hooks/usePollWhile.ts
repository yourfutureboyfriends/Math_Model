import { useEffect, useRef } from 'react';

/**
 * Re-run `load` while `active`: every `baseMs` while work is `running`; otherwise (waiting for data that is not
 * available yet) with backoff — base, ×1.6 each time, capped at `maxMs` — so an unavailable panel does not poll
 * every few seconds for as long as the page is open. Skipped while the browser tab is hidden.
 */
export function usePollWhile(active: boolean, running: boolean, load: () => unknown, baseMs = 8000, maxMs = 60000) {
  const delay = useRef(baseMs);
  useEffect(() => {
    if (!active) { delay.current = baseMs; return; }
    let timer: ReturnType<typeof setTimeout>;
    let live = true;
    const tick = () => {
      timer = setTimeout(() => {
        if (!live) return;
        if (document.visibilityState === 'visible') void load();
        delay.current = running ? baseMs : Math.min(maxMs, Math.round(delay.current * 1.6));
        tick();
      }, delay.current);
    };
    tick();
    return () => { live = false; clearTimeout(timer); };
  }, [active, running, load, baseMs, maxMs]);
}
