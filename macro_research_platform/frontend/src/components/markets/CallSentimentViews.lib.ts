// Shapes /api/v1/mkt/csnt returns (api/marketdata/call_sentiment.py) and small helpers for CallSentimentViews.tsx.

export interface ToneSummary { words: number; tone: number | null; positive_per_1k: number | null; negative_per_1k: number | null; uncertainty_per_1k: number | null }
export interface CallRow {
  id: number; date: string; fiscal_year: number | null; fiscal_quarter: number | null;
  management: ToneSummary; prepared: ToneSummary; answers: ToneSummary; questions: ToneSummary;
  has_qa: boolean; analysts: number; guidance: Record<string, number>;
  tone_change: number | null; tone_z: number | null; qa_minus_prepared: number | null;
  reaction?: { day1: number | null; day5: number | null } | null;
}
export interface Driver { speaker: string; text: string; pos: number; neg: number; net: number }
export interface Rising { term: string; mentions: number; per_10k: number; per_10k_before: number; lift: number }
export interface CsntResponse {
  symbol: string; calls: CallRow[]; gaps: { from: string; to: string; days: number }[];
  latest: CallRow & {
    drivers: { positive: Driver[]; negative: Driver[] }; analyst_drivers: { positive: Driver[]; negative: Driver[] };
    guidance_detail: { counts: Record<string, number>; examples: { speaker: string; direction: string; text: string }[] };
    rising: Rising[]; management_names: string[]; analyst_names: string[];
  };
  tone_vs_reaction: { n: number; correlation: number | null; note: string };
  method: string; source: string; stale?: boolean;
}
export interface PeerRow {
  symbol: string; error?: string; date?: string; quarter?: string | null; tone?: number | null; tone_change?: number | null; tone_z?: number | null;
  uncertainty_per_1k?: number | null; qa_minus_prepared?: number | null; analyst_tone?: number | null; reaction_day1?: number | null;
}

export const quarterLabel = (c: { fiscal_year: number | null; fiscal_quarter: number | null; date: string }) =>
  c.fiscal_year ? `FY${String(c.fiscal_year).slice(2)} Q${c.fiscal_quarter}` : c.date.slice(0, 10);

/** Plain-words reading of a tone z-score against the company's own calls. */
export function zWords(z: number | null | undefined): string {
  if (z == null) return 'not enough earlier calls to compare';
  const a = Math.abs(z);
  const dir = z > 0 ? 'more upbeat' : 'more downbeat';
  if (a < 0.5) return 'about its usual tone';
  if (a < 1.5) return `somewhat ${dir} than usual`;
  return `much ${dir} than usual`;
}

/** Guidance counts as a short phrase, most frequent first ("raised ×2 · reaffirmed"). */
export function guidanceText(g: Record<string, number>): string {
  const parts = Object.entries(g).sort((a, b) => b[1] - a[1]).map(([k, n]) => (n > 1 ? `${k} ×${n}` : k));
  return parts.length ? parts.join(' · ') : '—';
}

/** Comma/space separated symbols for the peer box, upper-cased, unique, at most 12. */
export function peerList(text: string): string[] {
  return Array.from(new Set(text.split(/[\s,;]+/).map((s) => s.trim().toUpperCase()).filter(Boolean))).slice(0, 12);
}
