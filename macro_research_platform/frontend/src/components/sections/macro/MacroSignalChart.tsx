import { useState } from 'react';
import { EChart } from '@/components/charts/EChart';

const labels = { growth: 'Growth', inflation: 'Inflation', liquidity: 'Liquidity', risk: 'Risk appetite' };
type Signal = keyof typeof labels;
export type MacroHistories = Partial<Record<Signal, {history?: (number | null)[]; historyLabels?: string[]}>>;

export function MacroSignalChart({signals}: {signals?: MacroHistories}) {
  const [selected, setSelected] = useState<Signal>('growth');
  const series = signals?.[selected];
  const values = (series?.history ?? []).map(value => typeof value === 'number' && Number.isFinite(value) ? value : null);
  const dated = series?.historyLabels?.length === values.length && series.historyLabels.every(Boolean);
  const axis = dated ? series!.historyLabels! : values.map((_, i) => String(i + 1));
  const count = values.filter(value => value !== null).length;
  return <section className="min-w-0 border-t border-border bg-surface-1 px-4 py-3" aria-label="Macro signal history">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h3 className="text-sm font-semibold text-text-primary">Signal history</h3>
        {count > 0 && <p className="text-2xs text-text-secondary">{labels[selected]} score · {dated ? axis[0]+' – '+axis[axis.length-1] : 'Observation order'}</p>}
      </div>
      <div role="group" aria-label="Chart signal" className="flex flex-wrap gap-1 rounded-md bg-surface-2 p-1">
        {(Object.keys(labels) as Signal[]).map(key=><button type="button" key={key} aria-pressed={selected===key}
          onClick={()=>setSelected(key)} className={'rounded px-2 py-1 text-xs '+(selected===key?'bg-surface-3 font-semibold text-text-primary':'text-text-secondary hover:text-text-primary')}>{labels[key]}</button>)}
      </div>
    </div>
    {count ? <EChart height={190} ariaLabel={labels[selected]+' historical scores'} option={{
      grid:{left:44,right:18,top:18,bottom:26},toolbox:{show:false},legend:{show:false},
      tooltip:{trigger:'axis'},xAxis:{type:'category',boundaryGap:false,data:axis},
      yAxis:{type:'value',min:0,max:1,interval:.25},series:[{name:labels[selected],type:'line',data:values,
        connectNulls:false,showSymbol:true,symbolSize:4,lineStyle:{width:2},areaStyle:{opacity:.09}}],
    }}/> : <p role="status" className="py-6 text-xs text-text-secondary">No historical scores available for {labels[selected].toLowerCase()}.</p>}
  </section>;
}
