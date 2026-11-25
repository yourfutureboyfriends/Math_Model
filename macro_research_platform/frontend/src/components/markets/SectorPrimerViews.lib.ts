// Shapes of /api/v1/mkt/prmr (api/marketdata/sector_primer.py) and helpers for SectorPrimerViews.tsx.

export interface Sens { factor: string; label: string; effect: number; t: number | null; significant: boolean }
export interface Holding { symbol: string; name: string; weight: number; forward_pe?: number | null; op_margin?: number | null;
  rev_growth?: number | null; market_cap?: number | null; change_pct?: number | null }
export interface Series { id: string; label: string; as_of?: string; value?: number; change_1y?: number | null; change_kind?: 'pct' | 'level';
  spark?: number[]; error?: string }
export type Windows = Partial<Record<'1m' | '3m' | 'ytd' | '1y', number | null>>
export interface PrimerResponse {
  id: string; etf: string; name: string; notes_date: string;
  notes: { summary: string; drivers: string[]; watch: string[]; risks: string[]; industries: string[]; valuation_note?: string | null };
  sectors: { id: string; etf: string; name: string }[];
  performance?: { sector: Windows; spy: Windows };
  sensitivities?: { rows: Sens[]; r2: number | null; weeks: number; market_beta: number; reading: string };
  valuation?: { sector_pe?: number | null; spy_pe?: number | null; sector_yield?: number | null; spy_yield?: number | null; top10_forward_pe_median?: number | null };
  holdings?: { top: Holding[]; count: number; top10_weight: number };
  series: Series[];
  regime: { available: boolean; regime?: string; stance?: string; rationale?: string; note?: string; reason?: string };
  news: { title: string; source?: string; url?: string; time?: string }[];
  errors: Record<string, string>; source: string; stale?: boolean;
}

/** An SVG polyline path for a sparkline in a w×h box (null when fewer than two points). */
export function sparkPath(vals: number[] | undefined, w = 80, h = 20): string | null {
  const v = (vals ?? []).filter((x) => Number.isFinite(x));
  if (v.length < 2) return null;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  return v.map((x, i) => `${i ? 'L' : 'M'}${Math.round((i / (v.length - 1)) * w * 10) / 10},${Math.round((h - ((x - lo) / span) * h) * 10) / 10}`).join(' ');
}

/** Plain reading of one sensitivity row ("oil, +10%" → "When oil moves +10%, …"). */
export function sensWords(s: Sens): string {
  const [name, move] = s.label.split(', ');
  const pct = Math.round(Math.abs(s.effect) * 1000) / 10;
  return `When ${name} moves ${move ?? ''}, the sector ${s.effect >= 0 ? 'beats' : 'lags'} the market by ${pct}% that week${s.significant ? '' : ' (weak: |t| < 2)'}.`;
}
