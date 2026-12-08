import { useMemo, useState } from 'react';
import { Activity, ArrowUpRight, BarChart3, Box, CalendarDays, Gauge, Landmark, Layers, Radar, Radio, TrendingUp, Workflow } from 'lucide-react';
import { openPanel } from '@/lib/commands';
import { useMacroStore } from '@/store/macroStore';
import { type PhasePoint3D, PhaseSpace3D } from '@/components/charts/Visuals3D';
import { type Dash, glanceTiles } from './MacroGlanceSection.lib';
import { WhatChanged } from './workspace/WhatChanged';

const destinations = [
  { panel: 'macro-releases', label: 'Release ledger', Icon: CalendarDays },
  { panel: 'macro-monitor', label: 'Monitoring', Icon: Radar },
  { panel: 'macro-models', label: 'Model evidence', Icon: Layers },
  { panel: 'macro-scenarios', label: 'Scenarios', Icon: Workflow },
];

const indicatorIcons = { recession: Gauge, signal: Radio, nowcast: TrendingUp, yield: Landmark, vix: Activity };

function regimeAccent(regimeValue: string): { border: string; badge: string; dot: string } {
  const v = regimeValue.toLowerCase();
  if (v.includes('goldilocks') || v.includes('expansion') || v.includes('risk-on')) {
    return { border: 'border-l-green', badge: 'bg-green/10 text-green border-green/30', dot: 'bg-green' };
  }
  if (v.includes('stagflation') || v.includes('crisis') || v.includes('risk-off')) {
    return { border: 'border-l-red', badge: 'bg-red/10 text-red border-red/30', dot: 'bg-red' };
  }
  if (v.includes('slowdown') || v.includes('contraction')) {
    return { border: 'border-l-amber', badge: 'bg-amber/10 text-amber border-amber/30', dot: 'bg-amber' };
  }
  return { border: 'border-l-blue', badge: 'bg-blue/10 text-blue border-blue/30', dot: 'bg-blue' };
}

function tileMeterPct(key: string, dash: Dash | null): number | null {
  if (!dash) return null;
  if (key === 'recession' && dash.recession?.probability != null) {
    return Math.max(0, Math.min(100, dash.recession.probability * 100));
  }
  if (key === 'signal' && dash.ensemble?.score != null) {
    return Math.max(0, Math.min(100, dash.ensemble.score * 100));
  }
  if (key === 'vix' && dash.keyMetrics?.vix != null) {
    return Math.max(0, Math.min(100, (dash.keyMetrics.vix / 45) * 100));
  }
  return null;
}

export function MacroGlanceSection() {
  const dash = useMacroStore((s) => s.fullDashboard) as Dash | null;
  const [show3D, setShow3D] = useState(true);
  const [regime, ...indicators] = glanceTiles(dash);
  const accent = regimeAccent(regime.value);

  // Build real 3D Macro State-Space coordinates from live dashboard metrics + canonical regime quadrant anchors
  const phasePoints = useMemo<PhasePoint3D[]>(() => {
    const score = dash?.ensemble?.score;
    const vix = dash?.keyMetrics?.vix;
    const tenYr = dash?.keyMetrics?.tenYearYield;
    const rec = dash?.recession?.probability;
    const gdp = dash?.nowcast?.gdpNowcast;
    if (score == null && vix == null && tenYr == null && gdp == null) return [];

    const growthZ = gdp != null ? (gdp - 2.0) / 1.5 : score != null ? (score - 0.5) * 3.0 : 0;
    const ratesZ = tenYr != null ? (tenYr - 3.5) / 1.2 : 0;
    const stressZ = vix != null ? (vix - 18.0) / 8.0 : rec != null ? (rec - 0.25) * 4.0 : 0;

    return [
      { label: 'Goldilocks Ref', x: 1.2, y: -0.6, z: -0.9, regime: 'Q1 Expansion' },
      { label: 'Reflation Ref', x: 1.0, y: 1.2, z: -0.2, regime: 'Q2 Overheat' },
      { label: 'Stagflation Ref', x: -1.1, y: 1.3, z: 1.1, regime: 'Q3 Stagflation' },
      { label: 'Contraction Ref', x: -1.3, y: -0.9, z: 1.4, regime: 'Q4 Recession' },
      { label: 'LIVE NOW', x: growthZ, y: ratesZ, z: stressZ, regime: regime.value },
    ];
  }, [dash, regime.value]);

  return (
    <>
      <section aria-label="Macro overview" className="workspace-surface fx-enter overflow-hidden rounded-xl border border-border bg-surface-1 shadow-sm">
        <header
          data-panel-header
          className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-gradient-to-r from-surface-2/80 via-surface-1 to-surface-1 px-4 py-3"
        >
          <div className="flex items-center gap-2.5">
            <span className="fx-beacon" aria-hidden="true" />
            <h2 className="text-base font-semibold tracking-tight text-text-primary">Macro overview</h2>
            <span className="hidden sm:inline-block text-2xs font-mono text-text-tertiary">
              {dash?.timestamp ? `Snapshot · ${dash.timestamp.slice(0, 16).replace('T', ' ')}` : 'Awaiting snapshot'}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span className="sm:hidden text-2xs text-text-secondary">
              {dash?.timestamp ? `Snapshot · ${dash.timestamp.slice(0, 16).replace('T', ' ')}` : 'Awaiting snapshot'}
            </span>
            {phasePoints.length > 0 && (
              <button
                type="button"
                onClick={() => setShow3D((v) => !v)}
                className="stage-3d-btn"
                data-active={show3D}
              >
                <Box size={11} aria-hidden />
                3D State Cube
              </button>
            )}
            <button
              type="button"
              onClick={() => openPanel('macro-institutional-pulse')}
              className="inline-flex items-center gap-1.5 rounded-md border border-bloomberg/40 bg-bloomberg/10 px-2.5 py-1 text-2xs font-mono font-medium text-bloomberg transition-colors hover:bg-bloomberg/20"
            >
              <Activity size={12} aria-hidden />
              Institutional pulse
              <ArrowUpRight size={11} aria-hidden />
            </button>
          </div>
        </header>

        <div className="grid grid-cols-2 gap-px bg-border sm:grid-cols-3">
          <button
            type="button"
            onClick={() => openPanel(regime.panel)}
            className={`group flex min-w-0 flex-col items-start justify-center border-l-4 ${accent.border} bg-gradient-to-br from-surface-2 to-surface-1 p-4 text-left transition-colors hover:from-surface-3 hover:to-surface-2`}
          >
            <span className="flex w-full items-center justify-between text-xs text-text-secondary">
              <span className="inline-flex items-center gap-2">
                <BarChart3 size={15} aria-hidden /> Economic regime
              </span>
              <ArrowUpRight size={13} className="opacity-60 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:opacity-100" />
            </span>
            <strong className="my-2 text-2xl font-bold tracking-tight text-text-primary">{regime.value}</strong>
            <span className="text-xs text-text-secondary">{regime.sub}</span>
            {regime.note && (
              <span role="status" className="mt-2 inline-flex items-center rounded border border-amber/30 bg-amber/10 px-2 py-0.5 text-2xs font-medium text-amber">
                {regime.note}
              </span>
            )}
          </button>

          {indicators.map((tile) => {
            const Icon = indicatorIcons[tile.key as keyof typeof indicatorIcons];
            const meter = tileMeterPct(tile.key, dash);
            const toneText = { good: 'text-green', bad: 'text-red', warn: 'text-amber', neutral: 'text-text-primary' }[tile.tone];
            const toneBar = { good: 'bg-green', bad: 'bg-red', warn: 'bg-amber', neutral: 'bg-blue' }[tile.tone];
            return (
              <button
                key={tile.key}
                type="button"
                onClick={() => openPanel(tile.panel)}
                className="group flex min-w-0 flex-col items-start justify-between bg-surface-1 px-4 py-3.5 text-left transition-colors hover:bg-surface-2"
              >
                <span className="flex w-full items-center justify-between text-xs text-text-secondary">
                  <span className="inline-flex items-center gap-1.5">
                    {Icon && <Icon size={13} aria-hidden />}
                    {tile.label}
                  </span>
                  <ArrowUpRight size={12} className="opacity-50 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:opacity-100" />
                </span>
                <strong className={`my-1.5 font-mono text-xl font-semibold tabular-nums tracking-tight ${toneText}`}>
                  {tile.value}
                </strong>
                <div className="w-full space-y-1.5">
                  {meter !== null && (
                    <div className="h-1 w-full overflow-hidden rounded-full bg-surface-3" aria-hidden>
                      <div className={`h-full rounded-full transition-all duration-500 ${toneBar}`} style={{ width: `${meter}%` }} />
                    </div>
                  )}
                  <span className="block truncate text-2xs text-text-tertiary">{tile.sub}</span>
                </div>
              </button>
            );
          })}
        </div>

        {show3D && phasePoints.length > 0 && (
          <div className="border-t border-border bg-surface-1/60 p-3">
            <PhaseSpace3D
              title="3D Macro Regime Phase-Space"
              subtitle={`Live state (${regime.value}) vs. canonical growth × rates × stress quadrants`}
              points={phasePoints}
              xAxisLabel="Growth"
              yAxisLabel="Rates"
              zAxisLabel="Vol/Stress"
              height={250}
            />
          </div>
        )}

        <nav aria-label="Macro workflows" className="grid grid-cols-2 gap-1.5 border-t border-border bg-surface-2/40 p-2 sm:grid-cols-4">
          {destinations.map(({ panel, label, Icon }) => (
            <button
              key={panel}
              type="button"
              onClick={() => openPanel(panel)}
              className="flex items-center justify-center gap-2 rounded-md border border-transparent py-2 text-xs font-medium text-text-secondary transition-colors hover:border-border hover:bg-surface-1 hover:text-text-primary"
            >
              <Icon size={14} aria-hidden />
              {label}
            </button>
          ))}
        </nav>
      </section>
      <WhatChanged />
    </>
  );
}
