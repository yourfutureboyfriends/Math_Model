/** Pure helpers for AnimatedText: split a display string around its first number and re-format a tweened value. */
export type NumberParts = { before: string; value: number; decimals: number; signed: boolean; after: string };

/** The first number in a display string ("7.9%", "+0.270", "11 of 11", "−4.1 pp"); null when there is none. */
export function splitNumber(text: string): NumberParts | null {
  const m = /([+\-−]?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?/.exec(text);
  if (!m) return null;
  const sign = m[1] === '−' || m[1] === '-' ? -1 : 1;
  const value = sign * Number(m[2].replace(/,/g, '') + (m[3] ?? ''));
  return { before: text.slice(0, m.index), value, decimals: m[3] ? m[3].length - 1 : 0, signed: m[1] === '+',
    after: text.slice(m.index + m[0].length) };
}

/** The display string with its number replaced by `v`, in the target's own style (decimals, explicit sign, minus). */
export function formatLike(p: NumberParts, v: number, minus: string): string {
  const r = Number(v.toFixed(p.decimals));  // eslint-disable-line no-restricted-syntax -- re-creates the caller's own formatting
  const abs = Math.abs(r).toFixed(p.decimals);  // eslint-disable-line no-restricted-syntax -- same
  const sign = r < 0 ? minus : p.signed && r > 0 ? '+' : '';
  return `${p.before}${sign}${abs}${p.after}`;
}

export const easeOutCubic = (x: number) => 1 - (1 - x) ** 3;
