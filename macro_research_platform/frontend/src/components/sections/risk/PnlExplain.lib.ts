// Shapes of /api/v1/fund/pnl-explain (api/pnl_explain.py) and helpers for PnlExplainSection.tsx.

export interface PnlRow { symbol: string; book: string; asset_class: string; sector_name?: string; sector_etf?: string | null; quantity: number;
  price?: number | null; start_price?: number | null; opened_today?: boolean; currency?: string; priced: boolean; reason?: string;
  move?: number | null; pnl?: number; price_pnl?: number; fx_pnl?: number; market?: number | null; sector?: number | null; specific?: number | null;
  beta_market?: number | null; beta_sector?: number | null; pnl_bps?: number | null; quote_source?: string; backup_price?: boolean }
export interface PnlResponse {
  positions: number; note?: string; as_of?: string; base_currency?: string; nav?: number | null; nav_basis?: string;
  spy_move?: number | null; sector_moves?: Record<string, number | null>;
  total?: number; total_bps?: number | null;
  components?: { market: number; sector: number; specific: number; fx: number; unexplained: number };
  components_bps?: Record<string, number | null>;
  by_book?: Record<string, number>; by_asset_class?: Record<string, number>; by_sector?: Record<string, number>;
  contributors?: string[]; detractors?: string[]; unpriced?: string[];
  rows: PnlRow[]; notes?: string[]; method?: string;
}

/** Money with sign and thousands, no decimals: 12345.6 → "+12,346". */
export function money(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const r = Math.round(v);
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toLocaleString('en-US')}`;
}

/** Basis points with sign, one decimal under 10. */
export function bps(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${a < 10 ? Math.round(a * 10) / 10 : Math.round(a)} bp`;
}

/** The legs of a waterfall: start at 0, each component adds, ending at the total. */
export function waterfall(c: PnlResponse['components']): { label: string; value: number; from: number; to: number }[] {
  if (!c) return [];
  const legs: [string, number][] = [['Market', c.market], ['Sector', c.sector], ['Specific', c.specific], ['Currency', c.fx]];
  if (Math.abs(c.unexplained) > 0.5) legs.push(['Not split (no history)', c.unexplained]);
  let at = 0;
  return legs.map(([label, value]) => { const from = at; at += value; return { label, value, from, to: at }; });
}
