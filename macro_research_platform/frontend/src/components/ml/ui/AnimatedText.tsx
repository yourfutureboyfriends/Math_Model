/** A value that counts to its new number when it changes (first number in the string only; 0.6 s, ease-out). Text
 *  without a number, the first render and reduced motion show the value as it is. */
import { useEffect, useRef, useState } from 'react';
import { easeOutCubic, formatLike, splitNumber } from './countUp';

const reduced = () => typeof window !== 'undefined' && (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  || document.documentElement.classList.contains('terminal-reduce-motion'));

export function AnimatedText({ value, duration = 600 }: { value: string; duration?: number }) {
  const [shown, setShown] = useState(value);
  const prev = useRef<number | null>(null);
  useEffect(() => {
    const to = splitNumber(value);
    const from = prev.current;
    prev.current = to?.value ?? null;
    if (!to || from == null || from === to.value || reduced()) { setShown(value); return; }
    const minus = value.includes('−') ? '−' : '-';
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / duration);
      setShown(k >= 1 ? value : formatLike(to, from + (to.value - from) * easeOutCubic(k), minus));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, duration]);
  return <>{shown}</>;
}
