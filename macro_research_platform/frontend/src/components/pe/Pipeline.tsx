// Deal pipeline: the fund's saved LBO cases by stage — headline returns from their last run, stage moves, notes and
// the activity log; "Open" loads a deal back into the workbench. Reads /api/v1/pe/deals.
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { Loader2, MessageSquarePlus } from 'lucide-react';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';
import { irrTone } from './peShared.lib';
import { unitFor } from './peShared.lib';
import { amt } from './peShared.lib';
import { xx } from './peShared.lib';
import { pct } from './peShared.lib';
import { api } from './peShared.lib';
import { openDeal } from './peShared.lib';
import { errorMessage } from '@/lib/errors';
import type { Deal, DealDetail, DealSummary, DealsResponse } from '@/types/pe';

export function Pipeline() {
  const [deals, setDeals] = useState<Deal[] | null>(null);
  const [stages, setStages] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<DealDetail | null>(null);
  const [text, setText] = useState('');
  const [query, setQuery] = useState('');
  const [stageFilter, setStageFilter] = useState('');
  const theme = useChartTheme();

  const irrOption = useMemo<EChartsCoreOption | null>(() => {
    const scored = (deals ?? []).filter((d) => d.stage !== 'Passed' && typeof d.summary?.irr === 'number');
    if (!scored.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 44, top: 18, bottom: 20, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      yAxis: { ...ax, type: 'category', inverse: true, data: scored.map((d) => d.name), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        name: 'Projected IRR',
        type: 'bar',
        barMaxWidth: 15,
        data: scored.map((d) => {
          const irrPct = Number(fixedDp((d.summary?.irr ?? 0) * 100, 1));
          const hurdle = (d.summary?.hurdle ?? 0.2) * 100;
          return {
            value: irrPct,
            itemStyle: {
              borderRadius: [0, 4, 4, 0],
              color: irrPct >= hurdle ? alpha(theme.green, 0.82) : irrPct >= hurdle * 0.75 ? alpha(theme.amber, 0.82) : alpha(theme.red, 0.82),
            },
          };
        }),
        label: { show: true, position: 'right', formatter: '{c}%', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { color: theme.accent, type: 'dashed', width: 1.3 },
          label: { formatter: '20% Hurdle', fontSize: 9, color: theme.accent, position: 'insideEndTop' },
          data: [{ xAxis: 20 }],
        },
      }],
    };
  }, [deals, theme]);

  const load = useCallback(() => api<DealsResponse>('/api/v1/pe/deals').then((j) => { setDeals(j.deals); setStages(j.stages); setErr(null); }).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const show = async (id: number) => { try { setOpen(await api<DealDetail>(`/api/v1/pe/deals/${id}`)); } catch (e) { setErr(errorMessage(e)); } };
  const move = async (id: number, stage: string) => {
    try { const d = await api<DealDetail>(`/api/v1/pe/deals/${id}/stage`, { stage }); if (open?.id === id) setOpen(d); load(); } catch (e) { setErr(errorMessage(e)); }
  };
  const addNote = async () => {
    if (!open || !text.trim()) return;
    try { setOpen(await api(`/api/v1/pe/deals/${open.id}/notes`, { text })); setText(''); load(); } catch (e) { setErr(errorMessage(e)); }
  };

  if (err && !deals) return <div className="text-xs text-red">{err}<button className="ml-2 underline" onClick={load}>Retry</button></div>;
  if (!deals) return <div className="p-6 text-xs text-text-tertiary"><Loader2 className="w-4 h-4 animate-spin inline mr-2" />Loading the pipeline…</div>;
  const active = stages.filter((s) => s !== 'Passed');
  const visibleDeals=[...active,'Passed'].flatMap(s=>deals.filter(d=>d.stage===s&&(!stageFilter||d.stage===stageFilter)&&`${d.name} ${d.symbol??''} ${d.owner??''}`.toLowerCase().includes(query.toLowerCase())));
  return (
    <div className="space-y-3">
      <div className="workspace-controls flex flex-wrap gap-2 items-center">
        <input aria-label="Search deals" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search name, ticker or owner…" className="rounded border border-border bg-surface-1 px-3 py-2 text-xs min-w-[240px]"/>
        <select aria-label="Filter deal stage" value={stageFilter} onChange={e=>setStageFilter(e.target.value)} className="rounded border border-border bg-surface-1 px-3 py-2 text-xs"><option value="">All stages</option>{stages.map(s=><option key={s}>{s}</option>)}</select>
        <button onClick={load} className="text-xs underline">Refresh pipeline</button>
        {err&&<span role="alert" className="text-xs text-red">{err}</span>}
      </div>
      {/* Funnel: count per stage */}
      <div className="flex flex-wrap gap-2">
        {stages.map((s) => { const k = deals.filter((d) => d.stage === s).length; return (
          <button type="button" aria-pressed={stageFilter===s} onClick={()=>setStageFilter(stageFilter===s?'':s)} key={s} className={cn('text-left px-3 py-2 rounded-xl border bg-surface-1 min-w-[110px] transition-colors hover:border-bloomberg/50', stageFilter===s ? 'border-bloomberg bg-bloomberg/10' : 'border-border', !k && 'opacity-60')}>
            <div className="text-[10px] uppercase tracking-[0.06em] text-text-tertiary">{s}</div>
            <div className="text-lg font-semibold tabular-nums">{k}</div>
          </button>); })}
      </div>
      {irrOption && (
        <div className="rounded-xl border border-border bg-surface-1 p-3 shadow-sm">
          <div className="mb-1 text-2xs font-semibold uppercase tracking-wider text-text-secondary">Active Deal IRR vs Hurdle (%)</div>
          <EChart height={Math.max(135, deals.filter((d) => d.stage !== 'Passed' && typeof d.summary?.irr === 'number').length * 26 + 34)} ariaLabel="Active private equity deals IRR versus hurdle" option={irrOption} />
        </div>
      )}
      {deals.length === 0 ? (
        <div className="p-6 rounded-xl border border-dashed border-border text-xs text-text-tertiary">No deals yet — build a case in the LBO workbench and press <b>Save to pipeline</b>. Deals are kept in this fund’s own database.</div>
      ) : (
        <div className={cn('grid grid-cols-1 gap-3 items-start',open&&'xl:grid-cols-[minmax(0,1fr)_380px]')}>
          <div className="rounded-xl border border-border bg-surface-1 overflow-x-auto">
            <table className="w-full text-[11.5px] tabular-nums">
              <thead><tr className="text-left text-text-tertiary"><th className="px-3 py-2 font-normal">Deal</th><th className="font-normal">Stage</th>
                <th className="font-normal text-right">EV</th><th className="font-normal text-right">Entry</th><th className="font-normal text-right">Leverage</th>
                <th className="font-normal text-right">IRR</th><th className="font-normal text-right">MOIC</th><th className="font-normal text-right">Max at hurdle</th><th className="font-normal text-right pr-3">Updated</th></tr></thead>
              <tbody>{visibleDeals.map((d) => { const sm: Partial<DealSummary> = d.summary ?? {}; const u = unitFor(sm.ev ? sm.ev / (sm.entry_multiple || 1) : null); return (
                <tr key={d.id} onClick={() => show(d.id)} className={cn('border-t border-border-subtle cursor-pointer', open?.id === d.id && 'bg-bloomberg/5', d.stage === 'Passed' && 'opacity-60')} tabIndex={0} onKeyDown={e=>{if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();e.currentTarget.click();}}}>
                  <td className="px-3 py-1.5"><div className="font-medium text-text-primary">{d.name}</div><div className="text-[10.5px] text-text-tertiary">{d.symbol ?? 'private'} · {d.owner}{sm.diligence && <span className="ml-2 text-amber">Diligence {sm.diligence.completed}/{sm.diligence.total}</span>}</div></td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <select aria-label={`Stage for ${d.name}`} value={d.stage} onChange={(e) => move(d.id, e.target.value)} className="rounded-md border border-border bg-bg/40 px-1.5 py-0.5 text-[11px]">
                      {stages.map((s) => <option key={s}>{s}</option>)}</select></td>
                  <td className="text-right">{sm.ev ? `${amt(sm.ev, sm.currency, u)}${u === 1e6 ? 'm' : ''}` : '—'}</td>
                  <td className="text-right">{xx(sm.entry_multiple, 1)}</td><td className="text-right">{xx(sm.leverage, 1)}</td>
                  <td className={cn('text-right font-semibold', irrTone(sm.irr, sm.hurdle ?? 0.2))}>{pct(sm.irr)}</td>
                  <td className="text-right">{xx(sm.moic)}</td><td className="text-right">{xx(sm.max_entry_multiple, 1)}</td>
                  <td className="text-right pr-3 text-text-tertiary">{(d.updated_at ?? '').slice(0, 10)}</td>
                </tr>); })}{!visibleDeals.length&&<tr><td colSpan={9}><div role="status" className="workspace-empty">No deals match these filters. <button className="underline" onClick={()=>{setQuery('');setStageFilter('');}}>Clear filters</button></div></td></tr>}</tbody>
            </table>
          </div>
          {open && (
            <div className="p-3.5 rounded-xl border border-border bg-surface-1 space-y-2.5">
              <div className="flex items-start gap-2">
                <div className="min-w-0"><div className="text-[13px] font-semibold text-text-primary truncate">{open.name}</div>
                  <div className="text-[10.5px] text-text-tertiary">{open.stage} · created {(open.created_at ?? '').slice(0, 10)} by {open.owner}</div></div>
                <button onClick={() => openDeal(open.id)} className="ml-auto px-2.5 py-1 rounded-lg bg-bloomberg text-white text-[11px] font-medium">Open in workbench</button>
              </div>
              {open.summary && open.summary.warnings.length > 0 && <div className="text-[11px] text-amber">{open.summary.warnings.join(' ')}</div>}
              <div className="flex gap-2">
                <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addNote()} placeholder="Add a note (IC feedback, diligence finding…)"
                  className="flex-1 rounded-md border border-border bg-bg/40 px-2 py-1.5 text-xs outline-none focus:border-bloomberg/60" />
                <button onClick={addNote} className="px-2 rounded-md border border-border" title="Add note"><MessageSquarePlus className="w-3.5 h-3.5" /></button>
              </div>
              <ol className="space-y-1.5 max-h-80 overflow-y-auto">
                {open.log.map((l, i) => (
                  <li key={i} className="text-[11px] border-l-2 border-border pl-2">
                    <div className="text-text-tertiary">{(l.at ?? '').replace('T', ' ').slice(0, 16)} · {l.author} · {l.kind}</div>
                    <div className="text-text-secondary">{l.text}</div></li>))}
              </ol>
            </div>)}
        </div>)}
    </div>
  );
}
