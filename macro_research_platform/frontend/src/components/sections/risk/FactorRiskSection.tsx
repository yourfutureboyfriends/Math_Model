/**
 * Factor Risk Model — the book's forecast risk split into factor and stock-specific parts: forecast volatility and
 * one-day VaR, each factor's and each position's share of risk, 2σ factor stress tests (alone and with the factors'
 * usual co-movement), factor correlations and a check of the forecast against realised P&L.
 * Backend: /api/v1/risk/factor-model (api/factor_risk_model.py, api/calculations/factor_risk.py).
 */
import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { money } from './PnlExplain.lib';
import { type FactorModelResponse, biasWords, shortFactor } from './FactorRisk.lib';

const pct = (v?: number | null, dp = 1) => (v == null || !Number.isFinite(v) ? '—' : `${fixedDp(v * 100, dp)}%`);
const spct = (v?: number | null, dp = 1) => (v == null || !Number.isFinite(v) ? '—' : `${v >= 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`);
const tone = (v?: number | null) => (v == null ? '' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : '');

function Tile({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return <div className="bg-surface-1 border border-border px-3 py-2"><div className="text-2xs uppercase tracking-wider text-text-tertiary">{label}</div>
    <div className="text-lg font-mono text-text-primary">{value}</div>{sub && <div className="text-2xs text-text-tertiary">{sub}</div>}</div>;
}

function Share({ v }: { v: number }) {
  const w = Math.min(100, Math.abs(v) * 100);
  return <div className="w-24 h-1.5 bg-surface-3 inline-block align-middle"><div className={cn('h-full', v >= 0 ? 'bg-amber' : 'bg-blue')} style={{ width: `${w}%` }} /></div>;
}

export function FactorRiskSection() {
  const [d, setD] = useState<FactorModelResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { apiCall<FactorModelResponse>('/api/v1/risk/factor-model').then(setD).catch((e) => setErr(errorMessage(e))); }, []);
  const f = d?.forecast;
  return (
    <section id="factor-risk" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Factor Risk Model</h2>
        <span className="text-2xs text-text-tertiary ml-2">Where the book&apos;s risk comes from — factors or individual stocks</span></div>
      {err && <div className="text-xs text-red">{err}</div>}
      {!d && !err && <div className="text-xs text-text-tertiary">Fitting every position to the factors (two years of daily returns)…</div>}
      {d && !d.available && <div className="text-xs text-text-tertiary border border-border p-3">{d.reason}</div>}
      {d?.available && f && <div className="space-y-3">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          <Tile label="Forecast volatility (annual)" value={pct(f.annual_vol_pct_nav)} sub={`${money(f.annual_vol).replace('+', '')} ${d.base_currency} a year`} />
          <Tile label="1-day VaR 95%" value={pct(f.var95_1d_pct_nav, 2)} sub={`${money(f.var95_1d).replace('+', '')} ${d.base_currency}`} />
          <Tile label="Factor vs stock-specific" value={`${pct(f.factor_share, 0)} / ${pct(f.specific_share, 0)}`} sub="share of forecast variance" />
          <Tile label="Forecast check" value={d.bias?.stat == null ? '—' : fixedDp(d.bias.stat, 2)} sub={biasWords(d.bias?.stat)} />
        </div>
        <div className="bg-surface-1 border border-border overflow-x-auto">
          <div className="px-2 pt-2 text-2xs uppercase tracking-wider text-text-tertiary">Factors — exposure, share of risk and 2σ stress</div>
          <table className="w-full text-xs font-mono">
            <thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal px-2 py-1">Factor</th><th className="text-left font-normal">Proxy</th>
              <th className="text-right font-normal">Exposure % NAV</th><th className="text-right font-normal">Factor vol</th><th className="text-left font-normal pl-3">Share of risk</th>
              <th className="text-right font-normal">2σ alone</th><th className="text-right font-normal pr-2">2σ with co-movement</th></tr></thead>
            <tbody>{d.factors!.map((x) => <tr key={x.factor} className="border-t border-border-subtle">
              <td className="px-2 py-1 font-sans">{x.label}</td><td className="text-text-tertiary">{x.proxy}</td>
              <td className="text-right">{spct(x.exposure_pct_nav)}</td><td className="text-right">{pct(x.vol_annual)}</td>
              <td className="pl-3"><Share v={x.contribution} /> <span className="ml-1">{spct(x.contribution)}</span></td>
              <td className={cn('text-right', tone(x.stress_alone))}>{money(x.stress_alone)}</td><td className={cn('text-right pr-2', tone(x.stress_correlated))}>{money(x.stress_correlated)}</td>
            </tr>)}
              <tr className="border-t border-border-subtle text-text-secondary"><td className="px-2 py-1 font-sans">Stock-specific</td><td /><td /><td />
                <td className="pl-3"><Share v={f.specific_share} /> <span className="ml-1">{spct(f.specific_share)}</span></td><td /><td /></tr></tbody>
          </table>
          <div className="px-2 pb-2 text-2xs text-text-tertiary">Share of risk: each factor&apos;s part of the forecast variance (negative = it offsets other exposures). Stress: a 2-standard-deviation one-day move, alone and with the other factors moving as they usually do alongside it.</div>
        </div>
        <div className="bg-surface-1 border border-border overflow-x-auto">
          <div className="px-2 pt-2 text-2xs uppercase tracking-wider text-text-tertiary">Positions — share of risk</div>
          <table className="w-full text-xs font-mono">
            <thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal px-2 py-1">Position</th><th className="text-right font-normal">Value</th>
              <th className="text-left font-normal pl-3">Share of risk</th><th className="text-right font-normal">Total vol</th><th className="text-right font-normal">Specific vol</th>
              <th className="text-right font-normal">R²</th><th className="text-left font-normal pl-3 pr-2">Largest loadings</th></tr></thead>
            <tbody>{d.positions!.map((p) => <tr key={p.symbol} className="border-t border-border-subtle">
              <td className="px-2 py-1"><span className="text-bloomberg">{p.symbol}</span> <span className="font-sans text-2xs text-text-tertiary">{p.books.join(', ')}</span></td>
              <td className="text-right">{money(p.market_value)}</td><td className="pl-3"><Share v={p.contribution} /> <span className="ml-1">{spct(p.contribution)}</span></td>
              <td className="text-right">{pct(p.total_vol)}</td><td className="text-right">{pct(p.specific_vol)}</td><td className="text-right">{p.r2 == null ? '—' : fixedDp(p.r2, 2)}</td>
              <td className="pl-3 pr-2 text-2xs">{Object.entries(p.loadings).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 3).map(([k, v]) => `${shortFactor(k)} ${fixedDp(v, 2)}`).join(' · ')}</td>
            </tr>)}</tbody>
          </table>
          {!!d.not_modelled?.length && <div className="px-2 pb-2 text-2xs text-amber">Not modelled: {d.not_modelled.map((n) => `${n.symbol} (${n.reason})`).join('; ')}.</div>}
        </div>
        {d.correlation && d.correlation.factors.length > 1 && <div className="bg-surface-1 border border-border overflow-x-auto p-2">
          <div className="text-2xs uppercase tracking-wider text-text-tertiary mb-1">Factor correlations (recent-weighted)</div>
          <table className="text-2xs font-mono"><thead><tr><th />{d.correlation.factors.map((x) => <th key={x} className="px-1 font-normal text-text-tertiary">{shortFactor(x)}</th>)}</tr></thead>
            <tbody>{d.correlation.matrix.map((row, i) => <tr key={i}><th className="pr-2 text-left font-normal text-text-tertiary">{shortFactor(d.correlation!.factors[i])}</th>
              {row.map((v, j) => <td key={j} className="px-1 text-center" style={{ background: i === j ? undefined : `rgb(var(${v >= 0 ? '--c-amber' : '--c-blue'}) / ${Math.round(Math.min(1, Math.abs(v)) * 50) / 100})` }}>{i === j ? '·' : fixedDp(v, 2)}</td>)}</tr>)}</tbody></table>
        </div>}
        <div className="text-2xs text-text-tertiary">{d.bias?.reading} {d.method} {d.observations} days, half-life {d.halflife_days} days.</div>
      </div>}
    </section>
  );
}
