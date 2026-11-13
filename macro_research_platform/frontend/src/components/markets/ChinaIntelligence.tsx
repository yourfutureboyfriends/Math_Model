import { useState } from 'react';
import { useAuth } from '@/context/AuthContext.lib';
import { errorMessage } from '@/lib/errors';
import { fetchJSONWithDeadline } from '@/lib/fetchDeadline';
import { fixedDp } from '@/lib/format';
import { workflowRequest } from '@/lib/serverResearch';
import { invalidateSharedJSON } from '@/lib/sharedJSON';
import { localToday } from '@/lib/utils';
import { type CoverageSnapshot, coverageAlerts } from './chinaHealth';
import { ErrorBox, Panel } from './shared';
import { useJSON } from './shared.lib';

type Metric={monthly?:number;ytd?:number;cargo_tonnes_ytd?:number;containers_teu_ytd?:number};
type Dataset={metrics:Record<string,Metric>;known_at:string;version:number;retained:boolean};
type Archive={id:string;version:number;period_end:string;source:string;sha256:string;raw_available:boolean;retained:boolean};
type ExposureRow={id:string;held?:boolean;payload:{symbol:string;payload:{entity:string;basis:string;share:number|null;effective_date:string;source_url:string;reasoning:string;case_id?:string}}};
type State={months:{period_end:string;caac:Dataset|null;mot:Dataset|null}[];archive:Archive[];events:{id:number;review_status:string;related_cases?:{id:string;title:string;symbol:string}[];payload:{summary:string;changes:unknown[];change_type:string}}[];exposures:ExposureRow[];cases:{id:string;symbol:string;title:string}[];jan_feb:{rows:{year:number;cargo_tonnes:number|null;yoy_pct:number|null;complete:boolean}[];note:string};validation:{status:string;captured_months:number;eligible_pairs:number;test_months:number;minimum_training_pairs:number;minimum_test_months:number;mae_tonnes:number|null;baseline_mae_tonnes:number|null;empirical_absolute_error_p80:number|null;note:string};portfolio_note:string;note:string};
type PMI={source_url:string;retrieved_at:string;stale?:boolean;published_at?:string;units:string;note:string;rows:{period_end:string;pmi:number;new_orders:number}[]};
type Trade={source:string;basis:string;ports:{port:string;as_of:string;imports_t_day:number|null;exports_t_day:number|null;complete_window:boolean}[]};
type News={note:string;retrieved_at:string;stale?:boolean;articles:{url:string;title:string;domain:string;language:string;indexed_at:string|null;status:string}[]};
type Holiday={year:number;prior_year:number;partial:boolean;note:string;calendar:Record<string,{date:string;source:string}>;ports:{port:string;matched_terminals:number;complete_pairs:number;days:{offset_days:number;date:string;prior_date:string;tonnes:number|null;prior_tonnes:number|null;yoy_pct:number|null}[]}[]};
type Registry={reviewed_at:string;note:string;sources:{id:string;name:string;url:string;use:string;clock:string;refresh_minutes:number|null}[]};
const tabs=['Release alerts','Activity','Exposure links','Disruptions','Source health','Validation'] as const;
const input='bg-surface-2 border border-border rounded px-2 py-1.5 text-xs';
const n=(v:number|null|undefined)=>v==null?'—':v.toLocaleString(undefined,{maximumFractionDigits:0});
async function request(path:string,body?:unknown){
 const {response,json,invalid}=await fetchJSONWithDeadline('/api/v1/mkt/tracking/china'+path,new AbortController().signal,120000,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined});
 if(!response.ok||invalid)throw Error(typeof json?.detail==='string'?json.detail:Array.isArray(json?.detail)?'Check the form fields and source details.':'China research request failed ('+response.status+')');
 invalidateSharedJSON();return json;
}
export function ChinaIntelligence({kind}:{kind:'flight'|'ship'}){
 const {user}=useAuth(),canWrite=!!user&&user.role!=='viewer';
 const [tab,setTab]=useState<typeof tabs[number]>('Release alerts'),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const state=useJSON<State>(canWrite?'/api/v1/mkt/tracking/china/intelligence':null);
 const [loadHoliday,setLoadHoliday]=useState(false),[holidayPort,setHolidayPort]=useState('Shanghai');
 const holiday=useJSON<Holiday>(tab==='Activity'&&loadHoliday?'/api/v1/mkt/tracking/china/holiday':null);
 const [loadContext,setLoadContext]=useState(false),[language,setLanguage]=useState<'english'|'chinese'|null>(null);
 const pmi=useJSON<PMI>(tab==='Activity'&&loadContext?'/api/v1/mkt/tracking/china/pmi':null);
 const trade=useJSON<Trade>(tab==='Activity'&&loadContext?'/api/v1/mkt/tracking/trade':null);
 const news=useJSON<News>(tab==='Disruptions'&&language?'/api/v1/mkt/tracking/china/news?language='+language:null);
 const registry=useJSON<Registry>(tab==='Source health'?'/api/v1/mkt/tracking/china/registry':null);
 const coverage=useJSON<CoverageSnapshot>(tab==='Source health'?'/api/v1/mkt/tracking/coverage?kind='+kind:null,60000);
 const [draft,setDraft]=useState({symbol:'',entity:'',effective_date:localToday(),basis:'qualitative',share:'',source_url:'',reasoning:'',case_id:'',release_id:''});
 const d=state.data;
 const run=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError('');setMessage('');try{await fn();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}};
 const archiveFile=async(row:Archive)=>{
  const response=await fetch('/api/v1/mkt/tracking/china/attachment?record_id='+encodeURIComponent(row.id)+'&version='+row.version);
  if(!response.ok)throw Error('Pinned attachment is unavailable or access was denied.');
  const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download='china-'+row.period_end+(row.source==='CAAC'?'.pdf':'.xlsx');a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 };
 return <Panel title="China research & surveillance"><div className="space-y-3 text-xs">
  <p className="text-text-secondary">Capture dated releases, review revisions, align transport activity and document company exposure. Records are private to your account and selected fund.</p>
  <div className="flex flex-wrap gap-2" role="tablist" aria-label="China intelligence workflows">{tabs.map(t=><button role="tab" aria-selected={tab===t} className={input+(tab===t?' text-bloomberg':'')} key={t} onClick={()=>setTab(t)}>{t}</button>)}</div>
  {!canWrite&&<p>Sign in with research access to capture releases or link company disclosures.</p>}
  <ErrorBox msg={state.error} onRetry={state.retry}/><ErrorBox msg={error}/>{message&&<p role="status" className="text-green">{message}</p>}
  {tab==='Release alerts'&&<>
   <button disabled={busy||!canWrite} className={input} onClick={()=>void run(async()=>{const result=await request('/capture',{});setMessage(result.saved.length+' release versions captured. '+result.note);state.retry();})}>{busy?'Checking releases…':'Capture releases & check changes'}</button>
   <p className="text-text-tertiary">Capture establishes your baseline. Subsequent checks distinguish new periods, revisions and attachment changes. Retained reports stay labelled; these are in-app research alerts, not scheduled email delivery.</p>
   {d&&!d.archive.length&&<p>No captured releases yet.</p>}
   <div className="space-y-2">{d?.events.map(e=><div className="border border-border rounded p-2" key={e.id}><strong>{e.payload.summary}</strong><span className="ml-2 text-text-tertiary">{e.review_status}</span>{e.related_cases?.map(c=><p key={c.id}><a className="text-bloomberg underline" href="#mkt/rdesk">Current research link: {c.symbol} · {c.title}</a></p>)}{e.payload.changes?.length>0&&<details><summary>Exact changed measures</summary><pre className="max-h-48 overflow-auto whitespace-pre-wrap">{JSON.stringify(e.payload.changes,null,2)}</pre></details>}{e.review_status==='unreviewed'&&<button className={input+' ml-2'} disabled={busy} onClick={()=>void run(async()=>{await workflowRequest('/inbox/'+e.id,'PUT',{status:'reviewed',expected_status:'unreviewed'});state.retry();})}>Mark reviewed</button>}</div>)}</div>
   <details><summary>Versioned source archive ({d?.archive.length??0} current releases)</summary>{d?.archive.map(r=><div key={r.id} className="border-t border-border py-2"><p>{r.source} · {r.period_end} · v{r.version}{r.retained?' · captured from retained source':''}</p><p className="text-text-tertiary break-all">SHA256 {r.sha256}</p><button disabled={busy||!r.raw_available} className={input} onClick={()=>void run(()=>archiveFile(r))}>{r.raw_available?'Download checksum-verified attachment':'Raw attachment unavailable'}</button></div>)}</details>
  </>}
  {tab==='Activity'&&<>
   <p className="text-text-tertiary">{d?.note}</p><button className={input} onClick={()=>{setLoadContext(true);if(loadContext){pmi.retry();trade.retry();}}}>Load PMI & port-trade context</button>
   <ErrorBox msg={pmi.error} onRetry={pmi.retry}/><ErrorBox msg={trade.error} onRetry={trade.retry}/>
   {pmi.data&&<p><a className="text-bloomberg underline" href={pmi.data.source_url} target="_blank" rel="noreferrer">NBS release</a> · published {pmi.data.published_at??'date not provided'} · retrieved {pmi.data.retrieved_at}{pmi.data.stale?' · retained snapshot':''} · {pmi.data.units} {pmi.data.note}</p>}
   <div className="overflow-auto"><table className="w-full text-right"><thead><tr><th className="text-left">Reporting month</th><th>Carrier cargo t / month</th><th>Airport movements / month</th><th>Port cargo t YTD</th><th>Containers TEU YTD</th><th>PMI</th></tr></thead><tbody>{d?.months.map(m=><tr key={m.period_end}><td className="text-left py-2">{m.period_end}</td><td>{n(m.caac?.metrics.air_cargo?.monthly)}</td><td>{n(m.caac?.metrics.movements?.monthly)}</td><td>{n(m.mot?.metrics['全国总计']?.cargo_tonnes_ytd)}</td><td>{n(m.mot?.metrics['全国总计']?.containers_teu_ytd)}</td><td>{pmi.data?.rows.find(r=>r.period_end===m.period_end)?.pmi??'—'}</td></tr>)}</tbody></table></div>
   {!d?.months.length&&<p>Capture releases to build your month-aligned activity history.</p>}
   <h4 className="font-semibold">January–February comparison</h4><p className="text-text-tertiary">{d?.jan_feb.note}</p>{d?.jan_feb.rows.map(r=><p key={r.year}>{r.year}: {r.complete?n(r.cargo_tonnes)+' tonnes':'Missing January or February'} · y/y {r.yoy_pct==null?'withheld':fixedDp(r.yoy_pct,1)+'%'}</p>)}
   <button className={input} onClick={()=>{setLoadHoliday(true);if(loadHoliday)holiday.retry();}}>Load Lunar New Year daily comparison</button><ErrorBox msg={holiday.error} onRetry={holiday.retry}/>{holiday.loading&&<p>Loading matched holiday windows…</p>}{holiday.data&&<details open><summary>{holiday.data.year} vs {holiday.data.prior_year} · matched Lunar New Year days</summary><p>{holiday.data.note}</p>{Object.entries(holiday.data.calendar).map(([year,entry])=><p key={year}><a className="text-bloomberg underline" href={entry.source} target="_blank" rel="noreferrer">Official calendar {year}</a> · New Year day {entry.date}</p>)}{holiday.data.partial&&<p className="text-amber">Provider sample is incomplete; comparisons withheld.</p>}<select aria-label="Holiday comparison port" className={input} value={holidayPort} onChange={e=>setHolidayPort(e.target.value)}>{holiday.data.ports.map(p=><option key={p.port}>{p.port}</option>)}</select>{!holiday.data.ports.length&&<p>No daily port observations returned; no comparison is available.</p>}{holiday.data.ports.filter(p=>p.port===holidayPort).map(p=><div key={p.port}><p>{p.matched_terminals} matched reporting terminals · {p.complete_pairs} complete date pairs</p><div className="overflow-auto max-h-72"><table className="w-full text-right"><thead><tr><th>Days from New Year</th><th>Current date</th><th>Prior date</th><th>Estimated tonnes</th><th>Prior tonnes</th><th>Change</th></tr></thead><tbody>{p.days.map(r=><tr key={r.offset_days}><td>{r.offset_days}</td><td>{r.date}</td><td>{r.prior_date}</td><td>{n(r.tonnes)}</td><td>{n(r.prior_tonnes)}</td><td>{r.yoy_pct==null?'—':fixedDp(r.yoy_pct,1)+'%'}</td></tr>)}</tbody></table></div></div>)}</details>}

   {trade.data&&<details><summary>Separate 28-day PortWatch proxy</summary><p>{trade.data.basis} This window is separate from calendar-month official statistics.</p>{trade.data.ports.filter(p=>['Shanghai','Ningbo-Zhoushan','Shenzhen','Guangzhou','Qingdao','Tianjin','Hong Kong'].includes(p.port)).map(p=><p key={p.port}>{p.port} to {p.as_of}: imports {n(p.imports_t_day)} t/day · exports {n(p.exports_t_day)} t/day{p.complete_window?'':' · incomplete window'}</p>)}</details>}
  </>}
  {tab==='Exposure links'&&<>
   <p className="text-text-tertiary">Link a port, cargo hub or corridor to a company using a dated disclosure. Numeric shares need a stated basis; unknown exposure remains qualitative. {d?.portfolio_note}</p>
   <form className="space-y-2" onSubmit={e=>{e.preventDefault();void run(async()=>{await request('/exposures',{...draft,symbol:draft.symbol.toUpperCase(),share:draft.share?Number(draft.share)/100:null,case_id:draft.case_id||null,release_id:draft.release_id||null});setMessage('Disclosure link saved with its pinned source version.');state.retry();});}}>
    <div className="grid sm:grid-cols-2 gap-2"><label>Company symbol<input required className={input+' block w-full'} value={draft.symbol} onChange={e=>setDraft({...draft,symbol:e.target.value,case_id:''})}/></label><label>Port, airport or corridor<input required className={input+' block w-full'} value={draft.entity} onChange={e=>setDraft({...draft,entity:e.target.value})}/></label><label>Effective date<input type="date" required className={input+' block w-full'} max={localToday()} value={draft.effective_date} onChange={e=>setDraft({...draft,effective_date:e.target.value})}/></label><label>Exposure basis<select className={input+' block w-full'} value={draft.basis} onChange={e=>setDraft({...draft,basis:e.target.value,share:''})}><option value="qualitative">Qualitative / unknown share</option><option value="revenue_share">Revenue share</option><option value="supply_share">Supply share</option></select></label>{draft.basis!=='qualitative'&&<label>Documented share (%)<input type="number" min="0.001" max="100" step="any" required className={input+' block w-full'} value={draft.share} onChange={e=>setDraft({...draft,share:e.target.value})}/></label>}<label>Disclosure URL<input type="url" required className={input+' block w-full'} value={draft.source_url} onChange={e=>setDraft({...draft,source_url:e.target.value})}/></label></div>
    <label>Evidence and reasoning<textarea required minLength={10} rows={3} className={input+' block w-full'} value={draft.reasoning} onChange={e=>setDraft({...draft,reasoning:e.target.value})}/></label>
    <label>Investment case (optional)<select className={input+' block w-full'} value={draft.case_id} onChange={e=>setDraft({...draft,case_id:e.target.value})}><option value="">No case</option>{d?.cases.filter(c=>c.symbol.toUpperCase()===draft.symbol.toUpperCase()).map(c=><option key={c.id} value={c.id}>{c.title}</option>)}</select></label>
    <label>Pin captured release (optional)<select className={input+' block w-full'} value={draft.release_id} onChange={e=>setDraft({...draft,release_id:e.target.value})}><option value="">Disclosure only</option>{d?.archive.map(r=><option key={r.id} value={r.id}>{r.source} {r.period_end} · v{r.version}</option>)}</select></label><button className={input} disabled={busy||!canWrite}>Save disclosure link</button>
   </form>
   {d?.exposures.map(r=><details key={r.id} className="border border-border rounded p-2"><summary>{r.payload.symbol} · {r.payload.payload.entity} · {r.held===undefined?'portfolio relevance unknown':r.held?'currently held':'not in current holdings'}</summary><p>{r.payload.payload.reasoning}</p><p>{r.payload.payload.basis} · {r.payload.payload.share==null?'share unknown':fixedDp(r.payload.payload.share*100,1)+'%'} · effective {r.payload.payload.effective_date}</p><a className="text-bloomberg underline" href={r.payload.payload.source_url} target="_blank" rel="noreferrer">Disclosure</a> · <a href="#mkt/rdesk" className="text-bloomberg underline">Research cases</a></details>)}
  </>}
  {tab==='Disruptions'&&<>
   <p className="text-text-tertiary">Discover reports in their original language. Indexing time is not event time, and a news report does not confirm an operational closure.</p><div className="flex gap-2">{(['english','chinese'] as const).map(l=><button className={input} key={l} onClick={()=>{setLanguage(l);if(language===l)news.retry();}}>Load {l} reports</button>)}</div><ErrorBox msg={news.error} onRetry={news.retry}/>{news.loading&&<p>Querying news discovery…</p>}<p>{news.data?.note}</p>{news.data&&<p className="text-text-tertiary">Retrieved {news.data.retrieved_at}{news.data.stale?' · retained discovery snapshot; latest refresh pending':''}</p>}{news.current&&news.data&&!news.data.articles.length&&<p>No matching reports returned; this does not establish that no disruption occurred.</p>}{news.current&&news.data?.articles.map(a=><article key={a.url} className="border border-border rounded p-2"><a className="text-bloomberg underline" href={a.url} target="_blank" rel="noreferrer">{a.title}</a><p>{a.domain} · {a.language} · indexed {a.indexed_at??'unknown'} · {a.status}</p></article>)}
  </>}
  {tab==='Source health'&&<>
   <h4 className="font-semibold">Coverage-aware diagnostics</h4><p className="text-text-tertiary">Traffic-collapse alerts are withheld: these sources do not supply a verified comparable receiver footprint. Acquisition failures, stale diagnostics and empty observations are separate states.</p><ErrorBox msg={coverage.error} onRetry={coverage.retry}/>{coverageAlerts(coverage.data,coverage.error,Date.now()/1000).slice(0,15).map(a=><p key={a.id}><strong>{a.kind}:</strong> {a.message}</p>)}
   <ErrorBox msg={registry.error} onRetry={registry.retry}/><p>{registry.data?.note} Reviewed {registry.data?.reviewed_at}.</p>{registry.data?.sources.map(s=><details key={s.id} className="border border-border rounded p-2"><summary>{s.name}</summary><p>{s.use}</p><p>{s.clock}</p><p>Cache interval {s.refresh_minutes??'provider-specific'} minutes</p><a className="text-bloomberg underline" href={s.url} target="_blank" rel="noreferrer">Source terms / documentation</a></details>)}
  </>}
  {tab==='Validation'&&d&&<>
   <h4 className="font-semibold">Transport nowcast validation: {d.validation.status}</h4><p>{d.validation.captured_months} first-vintage months · {d.validation.eligible_pairs} eligible forecast pairs · {d.validation.test_months} out-of-sample months.</p><p>Requires {d.validation.minimum_training_pairs} training pairs and {d.validation.minimum_test_months} out-of-sample forecasts. Historical documents first captured today do not create forecasts that existed in the past.</p><p>Model MAE {n(d.validation.mae_tonnes)} tonnes · persistence baseline MAE {n(d.validation.baseline_mae_tonnes)} tonnes · empirical 80th percentile absolute error {n(d.validation.empirical_absolute_error_p80)} tonnes.</p><p className="text-text-tertiary">{d.validation.note}</p>
  </>}
 </div></Panel>;
}
