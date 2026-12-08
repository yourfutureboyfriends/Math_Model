import { Activity, ArrowUpRight, BarChart3, Gauge, Landmark, Radio, TrendingUp, CalendarDays, Layers, Radar, Workflow } from 'lucide-react';
import { openPanel } from '@/lib/commands';
import { useMacroStore } from '@/store/macroStore';
import { type Dash, glanceTiles } from './MacroGlanceSection.lib';
import { WhatChanged } from './workspace/WhatChanged';

const destinations = [
  {panel: 'macro-releases', label: 'Release ledger', Icon: CalendarDays},
  {panel: 'macro-monitor', label: 'Monitoring', Icon: Radar},
  {panel: 'macro-models', label: 'Model evidence', Icon: Layers},
  {panel: 'macro-scenarios', label: 'Scenarios', Icon: Workflow},
];

const indicatorIcons = { recession: Gauge, signal: Radio, nowcast: TrendingUp, yield: Landmark, vix: Activity };

export function MacroGlanceSection() {
  const dash = useMacroStore(s => s.fullDashboard) as Dash | null;
  const [regime, ...indicators] = glanceTiles(dash);
  return <>
    <section aria-label="Macro overview" className="overflow-hidden rounded-lg border border-border bg-surface-1">
      <header data-panel-header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border px-4 py-3">
        <h2 className="text-base font-semibold text-text-primary">Macro overview</h2>
        <span className="text-2xs text-text-secondary">{dash?.timestamp ? `Snapshot · ${dash.timestamp.slice(0,16).replace('T',' ')}` : 'Awaiting snapshot'}</span>
      </header>
      <div className="grid grid-cols-2 gap-px bg-border sm:grid-cols-3">
        <button type="button" onClick={()=>openPanel(regime.panel)} className="group flex min-w-0 border-l-2 border-blue flex-col items-start justify-center bg-surface-2 p-4 text-left hover:bg-surface-3">
          <span className="flex items-center gap-2 text-xs text-text-secondary"><BarChart3 size={16} aria-hidden/> Economic regime <ArrowUpRight size={13}/></span>
          <strong className="my-2 text-2xl text-text-primary">{regime.value}</strong>
          <span className="text-xs text-text-secondary">{regime.sub}</span>
          {regime.note && <span role="status" className="mt-2 text-xs text-amber">{regime.note}</span>}
        </button>
        {indicators.map(tile=>{
          const Icon = indicatorIcons[tile.key as keyof typeof indicatorIcons];
          return <button key={tile.key} type="button" onClick={()=>openPanel(tile.panel)}
          className="flex min-w-0 flex-col items-start bg-surface-1 px-4 py-3 text-left hover:bg-surface-2">
          <span className="flex w-full items-center justify-between text-xs text-text-secondary"><span className="inline-flex items-center gap-2">{Icon && <Icon size={14} aria-hidden/>}{tile.label}</span><ArrowUpRight size={12}/></span>
          <strong className={'my-1 font-mono text-lg '+({good:'text-green',bad:'text-red',warn:'text-amber',neutral:'text-text-primary'}[tile.tone])}>{tile.value}</strong>
          <span className="text-2xs text-text-tertiary">{tile.sub}</span>
        </button>;})}
      </div>
      <nav aria-label="Macro workflows" className="grid grid-cols-2 gap-1 border-t border-border p-2 sm:grid-cols-4">
        {destinations.map(({panel,label,Icon})=><button key={panel} type="button" onClick={()=>openPanel(panel)}
          className="flex items-center justify-center gap-2 rounded py-2 text-xs text-text-secondary hover:bg-surface-3 hover:text-text-primary">
          <Icon size={14} aria-hidden/>{label}</button>)}
      </nav>
    </section>
    <WhatChanged/>
  </>;
}
