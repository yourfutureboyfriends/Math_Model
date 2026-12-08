// Shapes of /api/v1/pitches/scorecard (api/pitch_scorecard.py) and helpers for PitchScorecardSection.tsx.

export interface Stats { measured: number; hit_rate: number | null; avg_signed_excess: number | null; median_signed_excess: number | null;
  best: number | null; worst: number | null; reached_base_rate: number | null; broke_worst_rate: number | null; matured: number;
  brier: number | null; small_sample: boolean }
export interface AnalystRow extends Stats { analyst: string; pitches: number; approved: number; rejected: number; open: number; approval_rate: number | null }
export interface PitchRow { id: number; symbol: string; title?: string; analyst: string; status: string; decided_at: string | null; decided_by?: string;
  end: string | null; open: boolean; measurable: boolean; reason?: string; direction?: 'long' | 'short'; price_then?: number | null;
  expected_value?: number | null; return?: number; benchmark_return?: number | null; excess?: number | null; signed_excess?: number | null;
  hit?: boolean | null; days?: number | null; reached_base?: string | null; reached_best?: string | null; broke_worst?: string | null;
  matured?: boolean; outcome?: 'bear' | 'base' | 'bull' | null; brier?: number | null }
export interface ScorecardResponse {
  fund_benchmark: string; benchmark_label?: string; base_currency: string; pitches: number;
  analysts: AnalystRow[]; firm: Stats; committee: { approved: Stats; rejected: Stats; reading: string };
  rows: PitchRow[]; errors: Record<string, string>; method: string; computed: string;
}

/** Brier score in words: 0 perfect; 2/3 is what always guessing 1/3 each scores. */
export function brierWords(b: number | null | undefined, n: number): string {
  if (b == null || !n) return 'no pitch has reached its horizon yet';
  const q = b < 0.4 ? 'better than guessing' : b <= 0.75 ? 'about as good as guessing' : 'worse than guessing';
  return `${q} (${n} matured${n < 5 ? ', too few to judge' : ''})`;
}

/** Did the committee add value? Compares approved and rejected average signed excess. */
export function committeeWords(a: Stats, r: Stats): string {
  if (!a.measured || !r.measured || a.avg_signed_excess == null || r.avg_signed_excess == null) return 'Not enough decided pitches on both sides to compare yet.';
  const diff = a.avg_signed_excess - r.avg_signed_excess;
  const small = a.small_sample || r.small_sample ? ' — small samples, read with care' : '';
  return diff >= 0 ? `Approved pitches beat the ones passed on by ${Math.round(diff * 1000) / 10} pp on average${small}.`
    : `The pitches passed on did ${Math.round(-diff * 1000) / 10} pp better than the approved ones${small}.`;
}
