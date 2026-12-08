/**
 * Scroll to a dashboard panel and keep it in place while the page settles.
 *
 * Panels mount lazily (WhenNear) and off-screen panels use content-visibility:auto, so the panels between here
 * and the target change height while a scroll is in flight. A single smooth scrollIntoView therefore often ended
 * on a different panel (seen live: Quant → "Signal Performance" landed on Model Agreement on the first click).
 * This scrolls without animation, then keeps re-aligning the target until the layout has been quiet for `quietMs`
 * (a panel above that finishes loading late — seen live after a backend restart, when Fund Overview grew to 1,139 px
 * two seconds after the click — no longer pushes the target away), with a hard stop at `maxMs`. It stops at once
 * when the reader scrolls, drags, touches or types.
 */
import { hasPlaceholderFor, revealNear } from '@/components/ui/WhenNear.lib';

let cancelPrevious: (() => void) | undefined;

export function scrollToPanel(id: string, { quietMs = 1500, maxMs = 10_000, stepMs = 120, tolerancePx = 8 } = {}): () => void {
  cancelPrevious?.();
  let stopped = false;
  let firstTop: number | null = null;
  const started = Date.now();
  let quietSince = started;
  let triedUnnamed = false;
  const events = ['wheel', 'touchstart', 'keydown', 'mousedown'] as const;
  const stop = () => {
    stopped = true;
    if (cancelPrevious === stop) cancelPrevious = undefined;
    clearInterval(timer);
    clearTimeout(cap);
    events.forEach((e) => window.removeEventListener(e, stop));
  };
  const align = () => {
    if (stopped) return;
    const el = document.getElementById(id);
    if (!el || el.closest('[hidden]')) {
      if (!el && !triedUnnamed && Date.now() - started >= 400 && !hasPlaceholderFor(id)) {
        triedUnnamed = true;
        revealNear('*');
      } else revealNear(id);
      quietSince = Date.now();
      return;
    }            // not mounted yet: keep waiting (until maxMs)
    if (firstTop == null) { el.scrollIntoView({ block: 'start' }); firstTop = el.getBoundingClientRect().top; quietSince = Date.now(); return; }
    if (Math.abs(el.getBoundingClientRect().top - firstTop) > tolerancePx) { el.scrollIntoView({ block: 'start' }); quietSince = Date.now(); return; }
    if (Date.now() - quietSince >= quietMs) stop();          // settled
  };
  events.forEach((e) => window.addEventListener(e, stop, { passive: true }));
  const timer = setInterval(align, stepMs);
  const cap = setTimeout(stop, maxMs);
  cancelPrevious = stop;
  align();
  return stop;
}
