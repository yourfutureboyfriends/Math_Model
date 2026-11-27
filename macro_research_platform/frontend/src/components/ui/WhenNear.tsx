// Mounts its children only once they come within ~1.5 screens of the viewport, then keeps them mounted.
// The research dashboard has ~130 panels: mounting them all at once fires hundreds of requests through the browser's
// six connections per host, so the slow ones queue everything else (panels looked "disconnected"). Deferred, a panel
// asks for its data when you are about to see it. Printing or a missing IntersectionObserver mounts at once.
import { type ReactNode, useEffect, useRef, useState } from 'react';

export function WhenNear({ children, minHeight = 220, ids, label }: { children: ReactNode; minHeight?: number; ids?: string[]; label?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(() => typeof IntersectionObserver === 'undefined');
  useEffect(() => {
    if (near || !ref.current) return;
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) setNear(true); }, { rootMargin: '1400px 0px' });
    io.observe(ref.current);
    const onPrint = () => setNear(true);
    const onReveal = (e: Event) => {
      const id = (e as CustomEvent).detail;
      // '*' (a panel whose anchor lives inside another panel's component) wakes only placeholders on screen in this
      // workspace — never hidden ones: waking those mounted ~100 panels at once and jammed the browser's connections
      if (id === '*') { const el = ref.current; if (el?.offsetParent && !el.closest('[hidden]')) setNear(true); return; }
      if (ids?.includes(id) || ref.current?.closest('.terminal-section[id]')?.id === id) setNear(true);
    };
    window.addEventListener('beforeprint', onPrint);
    window.addEventListener('whennear:reveal', onReveal);
    return () => { io.disconnect(); window.removeEventListener('beforeprint', onPrint); window.removeEventListener('whennear:reveal', onReveal); };
  }, [near, ids]);
  if (near) return <>{children}</>;
  // A named placeholder: while scrolling, the reader sees which panel is about to load instead of an empty box.
  return (
    <div ref={ref} style={{ minHeight }} data-near-ids={ids?.join(' ')} className="when-near-placeholder" role="status"
      aria-label={label ? `${label} — loads as you scroll` : 'Panel loads as you scroll'}>
      {label && <div className="when-near-title">{label}</div>}
      <div className="when-near-lines" aria-hidden><span /><span /><span /></div>
    </div>
  );
}
