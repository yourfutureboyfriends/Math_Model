import { openPanel } from '@/lib/commands';
/**
 * MacroStudio — Discretionary Macro Thesis & Trade Execution Workstation
 * Connects human macro analysis to systematic regime models:
 *   Top:     Regime Ground Truth from the platform model vs. PM active stance
 *   Left:    Thesis Builder + Invalidation Guardrails
 *   Right:   Risk-Parity Tilt Visualization (Baseline → Target)
 *   Bottom:  Generated Trade Tickets → Stage to Blotter
 *   Footer:  Human Alpha Scorecard vs. Systematic Baseline
 */
import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, ChevronDown, PlusCircle, XCircle } from 'lucide-react';
import { UkPilot } from './UkPilot';
import { actorHeaders } from '@/lib/actor';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';

type AssetClass = 'EQUITY' | 'RATES' | 'COMMODITIES' | 'CRYPTO' | 'CASH';
type ThesisStatus = 'ACTIVE' | 'INVALIDATED' | 'EXPIRED' | 'ARCHIVED';

interface MacroThesis {
  id: string;
  fund_id: string;
  created_at: string;
  author: string;
  target_asset_class: AssetClass;
  thesis_summary: string;
  catalyst_event: string;
  invalidation_metric: string;
  invalidation_operator: string;
  invalidation_threshold: number;
  time_horizon_days: number;
  suggested_tilt_pct: number;
  status: ThesisStatus;
  invalidation_reason?: string;
}

interface TiltAllocation {
  asset_class: AssetClass;
  baseline_weight_pct: number;
  discretionary_tilt_pct: number;
  final_target_weight_pct: number;
  rationale: string;
  proxy_ticker: string;
}

interface GeneratedTrade {
  symbol: string;
  action: 'BUY' | 'SELL';
  asset_class: AssetClass;
  current_weight_pct: number;
  target_weight_pct: number;
  weight_delta_pct: number;
  suggested_shares: number;
  estimated_price: number;
  notional_value: number;
  thesis: string;
  order_type: string;
}

interface MacroStudioReport {
  regime: string;
  regime_description: string;
  growth_score: number | null;
  inflation_score: number | null;
  fund_nav: number;
  theses: MacroThesis[];
  allocations: TiltAllocation[];
  proposed_trades: GeneratedTrade[];
  governance_passed: boolean;
  governance_notes: string[];
}

interface Attribution {
  performance_status?: string;
  total_theses: number;
  active_theses: number;
  total_net_return_bps: number | null;
}

const AC_COLOR: Record<AssetClass, string> = {
  EQUITY: 'text-bloomberg',
  RATES: 'text-blue',
  COMMODITIES: 'text-amber',
  CRYPTO: 'text-green',
  CASH: 'text-text-secondary',
};

const AC_BG: Record<AssetClass, string> = {
  EQUITY: 'bg-bloomberg/15',
  RATES: 'bg-blue/15',
  COMMODITIES: 'bg-amber/15',
  CRYPTO: 'bg-green/15',
  CASH: 'bg-surface-3',
};

const STATUS_ICON: Record<ThesisStatus, JSX.Element> = {
  ACTIVE: <CheckCircle2 size={12} className="text-green" />,
  INVALIDATED: <XCircle size={12} className="text-red" />,
  EXPIRED: <AlertTriangle size={12} className="text-amber" />,
  ARCHIVED: <ChevronDown size={12} className="text-text-tertiary" />,
};

const OPERATORS = ['>', '<', '>=', '<='] as const;
const ASSET_CLASSES: AssetClass[] = ['EQUITY', 'RATES', 'COMMODITIES', 'CRYPTO', 'CASH'];

const COMMON_METRICS = ['US_02Y', 'US_10Y', 'VIX', 'SPY', 'DXY', 'BTC-USD', 'CRUDE_OIL'];

const bps = (v: number) => `${v > 0 ? '+' : ''}${v} bps`;
const pct = (v: number, dp = 1) => `${v >= 0 ? '+' : ''}${fixedDp(v, dp)}%`;
const money = (v: number) =>
  v >= 1e9 ? `$${fixedDp(v / 1e9, 2)}B` : v >= 1e6 ? `$${fixedDp(v / 1e6, 1)}M` : `$${fixedDp(v, 0)}`;

function WgtBar({ baseline, target }: { baseline: number; target: number }) {
  const tilt = target - baseline;
  return (
    <div className="flex items-center gap-2 text-[10px]">
      <div className="relative w-32 h-2 bg-surface-3 rounded-full overflow-hidden">
        <div className="absolute inset-y-0 left-0 bg-bloomberg/40 rounded-full" style={{ width: `${baseline}%` }} />
        {tilt !== 0 && (
          <div
            className={cn('absolute inset-y-0 rounded-full', tilt > 0 ? 'bg-green/70' : 'bg-red/60')}
            style={
              tilt > 0
                ? { left: `${baseline}%`, width: `${tilt}%` }
                : { left: `${target}%`, width: `${Math.abs(tilt)}%` }
            }
          />
        )}
      </div>
      <span className="font-mono w-10">{fixedDp(target, 1)}%</span>
    </div>
  );
}

export function MacroStudioSection() {
  const [report, setReport] = useState<MacroStudioReport | null>(null);
  const [attribution, setAttribution] = useState<Attribution | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stageResult, setStageResult] = useState<string | null>(null);
  const [stagingBusy, setStagingBusy] = useState(false);
  const [showThesisForm, setShowThesisForm] = useState(false);
  const [includeArchived, setIncludeArchived] = useState(false);

  const [thesisForm, setThesisForm] = useState({
    target_asset_class: 'EQUITY' as AssetClass,
    thesis_summary: '',
    catalyst_event: '',
    invalidation_metric: 'US_02Y',
    invalidation_operator: '>' as '>' | '<' | '>=' | '<=',
    invalidation_threshold: '',
    time_horizon_days: '30',
    suggested_tilt_pct: '0',
  });

  const loadReport = async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await fetch('/api/v1/macro-studio/report', { headers: { ...actorHeaders() } });
      if (!r.ok) throw new Error(await r.text());
      setReport(await r.json());
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  const loadAttribution = async () => {
    try {
      const r = await fetch('/api/v1/macro-studio/alpha-attribution', { headers: { ...actorHeaders() } });
      if (r.ok) setAttribution(await r.json());
    } catch { /* silent */ }
  };

  useEffect(() => {
    loadReport();
    loadAttribution();
  }, []);

  const submitThesis = async () => {
    const payload = {
      ...thesisForm,
      invalidation_threshold: parseFloat(thesisForm.invalidation_threshold) || 0,
      time_horizon_days: parseInt(thesisForm.time_horizon_days) || 30,
      suggested_tilt_pct: parseFloat(thesisForm.suggested_tilt_pct) || 0,
    };
    try {
      const r = await fetch('/api/v1/macro-studio/theses', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...actorHeaders() },
        body: JSON.stringify(payload),
      });
      if (!r.ok) {
        const errBody = await r.json().catch(() => ({}));
        setStageResult(`Error saving thesis: ${errBody?.detail ?? `HTTP ${r.status}`}`);
        return;
      }
      setShowThesisForm(false);
      setThesisForm({
        target_asset_class: 'EQUITY', thesis_summary: '', catalyst_event: '',
        invalidation_metric: 'US_02Y', invalidation_operator: '>', invalidation_threshold: '',
        time_horizon_days: '30', suggested_tilt_pct: '0',
      });
      loadReport();
    } catch {
      setStageResult('Error: network failure saving thesis');
    }
  };

  const archiveThesis = async (id: string) => {
    try {
      const r = await fetch(`/api/v1/macro-studio/theses/${id}/archive`, { method: 'POST', headers: actorHeaders() });
      if (!r.ok) {
        const errBody = await r.json().catch(() => ({}));
        setStageResult(`Error archiving thesis: ${errBody?.detail ?? `HTTP ${r.status}`}`);
        return;
      }
      loadReport();
    } catch {
      setStageResult('Error: network failure archiving thesis');
    }
  };

  const stageAllTrades = async () => {
    setStagingBusy(true);
    setStageResult(null);
    try {
      const r = await fetch('/api/v1/macro-studio/stage-blotter', {
        method: 'POST', headers: { 'Content-Type': 'application/json', ...actorHeaders() },
        body: JSON.stringify({}),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setStageResult(`Error staging trades: ${data?.detail ?? `HTTP ${r.status}`}`);
        return;
      }
      setStageResult(data.message ?? 'Done');
      loadReport();
    } catch (e) { setStageResult('Error: failed to stage trades'); }
    finally { setStagingBusy(false); }
  };

  const tiltMagnitude = useMemo(
    () => report?.allocations.reduce((s, a) => s + Math.abs(a.discretionary_tilt_pct), 0) ?? 0,
    [report]
  );

  const r = report;

  return (
    <div className="terminal-section space-y-4">
      <UkPilot theses={r?.theses ?? []} />
      {loading && !r && <p>Loading Macro Studio…</p>}
      {error && <p role="alert">{error}</p>}
      {/* Header */}
      <div className="section-header">
        <div className="section-header-left">
          <span className="section-tag" aria-hidden />
          <h2 className="section-title">Macro Studio</h2>
          <button className="text-xs text-bloomberg" onClick={() => openPanel('stock-ideas')}>Screen stocks for a macro thesis</button>
          <span className="text-[10px] text-text-tertiary ml-2">Discretionary Thesis & Trade Bridge</span>
        </div>
        <button onClick={loadReport} className="text-[10px] text-bloomberg hover:underline">Refresh</button>
      </div>

      {/* ── REGIME GROUND TRUTH ── */}
      {r && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
          <div className="border border-bloomberg/30 bg-bloomberg/5 rounded-lg p-3">
            <div className="text-[10px] uppercase tracking-widest text-bloomberg mb-1">Machine Regime</div>
            <div className="text-sm font-bold text-bloomberg">{r.regime}</div>
            <div className="text-[11px] text-text-secondary mt-1">{r.regime_description}</div>
            <div className="grid grid-cols-2 gap-1 mt-2 text-[10px] font-mono">
              {r.growth_score != null && <span>Growth: {fixedDp(r.growth_score * 100, 0)}</span>}
              {r.inflation_score != null && <span>Inflation: {fixedDp(r.inflation_score * 100, 0)}</span>}
            </div>
          </div>
          <div className="border border-border bg-surface-2 rounded-lg p-3">
            <div className="text-[10px] uppercase tracking-widest text-text-tertiary mb-1">Fund NAV</div>
            <div className="text-xl font-bold font-mono">{money(r.fund_nav)}</div>
            <div className="text-[10px] mt-1">Active Theses: <span className="font-mono text-bloomberg">{r.theses.filter(t => t.status === 'ACTIVE').length}</span></div>
            <div className="text-[10px]">Total Tilt: <span className={cn('font-mono', tiltMagnitude > 10 ? 'text-amber' : 'text-green')}>{fixedDp(tiltMagnitude, 1)}%</span></div>
          </div>
          <div className={cn('border rounded-lg p-3', r.governance_passed ? 'border-green/30 bg-green/5' : 'border-red/30 bg-red/5')}>
            <div className="text-[10px] uppercase tracking-widest mb-1">Governance</div>
            <div className={cn('text-sm font-bold', r.governance_passed ? 'text-green' : 'text-red')}>
              {r.governance_passed ? '✓ All Limits Passed' : '⚠ Limits Breached & Bounded'}
            </div>
            <div className="mt-2 space-y-0.5">
              {r.governance_notes.map((n, i) => (
                <div key={i} className="text-[10px] text-amber">{n}</div>
              ))}
              {r.governance_notes.length === 0 && <div className="text-[10px] text-text-tertiary">No constraints binding.</div>}
            </div>
          </div>
        </div>
      )}

      {/* ── ALLOCATION TILTS ── */}
      {r && (
        <div className="border border-border rounded-lg p-3 bg-surface-1">
          <div className="text-[11px] font-semibold mb-2">Asset Allocation — Baseline vs. Target</div>
          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className="text-text-tertiary text-left border-b border-border-subtle">
                  {['Asset Class', 'Proxy', 'Baseline', 'Tilt', 'Target', 'Weight bar', 'Rationale'].map(h => (
                    <th key={h} className="pb-1 pr-3 font-normal">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {r.allocations.map(a => (
                  <tr key={a.asset_class} className="border-t border-border-subtle">
                    <td className="py-1.5 pr-3">
                      <span className={cn('font-mono text-[10px] px-1 rounded', AC_BG[a.asset_class], AC_COLOR[a.asset_class])}>{a.asset_class}</span>
                    </td>
                    <td className="pr-3 font-mono">{a.proxy_ticker}</td>
                    <td className="pr-3 font-mono">{fixedDp(a.baseline_weight_pct, 1)}%</td>
                    <td className={cn('pr-3 font-mono font-semibold', a.discretionary_tilt_pct > 0 ? 'text-green' : a.discretionary_tilt_pct < 0 ? 'text-red' : 'text-text-tertiary')}>
                      {pct(a.discretionary_tilt_pct)}
                    </td>
                    <td className="pr-3 font-mono font-semibold">{fixedDp(a.final_target_weight_pct, 1)}%</td>
                    <td className="pr-3"><WgtBar baseline={a.baseline_weight_pct} target={a.final_target_weight_pct} /></td>
                    <td className="text-[10px] text-text-secondary max-w-[200px] truncate" title={a.rationale}>{a.rationale}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ── THESES ── */}
      <div className="border border-border rounded-lg p-3 bg-surface-1">
        <div className="flex items-center justify-between mb-2">
          <div className="text-[11px] font-semibold">Active Macro Theses</div>
          <div className="flex items-center gap-2">
            <label className="flex items-center gap-1 text-[10px] text-text-secondary cursor-pointer">
              <input type="checkbox" checked={includeArchived} onChange={e => setIncludeArchived(e.target.checked)} className="w-3 h-3" />
              Show archived
            </label>
            <button
              onClick={() => setShowThesisForm(v => !v)}
              className="flex items-center gap-1 text-[11px] text-bloomberg hover:underline"
            >
              <PlusCircle size={12} /> New thesis
            </button>
          </div>
        </div>

        {/* New Thesis Form */}
        {showThesisForm && (
          <div className="mb-3 p-3 border border-bloomberg/30 bg-bloomberg/5 rounded-lg space-y-2">
            <div className="text-[11px] font-semibold text-bloomberg">Add Macro Thesis</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px]">
              <label className="flex flex-col gap-0.5">
                Asset class
                <select value={thesisForm.target_asset_class}
                  onChange={e => setThesisForm(f => ({ ...f, target_asset_class: e.target.value as AssetClass }))}
                  className="bg-surface-1 border border-border rounded px-2 py-1">
                  {ASSET_CLASSES.map(ac => <option key={ac} value={ac}>{ac}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-0.5">
                Suggested tilt (%) — max ±15
                <input type="number" min="-15" max="15" step="0.5"
                  value={thesisForm.suggested_tilt_pct}
                  onChange={e => setThesisForm(f => ({ ...f, suggested_tilt_pct: e.target.value }))}
                  className="bg-surface-1 border border-border rounded px-2 py-1 font-mono" />
              </label>
              <label className="flex flex-col gap-0.5 sm:col-span-2">
                Thesis summary
                <input type="text" value={thesisForm.thesis_summary}
                  onChange={e => setThesisForm(f => ({ ...f, thesis_summary: e.target.value }))}
                  placeholder="E.g. Fed to cut 50 bps at November FOMC due to credit stress"
                  className="bg-surface-1 border border-border rounded px-2 py-1" />
              </label>
              <label className="flex flex-col gap-0.5">
                Catalyst event
                <input type="text" value={thesisForm.catalyst_event}
                  onChange={e => setThesisForm(f => ({ ...f, catalyst_event: e.target.value }))}
                  placeholder="E.g. FOMC November decision"
                  className="bg-surface-1 border border-border rounded px-2 py-1" />
              </label>
              <label className="flex flex-col gap-0.5">
                Time horizon (days)
                <input type="number" min="1" max="365"
                  value={thesisForm.time_horizon_days}
                  onChange={e => setThesisForm(f => ({ ...f, time_horizon_days: e.target.value }))}
                  className="bg-surface-1 border border-border rounded px-2 py-1 font-mono" />
              </label>
            </div>
            <div className="flex items-end gap-2 text-[11px]">
              <label className="flex flex-col gap-0.5 flex-1">
                Invalidation metric
                <select value={thesisForm.invalidation_metric}
                  onChange={e => setThesisForm(f => ({ ...f, invalidation_metric: e.target.value }))}
                  className="bg-surface-1 border border-border rounded px-2 py-1">
                  {COMMON_METRICS.map(m => <option key={m} value={m}>{m}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-0.5 w-20">
                If
                <select value={thesisForm.invalidation_operator}
                  onChange={e => setThesisForm(f => ({ ...f, invalidation_operator: e.target.value as typeof f.invalidation_operator }))}
                  className="bg-surface-1 border border-border rounded px-2 py-1">
                  {OPERATORS.map(o => <option key={o} value={o}>{o}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-0.5 w-28">
                Threshold
                <input type="number" step="any"
                  value={thesisForm.invalidation_threshold}
                  onChange={e => setThesisForm(f => ({ ...f, invalidation_threshold: e.target.value }))}
                  placeholder="4.45"
                  className="bg-surface-1 border border-border rounded px-2 py-1 font-mono" />
              </label>
            </div>
            <div className="text-[10px] text-text-secondary italic">
              The thesis is marked INVALIDATED if <span className="font-mono">{thesisForm.invalidation_metric} {thesisForm.invalidation_operator} {thesisForm.invalidation_threshold || '?'}</span>
            </div>
            <div className="flex gap-2">
              <button onClick={submitThesis}
                disabled={!thesisForm.thesis_summary || !thesisForm.catalyst_event || !thesisForm.invalidation_threshold}
                className="text-[11px] bg-bloomberg text-black px-3 py-1 rounded disabled:opacity-40">Add thesis</button>
              <button onClick={() => setShowThesisForm(false)} className="text-[11px] text-text-secondary hover:text-text-primary">Cancel</button>
            </div>
          </div>
        )}

        {/* Theses list */}
        {r && r.theses.filter(t => includeArchived || t.status !== 'ARCHIVED').length === 0 ? (
          <div className="text-[11px] text-text-tertiary py-2">No active theses — add one to tilt the systematic model.</div>
        ) : (
          <div className="space-y-1.5">
            {r?.theses.filter(t => includeArchived || t.status !== 'ARCHIVED').map(t => (
              <div key={t.id} className={cn('p-2 rounded border text-[11px]',
                t.status === 'ACTIVE' ? 'border-green/20 bg-green/5' :
                t.status === 'INVALIDATED' ? 'border-red/20 bg-red/5' : 'border-border bg-surface-2')}>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    {STATUS_ICON[t.status]}
                    <span className={cn('font-semibold', AC_COLOR[t.target_asset_class])}>{t.target_asset_class}</span>
                    <span className={cn('font-mono text-[10px]', t.suggested_tilt_pct > 0 ? 'text-green' : 'text-red')}>
                      {pct(t.suggested_tilt_pct)} tilt
                    </span>
                    <span className="text-text-tertiary text-[10px]">· {t.time_horizon_days}d · {t.author}</span>
                  </div>
                  {t.status !== 'ARCHIVED' && (
                    <button onClick={() => archiveThesis(t.id)} className="text-[10px] text-text-tertiary hover:text-red ml-auto shrink-0">archive</button>
                  )}
                </div>
                <div className="mt-1 text-text-primary">{t.thesis_summary}</div>
                <div className="mt-0.5 text-text-secondary text-[10px]">Catalyst: {t.catalyst_event}</div>
                <div className="text-[10px] text-text-tertiary">
                  Invalidate if <span className="font-mono">{t.invalidation_metric} {t.invalidation_operator} {t.invalidation_threshold}</span>
                </div>
                {t.status === 'INVALIDATED' && t.invalidation_reason && (
                  <div className="mt-1 text-[10px] text-red">{t.invalidation_reason}</div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ── PROPOSED TRADES ── */}
      {r && r.proposed_trades.length > 0 && (
        <div className="border border-border rounded-lg p-3 bg-surface-1">
          <div className="flex items-center justify-between mb-2">
            <div className="text-[11px] font-semibold">Generated Trade Tickets</div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] text-text-tertiary">
                {r.proposed_trades.length} order{r.proposed_trades.length !== 1 ? 's' : ''} · {money(r.proposed_trades.reduce((s, t) => s + t.notional_value, 0))} notional
              </span>
              <button
                onClick={stageAllTrades}
                disabled={stagingBusy || !r.governance_passed}
                className="flex items-center gap-1 text-[11px] bg-bloomberg disabled:bg-bloomberg/30 text-black px-3 py-1 rounded"
              >
                {stagingBusy ? 'Staging…' : '→ Stage to Blotter'}
              </button>
            </div>
          </div>
          {!r.governance_passed && (
            <div className="text-[10px] text-amber mb-2">⚠ Governance bounds breached — review notes above before staging.</div>
          )}
          {stageResult && (
            <div className={cn('text-[11px] rounded px-2 py-1 mb-2', stageResult.startsWith('Error') ? 'text-red bg-red/10' : 'text-green bg-green/10')}>
              {stageResult}
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className="text-text-tertiary text-left border-b border-border-subtle">
                  {['Action', 'Symbol', 'Class', 'Shares', 'Est. price', 'Notional', 'Weight Δ', 'Order type', 'Decision rationale'].map(h => (
                    <th key={h} className="pb-1 pr-3 font-normal">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {r.proposed_trades.map((t, i) => (
                  <tr key={i} className="border-t border-border-subtle">
                    <td className="py-1.5 pr-3">
                      <span className={cn('font-bold', t.action === 'BUY' ? 'text-green' : 'text-red')}>{t.action}</span>
                    </td>
                    <td className="pr-3 font-mono font-semibold">{t.symbol}</td>
                    <td className="pr-3">
                      <span className={cn('text-[10px] px-1 rounded font-mono', AC_BG[t.asset_class], AC_COLOR[t.asset_class])}>{t.asset_class}</span>
                    </td>
                    <td className="pr-3 font-mono">{t.suggested_shares.toLocaleString()}</td>
                    <td className="pr-3 font-mono">${t.estimated_price.toLocaleString()}</td>
                    <td className="pr-3 font-mono">{money(t.notional_value)}</td>
                    <td className={cn('pr-3 font-mono font-semibold', t.weight_delta_pct > 0 ? 'text-green' : 'text-red')}>
                      {pct(t.weight_delta_pct)}
                    </td>
                    <td className="pr-3 text-text-secondary">{t.order_type}</td>
                    <td className="min-w-56 whitespace-normal text-text-secondary">{t.thesis}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {r && r.proposed_trades.length === 0 && (
        <div className="text-[11px] text-text-tertiary border border-border rounded-lg p-3">
          No rebalancing trades needed — portfolio weights match regime targets within 0.5% tolerance.
        </div>
      )}

      {/* ── HUMAN ALPHA SCORECARD ── */}
      {attribution && (
        <div className="border border-border rounded-lg p-3 bg-surface-1">
          <div className="text-[11px] font-semibold mb-3">Human Alpha Scorecard</div>
          {attribution.performance_status !== "reconciled" || attribution.total_net_return_bps == null ? "Insufficient recorded history" : bps(attribution.total_net_return_bps)}
        </div>
      )}
    </div>
  );
}
