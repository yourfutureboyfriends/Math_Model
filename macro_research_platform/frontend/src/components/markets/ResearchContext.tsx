import { type ReactNode, useEffect, useState } from 'react';
import { EMPTY_RESEARCH_CONTEXT, type ResearchContext, useResearchContext, validResearchContext } from './ResearchContext.lib';
import { ErrorBox, Loading } from './shared';
import { useJSON } from './shared.lib';
export function ResearchContextBar({value,onChange}:{value?:ResearchContext;onChange:(value:ResearchContext)=>void}){
 const [draft,setDraft]=useState(value??EMPTY_RESEARCH_CONTEXT),[error,setError]=useState('');
 useEffect(()=>setDraft(value??EMPTY_RESEARCH_CONTEXT),[value]);
 return <details className="border border-border rounded-lg p-3 text-xs">
  <summary className="cursor-pointer">Linked research context · {value?.cutoff?'Historical archive':'Current research'} · {value?.currency??'USD'}</summary>
  <form className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3" onSubmit={e=>{e.preventDefault();if(!validResearchContext(draft)){setError('Use valid dates (start before end), a three-letter currency and a valid benchmark.');return;}setError('');onChange(draft);}}>
   {(['start','end','currency','benchmark'] as const).map(key=><label key={key}>{key==='start'?'Chart start':key==='end'?'Chart end':key==='currency'?'Requested currency':'Benchmark'}<input className="block w-full bg-surface-2 border border-border rounded p-2 mt-1" type={key==='start'||key==='end'?'date':'text'} value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}
   <label>Historical archive cutoff<input className="block w-full bg-surface-2 border border-border rounded p-2 mt-1" type="datetime-local" value={draft.cutoff?new Date(new Date(draft.cutoff).getTime()-new Date(draft.cutoff).getTimezoneOffset()*60000).toISOString().slice(0,16):''} onChange={e=>setDraft({...draft,cutoff:e.target.value?new Date(e.target.value).toISOString():''})}/></label>
   <label>Return convention<select className="block bg-surface-2 border border-border rounded p-2 mt-1" value={draft.returnBasis} onChange={e=>setDraft({...draft,returnBasis:e.target.value as ResearchContext['returnBasis']})}><option value="total">Total return</option><option value="price">Price return</option></select></label>
   <label className="col-span-2">Shared scenario notes<input maxLength={2000} className="block w-full bg-surface-2 border border-border rounded p-2 mt-1" value={draft.scenarioNotes} onChange={e=>setDraft({...draft,scenarioNotes:e.target.value})}/></label>
   <p className="col-span-full text-text-tertiary">Dates apply to price charts. Currency, benchmark, return convention and scenario notes are shared research instructions, not automatic conversions or model overrides. Historical mode replaces live panes with server-captured evidence.</p>
   <button type="submit" className="border border-border rounded p-2">Apply linked context</button><button type="button" onClick={()=>{setDraft(EMPTY_RESEARCH_CONTEXT);onChange(EMPTY_RESEARCH_CONTEXT);}}>Reset context</button>{error&&<p role="alert" className="text-amber col-span-full">{error}</p>}
  </form>
 </details>;
}
function ArchivePane({symbol}:{symbol?:string}){
 const context=useResearchContext();
 const state=useJSON<{note:string;observations:{id:string;version:number;payload:{kind:string;symbol?:string;payload:unknown}}[]}>('/api/v1/workflows/workbench/replay?cutoff='+encodeURIComponent(context?.cutoff??'')+(symbol?'&symbol='+encodeURIComponent(symbol):''));
 if(state.loading)return <Loading label="Loading historical evidence…"/>;
 if(state.error)return <ErrorBox msg={state.error} onRetry={state.retry}/>;
 return <div className="text-xs space-y-2"><p className="text-amber">Historical archive · live view suspended</p><p>{state.data?.note}</p>{state.data?.observations.map(row=><details key={row.id}><summary>{row.payload.symbol} · {row.payload.kind} · v{row.version}</summary><pre className="overflow-auto max-h-60 whitespace-pre-wrap">{JSON.stringify(row.payload.payload,null,2)}</pre></details>)}{state.data&&!state.data.observations.length&&<p>No captured data existed by this cutoff.</p>}</div>;
}
export function ResearchContextBoundary({symbol,children}:{symbol?:string;children:ReactNode}){
 const context=useResearchContext();
 if(context?.cutoff)return <ArchivePane symbol={symbol}/>;
 return <>{context&&<p className="text-[10px] text-text-tertiary mb-2">Linked context: {context.currency} · {context.benchmark} · {context.returnBasis} return requested. This pane retains native data conventions; chart dates follow the linked range.</p>}{children}</>;
}
