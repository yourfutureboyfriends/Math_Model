import {useId, useState} from 'react';
import {useJSON} from './shared.lib';
import type {Network, RecordRow} from './IssuerDisclosures';

interface Edge {
  key: string; name: string; target: string; upstream: boolean; records: RecordRow[];
}

type MapData = Pick<Network, 'company' | 'rows' | 'memberships'>;

export function connections(data: MapData, group = false): Edge[] {
  const edges = new Map<string, Edge>();
  const members = new Set([data.company, ...(group ? data.memberships ?? [] : []).map(m=>m.member)]);
  for (const row of data.rows) {
    const upstream = !!row.buyer && members.has(row.buyer);
    if (!upstream && (!row.supplier || !members.has(row.supplier))) continue;
    const name = upstream ? row.supplier : row.buyer;
    if (!name || members.has(name)) continue;
    const target = (upstream ? row.supplier_id : row.buyer_id) || name;
    const key = JSON.stringify([upstream,target]);
    const edge = edges.get(key) ?? {key,name,target,upstream,records:[]};
    edge.records.push(row);
    edges.set(key,edge);
  }
  return [...edges.values()].sort((a,b)=>a.name.localeCompare(b.name));
}

function countries(row:RecordRow) {
  return row.locations.flatMap(place=>place.includes(' · ') ? [place.split(' · ').slice(-1)[0]] : []);
}

export function SupplyGraph({data,cutoff="",group=false,onOpen,title="Supply-chain relationship map",compare=true}:{data:MapData;cutoff?:string;group?:boolean;onOpen?:(name:string)=>void;title?:string;compare?:boolean}) {
  const id = useId().replace(/:/g,'');
  const [query,setQuery] = useState('');
  const [country,setCountry] = useState('');
  const [selected,setSelected] = useState('');
  const [page,setPage] = useState(0);
  const [peer,setPeer] = useState('');
  const [draft,setDraft] = useState('');
  const comparison = useJSON<Network>(peer ? `/api/v1/mkt/splc-disclosures?company=${encodeURIComponent(peer)}&as_of=${cutoff}&group=${group}` : null);
  const all = connections(data,group);
  const other = comparison.data ? new Set(connections(comparison.data,group).map(e=>e.key)) : undefined;
  const regions = [...new Set(all.flatMap(e=>e.records.flatMap(countries)))].sort();
  const visible = all.filter(e=>(!peer || other?.has(e.key)) && e.name.toLowerCase().includes(query.toLowerCase()) &&
    (!country || e.records.some(r=>countries(r).includes(country))));
  const sides = [visible.filter(e=>e.upstream),visible.filter(e=>!e.upstream)];
  const pages = Math.max(1,...sides.map(s=>Math.ceil(s.length/7)));
  const current = Math.min(page,pages-1);
  const nodes = sides.map(s=>s.slice(current*7,current*7+7));
  const height = Math.max(130,Math.max(...nodes.map(s=>s.length))*43+50);
  const chosen = visible.find(e=>e.key===selected);
  return <section aria-label={title} className="space-y-2 rounded border border-border p-3">
    <h4 className="font-semibold">{title}</h4>
    <div className="flex flex-wrap gap-2">
      <input aria-label="Filter counterparties" placeholder="Filter counterparties" value={query} onChange={e=>{setQuery(e.target.value);setPage(0)}}/>
      {!!regions.length && <select aria-label="Manufacturing country" value={country} onChange={e=>{setCountry(e.target.value);setPage(0)}}><option value="">All manufacturing locations</option>{regions.map(c=><option key={c}>{c}</option>)}</select>}
      {compare && <form onSubmit={e=>{e.preventDefault();setPeer(draft.trim());setPage(0)}}><input aria-label="Compare company" placeholder="Peer ticker or legal name" value={draft} onChange={e=>setDraft(e.target.value)}/><button type="submit">Find shared counterparties</button></form>}
      {peer && <button onClick={()=>{setPeer('');setDraft('')}}>Clear comparison</button>}
    </div>
    {peer && comparison.loading ? <p role="status">Loading peer disclosures…</p> : comparison.error ? <p role="alert">{comparison.error}</p> :
    <><p>{visible.length} {peer?'shared ':''}directional links{peer?' with '+(comparison.data?.company ?? peer):''}{country?' with documented manufacturing in '+country:''} · {data.company}</p>
    {visible.length>0 && <div className="overflow-x-auto"><svg viewBox={`0 0 840 ${height}`} className="min-w-[600px] w-full" style={{maxHeight:390}} aria-label="Suppliers on the left and customers on the right">
      <defs><marker id={id} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="currentColor"/></marker></defs>
      <text x="12" y="16" fill="currentColor">Suppliers</text><text x="600" y="16" fill="currentColor">Customers</text>
      {nodes.map((list,col)=>list.map((edge,i)=>{
        const y=38+(height-54)*(i+.5)/list.length, mid=height/2, x=col?600:10;
        return <g key={edge.key}><path d={col?`M520 ${mid} C555 ${mid},560 ${y},600 ${y}`:`M240 ${y} C280 ${y},285 ${mid},320 ${mid}`} fill="none" stroke="currentColor" opacity=".55" markerEnd={`url(#${id})`}/>
          <g role="button" tabIndex={0} aria-label={edge.name} onClick={()=>setSelected(edge.key)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();setSelected(edge.key)}}} className="cursor-pointer text-bloomberg">
            <title>{edge.name}</title><rect x={x} y={y-15} width="230" height="30" rx="4" fill="currentColor" fillOpacity={chosen?.key===edge.key?0.27:0.09} stroke="currentColor"/>
            <text x={x+8} y={y+4} fill="currentColor">{edge.name.length>30?edge.name.slice(0,29)+'…':edge.name}</text>
          </g></g>;
      }))}
      <rect x="320" y={height/2-22} width="200" height="44" rx="4" stroke="currentColor" fill="currentColor" fillOpacity=".12"/><text x="420" y={height/2+4} textAnchor="middle" fill="currentColor"><title>{data.company}</title>{data.company.length>25?data.company.slice(0,24)+'…':data.company}</text>
    </svg></div>}
    {pages>1 && <div className="flex gap-3"><button disabled={!current} onClick={()=>setPage(current-1)}>Previous</button><span>{current+1} / {pages}</span><button disabled={current+1>=pages} onClick={()=>setPage(current+1)}>Next</button></div>}
    {chosen && <div className="border-t border-border pt-2">{onOpen && <button className="text-bloomberg" onClick={()=>onOpen(chosen.target)}>Explore {chosen.name} →</button>}{chosen.records.map((r,i)=><p key={i}>{r.supplier} → {r.buyer} · {r.detail} · <a href={r.url} className="underline" target="_blank" rel="noreferrer">{r.issuer} · {r.period}</a></p>)}</div>}
    {!visible.length && <p>No named links match the current evidence and filters.</p>}</>}
  </section>;
}
