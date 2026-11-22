import {SupplyPortfolio} from './SupplyPortfolio';
import {useState} from 'react';
import {connections} from './supplyGraph.lib';
import type {Network} from './IssuerDisclosures';
import {useJSON} from './shared.lib';

function IssuerRow({symbol,country,cutoff,onOpen}:{symbol:string;country:string;cutoff:string;onOpen:(symbol:string)=>void}) {
  const {data,loading,error}=useJSON<Network>(`/api/v1/mkt/splc-disclosures?company=${encodeURIComponent(symbol)}&as_of=${cutoff}`);
  const suppliers=data ? connections(data).filter(e=>e.upstream) : [];
  const mapped=suppliers.filter(e=>e.records.some(r=>r.locations.length>0));
  const exposed=mapped.filter(e=>e.records.some(r=>r.locations.some(l=>l.split(' · ').slice(-1)[0].trim().toLowerCase()===country.toLowerCase())));
  return <tr className="border-t border-border align-top"><td><button className="text-bloomberg" onClick={()=>onOpen(symbol)}>{symbol}</button></td>
    {error || loading || !data ? <td colSpan={4}>{error || 'Loading disclosures…'}</td> :
    <><td>{suppliers.length}</td><td>{mapped.length}</td><td>{mapped.length?exposed.length:'Unavailable'}</td><td>{exposed.length ? <details><summary>Inspect {exposed.length} suppliers</summary>{exposed.map(e=><div key={e.key}>{e.name}{e.records.filter(r=>r.locations.some(l=>l.split(' · ').slice(-1)[0].trim().toLowerCase()===country.toLowerCase())).map((r,i)=><a className="ml-2 underline" href={r.url} key={i} target="_blank" rel="noreferrer">{r.period}</a>)}</div>)}</details> : mapped.length ? 'No matching documented locations' : 'No supplier location evidence'}</td></>}
  </tr>;
}

export function SupplyMonitor({onOpen}:{onOpen:(s:string)=>void}) {
  const [basket,setBasket]=useState('AAPL, TSM'),[region,setRegion]=useState('Japan'),[asOf,setAsOf]=useState('');
  const [screen,setScreen]=useState({symbols:['AAPL','TSM'],country:'Japan',cutoff:''});
  const lists=useJSON<{watchlists:{id:number;name:string;symbols:string[]}[]}>('/api/v1/mkt/watchlists');
  const [page,setPage]=useState(0);
  const [error,setError]=useState('');
  return <section className="space-y-3 rounded border border-border p-4 text-sm"><h3>Supplier geography monitor</h3>
    <form className="flex flex-wrap items-end gap-3" onSubmit={e=>{e.preventDefault();
      const symbols=[...new Set(basket.split(',').map(s=>s.trim().toUpperCase()).filter(Boolean))];
      if(!symbols.length || !region.trim()){setError('Enter one or more tickers and a manufacturing country.');return;}
      setError('');setPage(0);setScreen({symbols,country:region.trim(),cutoff:asOf});
    }}><label>Load watchlist <select defaultValue="" onChange={e=>{const list=lists.data?.watchlists.find(w=>String(w.id)===e.target.value);if(list)setBasket(list.symbols.join(', '));e.target.value='';}}><option value="">Select list</option>{lists.data?.watchlists.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label><label>Tickers <input value={basket} onChange={e=>setBasket(e.target.value)}/></label>
    <label>Manufacturing country <input value={region} onChange={e=>setRegion(e.target.value)}/></label>
    <label>Known by <input type="date" value={asOf} onChange={e=>setAsOf(e.target.value)}/></label>
    <button type="submit" className="border border-border px-2">Run screen</button></form>
    {error && <p role="alert">{error}</p>}
    <p className="text-xs text-text-secondary">Counts distinct named suppliers in reviewed disclosures. A supplier can manufacture in several countries. Spend and revenue weights require separate evidence.</p>
    <div className="overflow-auto"><table className="w-full text-left text-xs"><thead><tr><th>Issuer</th><th>Named suppliers</th><th>With locations</th><th>In {screen.country}</th><th>Evidence</th></tr></thead><tbody>
      {screen.symbols.slice(page*12,page*12+12).map(s=><IssuerRow key={s} symbol={s} country={screen.country} cutoff={screen.cutoff} onOpen={onOpen}/>)}
    </tbody></table></div>
    {screen.symbols.length>12 && <div className="flex gap-3"><button disabled={!page} onClick={()=>setPage(page-1)}>Previous</button><span>{page+1} / {Math.ceil(screen.symbols.length/12)}</span><button disabled={(page+1)*12>=screen.symbols.length} onClick={()=>setPage(page+1)}>Next</button></div>}
    <SupplyPortfolio country={screen.country} cutoff={screen.cutoff}/>
    {lists.error && <p className="text-xs">Watchlist lookup unavailable. Tickers can be entered above.</p>}</section>;
}
