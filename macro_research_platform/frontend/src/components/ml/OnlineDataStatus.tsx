import {Panel} from './ui/Controls';
import {useDeepStatusQ,useOnlineStatusQ} from './api';
import {useStreamedPayload} from '@/store/mlStreamStore';
import type { OnlineStatusResponse } from '@/types/ml';
const date=(v:unknown)=>typeof v==='number'?new Date(v*1000).toISOString().replace('T',' ').slice(0,19)+' UTC':'Awaiting first update';
export function OnlineDataStatus(){
 // Prefer the pushed frame over the poll. The stream samples the same api.ml.online.status function
 // the REST route returns, on the same 30s cadence, so the payload is identical by construction.
 // The helper withholds it when the producer failed or the socket is no longer open, which resumes
 // the poll as an automatic fallback.
 const learningQuery=useDeepStatusQ(),learning=learningQuery.data?.continual;
 const streamed=useStreamedPayload<OnlineStatusResponse>('online_status');
 const q=useOnlineStatusQ(streamed!==undefined),d=streamed??q.data;
 return <Panel title="Continuous financial data & learning" sub="Automatic provider checks, accepted data versions and learning readiness.">
 {learning&&<div className="ml-inspection-card mb-4">
 <div className="flex flex-wrap justify-between gap-3"><b>Automatic model learning · {learning.enabled?'Enabled':'Disabled'}</b><span>{learning.action?.replace(/_/g,' ')??'Awaiting first check'}</span></div>
 <p className="mt-2 text-xs">Checks every six hours while the backend runs. Changed inputs permit weekly research refits; newly matured outcomes permit daily refits. Failed checks retry after 24 hours.</p>
 <p className="mt-2 text-xs">Next check eligible: {date(learning.next_check_eligible_at)} · Last training completed: {date(learning.last_completed)}</p>
 <p className="mt-2 text-xs text-text-secondary">{learning.improvement_claim} Existing production promotion gates remain in force.</p>
 {learning.error&&<p role="alert" className="text-xs text-red mt-2">{learning.error}</p>}
 {learning.observation?.known_label_counts&&<div className="flex flex-wrap gap-2 mt-3">{Object.entries(learning.observation.known_label_counts).map(([task,count])=><span className="ml-pill" key={task}>{task.replace(/_/g,' ')}: {String(count)} known outcomes</span>)}</div>}
 <details className="mt-3 text-xs"><summary className="cursor-pointer">Learning history · last {learning.events?.length??0} events</summary><ol className="mt-2 space-y-2">{[...(learning.events??[])].reverse().map((event,i)=><li key={i}>{date(event.at)} · {event.action.replace(/_/g,' ')}{event.as_of?' · inputs '+event.as_of:''}{event.new_matured_labels?' · new outcomes available':''}</li>)}</ol></details>
 </div>}
 {!d?<p className="text-xs">{q.isError?'Provider supervision status is unavailable.':'Loading provider supervision…'}</p>:<>
 <p className="text-xs">{d.enabled?'Online supervision enabled':'Online supervision disabled'} · {d.running?'Refreshing a source':'Waiting for the next scheduled source'} · Last check {date(d.last_check)}</p>
 <p className="text-xs text-text-secondary mt-2">{d.policy}</p>
 <div className="overflow-x-auto mt-3"><table className="w-full text-xs"><thead><tr><th>Source</th><th>Status</th><th>Last accepted</th><th>Coverage / review</th></tr></thead><tbody>{d.sources?.map((s)=><tr key={s.id}><td className="py-2 pr-3">{s.title}<p className="text-[10px] text-text-tertiary">{s.used_for}</p></td><td>{s.status?.replace(/_/g,' ')??'Awaiting first check'}</td><td className="font-mono whitespace-nowrap">{date(s.last_success)}</td><td>{s.quality?.series?`${s.quality.series} series · through ${s.quality.latest}`:s.quality?.quotes?`${s.quality.quotes} context quotes`:'Coverage pending'}{s.drift?.review_flag&&<p className="text-amber">Input shift requires review</p>}{s.error&&<p className="text-red">{s.error}</p>}</td></tr>)}</tbody></table></div>
 <p className="text-[11px] text-text-tertiary mt-3">{d.learning} No new provider subscription or entitlement is implied by these checks. The backend must remain running for scheduled updates.</p>
 </>}
 </Panel>;
}
