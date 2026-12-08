// Net liquidity card — payload type and formatting helpers (pure).
import { fixedDp } from '@/lib/format';

export interface NetLiquidity {
  available: boolean;
  asOf: string;
  unit: string;
  net: number;
  assets: number;
  tga: number;
  rrp: number;
  reserves: number | null;
  change4w: number | null;
  change13w: number | null;
  change52w: number | null;
  reservesChange13w: number | null;
  trend: 'Expanding' | 'Contracting' | 'Stable' | null;
  history: { date: string; net: number; reserves: number | null }[];
  formula: string;
  trendRule: string;
  source: string;
}

/** "$5.79tn" for ≥ 1000bn, else "$842bn". */
export function bnLabel(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  return Math.abs(v) >= 1000 ? `$${fixedDp(v / 1000, 2)}tn` : `$${fixedDp(v, 0)}bn`;
}

/** "+$26bn" / "−$104bn". */
export function bnChange(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  const s = `$${fixedDp(Math.abs(v), 0)}bn`;
  return Math.round(v) === 0 ? s : v > 0 ? `+${s}` : `−${s}`;
}
