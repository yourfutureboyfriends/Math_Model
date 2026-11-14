/**
 * Scroll to a dashboard panel and keep it in place while the page settles.
 *
 * Panels mount lazily (WhenNear) and off-screen panels use content-visibility:auto, so the panels between here
 * and the target change height while a scroll is in flight. A single smooth scrollIntoView therefore often ended
 * on a different panel (seen live: Quant → "Signal Performance" landed on Model Agreement on the first click).
 * This scrolls without animation, then re-aligns the target for a short settling period, and stops as soon as
 * the reader scrolls or types themselves.
 */
export function scrollToPanel(id: string, { settleMs = 1500, stepMs = 120, tolerancePx = 8 } = {}): () => void {
  let stopped = false;
  let firstTop: number | null = null;
  const stop = () => {
    stopped = true;
    window.removeEventListener('wheel', stop);
    window.removeEventListener('touchstart', stop);
    window.removeEventListener('keydown', stop);
  };
  const align = () => {
    const el = document.getElementById(id);
    if (!el || stopped) return;
    const top = el.getBoundingClientRect().top;
    if (firstTop == null) { el.scrollIntoView({ block: 'start' }); firstTop = el.getBoundingClientRect().top; return; }
    if (Math.abs(top - firstTop) > tolerancePx) el.scrollIntoView({ block: 'start' });
  };
  window.addEventListener('wheel', stop, { passive: true });
  window.addEventListener('touchstart', stop, { passive: true });
  window.addEventListener('keydown', stop);
  align();
  const timer = setInterval(align, stepMs);
  setTimeout(() => { clearInterval(timer); stop(); }, settleMs);
  return () => { clearInterval(timer); stop(); };
}
