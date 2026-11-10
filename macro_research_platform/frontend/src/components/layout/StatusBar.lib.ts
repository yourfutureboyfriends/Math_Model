import { fixedDp } from '@/lib/format';
import { useEffect, useState } from 'react';

export const DOCK_HEIGHT = { withTape: 48, withoutTape: 24 };
export const TAPE_KEY = 'ui_tape';
export function useTapeVisible(): [boolean, (v: boolean) => void] {
  const read = () => { try { return localStorage.getItem(TAPE_KEY) !== 'off'; } catch { return true; } };
  const [on, setOn] = useState(read);
  useEffect(() => {
    const h = () => setOn(read());
    window.addEventListener('ui-tape', h);
    return () => window.removeEventListener('ui-tape', h);
  }, []);
  const set = (v: boolean) => {
    try { localStorage.setItem(TAPE_KEY, v ? 'on' : 'off'); } catch { /* storage unavailable */ }
    window.dispatchEvent(new Event('ui-tape'));
  };
  return [on, set];
}
/** 1,234,567 → 1.23M; signed when asked. */

export function compactMoney(v: number | null | undefined, signed = false): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  const s = a >= 1e9 ? `${fixedDp((a / 1e9), 2)}B` : a >= 1e6 ? `${fixedDp((a / 1e6), 2)}M` : a >= 1e4 ? `${fixedDp((a / 1e3), 1)}K` : fixedDp(a, 0);
  return `${v < 0 ? '−' : signed && v > 0 ? '+' : ''}${s}`;
}
