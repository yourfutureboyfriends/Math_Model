// Types and helpers for the Earnings Preview section (api/routers/earnings_preview.py).
export type Consensus = {
  eps: number | null; eps_low: number | null; eps_high: number | null; eps_analysts: number | null; eps_year_ago: number | null;
  eps_growth: number | null; eps_dispersion: number | null; revenue: number | null; revenue_low: number | null; revenue_high: number | null;
  revenue_analysts: number | null; revenue_growth: number | null; drift_7d: number | null; drift_30d: number | null; drift_90d: number | null;
  revisions_up_30d: number | null; revisions_down_30d: number | null; currency?: string | null; as_of?: string | null;
};
export type Quarter = { date: string; eps_estimate: number | null; eps_reported: number | null; surprise_pct: number | null; reaction: number | null };
export type TrackRecord = {
  quarters: Quarter[]; sample: number; beat_rate: number | null; avg_surprise_pct: number | null; median_surprise_pct: number | null;
  beat_streak: number; avg_abs_reaction: number | null; reaction_sample: number; fell_on_beat: number; beats_with_reaction: number;
};
export type Call = {
  id: number; symbol: string; report_date: string; author: string; created_at: string; updated_at: string;
  view: View; our_eps: number | null; our_revenue: number | null; watch: string[]; plan: Plan; plan_note: string; consensus: Partial<Consensus>;
  reported_eps: number | null; surprise_pct: number | null; outcome: View | null; call_right: boolean | null; reaction: number | null;
  scored_at: string | null; outcome_note: string | null; locked: boolean;
};
export type Preview = {
  symbol: string; report_date: string | null; days_to_report: number | null; consensus: Consensus; track_record: TrackRecord;
  bar: { level: 'high' | 'normal' | 'low'; score: number; why: string[] };
  options: { implied_move: number | null; basis?: string; expiries: string[]; expiry_gap_days: number | null; rough: string | null;
    typical_move: number | null; ratio: number | null };
  position: { quantity: number; market_value: number | null; weight: number | null; books: string[]; at_stake: number | null } | null;
  pitch: { id: number; status: string; title?: string; thesis: string; catalysts: { event: string; expected_date?: string }[] } | null;
  restricted: boolean; currency: string | null; last_close: number | null; source: string; retrieved_at?: string; coverage_note: string;
  previews: Call[];
};
export type BookRow = { symbol: string; date: string; implied_move: number | null; at_stake: number | null;
  position: { market_value: number; weight: number | null }; preview: { id: number; view: View; plan: Plan; author: string } | null };
export type BookResponse = { days: number; rows: BookRow[]; no_date: string[]; nav: number | null; base_currency: string; missing: number };
export type CallsResponse = { previews: Call[]; record: { calls: number; right: number; hit_rate: number | null;
  by_author: { author: string; calls: number; right: number; hit_rate: number }[] }; due: number };

export type View = 'above' | 'inline' | 'below';
export type Plan = 'hold' | 'add' | 'trim' | 'exit' | 'hedge' | 'no_position';
export const VIEW_LABEL: Record<View, string> = { above: 'Beat (above consensus)', inline: 'In line', below: 'Miss (below consensus)' };
export const PLAN_LABEL: Record<Plan, string> = { hold: 'Hold through it', add: 'Add before', trim: 'Trim before', exit: 'Exit before',
  hedge: 'Hedge the event', no_position: 'No position' };

/** One watch item per line, blanks dropped, at most ten. */
export function parseWatch(s: string): string[] {
  return s.split('\n').map((x) => x.trim()).filter(Boolean).slice(0, 10);
}

/** "$96.7bn" style figure for large amounts (revenue); plain otherwise. */
export function big(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  if (a >= 1e12) return `${Math.round(v / 1e10) / 100}tn`;
  if (a >= 1e9) return `${Math.round(v / 1e8) / 10}bn`;
  if (a >= 1e6) return `${Math.round(v / 1e5) / 10}m`;
  return Math.round(v).toLocaleString('en-US');
}

/** The call on the next report, if one is saved for it (a moved date within five days still counts). */
export function callFor(p: Preview): Call | null {
  if (!p.report_date) return null;
  const t = Date.parse(p.report_date);
  return p.previews.find((c) => Math.abs(Date.parse(c.report_date) - t) <= 5 * 86400e3) ?? null;
}
