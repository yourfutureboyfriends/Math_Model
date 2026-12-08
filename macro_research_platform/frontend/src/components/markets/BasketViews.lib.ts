// Helpers for custom baskets (BasketViews.tsx): the member text box, the shapes /api/v1/baskets returns, CSV export.

export type Weighting = 'equal' | 'custom' | 'inverse_vol' | 'market_cap';
export type Rebalance = 'none' | 'monthly' | 'quarterly';
export interface BasketMember { symbol: string; weight: number | null }
export interface BasketDefinition { members: BasketMember[]; weighting: Weighting; rebalance: Rebalance; currency: 'usd' | 'local'; benchmark: string;
  cost_bps?: number; withholding?: number }
export interface SavedBasket { id: number; name: string; owner: string; note: string; created_at: string; updated_at: string; definition: BasketDefinition; mine: boolean }

export interface BasketStats {
  total_return: number; annual_return: number | null; annual_vol: number; max_drawdown: number; return_to_vol: number | null;
  beta: number | null; correlation: number | null; tracking_error: number | null; benchmark_return: number | null; excess_return: number | null;
}
export interface BasketMemberResult {
  symbol: string; currency: string; currency_assumed: boolean; target_weight: number; current_weight: number; return: number;
  contribution: number; contribution_3m: number; risk_contribution: number | null; last_price: number; since: string;
}
export interface BasketResult {
  definition: BasketDefinition; start: string; as_of: string; level: number; period: string; stats: BasketStats;
  windows: Record<'1d' | '1m' | '3m' | 'ytd' | '1y' | 'period', number | null>; members: BasketMemberResult[];
  costs?: { bps: number; points: number; drag: number; turnover_per_year: number; rebalances: number };
  cash: { weight: number; contribution: number }; rebalances: { date: string }[];
  series: { date: string; level: number; benchmark: number | null }[];
  correlation: { symbols: string[]; matrix: number[][] } | null; fx: string[]; notes: string[]; method: string; source: string;
  stale?: boolean; basket?: { id: number; name: string; owner: string; mine: boolean; updated_at: string; note: string };
}

export const EMPTY_DEF: BasketDefinition = { members: [], weighting: 'equal', rebalance: 'quarterly', currency: 'usd', benchmark: 'SPY' };

/**
 * Members typed one per line (or separated by commas): "AAPL", "AAPL 30" or "AAPL 30%" (percent of the basket),
 * "TSLA -10" for a short. Returns the members and any lines that could not be read.
 */
export function parseMembers(text: string): { members: BasketMember[]; errors: string[] } {
  const members: BasketMember[] = [], errors: string[] = [];
  for (const raw of text.split(/[\n,;]+/)) {
    const line = raw.trim();
    if (!line) continue;
    const m = /^([A-Za-z0-9.^=_-]{1,20})(?:\s+|\s*:\s*)?(-?\d+(?:\.\d+)?)?\s*%?$/.exec(line);
    if (!m) { errors.push(line); continue; }
    members.push({ symbol: m[1].toUpperCase(), weight: m[2] != null ? Number(m[2]) / 100 : null });
  }
  return { members, errors };
}

/** The member text box contents for a saved definition (weights back to percent). */
const round4 = (x: number) => Math.round(x * 1e4) / 1e4;

export function formatMembers(ms: BasketMember[]): string {
  return ms.map((m) => (m.weight == null ? m.symbol : `${m.symbol} ${round4(m.weight * 100)}`)).join('\n');
}

/** Sum of entered weights in percent, or null when none are entered. */
export function weightSum(ms: BasketMember[]): number | null {
  const ws = ms.filter((m) => m.weight != null);
  return ws.length ? round4(ws.reduce((a, m) => a + (m.weight ?? 0), 0) * 100) : null;
}

/** What is wrong with a definition before it is sent (the server checks again). */
export function definitionProblem(d: BasketDefinition): string | null {
  if (!d.members.length) return 'Add at least one member.';
  if (d.members.length > 50) return 'A basket holds at most 50 members.';
  const seen = new Set<string>();
  for (const m of d.members) {
    if (seen.has(m.symbol)) return `${m.symbol} is in the basket twice.`;
    seen.add(m.symbol);
  }
  if (d.weighting === 'custom' && d.members.some((m) => m.weight == null)) return 'Custom weighting needs a weight on every member.';
  return null;
}

/** The index (and benchmark, rebased to the same start) as CSV. */
export function seriesCsv(r: BasketResult): string {
  const head = `date,basket,${r.definition.benchmark ? r.definition.benchmark : 'benchmark'}`;
  return [head, ...r.series.map((p) => `${p.date},${p.level},${p.benchmark ?? ''}`)].join('\n');
}

/** Background for a correlation cell: amber for positive, blue for negative, stronger further from zero. */
export function corrBg(v: number): string {
  const a = Math.round(Math.min(1, Math.abs(v)) * 55) / 100;
  return v >= 0 ? `rgb(var(--c-amber) / ${a})` : `rgb(var(--c-blue) / ${a})`;
}

/** A number box's text as a value within [lo, hi], or null when it is empty or not a number. */
export function boundedNumber(text: string, lo: number, hi: number): number | null {
  if (!text.trim()) return null;
  const v = Number(text);
  return Number.isFinite(v) && v >= lo && v <= hi ? v : null;
}
