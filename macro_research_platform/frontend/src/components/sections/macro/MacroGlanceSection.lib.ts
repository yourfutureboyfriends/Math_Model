// The tiles behind the Macro "At a glance" strip: values, one-line context and a tone, from the dashboard payload.
import { fixedDp, pct } from '@/lib/format';

export type Dash = {
  regime?: { current?: string; confidence?: string; duration?: number | null; alert?: string | null };
  recession?: { probability?: number | null; level?: string };
  ensemble?: { score?: number | null; conviction?: string | null; bullishPct?: number | null };
  nowcast?: { available?: boolean; gdpNowcast?: number | null; quarter?: string };
  keyMetrics?: { tenYearYield?: number | null; tenYearChange?: number | null; vix?: number | null; vixChange?: number | null };
  timestamp?: string;
};

export type Tone = 'good' | 'bad' | 'warn' | 'neutral';
export type Tile = { key: string; label: string; value: string; sub: string; tone: Tone; panel: string; note?: string | null };

const title = (s?: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '—');
const months = (m?: number | null) => (m == null ? 'duration n/a' : m < 1 ? 'under 1 mo' : `${Math.round(m)} mo`);

export function glanceTiles(d: Dash | null | undefined): Tile[] {
  const r = d?.regime, rec = d?.recession, e = d?.ensemble, n = d?.nowcast, k = d?.keyMetrics;
  const p = rec?.probability ?? null;
  const tenChg = k?.tenYearChange ?? null;
  return [
    { key: 'regime', label: 'Regime', value: title(r?.current), panel: 'regime',
      sub: `${r?.confidence ?? '—'} confidence · ${months(r?.duration)}`, tone: r?.alert ? 'warn' : 'neutral', note: r?.alert ?? null },
    { key: 'recession', label: 'Recession, 12 months', value: pct(p, 1), panel: 'key-metrics',
      sub: rec?.level ? `${rec.level} · NBER, next 12 mo` : 'NBER, next 12 mo',
      tone: p == null ? 'neutral' : p >= 0.4 ? 'bad' : p >= 0.2 ? 'warn' : 'good' },
    { key: 'signal', label: 'Composite signal', value: e?.score == null ? '—' : fixedDp(e.score, 2), panel: 'ensemble',
      sub: `${e?.conviction ?? '—'}${e?.bullishPct == null ? ' conviction' : ` · ${Math.round(e.bullishPct)}% bullish`}`,
      tone: e?.score == null ? 'neutral' : e.score >= 0.55 ? 'good' : e.score <= 0.45 ? 'bad' : 'neutral' },
    { key: 'nowcast', label: 'GDP nowcast', value: n?.available && n.gdpNowcast != null ? `${fixedDp(n.gdpNowcast, 1)}%` : '—', panel: 'nowcast',
      sub: n?.quarter ? `${n.quarter} · q/q annualised` : 'q/q annualised', tone: n?.gdpNowcast == null ? 'neutral' : n.gdpNowcast < 0 ? 'bad' : 'neutral' },
    { key: 'yield', label: 'US 10-year', value: k?.tenYearYield == null ? '—' : `${fixedDp(k.tenYearYield, 2)}%`, panel: 'yield-curve',
      sub: tenChg == null ? 'day change unavailable' : `${tenChg >= 0 ? '+' : ''}${fixedDp(tenChg, 1)} bp on the day`, tone: 'neutral' },
    { key: 'vix', label: 'VIX', value: k?.vix == null ? '—' : fixedDp(k.vix, 1), panel: 'risk-indicators',
      sub: k?.vix == null ? 'equity volatility' : k.vix >= 30 ? 'stressed (≥ 30)' : k.vix >= 20 ? 'elevated (20–30)' : 'calm (< 20)',
      tone: k?.vix == null ? 'neutral' : k.vix >= 30 ? 'bad' : k.vix >= 20 ? 'warn' : 'good' },
  ];
}
