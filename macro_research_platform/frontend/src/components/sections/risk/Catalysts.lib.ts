// Shapes of /api/v1/fund/catalysts (api/holdings_calendar.py) and helpers for CatalystCalendarSection.tsx.

export interface CatalystEvent { date: string; time?: string | null; kind: 'earnings' | 'ex_dividend' | 'dividend_paid' | 'pitch_catalyst' | 'macro' | 'other';
  title: string; detail?: string | null; impact?: string; pitch_id?: number; source?: string;
  position: { symbol: string; market_value: number | null; weight: number | null; books: string[]; quantity?: number } | null;
  implied_move?: number | null; move_basis?: string; at_stake?: number | null; cash?: number; cash_currency?: string }
export interface CatalystResponse {
  from: string; to: string; days: number; nav: number | null; events: CatalystEvent[]; holdings: number; gross: number;
  no_earnings_date: string[]; at_stake_total: number; biggest: CatalystEvent[]; note: string; base_currency?: string;
}

export const KIND_LABEL: Record<CatalystEvent['kind'], string> = { earnings: 'Earnings', ex_dividend: 'Ex-dividend', dividend_paid: 'Dividend paid',
  pitch_catalyst: 'Pitch catalyst', macro: 'Macro', other: 'Event' };

/** Monday of the week a date falls in (YYYY-MM-DD), for grouping. */
export function weekOf(d: string): string {
  const t = new Date(`${d}T12:00:00Z`);
  const dow = (t.getUTCDay() + 6) % 7;
  t.setUTCDate(t.getUTCDate() - dow);
  return t.toISOString().slice(0, 10);
}

/** Events grouped by week, in date order. */
export function byWeek(events: CatalystEvent[]): [string, CatalystEvent[]][] {
  const m = new Map<string, CatalystEvent[]>();
  for (const e of events) m.set(weekOf(e.date), [...(m.get(weekOf(e.date)) ?? []), e]);
  return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]));
}
