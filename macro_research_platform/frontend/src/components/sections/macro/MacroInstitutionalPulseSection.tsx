// Institutional Macro Command Pulse — Live Official Funding/Repo Stress (OFR),
// Cross-Asset Vol & Tail Skew (CBOE), G7/G10 FX-Hedged Sovereign Yields (US/ECB/MOF/BoC/RBA/BIS),
// Promoted ML Signals, Interactive ECharts Visuals & Quick Launch into Bloomberg Macro Desk Workstations.
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { Activity, ArrowUpRight, Box, Globe2, RefreshCw, ShieldAlert, Sparkles } from 'lucide-react';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { goMarkets } from '@/lib/marketsRoute';
import { setHubMode } from '@/lib/hubMode';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { type GlobeHub, MacroGlobe3D, Surface3D } from '@/components/charts/Visuals3D';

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

const SOVEREIGN_COORDS: Record<string, { lat: number; lon: number }> = {
  USD: { lat: 40.7, lon: -74.0 },
  EUR: { lat: 50.1, lon: 8.7 },
  GBP: { lat: 51.5, lon: -0.1 },
  JPY: { lat: 35.7, lon: 139.7 },
  CAD: { lat: 43.7, lon: -79.4 },
  AUD: { lat: -33.9, lon: 151.2 },
  CHF: { lat: 47.4, lon: 8.5 },
  CNY: { lat: 31.2, lon: 121.5 },
};

const SHOCK_STEPS_BPS = [-100, -50, -25, 0, 25, 50, 100] as const;

export function MacroInstitutionalPulseSection() {
  const [base, setBase] = useState<string>('USD');
  const [view3D, setView3D] = useState<'globe' | 'surface' | 'off'>('globe');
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

  // 3D Sovereign Globe Hubs & Capital-Flow Arcs derived strictly from live ranked sovereign feeds
  const globeHubs = useMemo<GlobeHub[]>(() => {
    const rows = data?.global_sovereigns.ranked ?? [];
    return rows
      .filter((r) => Boolean(SOVEREIGN_COORDS[r.currency]))
      .map((r) => {
        const coord = SOVEREIGN_COORDS[r.currency];
        const spread = r.spread_vs_domestic_bps ?? r.fx_hedge_pickup_bps;
        return {
          id: r.currency,
          label: `${r.country} (${r.currency})`,
          sublabel: `Unhedged ${fixedDp(r.unhedged_10y_pct, 2)}% · FX pickup ${r.fx_hedge_pickup_bps >= 0 ? '+' : ''}${fixedDp(r.fx_hedge_pickup_bps, 0)}bp`,
          lat: coord.lat,
          lon: coord.lon,
          value: r.hedged_10y_pct,
          valueText: `${fixedDp(r.hedged_10y_pct, 2)}%`,
          tone: spread > 15 ? 'positive' : spread < -15 ? 'negative' : 'accent',
          symbol: r.currency,
        };
      });
  }, [data?.global_sovereigns.ranked]);

  const globeArcs = useMemo(() => {
    const ids = globeHubs.map((h) => h.id);
    if (ids.length < 2) return [];
    const anchor = ids.includes(base) ? base : ids[0];
    return ids.filter((id) => id !== anchor).map((id) => ({ fromId: anchor, toId: id }));
  }, [base, globeHubs]);

  // 3D Sovereign Yield × Rate Shock Surface (live FX-hedged 10Y yields across parallel curve shocks)
  const surface3dData = useMemo(() => {
    const rows = (data?.global_sovereigns.ranked ?? []).slice(0, 6);
    if (rows.length < 2) return null;
    const xLabels = SHOCK_STEPS_BPS.map((bp) => `${bp >= 0 ? '+' : ''}${bp}bp`);
    const yLabels = rows.map((r) => r.currency);
    const zMatrix = rows.map((r) => SHOCK_STEPS_BPS.map((bp) => r.hedged_10y_pct + bp / 100));
    return { xLabels, yLabels, zMatrix };
  }, [data?.global_sovereigns.ranked]);

  return (
    <section aria-label="Institutional macro pulse" className="workspace-surface fx-enter overflow-hidden rounded-xl border border-border bg-surface-1 shadow-sm">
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

      {/* Interactive 3D Sovereign Telemetry Stage (Globe / Yield Shock Surface) */}
      {(globeHubs.length > 0 || surface3dData) && (
        <div className="border-t border-border bg-surface-1/60 p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Box size={13} className="text-bloomberg" />
              <span className="text-2xs font-semibold uppercase tracking-wider text-text-secondary">
                3D Global Sovereign Telemetry ({base} Base)
              </span>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                className="stage-3d-btn"
                data-active={view3D === 'globe'}
                onClick={() => setView3D('globe')}
              >
                <Globe2 className="w-3 h-3" /> 3D Globe
              </button>
              {surface3dData && (
                <button
                  type="button"
                  className="stage-3d-btn"
                  data-active={view3D === 'surface'}
                  onClick={() => setView3D('surface')}
                >
                  <Box className="w-3 h-3" /> 3D Yield Surface
                </button>
              )}
              <button
                type="button"
                className="stage-3d-btn"
                data-active={view3D === 'off'}
                onClick={() => setView3D(view3D === 'off' ? 'globe' : 'off')}
              >
                {view3D === 'off' ? 'Show 3D' : 'Hide 3D'}
              </button>
            </div>
          </div>

          {view3D === 'globe' && globeHubs.length > 0 && (
            <MacroGlobe3D
              title={`Global ${base}-Hedged 10Y Sovereign Globe`}
              subtitle="Live official central bank curves & capital-flow links"
              hubs={globeHubs}
              arcs={globeArcs}
              height={295}
              onSelectHub={() => goMarkets('FXWB')}
            />
          )}

          {view3D === 'surface' && surface3dData && (
            <Surface3D
              title={`G7/G10 ${base}-Hedged 10Y Yield × Rate Shock Surface`}
              subtitle="Interactive 3D parallel shift sensitivity"
              xLabels={surface3dData.xLabels}
              yLabels={surface3dData.yLabels}
              zMatrix={surface3dData.zMatrix}
              xTitle="Rate Shock"
              yTitle="Sovereign"
              zUnit="%"
              zDecimals={2}
              palette="cyber"
              height={295}
            />
          )}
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
