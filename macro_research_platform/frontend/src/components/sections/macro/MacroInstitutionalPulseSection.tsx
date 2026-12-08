// Institutional Macro Command Pulse — Live Official Funding/Repo Stress (OFR),
// Cross-Asset Vol & Tail Skew (CBOE), G7/G10 FX-Hedged Sovereign Yields (US/ECB/MOF/BoC/RBA/BIS),
// Promoted ML Signals, Interactive ECharts Visuals & Quick Launch into Bloomberg Macro Desk Workstations.
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { Activity, ArrowUpRight, Globe2, RefreshCw, ShieldAlert, Sparkles } from 'lucide-react';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { goMarkets } from '@/lib/marketsRoute';
import { setHubMode } from '@/lib/hubMode';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';

interface SovereignRow {
  country: string;
  currency: string;
  unhedged_10y_pct: number;
  fx_hedge_pickup_bps: number;
  hedged_10y_pct: number;
  spread_vs_domestic_bps: number | null;
}

interface PulseResponse {
  as_of: string;
  base_currency: string;
  funding_stress: {
    available: boolean;
    stress_regime?: string;
    stress_flags?: string[];
    spreads_bps?: { sofr_minus_effr: number | null; gcf_minus_triparty: number | null; sofr_minus_tgcr: number | null };
    series?: Record<string, { value: number; as_of: string }>;
    error?: string;
  };
  vol_surface: {
    available: boolean;
    term_structure?: { vix_1m: number | null; vix_3m: number | null; vix_to_vix3m_ratio: number | null; regime: string };
    tail_and_vol_of_vol?: { skew: number | null; vvix: number | null; tail_regime: string };
    errors?: Record<string, string>;
  };
  global_sovereigns: {
    available: boolean;
    sources_ok: string[];
    ranked: SovereignRow[];
  };
  institutional_feeds: {
    configured_count: number;
    domains?: Record<string, { configured: boolean; provider?: string }>;
  };
  promoted_ml: {
    eligible: boolean;
    model_id?: string | null;
    reason?: string;
    signals?: Record<string, number>;
  };
}

const DESK_SHORTCUTS: ReadonlyArray<{ code: string; label: string }> = [
  { code: 'REPO', label: 'OFR Repo' },
  { code: 'VOLS', label: 'Vol Surface' },
  { code: 'FXWB', label: 'FX-Hedged WB' },
  { code: 'DLV', label: 'UST CTD/DLV' },
  { code: 'SWPM', label: 'Swap Manager' },
  { code: 'CDSW', label: 'CDS Pricer' },
  { code: 'GWIRP', label: 'Global WIRP' },
  { code: 'FIATTR', label: 'PORT Attrib' },
  { code: 'MRSK', label: 'Macro Risk Ops' },
];

const BASE_CCYS = ['USD', 'EUR', 'GBP', 'JPY'] as const;

export function MacroInstitutionalPulseSection() {
  const [base, setBase] = useState<string>('USD');
  const [data, setData] = useState<PulseResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const theme = useChartTheme();

  const load = useCallback(async (ccy: string) => {
    setLoading(true);
    setErr(null);
    try {
      setData(await apiCall<PulseResponse>(`/api/v1/macro/institutional-pulse?base_currency=${encodeURIComponent(ccy)}`));
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(base);
  }, [base, load]);

  const fs = data?.funding_stress;
  const vs = data?.vol_surface;
  const topSov = data?.global_sovereigns.ranked[0] ?? null;
  const feedTotal = Object.keys(data?.institutional_feeds.domains ?? {}).length;

  const stressTone =
    fs?.stress_regime === 'STRESSED' ? 'text-red' : fs?.stress_regime === 'WATCH' ? 'text-amber' : 'text-green';
  const stressBorder =
    fs?.stress_regime === 'STRESSED' ? 'border-t-red' : fs?.stress_regime === 'WATCH' ? 'border-t-amber' : 'border-t-green';
  const volTone =
    vs?.term_structure?.regime === 'BACKWARDATION_STRESS'
      ? 'text-red'
      : vs?.term_structure?.regime === 'FLAT_ELEVATED'
        ? 'text-amber'
        : 'text-green';
  const volBorder =
    vs?.term_structure?.regime === 'BACKWARDATION_STRESS'
      ? 'border-t-red'
      : vs?.term_structure?.regime === 'FLAT_ELEVATED'
        ? 'border-t-amber'
        : 'border-t-green';

  // Chart 1: OFR Funding Spreads (bps)
  const repoOption = useMemo<EChartsCoreOption | null>(() => {
    if (!fs?.available || !fs.spreads_bps) return null;
    const rows = [
      { label: 'SOFR−EFFR', val: fs.spreads_bps.sofr_minus_effr },
      { label: 'GCF−Tri', val: fs.spreads_bps.gcf_minus_triparty },
      { label: 'SOFR−TGCR', val: fs.spreads_bps.sofr_minus_tgcr },
    ].filter((r): r is { label: string; val: number } => r.val != null && Number.isFinite(r.val));
    if (!rows.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 36, right: 12, top: 22, bottom: 26 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { type: 'category', data: rows.map((r) => r.label), ...ax, splitLine: { show: false } },
      yAxis: { type: 'value', name: 'bp', ...ax },
      series: [
        {
          type: 'bar',
          barMaxWidth: 28,
          data: rows.map((r) => ({
            value: Number(fixedDp(r.val, 1)),
            itemStyle: {
              borderRadius: r.val >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4],
              color: Math.abs(r.val) >= 15 ? theme.red : Math.abs(r.val) >= 8 ? theme.amber : theme.series[0],
            },
          })),
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: alpha(theme.amber, 0.7), type: 'dashed', width: 1 },
            label: { formatter: 'Watch 15bp', fontSize: 9, color: theme.amber, position: 'insideEndTop' },
            data: [{ yAxis: 15 }],
          },
        },
      ],
    };
  }, [fs, theme]);

  // Chart 2: CBOE Vol Term Slope & Tail Metrics
  const volOption = useMemo<EChartsCoreOption | null>(() => {
    if (!vs?.available || !vs.term_structure) return null;
    const v1 = vs.term_structure.vix_1m;
    const v3 = vs.term_structure.vix_3m;
    if (v1 == null && v3 == null) return null;
    const ax = axisStyle(theme);
    const pts = [
      ...(v1 != null ? [{ label: 'VIX 1M', val: v1 }] : []),
      ...(v3 != null ? [{ label: 'VIX 3M', val: v3 }] : []),
    ];
    const lineColor =
      vs.term_structure.regime === 'BACKWARDATION_STRESS'
        ? theme.red
        : vs.term_structure.regime === 'FLAT_ELEVATED'
          ? theme.amber
          : theme.green;
    return {
      grid: { left: 36, right: 16, top: 22, bottom: 26 },
      toolbox: { show: false },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: pts.map((p) => p.label), ...ax, splitLine: { show: false } },
      yAxis: { type: 'value', scale: true, ...ax },
      series: [
        {
          name: 'Implied Vol',
          type: 'line',
          data: pts.map((p) => Number(fixedDp(p.val, 2))),
          symbolSize: 8,
          lineStyle: { width: 2.5, color: lineColor },
          itemStyle: { color: lineColor },
          areaStyle: { color: alpha(lineColor, 0.14) },
          label: { show: true, position: 'top', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        },
      ],
    };
  }, [vs, theme]);

  // Chart 3: G7/G10 Unhedged vs FX-Hedged 10Y Yields
  const sovOption = useMemo<EChartsCoreOption | null>(() => {
    const rows = (data?.global_sovereigns.ranked ?? []).slice(0, 6);
    if (!rows.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 48, right: 16, top: 24, bottom: 22, containLabel: true },
      toolbox: { show: false },
      legend: { show: true, top: 0, right: 0, itemWidth: 10, itemHeight: 6, textStyle: { fontSize: 10 } },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      yAxis: {
        type: 'category',
        inverse: true,
        data: rows.map((r) => `${r.currency}`),
        ...ax,
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Unhedged',
          type: 'bar',
          barMaxWidth: 9,
          itemStyle: { color: alpha(theme.series[0], 0.55), borderRadius: [0, 3, 3, 0] },
          data: rows.map((r) => Number(fixedDp(r.unhedged_10y_pct, 2))),
        },
        {
          name: `${base}-Hedged`,
          type: 'bar',
          barMaxWidth: 9,
          itemStyle: { color: theme.accent, borderRadius: [0, 3, 3, 0] },
          data: rows.map((r) => Number(fixedDp(r.hedged_10y_pct, 2))),
        },
      ],
    };
  }, [base, data?.global_sovereigns.ranked, theme]);

  const hasVisuals = Boolean(repoOption ?? volOption ?? sovOption);

  return (
    <section aria-label="Institutional macro pulse" className="overflow-hidden rounded-xl border border-border bg-surface-1 shadow-sm">
      <header
        data-panel-head
        className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-gradient-to-r from-surface-2/80 via-surface-1 to-surface-1 px-4 py-2.5"
      >
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold tracking-tight text-text-primary">Institutional Macro Pulse</h2>
          <span className="rounded bg-surface-2 px-1.5 py-0.5 text-2xs font-mono text-text-tertiary">
            OFR Repo · CBOE Vol/Skew · G7/G10 FX-Hedged Curves · Promoted ML
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="text-2xs text-text-tertiary">Base</span>
          {BASE_CCYS.map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setBase(c)}
              className={`rounded px-1.5 py-0.5 text-2xs font-mono border transition-colors ${
                base === c
                  ? 'border-bloomberg text-bloomberg bg-bloomberg/15 font-semibold'
                  : 'border-border text-text-secondary hover:text-text-primary'
              }`}
            >
              {c}
            </button>
          ))}
          <button
            type="button"
            onClick={() => void load(base)}
            disabled={loading}
            aria-label="Refresh institutional macro pulse"
            className="ml-1 inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-2xs font-mono text-text-secondary transition-colors hover:border-bloomberg/50 hover:text-text-primary"
          >
            <RefreshCw size={11} className={loading ? 'animate-spin' : ''} />
            {loading ? 'Loading' : 'Refresh'}
          </button>
        </div>
      </header>

      {err && <div className="px-4 py-2 text-xs font-mono text-amber border-b border-border">{err}</div>}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-px bg-border">
        {/* 1. OFR Funding & Repo Stress */}
        <button
          type="button"
          onClick={() => goMarkets('REPO')}
          className={`group flex flex-col items-start border-t-2 ${fs?.available ? stressBorder : 'border-t-transparent'} bg-surface-1 p-3.5 text-left transition-colors hover:bg-surface-2`}
        >
          <span className="flex w-full items-center justify-between text-xs text-text-secondary">
            <span className="inline-flex items-center gap-1.5"><ShieldAlert size={13} /> Funding &amp; Repo (OFR)</span>
            <ArrowUpRight size={12} className="opacity-50 group-hover:opacity-100" />
          </span>
          <strong className={`my-1.5 font-mono text-base font-bold ${fs?.available ? stressTone : 'text-text-tertiary'}`}>
            {fs?.available ? (fs.stress_regime ?? 'NORMAL') : 'Offline / Cached'}
          </strong>
          <span className="text-2xs font-mono text-text-tertiary">
            {fs?.available
              ? `SOFR−EFFR ${fs.spreads_bps?.sofr_minus_effr != null ? `${fixedDp(fs.spreads_bps.sofr_minus_effr, 1)}bp` : '—'} · GCF−Tri ${fs.spreads_bps?.gcf_minus_triparty != null ? `${fixedDp(fs.spreads_bps.gcf_minus_triparty, 1)}bp` : '—'}`
              : 'Open REPO monitor for live OFR STFM'}
          </span>
        </button>

        {/* 2. CBOE Cross-Asset Vol & Tail Skew */}
        <button
          type="button"
          onClick={() => goMarkets('VOLS')}
          className={`group flex flex-col items-start border-t-2 ${vs?.available ? volBorder : 'border-t-transparent'} bg-surface-1 p-3.5 text-left transition-colors hover:bg-surface-2`}
        >
          <span className="flex w-full items-center justify-between text-xs text-text-secondary">
            <span className="inline-flex items-center gap-1.5"><Activity size={13} /> Vol Term &amp; Tail Skew</span>
            <ArrowUpRight size={12} className="opacity-50 group-hover:opacity-100" />
          </span>
          <strong className={`my-1.5 font-mono text-base font-bold ${vs?.available ? volTone : 'text-text-tertiary'}`}>
            {vs?.available ? (vs.term_structure?.regime.replace(/_/g, ' ') ?? 'ACTIVE') : 'Offline / Cached'}
          </strong>
          <span className="text-2xs font-mono text-text-tertiary">
            {vs?.available
              ? `VIX/3M ${vs.term_structure?.vix_to_vix3m_ratio != null ? fixedDp(vs.term_structure.vix_to_vix3m_ratio, 3) : '—'} · SKEW ${vs.tail_and_vol_of_vol?.skew != null ? fixedDp(vs.tail_and_vol_of_vol.skew, 1) : '—'} · VVIX ${vs.tail_and_vol_of_vol?.vvix != null ? fixedDp(vs.tail_and_vol_of_vol.vvix, 1) : '—'}`
              : 'Open VOLS for CBOE VIX9D–6M, SKEW, OVX, GVZ'}
          </span>
        </button>

        {/* 3. G7/G10 FX-Hedged Sovereign Yields */}
        <button
          type="button"
          onClick={() => goMarkets('FXWB')}
          className="group flex flex-col items-start border-t-2 border-t-bloomberg/70 bg-surface-1 p-3.5 text-left transition-colors hover:bg-surface-2"
        >
          <span className="flex w-full items-center justify-between text-xs text-text-secondary">
            <span className="inline-flex items-center gap-1.5"><Globe2 size={13} /> Top {base}-Hedged 10Y</span>
            <ArrowUpRight size={12} className="opacity-50 group-hover:opacity-100" />
          </span>
          <strong className="my-1.5 font-mono text-base font-bold text-bloomberg">
            {topSov ? `${topSov.country} ${fixedDp(topSov.hedged_10y_pct, 2)}%` : 'G7/G10 Curves'}
          </strong>
          <span className="text-2xs font-mono text-text-tertiary">
            {topSov
              ? `Unhedged ${fixedDp(topSov.unhedged_10y_pct, 2)}% · FX pickup ${topSov.fx_hedge_pickup_bps >= 0 ? '+' : ''}${fixedDp(topSov.fx_hedge_pickup_bps, 0)}bp (${data?.global_sovereigns.sources_ok.length ?? 0} CBs)`
              : 'Open FXWB for US/ECB/MOF/BoC/RBA curves'}
          </span>
        </button>

        {/* 4. Promoted ML Alpha & Feed Readiness */}
        <button
          type="button"
          onClick={() => setHubMode('ml')}
          className={`group flex flex-col items-start border-t-2 ${data?.promoted_ml.eligible ? 'border-t-green' : 'border-t-blue/60'} bg-surface-1 p-3.5 text-left transition-colors hover:bg-surface-2`}
        >
          <span className="flex w-full items-center justify-between text-xs text-text-secondary">
            <span className="inline-flex items-center gap-1.5"><Sparkles size={13} /> ML Bridge &amp; Feeds</span>
            <ArrowUpRight size={12} className="opacity-50 group-hover:opacity-100" />
          </span>
          <strong className={`my-1.5 font-mono text-base font-bold ${data?.promoted_ml.eligible ? 'text-green' : 'text-text-primary'}`}>
            {data?.promoted_ml.eligible
              ? `PROMOTED (${Object.keys(data.promoted_ml.signals ?? {}).length} tilts)`
              : `${data?.institutional_feeds.configured_count ?? 0}/${feedTotal || 5} Feeds Active`}
          </strong>
          <span className="text-2xs font-mono text-text-tertiary">
            {data?.promoted_ml.eligible && data.promoted_ml.signals
              ? Object.entries(data.promoted_ml.signals)
                  .slice(0, 4)
                  .map(([k, v]) => `${k} ${v >= 0 ? '+' : ''}${fixedDp(v, 2)}`)
                  .join(' · ')
              : 'ML bridge fail-closed until 2-stage gate passes'}
          </span>
        </button>
      </div>

      {/* Live Interactive Visual Analytics Strip */}
      {hasVisuals && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-px border-t border-border bg-border">
          <div className="bg-surface-1 p-3">
            <div className="mb-1 flex items-center justify-between">
              <span className="text-2xs font-semibold uppercase tracking-wider text-text-secondary">OFR Funding Spreads (bp)</span>
              <button type="button" onClick={() => goMarkets('REPO')} className="text-2xs font-mono text-bloomberg hover:underline">
                REPO ↗
              </button>
            </div>
            {repoOption ? (
              <EChart height={155} ariaLabel="OFR funding spreads bar chart" option={repoOption} />
            ) : (
              <div className="flex h-[155px] items-center justify-center text-2xs text-text-tertiary">Awaiting OFR spread telemetry</div>
            )}
          </div>

          <div className="bg-surface-1 p-3">
            <div className="mb-1 flex items-center justify-between">
              <span className="text-2xs font-semibold uppercase tracking-wider text-text-secondary">CBOE Vol Term Slope</span>
              <button type="button" onClick={() => goMarkets('VOLS')} className="text-2xs font-mono text-bloomberg hover:underline">
                VOLS ↗
              </button>
            </div>
            {volOption ? (
              <EChart height={155} ariaLabel="CBOE volatility term slope chart" option={volOption} />
            ) : (
              <div className="flex h-[155px] items-center justify-center text-2xs text-text-tertiary">Awaiting CBOE term curve</div>
            )}
          </div>

          <div className="bg-surface-1 p-3">
            <div className="mb-1 flex items-center justify-between">
              <span className="text-2xs font-semibold uppercase tracking-wider text-text-secondary">G7/G10 {base}-Hedged 10Y (%)</span>
              <button type="button" onClick={() => goMarkets('FXWB')} className="text-2xs font-mono text-bloomberg hover:underline">
                FXWB ↗
              </button>
            </div>
            {sovOption ? (
              <EChart height={155} ariaLabel="FX-hedged sovereign 10-year yields comparison chart" option={sovOption} />
            ) : (
              <div className="flex h-[155px] items-center justify-center text-2xs text-text-tertiary">Awaiting global sovereign curves</div>
            )}
          </div>
        </div>
      )}

      {/* Quick jump strip into all institutional Bloomberg macro desk tools */}
      <div className="flex flex-wrap items-center gap-1.5 border-t border-border bg-surface-2/50 px-3 py-2">
        <span className="text-2xs font-mono uppercase tracking-wide text-text-tertiary mr-1">Macro Desk:</span>
        {DESK_SHORTCUTS.map((s) => (
          <button
            key={s.code}
            type="button"
            onClick={() => goMarkets(s.code)}
            className="rounded-md border border-border bg-surface-1 px-2 py-0.5 text-2xs font-mono text-text-secondary transition-colors hover:border-bloomberg hover:bg-bloomberg/10 hover:text-bloomberg"
          >
            <span className="font-semibold text-bloomberg">{s.code}</span> {s.label}
          </button>
        ))}
      </div>
    </section>
  );
}
