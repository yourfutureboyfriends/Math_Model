/**
 * VaRStressSection — Phase 3 Value-at-Risk & stress testing.
 *
 * Real VaR (historical / parametric / Monte Carlo, 95-99%, 1d-10d) on the ingested
 * positions, VaR contribution by position, predefined historical stress scenarios, a
 * custom factor-shock builder, and concentration. Reads /api/v1/risk/{var,stress-test,
 * concentration}. Shows explicit "no positions" state when the book is empty.
 */
import { useCallback, useEffect, useState } from 'react';
import { errorMessage } from '@/lib/errors';
import { baseMoney, useBaseCurrency } from '@/lib/baseCurrency';
import { BarList } from '@/components/ui/BarList';
import { RefreshCw, ShieldAlert } from 'lucide-react';
import { fixedDp } from '@/lib/format';
import { Unavailable } from '@/components/ui/Unavailable';
import type { BookVarResponse, ConcentrationResponse, CustomStressResponse, StressTestResponse, VarBacktestResponse } from '@/types/risk';

const usd = (v: number | null | undefined, dp = 0) => baseMoney(v, dp);   // the fund's base currency, not always $

const CUSTOM_FACTORS = [
  ['equity', 'Equity'], ['rates', 'Rates'], ['credit', 'Credit (HY−Tsy)'],
  ['commodity', 'Commodity'], ['usd', 'USD'], ['volatility', 'Vol'],
] as const;

export function VaRStressSection() {
  useBaseCurrency();
  const [varData, setVarData] = useState<BookVarResponse | null>(null);
  const [stress, setStress] = useState<StressTestResponse | null>(null);
  const [conc, setConc] = useState<ConcentrationResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [shocks, setShocks] = useState<Record<string, string>>({});
  const [custom, setCustom] = useState<CustomStressResponse | null>(null);

  const [bt, setBt] = useState<VarBacktestResponse | null>(null);
  const [failure, setFailure] = useState<string | null>(null);   // a failed load is not an empty book
  const load = useCallback(async () => {
    setLoading(true);
    // An error answer (503, 403 …) is reported as such; only a successful answer can say the book is empty.
    const get = (p: string) => fetch(p).then(async (r) => {
      const j = await r.json().catch(() => null);
      if (!r.ok) throw new Error(r.status === 403 ? `not permitted for your role (${typeof j?.detail === 'string' ? j.detail : 'HTTP 403'})`
        : `${typeof j?.detail === 'string' ? j.detail : 'request failed'} (HTTP ${r.status})`);
      return j;
    });
    try {
      const [v, s, c] = await Promise.allSettled([get('/api/v1/risk/var'), get('/api/v1/risk/stress-test'), get('/api/v1/risk/concentration')]);
      if (v.status === 'rejected') setFailure(`VaR could not be loaded — ${errorMessage(v.reason)}`);
      else { setFailure(null); setVarData(v.value); }                 // a failed refresh keeps the last VaR shown
      if (s.status === 'fulfilled') setStress(s.value);
      if (c.status === 'fulfilled') setConc(c.value);
      fetch('/api/v1/risk/var/backtest').then((r) => r.json()).then(setBt).catch(() => setBt(null));
    } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const runCustom = async () => {
    const parsed: Record<string, number> = {};
    Object.entries(shocks).forEach(([k, v]) => { const n = Number(v); if (v !== '' && !isNaN(n)) parsed[k] = n / 100; });
    if (!Object.keys(parsed).length) return;
    const r = await fetch('/api/v1/risk/stress-test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ shocks: parsed }),
    });
    setCustom(await r.json());
  };

  const available = varData?.available;
  const worstStress = stress?.scenarios?.length ? Math.max(...stress.scenarios.map((s) => Math.abs(s.total_pnl)), 1) : 1;

  return (
    <div id="var-stress" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><ShieldAlert className="w-3 h-3" /></span>
          <h2 className="section-title">VaR & Stress Testing</h2>
          {available && <span className="section-meta">{varData.observations} obs · {varData.book}</span>}
        </div>
        <button onClick={load} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !varData && !failure && <div className="p-6 text-center text-sm text-text-secondary">Computing VaR…</div>}
      {failure && <div role="alert" className="p-3 mb-2 border border-red/35 bg-red/[0.06] text-xs text-red flex items-start gap-2">
        <span className="flex-1">{failure}{varData ? ' Showing the last VaR loaded.' : ''}</span>
        <button type="button" onClick={load} className="underline shrink-0">Retry</button></div>}

      {varData && !available && !failure && (
        <Unavailable reason={varData.reason} fallback="VaR unavailable — add positions first." measures="Value at risk" />
      )}

      {available && (
        <div className="space-y-3">
          {/* VaR table */}
          <div className="border border-border bg-surface-1 overflow-x-auto">
            <div className="px-3 py-1.5 border-b border-border-subtle bg-surface-2 text-2xs text-text-tertiary uppercase tracking-wider">
              Value at Risk (potential loss)
            </div>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border-subtle text-2xs text-text-tertiary uppercase">
                  <th className="text-left py-2 px-3 font-medium">Method</th>
                  <th className="text-right py-2 px-3 font-medium">95% · 1d</th>
                  <th className="text-right py-2 px-3 font-medium">95% · 10d</th>
                  <th className="text-right py-2 px-3 font-medium">99% · 1d</th>
                  <th className="text-right py-2 px-3 font-medium">99% · 10d</th>
                </tr>
              </thead>
              <tbody>
                {(['historical', 'parametric', 'monte_carlo'] as const).map((m) => (
                  <tr key={m} className="border-b border-border-subtle last:border-0">
                    <td className="py-2 px-3 capitalize text-text-primary">{m.replace('_', ' ')}</td>
                    <td className="py-2 px-3 text-right font-mono text-red">{usd(varData.var['95'][m]['1d'])}</td>
                    <td className="py-2 px-3 text-right font-mono text-red">{usd(varData.var['95'][m]['10d'])}</td>
                    <td className="py-2 px-3 text-right font-mono text-red">{usd(varData.var['99'][m]['1d'])}</td>
                    <td className="py-2 px-3 text-right font-mono text-red">{usd(varData.var['99'][m]['10d'])}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {varData.tail_risk && (
              <div className="px-3 py-2 border-t border-border-subtle grid md:grid-cols-3 gap-3 text-xs">
                <div><div className="text-2xs text-text-tertiary uppercase mb-0.5">Expected shortfall 97.5% · 1d</div>
                  <div className="font-mono text-red">{usd(varData.tail_risk.expected_shortfall_975.historical)} <span className="text-text-tertiary font-sans">historical</span></div>
                  <div className="font-mono text-text-secondary">{usd(varData.tail_risk.expected_shortfall_975.filtered_hs)} <span className="text-text-tertiary font-sans">filtered HS</span> · {usd(varData.tail_risk.expected_shortfall_975.normal)} <span className="text-text-tertiary font-sans">normal</span></div></div>
                <div><div className="text-2xs text-text-tertiary uppercase mb-0.5">95% · 1d, volatility-aware</div>
                  <div className="font-mono text-text-secondary">{usd(varData.tail_risk.var_95_1d_models.ewma_094)} <span className="text-text-tertiary font-sans">EWMA</span> · {usd(varData.tail_risk.var_95_1d_models.filtered_hs)} <span className="text-text-tertiary font-sans">FHS</span></div>
                  <div className="font-mono text-text-secondary">{usd(varData.tail_risk.var_95_1d_models.cornish_fisher)} <span className="text-text-tertiary font-sans">Cornish–Fisher (skew {varData.tail_risk.pnl_moments.skew}, ex. kurt {varData.tail_risk.pnl_moments.excess_kurtosis})</span></div></div>
                <div><div className="text-2xs text-text-tertiary uppercase mb-0.5">VaR backtest (recorded VaR vs realised)</div>
                  {bt?.available ? <>
                    <div className={bt.traffic_light === 'green' ? 'text-green' : bt.traffic_light === 'yellow' ? 'text-amber' : 'text-red'}>{bt.traffic_light} zone · {bt.exceptions} breaches / {bt.days} days (expected {bt.expected})</div>
                    <div className="text-text-tertiary">Kupiec p {bt.kupiec_p} · independence p {bt.christoffersen_ind_p}</div></>
                    : <div className="text-text-tertiary">{bt?.reason ?? '—'}</div>}</div>
                <div className="md:col-span-3 text-[10px] text-text-tertiary">{varData.tail_risk.notes}</div>
              </div>)}
            {varData.method && <p className="text-2xs text-text-tertiary">Measure: {varData.method.measure}. Horizon: {varData.method.horizons}. Sample: {varData.observations} daily P&L observations{varData.sample?.from ? ` (${varData.sample.from} → ${varData.sample.to})` : ''}. {varData.method.exclusions}. {varData.method.signed_tail_returns}.</p>}
            {varData.component_var_95_1d?.length > 0 && (
              <div className="px-3 py-2 border-t border-border-subtle">
                <BarList title="VaR contribution (95% 1d) — positive adds risk, negative hedges" diverging labelWidth="5rem"
                  posColor="#e66767" negColor="#199e70" fmt={(v) => usd(v)}
                  data={[...varData.component_var_95_1d].sort((a, b) => b.component_var - a.component_var)
                    .map((c) => ({ label: c.symbol, value: c.component_var, sub: `${fixedDp((c.pct_of_var * 100), 0)}%` }))} />
              </div>
            )}
          </div>

          {/* Predefined stress scenarios */}
          {stress?.available && (
            <div className="p-3 bg-surface-1 border border-border space-y-2">
              <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Historical Stress Scenarios (est. P&L)</div>
              {stress.scenarios.map((s) => {
                const w = (Math.abs(s.total_pnl) / worstStress) * 100;
                return (
                  <div key={s.id} className="flex items-center gap-2 text-xs">
                    <span className="w-52 shrink-0 text-text-secondary truncate">{s.label}</span>
                    <div className="flex-1 h-3 bg-surface-3 relative">
                      <div className={`absolute top-0 bottom-0 left-0 ${s.total_pnl < 0 ? 'bg-red' : 'bg-green'}`} style={{ width: `${w}%` }} />
                    </div>
                    <span className={`w-24 text-right font-mono ${s.total_pnl < 0 ? 'text-red' : 'text-green'}`}>{usd(s.total_pnl)}</span>
                  </div>
                );
              })}
            </div>
          )}

          {/* Custom scenario builder */}
          <div className="p-3 bg-surface-1 border border-border">
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-2">Custom Scenario — shock factors (% return)</div>
            <div className="workspace-controls flex flex-wrap items-end gap-2">
              {CUSTOM_FACTORS.map(([key, label]) => (
                <div key={key} className="w-24">
                  <label className="text-2xs text-text-tertiary">{label} %</label>
                  <input value={shocks[key] ?? ''} onChange={(e) => setShocks({ ...shocks, [key]: e.target.value })}
                    placeholder="-20" className="w-full bg-surface-2 border border-border-subtle px-2 py-1 text-sm font-mono text-text-primary" />
                </div>
              ))}
              <button onClick={runCustom} className="px-3 py-1 border border-bloomberg-border bg-bloomberg-muted text-bloomberg text-xs hover:bg-bloomberg/20">Run</button>
              {custom?.available && (
                <div className="text-sm font-mono ml-2">
                  Est. P&L: <span className={custom.total_pnl < 0 ? 'text-red' : 'text-green'}>{usd(custom.total_pnl)}</span>
                </div>
              )}
            </div>
          </div>

          {/* Concentration */}
          {conc?.available && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
              {[
                ['Largest Name (gross)', `${conc.largest_name} ${fixedDp((conc.largest_weight * 100), 0)}%`],
                ['Top-5 (gross)', `${fixedDp((conc.top5_concentration * 100), 0)}%`],
                ['HHI', fixedDp(conc.hhi, 2)],
                [`Single-name breaches${conc.single_name_limit != null && conc.limit_basis?.includes('NAV') ? ` (>${fixedDp((conc.single_name_limit * 100), 0)}% NAV)` : ''}`,
                  `${conc.breaches.length}${conc.warnings?.length ? ` · ${conc.warnings.length} warn` : ''}`,
                  conc.breaches.length ? 'text-red' : conc.warnings?.length ? 'text-amber' : 'text-green'],
              ].map(([label, val, tone]) => (
                <div key={label as string} className="p-2 bg-surface-1 border border-border">
                  <div className="text-2xs text-text-tertiary uppercase tracking-wider">{label}</div>
                  <div className={`text-sm font-mono font-bold ${(tone as string) || 'text-text-primary'}`}>{val}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
