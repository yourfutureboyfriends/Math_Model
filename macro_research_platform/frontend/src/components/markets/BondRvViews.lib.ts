import { fixedDp } from '@/lib/format';
import type { BrvSecurity } from '@/types/markets/research';

export interface BrvFilter { kind: 'nominal' | 'tips' | 'bills' | 'all'; minYears: number; maxYears: number; otrOnly: boolean }

/** "T 4.250 05/15/35", "TII 1.625 04/15/30", "B 01/14/27" — the desk shorthand. */
export function bondLabel(s: Pick<BrvSecurity, 'type' | 'coupon' | 'maturity'>): string {
  const [y, m, d] = s.maturity.split('-');
  const date = `${m}/${d}/${y.slice(2)}`;
  if (s.type === 'Bill') return `B ${date}`;
  if (s.type === 'Frn') return `TF ${date}`;
  return `${s.type === 'Tips' ? 'TII' : 'T'} ${fixedDp(s.coupon * 100, 3)} ${date}`;
}

export function passesFilter(s: BrvSecurity, f: BrvFilter): boolean {
  const kindOk = f.kind === 'all' || (f.kind === 'nominal' ? s.type === 'Note' || s.type === 'Bond'
    : f.kind === 'tips' ? s.type === 'Tips' : s.type === 'Bill');
  return kindOk && s.years >= f.minYears && s.years <= f.maxYears && (!f.otrOnly || s.on_the_run);
}

/** CUSIP prefix, a coupon ("4.25", "4 1/4" is not parsed) or a maturity year / month ("2035", "05/35"). */
export function matchesQuery(s: BrvSecurity, q: string): boolean {
  const t = q.trim().toUpperCase();
  if (!t) return true;
  if (/^[0-9A-Z]{4,9}$/.test(t) && /[A-Z]/.test(t) && s.cusip.startsWith(t)) return true;
  if (s.cusip === t) return true;
  if (/^\d{4}$/.test(t)) return s.maturity.startsWith(t);
  if (/^\d{1,2}\/\d{2}$/.test(t)) { const [m, y] = t.split('/'); return s.maturity.slice(2, 4) === y && s.maturity.slice(5, 7) === m.padStart(2, '0'); }
  if (/^\d+(\.\d+)?%?$/.test(t)) return Math.abs(s.coupon * 100 - parseFloat(t)) < 0.0005;
  return bondLabel(s).toUpperCase().includes(t) || s.cusip.includes(t);
}
