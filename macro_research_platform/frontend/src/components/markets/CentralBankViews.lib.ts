import type { CbwItem } from '@/types/markets/research';

/** Every phrase behind a score, so it can be checked. */
export function phraseTitle(r: Pick<CbwItem, 'hawkish' | 'dovish' | 'negated' | 'words'>): string {
  const list = (o?: Record<string, number>) => Object.entries(o ?? {}).map(([p, n]) => (n > 1 ? `${p} ×${n}` : p)).join(', ') || 'none';
  return `Hawkish: ${list(r.hawkish)}\nDovish: ${list(r.dovish)}\nNegated (not counted): ${list(r.negated)}\n${r.words ?? '—'} words`;
}
