// Types and helpers for the Post-Mortems section (api/routers/post_mortems.py).
export type Verdict = 'right_right' | 'right_wrong' | 'wrong_right' | 'wrong_wrong';
export type CatalystRow = { event: string; expected_date?: string | null; status: 'happened' | 'late' | 'did_not' | 'pending'; note: string };
export type KillRow = { description: string; type?: string | null; triggered: boolean; acted: boolean; note: string };
export type Facts = {
  measurable?: boolean; reason?: string; direction?: 'long' | 'short'; return?: number | null; benchmark_return?: number | null;
  signed_excess?: number | null; hit?: boolean | null; days?: number | null; reached_base?: string | null; reached_best?: string | null;
  broke_worst?: string | null; outcome?: string | null; brier?: number | null; fund_benchmark?: string; decided_at?: string | null;
  closed_at?: string | null; closed_price?: number | null; price_then?: number | null;
  earnings_calls?: { report_date: string; view: string; outcome: string | null; call_right: boolean | null }[];
};
export type PostMortem = {
  id: number; pitch_id: number; symbol: string; author: string; status: 'draft' | 'submitted' | 'signed_off'; verdict: Verdict;
  verdict_label: string; thesis: 'held' | 'partly' | 'failed'; catalysts: CatalystRow[]; kills: KillRow[]; errors: string[];
  went_right: string; went_wrong: string; lessons: string[]; facts: Facts; reviewer: string | null; reviewed_at: string | null;
  review_note: string | null; updated_at: string;
};
export type PitchView = {
  pitch: { id: number; symbol: string; title?: string; analyst: string; decided_at: string; closed_at: string; closed_price: number | null };
  template: { catalysts: CatalystRow[]; kills: KillRow[]; thesis_text: string };
  post_mortem: PostMortem | null; facts: Facts; verdicts: Record<Verdict, string>; errors: string[];
};
export type DueRow = { pitch_id: number; symbol: string; title?: string; analyst: string; closed_at: string | null; days_since_close: number | null; overdue?: boolean;
  post_mortem: { id: number; status: string } | null };
export type Lesson = { lesson: string; symbol: string; pitch_id: number; verdict: Verdict; errors: string[]; author: string; signed_off: string };
export type Overview = { due: DueRow[]; items: PostMortem[];
  library: { post_mortems: number; verdicts: Record<Verdict, number>; errors: Record<string, number>; lessons: Lesson[]; luck_share: number | null; reading: string } };

export const ERROR_LABEL: Record<string, string> = { thesis: 'Thesis', valuation: 'Valuation', timing: 'Timing', catalyst: 'Catalyst',
  sizing: 'Sizing', risk_control: 'Risk control', process: 'Process', external_shock: 'External shock', none: 'None' };
export const CATALYST_LABEL: Record<CatalystRow['status'], string> = { happened: 'Happened', late: 'Late', did_not: "Didn't happen", pending: 'Still pending' };

/** The verdicts the measured result allows: a call that beat the benchmark can't be "wrong", one that lost can't be "right". */
export function allowedVerdicts(f: Facts): Verdict[] {
  const all: Verdict[] = ['right_right', 'right_wrong', 'wrong_right', 'wrong_wrong'];
  if (f.hit == null) return all;
  return all.filter((v) => v.startsWith(f.hit ? 'right' : 'wrong'));
}

export function lines(s: string): string[] {
  return s.split('\n').map((x) => x.trim()).filter(Boolean).slice(0, 10);
}
