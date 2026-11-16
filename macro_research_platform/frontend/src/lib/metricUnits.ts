// Units of the dashboard's headline numbers, each traced to where the backend computes it — never inferred from the
// size of a value. Used for card labels, tooltips and exports so the same figure carries the same definition
// everywhere. (Global Macro cells carry their own server-side descriptors: api/global_macro.py.)
//
// Sources: api/handlers/dashboard_handler.py (key_metrics, _chg_tickers: every *ChangePct and vixChange is a FRACTION
// of 1 — 0.0123 = +1.23 %), api/handlers/dashboard_sections.py (nowcast), api/release_calendar.py (series units).
import { fixedDp } from '@/lib/format';

export type MetricUnit = {
  label: string;            // short display unit
  kind: 'level' | 'pct_level' | 'pct_change' | 'pp_change' | 'bp_change' | 'score' | 'probability' | 'index';
  period?: 'daily' | 'm/m' | 'q/q saar' | 'y/y';
  basis?: 'real' | 'nominal';
  adjustment?: 'SA' | 'NSA' | 'n/a';
  currency?: string;
  scale?: 'fraction';       // stored as a fraction of 1 (multiply by 100 to show %)
  source: string;           // what the backend actually reads
};

export const METRIC_UNITS: Record<string, MetricUnit> = {
  spxLevel: { label: 'index pts', kind: 'index', source: 'S&P 500 (^GSPC) last close / live quote', currency: 'USD' },
  spxChangePct: { label: '% 1-day', kind: 'pct_change', period: 'daily', scale: 'fraction', source: '^GSPC close-to-close' },
  ndxLevel: { label: 'index pts', kind: 'index', source: 'Nasdaq-100 (^NDX)', currency: 'USD' },
  ndxChangePct: { label: '% 1-day', kind: 'pct_change', period: 'daily', scale: 'fraction', source: '^NDX close-to-close' },
  tenYearYield: { label: '% (level)', kind: 'pct_level', basis: 'nominal', source: 'US 10Y Treasury yield (live ^TNX, else FRED DGS10)' },
  tenYearChange: { label: 'bp 1-day', kind: 'bp_change', period: 'daily', source: '^TNX close-to-close × 100' },
  twoYearYield: { label: '% (level)', kind: 'pct_level', basis: 'nominal', source: 'US Treasury par curve 2Y (else FRED DGS2)' },
  fedRate: { label: '% (level)', kind: 'pct_level', basis: 'nominal', source: 'Effective federal funds rate, daily (FRED DFF)' },
  dxy: { label: 'index pts', kind: 'index', source: 'ICE US Dollar Index (DX-Y.NYB)' },
  dxyChangePct: { label: '% 1-day', kind: 'pct_change', period: 'daily', scale: 'fraction', source: 'DX-Y.NYB close-to-close' },
  eurusd: { label: 'USD per EUR', kind: 'level', source: 'EURUSD=X' },
  eurusdChangePct: { label: '% vs NY close', kind: 'pct_change', period: 'daily', scale: 'fraction', source: 'live quote vs last New York close' },
  gold: { label: 'USD/oz', kind: 'level', currency: 'USD', source: 'COMEX gold front-month future (GC=F)' },
  goldChangePct: { label: '% 1-day', kind: 'pct_change', period: 'daily', scale: 'fraction', source: 'GC=F close-to-close' },
  oil: { label: 'USD/bbl', kind: 'level', currency: 'USD', source: 'NYMEX WTI front-month future (CL=F)' },
  oilChangePct: { label: '% 1-day', kind: 'pct_change', period: 'daily', scale: 'fraction', source: 'CL=F close-to-close' },
  vix: { label: 'index pts', kind: 'index', source: 'CBOE VIX (^VIX)' },
  vixChange: { label: '% 1-day', kind: 'pct_change', period: 'daily', scale: 'fraction',
               source: '^VIX close-to-close PERCENT change (despite the field name, not index points)' },
  growthScore: { label: 'score 0–100', kind: 'score', source: 'growth signal (equity momentum based), not a growth rate' },
  inflationScore: { label: 'score 0–100', kind: 'score', source: 'inflation signal, not an inflation rate' },
  liquidityScore: { label: 'score 0–100', kind: 'score', source: 'liquidity signal' },
  riskScore: { label: 'score 0–100', kind: 'score', source: 'risk signal' },
  recessionProbability: { label: 'probability, 12 mo', kind: 'probability', scale: 'fraction', source: 'recalibrated probit ensemble' },
  compositeScore: { label: 'score 0–1', kind: 'score', source: 'model ensemble score; 0.5 = neutral; not a probability' },
  nowcast: { label: '% q/q saar', kind: 'pct_change', period: 'q/q saar', basis: 'real', adjustment: 'SA',
             source: 'Atlanta Fed GDPNow / NY Fed Staff Nowcast, real GDP' },
  hyOas: { label: '% (spread level)', kind: 'pct_level', source: 'ICE BofA US High Yield OAS (FRED BAMLH0A0HYM2)' },
};

/** One-line definition for tooltips and export headers. */
export function unitTitle(key: string): string {
  const u = METRIC_UNITS[key];
  if (!u) return '';
  const parts = [u.label, u.period && u.kind !== 'level' ? `(${u.period})` : null, u.basis, u.adjustment && u.adjustment !== 'n/a' ? u.adjustment : null,
                 u.currency && u.kind === 'level' ? u.currency : null].filter(Boolean);
  return `${parts.join(' ')} — ${u.source}`;
}

/** Display a value in its unit; keeps a valid zero, shows '—' for missing or non-finite values. */
export function formatMetric(key: string, value: number | null | undefined, dp = 2): string {
  const u = METRIC_UNITS[key];
  if (value == null || !Number.isFinite(value)) return '—';
  const v = u?.scale === 'fraction' ? value * 100 : value;
  const sign = u && (u.kind === 'pct_change' || u.kind === 'bp_change' || u.kind === 'pp_change') && v > 0 ? '+' : '';
  const text = fixedDp(v, dp);
  if (!u) return text;
  if (u.kind === 'pct_change') return `${sign}${text}%`;
  if (u.kind === 'bp_change') return `${sign}${text} bp`;
  if (u.kind === 'pp_change') return `${sign}${text} pp`;
  if (u.kind === 'pct_level') return `${text}%`;
  if (u.kind === 'probability') return `${text}%`;
  return text;
}
