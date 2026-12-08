// Whether the viewport is phone-narrow. Listens to BOTH the media query's change event and window resize: some
// environments (device emulation, embedded panes, older WebKit) resize the window without firing the media-query
// change, which left a desktop-width sidebar docked over a 375 px page.
import { useEffect, useState } from 'react';

export const NARROW_QUERY = '(max-width: 767px)';

export function isNarrow(): boolean {
  if (typeof window === 'undefined') return false;
  const mq = window.matchMedia?.(NARROW_QUERY);
  return mq ? mq.matches : window.innerWidth <= 767;
}

export function useNarrowViewport(onChange?: (narrow: boolean) => void): boolean {
  const [narrow, setNarrow] = useState(isNarrow);
  useEffect(() => {
    let last = isNarrow();
    const check = () => {
      const now = isNarrow();
      if (now !== last) { last = now; setNarrow(now); onChange?.(now); }
    };
    // A resize can be reported before the new width is visible to matchMedia (seen under device emulation), so
    // re-check on the next frame and once more shortly after.
    const timers: ReturnType<typeof setTimeout>[] = [];
    const settle = () => { check(); requestAnimationFrame(check); timers.push(setTimeout(check, 150)); };
    const mq = window.matchMedia?.(NARROW_QUERY);
    mq?.addEventListener?.('change', settle);
    window.addEventListener('resize', settle);
    check();
    return () => { mq?.removeEventListener?.('change', settle); window.removeEventListener('resize', settle); timers.forEach(clearTimeout); };
  }, [onChange]);
  return narrow;
}
