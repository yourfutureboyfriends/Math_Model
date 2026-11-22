import {useState} from 'react';
import {useJSON} from './shared.lib';
import type {Network} from './IssuerDisclosures';
import {connections} from './SupplyGraph';

interface Position {symbol:string; quantity:number; market_value:number|null; value_currency?:string; fx_unavailable?:boolean}
interface Book {positions:Position[]; currency:string; priced_at:string}
interface Assumption {share:string; basis:string}
const fmt=(n:number|null)=>n==null?'Unavailable':n.toLocaleString(undefined,{maximumFractionDigits:2});

export function scenario(value:number|null, share:string, shock:string, basis:string) {
  const weight=Number(share),change=Number(shock);
  if(value==null || !Number.isFinite(value) || !share.trim() || !shock.trim() || !basis.trim()
    || !Number.isFinite(weight) || weight<0 || weight>100 || !Number.isFinite(change) || change < -100) return null;
  const result=value*(weight/100)*(change/100);
  if (result===0) return 0;
  return Number.isFinite(result)?result:null;
}

function Evidence({symbol,day,country}:{symbol:string;day:string;country:string}) {
  const {data,error}=useJSON<Network>(`/api/v1/mkt/splc-disclosures?company=${encodeURIComponent(symbol)}&as_of=${day}`);
  if(!data) return <span>{error?'Disclosure search unavailable':'Loading…'}</span>;
  const hits=connections(data).filter(e=>e.upstream && e.records.some(r=>r.locations.some(l=>l.split(' · ').slice(-1)[0].toLowerCase()===country.toLowerCase())));
  return hits.length?<details><summary>{hits.length} documented suppliers</summary>{hits.map(e=>{
    const record=e.records.find(r=>r.locations.some(l=>l.split(' · ').slice(-1)[0].toLowerCase()===country.toLowerCase()))!;
    return <div key={e.key}><a href={record.url} target="_blank" rel="noreferrer">{e.name} · {record.period}</a></div>;
  })}</details>:<span>No matching location evidence</span>;
}

function ScenarioBook({book,country}:{book:Book;country:string}){
  const [shock,setShock]=useState('');
  const [inputs,setInputs]=useState<Record<string,Assumption>>({});
  const grouped=new Map<string,number|null>();
  for(const p of book.positions){
    if(p.quantity===0) continue;
    const previous=grouped.has(p.symbol)?grouped.get(p.symbol):0;
    const usable=!p.fx_unavailable && p.value_currency===book.currency && p.market_value!=null && Number.isFinite(p.market_value);
    grouped.set(p.symbol,previous!=null && usable?previous+p.market_value!:null);
  }
  const results=Array.from(grouped,([symbol,value])=>{
    const input=inputs[symbol]??{share:'',basis:''};
    return {symbol,value,input,pnl:scenario(value,input.share,shock,input.basis)};
  });
  const covered=results.filter(r=>r.pnl!=null);
  const gross=results.every(r=>r.value!=null)?results.reduce((s,r)=>s+Math.abs(r.value!),0):null;
  const subtotal=covered.reduce((s,r)=>s+r.pnl!,0);
  const update=(symbol:string,input:Assumption)=>setInputs(old=>({...old,[symbol]:input}));
  if(!results.length)return <p>No open holdings in the current book.</p>;
  return <><p>{country} · Current book calculated {book.priced_at} · {book.currency}. Disclosure cutoff uses the book calculation day.</p>
    <label>Price shock on the affected portion (%) <input type="number" step="any" min="-100" value={shock} onChange={e=>setShock(e.target.value)}/></label>
    <p>Scenario P&amp;L = signed base-currency position × analyst-assumed affected share × price shock. Document the basis for each share, including zero.</p>
    <div className="overflow-auto"><table className="w-full text-left"><thead><tr>{['Holding','Signed value','Gross weight','Country evidence','Affected share %','Assumption basis','Scenario P&L'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>
    {results.map(({symbol,value,input,pnl})=><tr key={symbol}><td>{symbol}</td><td>{fmt(value)}</td><td>{gross && value!=null?fmt(Math.abs(value)/gross*100)+'%':'Unavailable'}</td>
    <td><Evidence symbol={symbol} country={country} day={book.priced_at.slice(0,10)}/></td><td><input type="number" min="0" max="100" step="any" aria-label={symbol+' affected share'} value={input.share} onChange={e=>update(symbol,{...input,share:e.target.value})}/></td>
    <td><input aria-label={symbol+' assumption basis'} value={input.basis} onChange={e=>update(symbol,{...input,basis:e.target.value})}/></td><td>{fmt(pnl)}</td></tr>)}</tbody></table></div>
    <p>Whole-book scenario P&amp;L · {fmt(covered.length===results.length?subtotal:null)} {book.currency}. Modelled {covered.length}/{results.length} holdings{covered.length>0 && covered.length<results.length?' · modelled subtotal '+fmt(subtotal)+' '+book.currency:''}.</p></>;
}

function CurrentBook({country}:{country:string}){
  const {data,error,loading}=useJSON<Book>('/api/v1/portfolio/positions');
  if(error || loading || !data)return <p role="status">{error||'Loading the current fund…'}</p>;
  return <ScenarioBook key={data.priced_at+country} book={data} country={country}/>;
}

export function SupplyPortfolio({country,cutoff}:{country:string;cutoff:string}){
  const [open,setOpen]=useState(false);
  return <section className="space-y-2 rounded border border-border p-3"><button onClick={()=>setOpen(!open)} aria-expanded={open}>Current fund · country shock scenario</button>
    {open && (cutoff?<p>Clear the historical cutoff and run the screen to use current holdings.</p>:<CurrentBook country={country}/>)}</section>;
}
