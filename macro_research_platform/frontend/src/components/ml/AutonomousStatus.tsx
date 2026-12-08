import {useState} from 'react';
import {Panel} from './ui/Controls';
import {send,useAutonomousStatusQ} from './api';
import type {QueuedResponse} from '@/types/mlOps';
import {useStreamedPayload} from '@/store/mlStreamStore';
import { fixedDp } from '@/lib/format';
import type { AutonomousStatusResponse } from '@/types/ml';
const time=(value:unknown)=>value?new Date(value as string|number).toLocaleString():'Not yet recorded';
const LABELS:Record<string,string>={recession_12m:'Recession',spx_drawdown_6m:'Equity drawdown',yields_up_3m:'Treasury yields',inflation_up_3m:'Inflation',oil_up_3m:'Oil',unemployment_up_6m:'Unemployment',fed_cut_6m:'Fed cut',indpro_down_6m:'Industrial production',housing_down_6m:'Housing starts'};
/** A count the pipeline did not report is not a count of zero. Both of these come from
 *  source_replay_readiness, but only its readiness path reports the threshold — the trained-cohort
 *  path reports a count alone. 24 is that function's default argument, so supplying it here would
 *  state as policy a number the server did not report. */
const originsText=(f:{labelled_monthly_origins?:number|null;required_monthly_origins?:number|null})=>
 typeof f.labelled_monthly_origins!=='number'?'labelled monthly origins not reported'
 :`${f.labelled_monthly_origins}${typeof f.required_monthly_origins==='number'?`/${f.required_monthly_origins}`:''} labelled monthly origins`;
const pairedRows=(v:unknown)=>typeof v==='number'?`${v} matured paired rows`:'Not reported';
export function AutonomousStatus(){
 // Prefer the pushed frame over the poll. The stream samples the same api.ml.autonomous.status
 // function on the same 5s cadence, so the payload shape is identical by construction. The helper
 // withholds it when the producer failed or the socket is no longer open, which resumes the poll.
 const streamed=useStreamedPayload<AutonomousStatusResponse>('autonomous_status');
 const q=useAutonomousStatusQ(streamed!==undefined),d=streamed??q.data,s=d?.state??{},f=d?.forecast;
 const [busy,setBusy]=useState(false),[message,setMessage]=useState('');
 const dataHeld=s.last_run?.status==='held_data_quality';
 const forage=s.query_collection??s.research_probes?.foraging;
 const validationPending=s.last_run?.reason==='insufficient_evidence';
 return <Panel title="Autonomous daily learning" sub="Observed information → cited events → frozen graph → research updates → prospective deployment checks.">
 {!d?<p className="text-xs" role="status">{q.error?'Autonomous pipeline status is unavailable.':'Loading autonomous pipeline status…'}</p>:<>
 <div className="flex flex-wrap items-center justify-between gap-3"><div className="text-xs"><b>{d.job?.running?'Running in the background':dataHeld?'Data checks need a retry':s.phase==='complete'?'Learning cycle complete':s.phase?.replace(/_/g,' ')??'Ready to initialize'}</b><p className="mt-1 text-text-secondary">{dataHeld?'The cycle retained existing served forecasts because source checks did not pass.':s.message??d.schedule}</p></div><button className="ml-btn" disabled={busy||d.job?.running||!d.enabled} onClick={async()=>{setBusy(true);setMessage('');try{const r=await send<QueuedResponse>('/api/v1/ml/autonomous/run','POST');setMessage(r.queued?'Initialization / learning run queued. Existing served forecasts remain until a gate passes.':r.reason??'Already running.');void q.refetch();}catch(e){setMessage(e instanceof Error?e.message:String(e));}finally{setBusy(false);}}}>{d.job?.running?'Learning job running…':'Run data & learning cycle'}</button></div>
 <div className="mt-3 grid gap-3 sm:grid-cols-3 text-xs"><div><b>Provider</b><p>{s.provider?.available?`${s.provider.provider} · ${s.provider.model}`:s.provider?'Provider unavailable':'Checking configured AI provider'}</p></div><div><b>Latest input month</b><p>{s.input_month??'Awaiting source snapshot'}</p></div><div><b>Last model update</b><p>{time(s.trained_through)}</p></div><div><b>Learning mode</b><p>{s.training_mode?.replace(/_/g,' ')??'Not trained yet'}</p></div><div><b>New labelled origins</b><p>{s.new_matured_origins ?? 'Not reported'}</p></div><div><b>Prospective evidence</b><p>{pairedRows(s.evaluation?.matured_paired_rows)}</p>{validationPending&&<p className="mt-1 text-text-tertiary">Waiting for forecast outcomes to become observable</p>}</div></div>
 {s.phase==='training_foundation'&&<p className="mt-2 text-xs" role="status">Epoch {s.epoch??0}/{s.epochs??'…'}{typeof s.loss==='number'?` · training objective ${fixedDp(s.loss, 4)}`:''}</p>}
 <p className="mt-3 text-xs text-text-secondary">{d.learning_policy}</p><p className="mt-2 text-[11px] text-text-tertiary">{d.promotion_policy}</p>
 {s.research_probes&&<details className="mt-3 rounded border border-border p-3 text-xs"><summary className="cursor-pointer">Causal discovery & stress research</summary><p className="mt-2 text-text-secondary">{s.research_probes.scope}</p><div className="mt-3 grid gap-3 sm:grid-cols-3"><div><b>Causal graph</b><p>{s.research_probes.causal?.status?.replace(/_/g,' ')??'Awaiting fit'}</p>{s.research_probes.causal?.variables!=null&&<p>{s.research_probes.causal.variables} observed variables · {s.research_probes.causal.lagged_edges} lagged links</p>}</div><div><b>World-model stress</b><p>{s.research_probes.world_model?.status?.replace(/_/g,' ')??'Awaiting fit'}</p>{s.research_probes.world_model?.synthetic_paths!=null&&<p>{s.research_probes.world_model.synthetic_paths} synthetic research paths</p>}</div><div><b>Information foraging</b><p>{forage?.status?.replace(/_/g,' ')??'Awaiting recorded queries'}</p><p>Live PPO selection {forage?.live_ppo_enabled?'active':'inactive'}</p>{forage?.distinct_days!=null&&<p>{forage.distinct_days} distinct collection days · {forage.complete_episodes} complete episodes</p>}{forage?.verified_episodes!=null&&<p>{forage.verified_episodes} verified episodes · {originsText(forage)}</p>}{forage?.reason&&<p className="mt-1 text-text-tertiary">{forage.reason}</p>}</div></div></details>}
 <details className="mt-3 rounded border border-border p-3 text-xs">
   <summary className="cursor-pointer">Valuation evidence for the six-month equity drawdown forecast</summary>
   <p className="mt-2">{s.valuation_shadow?.status ?? 'Awaiting the first valuation and forecast comparison'}</p>
   {s.valuation_shadow?.universe && <p>{s.valuation_shadow.eligible} of {s.valuation_shadow.universe.length} issuers covered · {s.valuation_shadow.paired_months} matured comparison months</p>}
   {Object.entries(s.valuation_shadow?.scores ?? {}).map(([name, score]) => <p key={name}>{name.replace(/_/g, ' ')} · Brier score {fixedDp(score.brier, 3)} · calibration bias {fixedDp(score.calibration_bias, 3)}</p>)}
 </details>
 {s.source_policy&&<p className="mt-2 text-xs text-text-secondary">Offline source policy: {s.source_policy.status?.replace(/_/g,' ')}. Live source selection requires its own prospective evaluation.</p>}
 {s.debate&&<p className="mt-3 text-xs text-text-secondary">Evidence debate: {s.debate.status?.replace(/_/g,' ')}{s.debate.reason?` · ${s.debate.reason}`:''}</p>}
 {validationPending&&<p className="mt-2 text-xs text-text-secondary">Learning completed. Deployment is waiting for independently observed outcomes; the existing served model stays active.</p>}
 {s.last_run&&<p className="mt-2 text-xs">Last decision: {String(s.last_run.reason??s.last_run.status??'Recorded').replace(/_/g,' ')}{s.last_run.source_failures?.length?` · ${s.last_run.source_failures.length} source/extraction checks need a retry`:''}</p>}
 {f && <ForecastMatrix forecast={f}/>}
 {f && <p className="mt-2 text-text-tertiary">{s.foundation_history} {s.evaluation?.note}</p>}
 {!!d.recent_events?.length&&<details className="mt-3 text-xs"><summary className="cursor-pointer">Recent cited events ({d.recent_events.length})</summary><ul className="mt-2 space-y-3">{d.recent_events.map((e,i)=><li key={i} className="rounded border border-border p-2"><b>{e.entity} · {e.action?.replace(/_/g,' ')}</b><p className="mt-1">{e.evidence}</p><div className="mt-1 text-text-tertiary">Observed {time(e.available_at)} · extraction confidence {typeof e.confidence==='number'?`${Math.round(e.confidence*100)}% (uncalibrated)`:'not reported'}</div>{typeof e.source_url==='string'&&e.source_url.startsWith('https://')&&<a href={e.source_url} target="_blank" rel="noreferrer" className="text-blue underline">Original source</a>}</li>)}</ul></details>}
 {(d.failure!=null||d.job?.error)&&<p className="mt-3 text-xs text-red" role="alert">{d.failure?.message??d.job.error}</p>}
 <p className="mt-3 text-[11px] text-text-tertiary">{d.schedule} Data collected now are not backfilled as historical point-in-time observations.</p>
 </>}{message&&<p className="mt-2 text-xs" role="status">{message}</p>}
 </Panel>;
}

function ForecastMatrix({forecast}: {forecast: NonNullable<AutonomousStatusResponse['forecast']>}) {
 const [calibratedOnly, setCalibratedOnly] = useState(false);
 const [selected, setSelected] = useState('all');
 const {tasks, horizons, probabilities, calibration_ready: ready} = forecast;
 const horizon = horizons.some(h => String(h) === selected) ? selected : 'all';
 const columns = horizons.map((months, index) => ({months, index}))
   .filter(col => horizon === 'all' || String(col.months) === horizon);
 return <section aria-label="Research forecast matrix" className="mt-4 rounded-md border border-border bg-surface-1 p-3">
   <div className="flex flex-wrap items-end justify-between gap-3">
     <div><h3 className="text-sm font-semibold">Research forecasts</h3>
       <p className="text-xs text-text-secondary">Recorded {time(forecast.origin)}{forecast.graph_nodes != null && ` · ${forecast.graph_nodes} graph nodes`}</p></div>
     <div className="flex flex-wrap items-center gap-3 text-xs">
       <select aria-label="Forecast horizon" className="rounded border border-border bg-surface-2 p-1" value={horizon} onChange={e=>setSelected(e.target.value)}>
         <option value="all">All horizons</option>
         {horizons.map(h=><option key={h} value={h}>{h} {h===1?'month':'months'}</option>)}
       </select>
       <label><input type="checkbox" checked={calibratedOnly} onChange={e=>setCalibratedOnly(e.target.checked)}/> Calibrated only</label>
     </div>
   </div>
   <div className="mt-3 overflow-x-auto"><table className="w-full text-xs"><caption className="sr-only">Research event probabilities by task and horizon</caption>
     <thead><tr><th scope="col" className="text-left">Forecast event</th>{columns.map(col=><th scope="col" key={col.months}>{col.months}m</th>)}</tr></thead>
     <tbody>{tasks.map((task,j)=><tr key={task} className="border-t border-border">
       <th scope="row" className="p-2 text-left font-medium">{LABELS[task]??task}</th>
       {columns.map(({months,index})=>{
         const value=probabilities[index]?.[j], calibrated=ready[index]?.[j]===true;
         const valid=Number.isFinite(value) && value>=0 && value<=1;
         return <td key={months} className="min-w-20 p-2 text-center">
           {valid && (!calibratedOnly || calibrated) ? <>
             <span className="font-mono">{fixedDp(100*value,1)}%</span>
             {!calibrated && <span className="text-text-tertiary"> raw</span>}
             <div aria-hidden="true" className="mt-1 h-1 overflow-hidden rounded bg-surface-3"><div className={calibrated?'h-full bg-blue':'h-full bg-text-tertiary'} style={{width:`${value*100}%`}}/></div>
           </> : <span className="text-text-tertiary">{valid?'Uncalibrated':'Unavailable'}</span>}
         </td>;
       })}
     </tr>)}</tbody></table></div>
   <p className="mt-2 text-2xs text-text-tertiary">Bar length shows event probability. Raw estimates have insufficient calibration evidence.</p>
 </section>;
}
