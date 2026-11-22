import {SupplyGraph} from './SupplyGraph';
import {useState} from 'react';
import {useJSON} from './shared.lib';
import {ErrorBox, Loading} from './shared';

export interface RecordRow {
  supplier: string | null; buyer: string | null; issuer: string; period: string; url: string;
  detail: string; locations: string[]; percent: number | null; award_amount?: number | null;
  supplier_id?: string; buyer_id?: string; currency?: string; lots?: string[]; observed?: string; winners?: number;
}
export interface Network {
  ownership?: {member:string; period:string; source:string; parents:Record<string,{name?:string; exception?:string} | null>};
  memberships?: {member:string; source:string; period:string}[]; latest_window?:Record<string,string>;
  shipment_providers: string[]; shipments: {provider:string; shipment_id:string; shipper:string; consignee:string; departure:string; origin:string; destination:string; goods:string; source_url:string}[];
  company: string; rows: RecordRow[]; counterparties: number; sources: number; observed: string;
  coverage: {market: string; reviewed: string[]; unreviewed: string[]}[]; quantified: number; reviewed_issuers: number; directory: string[]; uk_award_rows: number;
}
export function IssuerDisclosures({symbol}: {symbol: string}) {
  const [company,setCompany] = useState(symbol);
  const [history,setHistory] = useState<string[]>([]);
  function explore(next:string) {
    if (!next || next===company) return;
    setHistory(previous=>[...previous,company]);
    setCompany(next);
  }
  function back() {
    const previous=history[history.length-1];
    if (!previous) return;
    setCompany(previous);
    setHistory(history.slice(0,-1));
  }
  const [group,setGroup] = useState(false);
  const [query,setQuery] = useState('');
  const [cutoff,setCutoff] = useState('');
  const {data,error,loading} = useJSON<Network>(`/api/v1/mkt/splc-disclosures?company=${encodeURIComponent(company)}&as_of=${cutoff}&group=${group}`);
  return <section className="rounded border border-border p-3 text-xs space-y-2">
    <h3 className="font-semibold">Issuer disclosures and UK awards</h3>
    <div className="flex flex-wrap items-center gap-3">
      {history.length>0 && <button type="button" onClick={back} aria-label="Previous supply-chain entity">← {history[history.length-1]}</button>}
      <label>Entity <select value={company} onChange={e=>explore(e.target.value)} className="max-w-64">
        {Array.from(new Set([symbol,company,...(data?.directory ?? [])])).map(n=><option key={n}>{n}</option>)}
      </select></label>
      <form onSubmit={e=>{e.preventDefault();if(query.trim()) explore(query.trim())}}><input aria-label="Find exact company or registry ID" placeholder="Company name or registry ID" value={query} onChange={e=>setQuery(e.target.value)}/><button type="submit">Find</button></form>
      {!!data?.memberships?.length && <label><input type="checkbox" checked={group} onChange={e=>setGroup(e.target.checked)}/> Include documented subsidiary</label>}
      <label>Known to Moriah by <input type="date" value={cutoff} onChange={e=>setCutoff(e.target.value)}/></label>
    </div>
    {loading && <Loading label="Loading disclosure records…"/>}{error && <ErrorBox msg={error}/>}
    {data && <><SupplyGraph key={JSON.stringify([data.company,cutoff,group])} data={data} cutoff={cutoff} group={group} onOpen={explore}/><p>{data.company} · {data.counterparties} distinct named counterparties · {data.sources} source documents · {data.rows.length} disclosure and award records · {data.quantified} with reported percentage exposure</p>
      {data.ownership && <p><a className="text-bloomberg" target="_blank" rel="noreferrer" href={data.ownership.source}>{data.ownership.member} · GLEIF {data.ownership.period}</a> · {Object.entries(data.ownership.parents).map(([k,v])=>k+' · '+(v?.name ?? v?.exception ?? 'unreported')).join(' / ')}</p>}
      {data.memberships?.map(m=><p key={m.source+m.member}>{m.member} · <a className="text-bloomberg" href={m.source} target="_blank" rel="noreferrer">Group evidence dated {m.period}</a></p>)}
      <p>Latest completed publication windows · {['Find a Tender','Contracts Finder'].map(s=>s+' '+(data.latest_window?.[s] ?? '(awaiting import)')).join(' · ')}</p>
      <details><summary>Physical shipment observations ({data.shipments.length})</summary>
        {data.shipments.length ? data.shipments.map(s=><p key={s.provider+s.shipment_id}>{s.departure} · {s.shipper} → {s.consignee} · {s.origin} → {s.destination} · {s.goods} · <a href={s.source_url} target="_blank" rel="noreferrer">{s.provider}</a></p>) : <p>{data.shipment_providers?.length ? 'No matching shipment in '+data.shipment_providers.join(', ')+' for this entity and cutoff.' : 'No provider shipment records have been loaded for this cutoff.'}</p>}
      </details>
      <a className="text-bloomberg" target="_blank" rel="noreferrer" href={"https://search.gleif.org/#/search/simpleSearch="+encodeURIComponent(data.company)}>Look up legal entities and accounting parents in GLEIF</a>
      <p className="text-text-tertiary">Pilot archive contains {data.reviewed_issuers} reviewed issuers and {data.uk_award_rows} UK award-party records. Dates and figures describe the cited period.</p>
      <details><summary>Source coverage across the six-company pilot</summary><ul>{data.coverage.map(c=><li key={c.market}>{c.market} · {c.reviewed.length}/{c.reviewed.length+c.unreviewed.length} reviewed · {[...c.reviewed,...c.unreviewed.map(n=>n+' (awaiting review)')].join(', ')}</li>)}</ul></details>
      {data.rows.length === 0 ? <p>No archive evidence for this entity at the selected date.</p> :
        <div className="max-h-96 overflow-auto"><table className="w-full text-left"><thead><tr><th>Supplier → customer</th><th>Disclosure / exposure</th><th>Period / source</th></tr></thead>
        <tbody>{data.rows.map((r,i)=><tr key={i} className="border-t border-border align-top"><td>{[r.supplier,r.buyer].map((p,j)=><span key={j}>{j===1?' → ':''}{p?<button className="text-bloomberg" onClick={()=>explore((j===0?r.supplier_id:r.buyer_id) || p)} title={(j===0?r.supplier_id:r.buyer_id) || p}>{p}</button>:'Undisclosed'}</span>)}</td>
          <td>{r.detail}{r.percent!=null && <strong> · {r.percent}%</strong>}
          {r.award_amount!=null && <div>Award total · {r.currency} {r.award_amount.toLocaleString()}{(r.winners??0)>1?' across all named winners':''}</div>}
          {!!r.lots?.length && <div>Lots {r.lots.join(', ')}</div>}
          {!!r.locations.length && <details><summary>Manufacturing locations ({r.locations.length})</summary>{r.locations.map(l=><div key={l}>{l}</div>)}</details>}</td>
          <td>{r.period} · <a href={r.url} target="_blank" rel="noreferrer" className="text-bloomberg">{r.issuer}</a><div>First observed {r.observed ?? data.observed}</div></td></tr>)}</tbody></table></div>}
    </>}
  </section>;
}
