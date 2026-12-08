// Per-book risk limits (BookLimits.tsx): the API's shape and the percent boxes' parsing.

export interface BookLimitsResponse {
  limits: Record<string, Record<string, { soft: number; hard: number }>>;
  books: string[];
  metrics: Record<string, { label: string; unit: string }>;
  basis: string;
}

export type Draft = Record<string, { soft: string; hard: string }>;

/** The editor's boxes (percent of NAV) for one book's saved limits. */
export function toDraft(saved: Record<string, { soft: number; hard: number }> | undefined, metrics: string[]): Draft {
  const pct = (v: number) => String(Math.round(v * 1e6) / 1e4);
  return Object.fromEntries(metrics.map((m) => [m, saved?.[m] ? { soft: pct(saved[m].soft), hard: pct(saved[m].hard) } : { soft: '', hard: '' }]));
}

/** The PUT body from the boxes (fractions of NAV); a metric with both boxes empty is left unlimited. */
export function fromDraft(d: Draft): { body: Record<string, { soft: number; hard: number }>; error: string | null } {
  const body: Record<string, { soft: number; hard: number }> = {};
  for (const [m, v] of Object.entries(d)) {
    if (!v.soft.trim() && !v.hard.trim()) continue;
    const soft = Number(v.soft), hard = Number(v.hard);
    if (!v.soft.trim() || !v.hard.trim() || !Number.isFinite(soft) || !Number.isFinite(hard)) return { body, error: 'Fill both soft and hard, as % of NAV.' };
    if (soft < 0 || hard < 0 || soft > hard) return { body, error: 'Each limit needs 0 ≤ soft ≤ hard.' };
    body[m] = { soft: soft / 100, hard: hard / 100 };
  }
  return { body, error: null };
}

/** Firm rows first, then each book's rows under its name. */
export function splitByBook<T extends { book?: string }>(rows: T[]): { firm: T[]; books: [string, T[]][] } {
  const firm = rows.filter((r) => !r.book);
  const map = new Map<string, T[]>();
  for (const r of rows) if (r.book) map.set(r.book, [...(map.get(r.book) ?? []), r]);
  return { firm, books: [...map.entries()].sort((a, b) => a[0].localeCompare(b[0])) };
}
