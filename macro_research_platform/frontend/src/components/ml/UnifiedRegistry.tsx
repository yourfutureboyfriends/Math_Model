import {fixedDp} from '@/lib/format';
import {useState} from 'react';
import {send,useLifecycleQ,useServingQ} from './api';
import type {LifecycleRecord,TransitionResponse} from '@/types/mlOps';

/** One registry view over the three serving owners — native, institutional and discovered factors.
 * Each family keeps its own gate and approval rule; this shows the resulting state and routes an
 * authorized transition to the adapter that actually owns serving. A request the evidence cannot
 * support comes back as a hold, which is rendered as a hold rather than as a success. */
export function UnifiedRegistry({compact=false}:{compact?:boolean}){
 const q=useLifecycleQ(),serving=useServingQ();
 const [message,setMessage]=useState(''),[pending,setPending]=useState(false);
 const [confirm,setConfirm]=useState<{record:LifecycleRecord,action:string}|null>(null),[note,setNote]=useState('');
 // The request carries the state the operator reviewed (incumbent, pointer version, stage). If the
 // registry changed meanwhile the server answers 409 instead of acting on an unreviewed state.
 const transition=async(record:LifecycleRecord,action:string)=>{
  setPending(true);
  try{
   const r=await send<TransitionResponse>('/api/v1/ml/lifecycle/transition','POST',{identity:record.id,action,note,expected:record.expected??null});
   const outcome=r?.result;
   setMessage(outcome?.decision==='hold'?`Held, not applied: ${outcome.reason}`:`${action} applied to ${record.id}${outcome?.version!=null?` (serving version ${outcome.version})`:''}.`);
  }catch(e){const m=e instanceof Error?e.message:`${action} refused`;setMessage(/changed since|retrained since|reload/i.test(m)?`Rejected as stale: ${m}`:/403|cannot do this/i.test(m)?`Not permitted: ${m}`:m);}
  finally{setPending(false);setConfirm(null);setNote('');void q.refetch();void serving.refetch();}
 };
 const records=q.data?.records??[];
 const history=(
  <>
   {!!q.data?.transitions?.length&&<div className="mt-3"><b>Applied transitions</b>{q.data.transitions.map((t)=>
    <p className="mt-1" key={t.identity}>{t.at} · {t.by} · {t.action} · {t.identity} · {t.result?.adapter??t.result?.decision}</p>)}</div>}
   {!!q.data?.holds?.length&&<div className="mt-3"><b>Held requests</b>{q.data.holds.map((t)=>
    <p className="mt-1 text-text-tertiary" key={t.identity}>{t.at} · {t.by} · {t.action} held · {t.result?.reason}</p>)}</div>}
   {!q.data?.transitions?.length&&!q.data?.holds?.length&&<p className="mt-3 text-text-tertiary">No transition has been requested yet.</p>}
  </>);
 const body=q.isError
  ? <p role="alert">Unified registry unavailable: {(q.error as Error).message}</p>
  : !q.data
   ? <p className="text-text-tertiary">Loading unified registry…</p>
   : <>
     <p className="text-text-tertiary">{q.data.policy}</p>
     <p className="text-text-tertiary mt-1">Identity contract: {q.data.identity_contract}</p>
     {records.length
      ? <div className="overflow-x-auto"><table className="w-full mt-3"><thead><tr>
        {['Model','Family / task','Stage','Evidence','Promotion blockers','Actions'].map(h=><th key={h} className="text-left p-2">{h}</th>)}
        </tr></thead><tbody>{records.map((r)=><tr key={r.id} className="border-t border-border align-top">
        <td className="p-2">{r.name}<p className="text-text-tertiary break-all">{r.id}</p></td>
        <td className="p-2">{r.family} · {r.task}{r.horizon!=null?<p className="text-text-tertiary">horizon {r.horizon}m</p>:null}</td>
        <td className="p-2">{r.stage}</td>
        <td className="p-2">{r.observed_origins??'—'} observed origins{r.issued_forecasts!=null?` · ${r.issued_forecasts} issued`:''}
          {r.coverage?.available?<p className="text-text-tertiary">coverage {fixedDp(r.coverage.realized_coverage,3)}{r.coverage.nominal_coverage!=null?` / nominal ${fixedDp(r.coverage.nominal_coverage,3)}`:''} · {r.coverage.coverage_state}</p>:null}
          {r.uncertainty?.calibration?<p className="text-text-tertiary">calibration {r.uncertainty.calibration}</p>:null}
          {r.incumbent_cohort?.available===false?<p className="text-text-tertiary">incumbent cohort: {r.incumbent_cohort.reason}</p>:null}
          <p className="text-text-tertiary">{r.policy}</p>{r.note?<p className="text-text-tertiary">{r.note}</p>:null}</td>
        <td className="p-2">{r.promotion_eligible?<span className="ml-pill">none recorded</span>
          :<ul className="list-disc pl-4">{(r.promotion_blockers??[]).map((b)=><li key={b}>{b}</li>)}</ul>}</td>
        <td className="p-2">{r.actions?.length
          ? <div className="flex flex-wrap gap-1">{r.actions.map((a)=><button key={a} className="ml-btn" disabled={pending} onClick={()=>setConfirm({record:r,action:a})}>{a}</button>)}</div>
          : <span className="text-text-tertiary">none</span>}</td>
       </tr>)}</tbody></table></div>
      : <p className="mt-3 text-text-tertiary">No model artifacts are registered yet.</p>}
     {confirm&&<div role="dialog" aria-label="Confirm transition" className="ml-inspection-card mt-3">
      <b>{confirm.action} {confirm.record.name}?</b>
      <p className="text-text-tertiary mt-1">{confirm.record.id} · reviewed against incumbent {confirm.record.expected?.incumbent??'—'}{confirm.record.expected?.version!=null?`, serving version ${confirm.record.expected.version}`:''}. The owning gate re-checks the evidence; a request it cannot support is recorded as a hold.</p>
      <label className="block mt-2">Reason (recorded with the decision)<textarea className="w-full mt-1 bg-surface-2 border border-border rounded p-1" maxLength={500} value={note} onChange={e=>setNote(e.target.value)}/></label>
      <div className="flex gap-2 mt-2"><button className="ml-btn" data-variant="primary" disabled={pending} onClick={()=>void transition(confirm.record,confirm.action)}>{pending?'Submitting…':`Confirm ${confirm.action}`}</button><button className="ml-btn" disabled={pending} onClick={()=>setConfirm(null)}>Cancel</button></div>
     </div>}
     {message&&<p role="status" className="mt-2">{message}</p>}
     {serving.data&&<div className="mt-3"><b>Discovered-factor serving</b>
      {Object.values(serving.data.pointers??{}).some((p)=>p.candidate_id)
       ?Object.values(serving.data.pointers??{}).filter((p)=>p.candidate_id).map((p)=><p key={p.task} className="mt-1">{p.task}: factor:{String(p.candidate_id).slice(0,12)} · version {p.version} · approved by {p.approved_by} {p.approved_at}</p>)
       :<p className="mt-1 text-text-tertiary">No discovered factor serves any task. Native or institutional models serve every task.</p>}
      {!!serving.data.history?.length&&serving.data.history.slice(0,10).map((h)=><p key={h.id} className="mt-1 text-text-tertiary">{h.at} · {h.by} · {h.action} {h.task} → {h.candidate_id?`factor:${String(h.candidate_id).slice(0,12)}`:'native incumbent'} (v{h.version}){h.reason?` · ${h.reason}`:''}</p>)}
      {!!serving.data.inferences?.filter((i)=>i.fallback).length&&<p className="mt-1 text-amber">Recent serving fallbacks: {serving.data.inferences.filter((i)=>i.fallback).slice(0,3).map((i)=>`${i.task} ${i.month}: ${i.fallback}`).join('; ')}</p>}
     </div>}
     {history}
     <p className="mt-2 text-text-tertiary">Retire, promote and rollback need the pm or risk role. A discovered factor can serve only through the serving adapter's compare-and-swap promotion, which re-checks its frozen bundle, a paired prospective cohort of at least 24 matured origins against the actual incumbent's on-time forecasts, calibration, coverage and data contracts. Rollback restores the previous verified artifact or the native incumbent.</p>
   </>;
 if(!compact)return <div className="text-xs">{body}</div>;
 return <details className="ml-inspection-card mt-3 text-xs"><summary>Unified model registry</summary>{body}</details>;
}
