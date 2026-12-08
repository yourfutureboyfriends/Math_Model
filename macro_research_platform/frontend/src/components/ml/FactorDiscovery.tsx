import {fixedDp} from '@/lib/format';
import {useState} from 'react';
import {send,useFactorDiscoveryQ} from './api';
import {Panel} from './ui/Controls';
import {UnifiedRegistry} from './UnifiedRegistry';
import type {QueuedResponse} from '@/types/mlOps';
export function FactorDiscovery(){
 const q=useFactorDiscoveryQ(),d=q.data;
 const [message,setMessage]=useState(''),[pending,setPending]=useState(false);
 const run=async()=>{setPending(true);try{const r=await send<QueuedResponse>('/api/v1/ml/factor-discovery','POST');setMessage(r.queued?'Research queued. Results refresh automatically.':'Research is already running.');void q.refetch();}catch(e){setMessage(e instanceof Error?e.message:'Could not start research');}finally{setPending(false);}};
 const led=d?.ledger;
 return <Panel bodyClass="ml-scroll" title="Autonomous factor lab" sub="Generates changes, trends, standardized surprises and cross-source interactions from available lagged inputs. Tests their incremental value across forecast tasks." actions={<button className="ml-btn" disabled={pending||d?.running} onClick={()=>void run()}>{d?.running?'Research running…':'Run discovery'}</button>}>
 <p className="text-xs">{d?.run_at?`${d.available_sources} input series · ${d.candidate_universe} generated recipes · ${d.tested_factors} factors tested in this batch · ${d.run_at}`:q.isError?'Discovery status unavailable.':'No completed discovery run yet. Scheduled monthly on the 3rd while the backend is running.'}</p>
 {message&&<p role="status" className="text-xs mt-2">{message}</p>}{d?.error&&<p role="alert" className="text-xs mt-2">{d.error}</p>}
 {!!d?.interrupted_runs?.length&&<p role="alert" className="text-xs mt-2 text-red">Interrupted runs: {d.interrupted_runs.map((r)=>r.run_id.slice(0,8)).join(', ')}. A worker was stopped mid-scan; nothing resumes it and the last completed report below is still the authoritative result.</p>}
 <p className="text-xs text-text-secondary mt-2">{d?.method} These are exploratory results. Searching many ideas can produce lucky winners, so each p-value is corrected for every trial searched for that task. No accuracy improvement is assumed.</p>
 {led&&<div className="ml-inspection-card mt-3">
 <b>Research lifecycle & evidence</b>
 <div className="flex flex-wrap gap-2 mt-2">{Object.entries(led.counts??{}).map(([key,count])=><span className="ml-pill" key={key}>{key.replace(/_/g,' ')}: {String(count)}</span>)}</div>
 <p className="text-xs mt-2">Propose → historical screen → frozen shadow model → future outcomes → independent deployment review. Shadow models do not replace production. Missing or extreme inputs can withhold a forecast.</p>
 <p className="text-xs mt-2">Shadow variants read inputs a fixed number of months before the target they predict, because the slowest series in a task trails the calendar. Their performance is measured separately from historical screening. First observed eligible outcomes are retained, including losses.</p>
 <details className="mt-3 text-xs"><summary>Discovered data sources</summary>{led.sources?.length?led.sources.map((s)=><div key={s.identity} className="mt-2"><a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>
  <p className="text-text-tertiary">{s.history_months} months · units {s.units??'unrecorded'} · research lag {s.lag_months} months{s.release_delay_months!=null?` (observed publication delay ${s.release_delay_months}m)`:''} · {s.seasonal_adjustment||'seasonal adjustment unrecorded'}</p>
  <p className="text-text-tertiary">{s.usage}</p><p>{s.scope}</p></div>):<p>No accepted sources yet. Provider failures and rejected histories remain recorded.</p>}
  {!!led.source_rejections?.length&&<p className="mt-2 text-text-tertiary">Rejected this batch: {led.source_rejections.map((r)=>`${r.series} (${r.detail||r.reason})`).join('; ')}</p>}</details>
 <details className="mt-3 text-xs"><summary>Shadow forecasts and uncertainty</summary>{led.forecasts?.length?led.forecasts.map((f)=><p key={f.identity} className="mt-2">{f.task} · inputs {f.as_of??'—'} · horizon {f.horizon??1}m · target {f.origin} · issued {String(f.issued_at).slice(0,10)} · label set {JSON.stringify(f.label_set??[0,1])} · calibration examples {f.uncertainty?.count??0} · {f.uncertainty?.status??'Unavailable'}</p>):<p className="mt-2">No forecast issued yet. A candidate forecasts only once its frozen horizon clears the calendar, and never for a month that has already begun.</p>}
  {!!led.abstentions?.length&&<p className="mt-2 text-text-tertiary">Withheld: {led.abstentions.map((a)=>`${a.origin??'no origin'} — ${a.reason}`).join('; ')}</p>}
  <p>These are possible-outcome sets, not confidence intervals around a probability. Time-series coverage is monitored, not guaranteed.</p></details>
 <details className="mt-3 text-xs"><summary>Research hypotheses</summary>{led.hypotheses?.length?led.hypotheses.flatMap((run)=>run.proposals.map((p)=><div className="mt-3" key={run.identity+p.factor}><b>{p.factor}</b><p>{p.hypothesis}</p><p>{p.mechanism}</p><p>Reject if: {p.rejection_criterion}</p></div>)):<p className="mt-2">No AI hypotheses recorded. Deterministic factor discovery remains available when the configured AI provider is unavailable.</p>}
  {!!led.agent_failures?.length&&<p className="mt-2 text-text-tertiary">Provider unavailable for {led.agent_failures.length} batch(es); the deterministic fallback ran instead. A failed batch is not retried within the same monthly catalogue.</p>}</details>
 <details className="mt-3 text-xs"><summary>Recent experiment runs</summary>{led.recent_runs?.map((r)=><p className="mt-2" key={r.identity}>{r.run_at} · {r.run_id} · {r.result_count??r.results?.length??0} results</p>)}{led.recent_failures?.map((r)=><p className="mt-2 text-red" key={r.identity}>{r.recorded_at} · {r.reason}</p>)}{!led.recent_runs?.length&&!led.recent_failures?.length&&<p className="mt-2">No completed or failed run recorded yet.</p>}</details>
 <details className="mt-3 text-xs"><summary>Prospective evidence</summary>{led.evaluations?.length?led.evaluations.map((r)=><div className="mt-2" key={r.identity}>{r.candidate_id.slice(0,12)} · {r.origins} matured forecasts · Brier gain {fixedDp(r.brier_gain,5)} · {r.status}
   <p className="text-text-tertiary">Label-set coverage {r.realized_coverage==null?'—':fixedDp(r.realized_coverage,3)}{r.nominal_coverage!=null?` against nominal ${fixedDp(r.nominal_coverage,3)}`:''} · {r.production_eligible?'eligible':'not production eligible'}</p></div>):<p className="mt-2">No matured shadow evidence yet. Forecast horizons must elapse before accuracy can be scored.</p>}</details>
 <details className="mt-3 text-xs"><summary>Lifecycle history</summary>
  {led.transitions?.length?led.transitions.map((t)=><p className="mt-2" key={t.identity}>{t.at} · {t.by} · {t.action} · {t.identity} · {t.result?.adapter??t.result?.decision}</p>):<p className="mt-2">No transition has been applied.</p>}
  {led.holds?.length?led.holds.map((t)=><p className="mt-2 text-text-tertiary" key={t.identity}>{t.at} · {t.by} · {t.action} held · {t.result?.reason}</p>):<p className="mt-2">No request has been held.</p>}
  {led.retirements?.length?led.retirements.map((t)=><p className="mt-2" key={t.identity}>{t.at} · {t.by} retired {t.identity}. Outstanding forecasts keep being scored as they mature.</p>):null}
  <p className="mt-2 text-text-tertiary">Every transition is append-only evidence: who asked, when, and what the owning gate decided.</p></details>
 </div>}
 <UnifiedRegistry compact/>
 {!!d?.results?.length&&<div className="overflow-x-auto mt-3"><table className="w-full text-xs"><thead><tr>{['Factor / recipe','Task','Earlier Brier gain','Recent 48m gain','p','p adjusted for search','Trials','Status'].map(x=><th key={x} className="text-left p-2">{x}</th>)}</tr></thead><tbody>{d.results.map((r,i)=><tr key={i} className="border-t border-border">
   <td className="p-2 max-w-xs break-words">{r.factor??'—'}{r.hypothesis?<p className="text-text-tertiary">{r.hypothesis.hypothesis}</p>:null}</td>
   <td className="p-2">{r.task}</td><td className="p-2">{r.discovery_gain==null?'—':fixedDp(r.discovery_gain,5)}</td>
   <td className="p-2">{r.recent_48m_gain==null?'—':fixedDp(r.recent_48m_gain,5)}</td>
   <td className="p-2">{r.p_value==null?'—':fixedDp(r.p_value,3)}</td><td className="p-2">{r.adjusted_p==null?'—':fixedDp(r.adjusted_p,3)}</td>
   <td className="p-2">{r.trials_searched??'—'}</td><td className="p-2">{r.status}{r.reason?` (${r.reason})`:''}</td></tr>)}</tbody></table></div>}
 {!!d?.results?.length&&<p className="text-2xs text-text-tertiary mt-2">A factor is enrolled as a frozen shadow model only when its gain survives the correction for every trial searched for that task. Nothing here is a claim of improved prediction.</p>}
 </Panel>;
}
