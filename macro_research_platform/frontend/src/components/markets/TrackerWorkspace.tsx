import { type Sample, compareSamples } from './trackerWorkspace.lib';
import { useState } from 'react';
import { useAuth } from '@/context/AuthContext.lib';
import { currentFund } from '@/lib/fund';
import { useStickyState } from '@/lib/stickyState';
import { type MapBounds, type MapView } from './LiveMap';
import { exportObservations } from './trackerAnalysis';

type Filters = Record<string, string | number | boolean | string[] | null>;
type Saved = { id: string; name: string; view: MapView; filters: Filters };
export function TrackerWorkspace(props:{kind:'ship'|'flight';bounds:MapBounds|null;filters:Filters;ids:string[];source:string;available:boolean;onRestore:(view:MapView,filters:Filters)=>void}) {
 const {user}=useAuth();
 return <Workspace key={currentFund()+':'+(user?.username??'guest')+':'+props.kind} {...props} scope={currentFund()+':'+(user?.username??'guest')}/>;
}
function Workspace({kind,bounds,filters,ids,source,available,onRestore,scope}:{kind:'ship'|'flight';bounds:MapBounds|null;filters:Filters;ids:string[];source:string;available:boolean;onRestore:(view:MapView,filters:Filters)=>void;scope:string}) {
 const [saved,setSaved]=useStickyState<Saved[]>('tracker-workspace.v1:'+scope+':'+kind,[]);
 const [name,setName]=useState(''),[note,setNote]=useState(''),[message,setMessage]=useState('');
 const [baseline,setBaseline]=useState<Sample|null>(null),[comparison,setComparison]=useState<{sample:Sample;result:ReturnType<typeof compareSamples>}|null>(null);
 const sample=():Sample=>({at:new Date().toISOString(),ids:[...new Set(ids)],context:JSON.stringify({filters,source,view:bounds?{lon:bounds.lon,lat:bounds.lat,zoom:bounds.zoom,width:bounds.width,height:bounds.height}:null})});
 const button='rounded border border-border px-2 py-1 text-xs disabled:opacity-40';
 const views=Array.isArray(saved)?saved.filter(v=>v&&typeof v.name==='string'&&v.view&&Number.isFinite(v.view.lon)&&Number.isFinite(v.view.lat)&&Number.isFinite(v.view.zoom)&&v.filters):[];
 return <details className="border border-border rounded bg-surface-1 p-3 text-xs">
  <summary className="cursor-pointer font-semibold">Map workspace · saved views, sample comparison & research note</summary>
  <div className="space-y-3 pt-3">
   <p className="text-text-tertiary">Views are saved in this browser for this login and fund. They contain map settings, not live data. Notes and comparisons last for this page session; export to keep them.</p>
   <div className="flex flex-wrap gap-2 items-center"><input aria-label="Saved map view name" maxLength={60} value={name} onChange={e=>setName(e.target.value)} placeholder="Name this view" className="bg-surface-2 border border-border rounded px-2 py-1"/><button className={button} disabled={!bounds||!name.trim()||views.length>=20} onClick={()=>{if(!bounds)return;setSaved([...views,{id:crypto.randomUUID(),name:name.trim(),view:{lon:bounds.lon,lat:bounds.lat,zoom:bounds.zoom},filters:structuredClone(filters)}]);setName('');setMessage('Map view saved.');}}>Save current view</button><span>{views.length}/20 views</span></div>
   <div className="flex flex-wrap gap-2">{views.map(v=><span key={v.id} className="inline-flex gap-1"><button className={button} onClick={()=>{onRestore(v.view,v.filters);setMessage('Restored '+v.name);}}>{v.name}</button><button aria-label={'Delete saved view '+v.name} className={button} onClick={()=>setSaved(views.filter(x=>x.id!==v.id))}>×</button></span>)}</div>
   <div className="flex flex-wrap gap-2"><button className={button} disabled={!available||!bounds} onClick={()=>{setBaseline(sample());setComparison(null);setMessage('Reference sample captured.');}}>Capture reference sample</button><button className={button} disabled={!baseline||!available||!bounds} onClick={()=>{if(baseline){const next=sample();setComparison({sample:next,result:compareSamples(baseline,next)});}}}>Compare current sample</button><button className={button} disabled={!baseline} onClick={()=>{setBaseline(null);setComparison(null);}}>Clear comparison</button></div>
   {baseline&&<p>Reference: {baseline.ids.length} unique visible identifiers · {baseline.at}</p>}
   {comparison&&<p role="status">{comparison.result.added} newly observed · {comparison.result.absent} no longer observed · {comparison.result.retained} retained. Compared at {comparison.sample.at}. {!comparison.result.comparable?'Settings, viewport or source changed; samples are not directly comparable. ':''}These are sample differences, not arrivals, departures or verified traffic changes. Receiver coverage may differ even with identical settings.</p>}
   <label className="block">Research note<textarea aria-label="Tracker research note" value={note} maxLength={5000} onChange={e=>setNote(e.target.value)} placeholder="Record your question, evidence and follow-up…" className="block w-full mt-1 bg-surface-2 rounded border border-border p-2" rows={3}/></label>
   <button className={button} disabled={!note.trim()&&!baseline} onClick={()=>exportObservations(kind+'-research',[],{note,filters,source,view:bounds,baseline,comparison,scope:'browser research record; not a verified investment case'})}>Export research record (JSON)</button>
   <p role="status" aria-live="polite">{message}</p>
  </div>
 </details>;
}
