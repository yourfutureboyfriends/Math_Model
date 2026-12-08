import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import { actorHeaders } from '@/lib/actor';
import { fixedDp } from '@/lib/format';

type Row = Record<string, string | number | null> & { id: number; kind: string; recorded: string; release: string; event: string };
type EventFile = { key: string; history: Row[]; review: {
  status: string; increment_gbp: number | null; baseline_gbp?: number; macro_gbp?: number;
  book_status?: string; quant_book_gbp?: number; combined_book_gbp?: number; valuation_at?: string; cost_gbp?: number; risk?: Record<string, number>;
} };
type OpeningSnapshot = {
  id: number; name: string; capital: number; observed: string; baseline_source: string;
  cost_bps: number; holdings: Record<string, number>; gilt_close: number | null;
};
function localTime(instant: string) {
  const date = new Date(instant);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, -1);
}
const endpoint = '/api/v1/macro-studio/uk-events';
const labels: Record<string, string> = {
  forecast: 'House forecast (%)', consensus: 'Consensus (%)', consensus_source: 'Consensus source',
  deployment_id: 'Linked GBP quant deployment ID (optional)', baseline_source: 'Quant position source / snapshot ID', market_pricing: 'Market-implied view, source and observation time',
  baseline: 'Quant baseline units', tilt: 'Proposed change in units', capital: 'Opening sleeve capital (£)',
  price: 'Observed price', source: 'Observation source', observed: 'Observation time',
  invalidation: 'Invalidation condition', duration: 'Modified duration (years)', cost_bps: 'Execution cost (bp)',
  rationale: 'PM rationale', value: 'Published value (%)', release: 'Scheduled release',
};
function field(name: string, type = 'text', required = true, label = labels[name]) {
  return <label key={name} className="grid gap-1">{label}
    <input className="bg-surface-1 border border-border rounded p-1" name={name} type={type}
      step={type !== 'text' ? 'any' : undefined} required={required} />
  </label>;
}
export function UkPilot({ theses }: { theses: {id: string; thesis_summary: string}[] }) {
  const [files, setFiles] = useState<EventFile[]>([]);
  const [key, select] = useState('');
  const [kind, setKind] = useState('forecast');
  const [symbol, setSymbol] = useState('GBPUSD=X');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [snapshots, setSnapshots] = useState<OpeningSnapshot[] | null>(null);
  async function loadSnapshots() {
    try {
      const r = await fetch('/api/v1/macro-studio/uk-opening-snapshots', {headers: actorHeaders()});
      if (!r.ok) throw Error('Could not load final quant closes from the running API');
      setSnapshots(await r.json());
    } catch (e) { setError(String(e)); }
  }
  const retry = useRef({ body: '', token: '' });
  const load = useCallback(async () => {
    const r = await fetch(endpoint, {headers: actorHeaders()});
    if (!r.ok) throw Error(r.status === 404 ? 'The running API lacks the UK desk routes. Restart the backend with the updated project.' : 'Could not load UK events');
    const data: EventFile[] = await r.json();
    setFiles(data);
    return data;
  }, []);
  useEffect(() => { load().catch(e => setError(String(e))); }, [load]);
  const file = files.find(f => f.key === key);
  const history = file?.history ?? [];
  const forecast = history.slice().reverse().find(r => r.kind === 'forecast');
  const decision = history.find(r => r.kind === 'decision');
  const choices = file ? [
    ...(!decision ? ['forecast','decision'] : []), 'result',
    ...(decision?.action === 'trade' && !history.some(r => r.kind === 'fill') ? ['fill'] : decision ? ['mark'] : []),
  ] : ['forecast'];
  const action = choices.includes(kind) ? kind : choices[0];
  const markRequest = useRef(0);
  useEffect(() => { markRequest.current++; }, [key, action, symbol]);
  const [markStatus, setMarkStatus] = useState('');
  useEffect(() => { setMarkStatus(''); }, [key, action, symbol]);
  async function importMark(form: HTMLFormElement) {
    const request = ++markRequest.current;
    setMarkStatus('Fetching IGLT.L…');
    try {
      const response = await fetch('/api/v1/macro-studio/gilt-mark?closing=' + (action === 'mark'), {headers: actorHeaders()});
      if (!response.ok) throw Error('IGLT.L feed unavailable. Enter a sourced observation.');
      const mark = await response.json();
      if (request !== markRequest.current || !form.isConnected) return;

      const put = (name: string, value: string) => {
        const input = form.elements.namedItem(name);
        if (input instanceof HTMLInputElement) input.value = value;
      };
      put(action === 'forecast' ? 'price' : 'value', String(mark.value));
      put('observed', localTime(mark.observed));
      put('source', mark.source);
      setMarkStatus(mark.stale ? 'Imported mark is over 24 hours old.' : 'Observation imported.');
    } catch (e) {
      if (request === markRequest.current) setMarkStatus(String(e));
    }
  }
  async function save(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault();
    if (busy) return;
    setBusy(true); setError('');
    const form = ev.currentTarget;
    try {
      const payload: Record<string, unknown> = {kind: action};
      for (const input of Array.from(form.elements)) {
        if (!(input instanceof HTMLInputElement || input instanceof HTMLSelectElement) || !input.name || !input.value) continue;
        payload[input.name] = input.type === 'number' ? Number(input.value)
          : input.type === 'datetime-local' ? new Date(input.value).toISOString() : input.value;
      }
      if (file) Object.assign(payload, {event: history[0].event, release: history[0].release});
      if (action === 'decision') payload.version = forecast?.id;
      const body = JSON.stringify(payload);
      if (retry.current.body !== body) retry.current = { body, token: crypto.randomUUID() };
      const r = await fetch(endpoint + '/' + retry.current.token, {method:'POST', body,
        headers: {...actorHeaders(), 'Content-Type':'application/json'}});
      if (!r.ok) { const reason = (await r.json()).detail; throw Error(typeof reason === 'string' ? reason : 'Check the required fields and units'); }
      const updated = await load();
      const saved = updated.find(f => f.history[0].event === payload.event &&
        Date.parse(f.history[0].release) === Date.parse(String(payload.release)));
      select(saved?.key ?? ''); retry.current.body = ''; form.reset();
    } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  const units = (action === 'forecast' ? symbol : forecast?.symbol) === 'IGLT.L' ? 'GBP per ETF share' : 'USD per GBP';
  return <section className="border border-border rounded p-3 space-y-3 text-xs">
    <h3 className="font-semibold">UK macro paper desk</h3>
    <label>Event file <select value={key} onChange={e => {select(e.target.value);setKind('forecast');setError('');}}>
      <option value="">New event</option>{files.map(f => <option key={f.key}>{f.key}</option>)}</select></label>
    {file && <div>{forecast && <p>{forecast.symbol} · Baseline {forecast.baseline} · Proposed change {Number(forecast.tilt) > 0 ? '+' : ''}{forecast.tilt} · Target {Number(forecast.baseline) + Number(forecast.tilt)} {forecast.symbol==='IGLT.L' ? 'shares' : 'GBP base units'}</p>}
      {decision && !file.review.valuation_at && <p>{decision.action==='trade' && !history.some(r=>r.kind==='fill') ? 'Awaiting paper fill and closing mark' : 'Awaiting closing mark'}</p>}
      {Object.entries(file.review.risk ?? {}).map(([k,v]) => <span className="mr-4" key={k}>{k} {fixedDp(v, 2)}</span>)}
      <p>Weekly sleeve review · {file.review.increment_gbp == null ? file.review.status :
        `Quant £${fixedDp(file.review.baseline_gbp, 2)} · Quant + macro £${fixedDp(file.review.macro_gbp, 2)} · Contribution £${fixedDp(file.review.increment_gbp, 2)} · Costs £${fixedDp(file.review.cost_gbp, 2)}`}</p>
      {forecast?.deployment_id && <p>Deployment {forecast.deployment_id} · {file.review.quant_book_gbp == null ?
        file.review.book_status ?? 'Awaiting matched valuations' :
        `Quant book £${fixedDp(file.review.quant_book_gbp, 2)} · Combined £${fixedDp(file.review.combined_book_gbp, 2)}`}</p>}
      {file.review.valuation_at && <p>Valuation as of {file.review.valuation_at}{Date.now()-Date.parse(file.review.valuation_at)>86400000 ? ' · Stale closing mark' : ''}</p>}
      {forecast && Date.now()-Date.parse(String(forecast.observed))>86400000 && <p>Stale proposal price (over 24 hours)</p>}
      {history.map(r => <details key={r.id}><summary>{r.kind === 'result' ? (history.find(x => x.kind==='result')?.id === r.id ? 'First publication' : 'Revision') : r.kind} · {r.recorded} · {Date.parse(r.recorded)>=Date.parse(r.release) ? 'After release' : 'Before release'}</summary>
        <dl className="grid grid-cols-2">{Object.entries(r).filter(([,v])=>v!=null && v!=='').map(([k,v])=><div key={k}><dt>{k==='price' || (k==='value' && r.kind!=='result') ? (forecast?.symbol==='IGLT.L' ? 'GBP per share' : 'USD per GBP') : labels[k] ?? k}</dt><dd>{String(v)}</dd></div>)}</dl></details>)}</div>}
    <label>Entry <select value={action} onChange={e=>setKind(e.target.value)}>{choices.map(k=><option key={k}>{k}</option>)}</select></label>
    <form key={key+action} onSubmit={save} className="grid sm:grid-cols-3 gap-2">
      {!file && <><label>Event <select name="event"><option>UK CPI</option><option>Bank of England</option></select></label>{field('release','datetime-local')}</>}
      {action==='forecast' && <><label>Linked studio thesis <select name="thesis_id"><option value="">Event-specific thesis</option>{theses.map(t=><option key={t.id} value={t.id}>{t.thesis_summary}</option>)}</select></label><label>Instrument <select name="symbol" value={symbol} onChange={e=>setSymbol(e.target.value)}><option>GBPUSD=X</option><option>IGLT.L</option></select></label>
        <button type="button" onClick={loadSnapshots} className="border border-border rounded">Find quant opening snapshot</button>
        {snapshots?.length === 0 && <p>No fund-linked GBP deployment has an eligible final close.</p>}
        {!!snapshots?.length && <label>Opening snapshot <select defaultValue="" onChange={e => {
          const selected = snapshots.find(x => x.id === Number(e.target.value));
          const form = e.target.form;
          if (!selected || !form) return;
          const fields = {deployment_id: selected.id, capital: selected.capital, cost_bps: selected.cost_bps,
            baseline_source: selected.baseline_source, baseline: selected.holdings[symbol] ?? 0,
            opening_observed: localTime(selected.observed),
            ...(symbol === 'IGLT.L' && selected.gilt_close != null ? {price: selected.gilt_close,
              observed: localTime(selected.observed), source: selected.baseline_source} : {})};
          for (const [name, value] of Object.entries(fields)) {
            const input = form.elements.namedItem(name);
            if (input instanceof HTMLInputElement) input.value = String(value);
          }
        }}><option value="">Select a final close</option>{snapshots.map(x=><option key={x.id} value={x.id}>{x.name} · {x.observed}</option>)}</select></label>}
        {field('opening_observed','datetime-local',false,'Linked quant closing time')}{field('deployment_id','number',false)}{field('baseline_source')}{field('market_pricing')}{field('forecast','number')}{field('consensus','number',false)}{field('consensus_source','text',false)}
        {['baseline','tilt','capital','cost_bps'].map(n=>field(n,'number'))}{field('price','number',true,units)}
        {symbol==='IGLT.L' && field('duration','number')}{field('invalidation')}</>}
      {action==='decision' ? <><label>Decision <select name="action"><option>hold</option><option>trade</option><option>reject</option></select></label>{field('rationale')}</> :
        <>{action!=='forecast' && field('value','number',true,action==='result'?'Published value (%)':units)}{field('observed','datetime-local')}{field('source')}</>}
      {((action === 'forecast' && symbol === 'IGLT.L') || (action === 'mark' && forecast?.symbol === 'IGLT.L')) &&
        <button type="button" className="border border-border rounded" onClick={e => {
          if (e.currentTarget.form) void importMark(e.currentTarget.form);
        }}>{action === 'forecast' ? 'Load gilt quote' : 'Load gilt close'}</button>}
      {markStatus && <span role="status">{markStatus}</span>}
      <button type="submit" disabled={busy} className="border border-border rounded">{busy?'Saving…':'Save entry'}</button>
    </form>{error && <p role="alert">{error}</p>}
  </section>;
}
