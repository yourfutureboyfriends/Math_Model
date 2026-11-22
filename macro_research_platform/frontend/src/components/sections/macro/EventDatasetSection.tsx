/**
 * Macro Event Dataset — point-in-time US releases (CPI, core CPI, payrolls, unemployment; ALFRED vintages) and FOMC
 * decisions, each with a labelled surprise proxy and the reaction of FX, equity, rates, gold and commodity proxies
 * from the first close after the release. Versioned by hash; summaries are descriptive and in-sample.
 * Backend: /api/v1/research/events (api/event_dataset.py).
 */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { EventDatasetResponse, EventSummaryResponse } from '@/types/macro';

const f = (v: number | null | undefined, d = 2) => (v == null ? '—' : fixedDp(v, d));
const sel = 'bg-surface-1 border border-border px-2 py-1 text-xs text-text-primary outline-none';

export function EventDatasetSection() {
  const [event, setEvent] = useState('us_cpi');
  const [eventTypes, setEventTypes] = useState<Record<string, string>>({ us_cpi: 'US CPI' });
  const [horizon, setHorizon] = useState<'h0' | 'h5'>('h0');
  const [d, setD] = useState<EventDatasetResponse | null>(null);
  const [s, setS] = useState<EventSummaryResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [shock,setShock] = useState('1');
  const magnitude = shock.trim() ? Number(shock) : NaN;
  const [nonce, setNonce] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setErr(null); setD(null); setS(null);
    async function read<T>(url:string):Promise<T> {
      const response = await fetch(url,{signal:controller.signal});
      if (!response.ok) throw new Error(`Event dataset request failed (HTTP ${response.status})`);
      return response.json();
    }
    Promise.all([
      read<EventDatasetResponse>(`/api/v1/research/events?event=${event}&limit=24`),
      read<EventSummaryResponse>(`/api/v1/research/events/summary?event=${event}&horizon=${horizon}`),
    ]).then(([dataset,summary])=>{
      if (controller.signal.aborted) return;
      if (dataset.hash && summary.hash && dataset.hash!==summary.hash) throw new Error('Dataset changed during loading. Retry to use one vintage.');
      setEventTypes(dataset.event_types);
      setD(dataset);setS(summary);
    }).catch(e=>{if(!controller.signal.aborted)setErr(errorMessage(e));});
    return ()=>controller.abort();
  }, [event, horizon, nonce]);
  const rebuild = async () => {
    setBusy(true);
    try { const r = await fetch('/api/v1/research/events/rebuild', { method: 'POST' }); if (!r.ok) throw new Error(`HTTP ${r.status}`); setD(null); setS(null); setNonce((n) => n + 1); }
    catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const assets: string[] = d ? Object.keys(d.assets) : [];
  const show = ['USDJPY=X', 'EURUSD=X', 'CSPX.L', 'IDTL.L', 'SGLN.L', 'DGS2'];
  return (
    <div className="border border-border bg-surface-1">
      <div className="workspace-controls px-3 py-2 border-b border-border flex items-center gap-2 flex-wrap">
        <span className="text-xs font-medium text-text-primary uppercase tracking-wider">Macro Event Dataset</span>
        <span className="text-2xs text-text-tertiary">point-in-time releases · surprise proxies · cross-asset reactions</span>
        <div className="ml-auto flex gap-1 items-center">
          <select aria-label="Economic release" className={sel} value={event} onChange={(e) => setEvent(e.target.value)}>
            {Object.entries(eventTypes).map(([k, v]) => <option key={k} value={k}>{v as string}</option>)}</select>
          <select aria-label="Reaction horizon" className={sel} value={horizon} onChange={(e) => setHorizon(e.target.value as 'h0' | 'h5')}><option value="h0">first close after</option><option value="h5">+5 sessions</option></select>
          <a className="text-2xs px-2 py-1 border border-border hover:border-bloomberg" href={`/api/v1/research/events.csv?event=${event}`} target="_blank" rel="noreferrer">CSV</a>
          <button className="text-2xs px-2 py-1 border border-border hover:border-bloomberg" disabled={busy} onClick={rebuild}>{busy ? <Loader2 className="w-3 h-3 animate-spin" /> : 'Rebuild'}</button>
        </div>
      </div>
      <div className="p-3 space-y-3 text-xs">
        {err && <div role="alert" className="text-amber text-2xs">{err} <button onClick={()=>setNonce(n=>n+1)}>Retry</button></div>}
        {err ? null : !d || !s ? <div className="text-2xs text-text-tertiary flex items-center gap-2"><Loader2 className="w-3 h-3 animate-spin" />Building the dataset (first time ≈ 20 s)…</div> : (<>
          <div>
            <div className="text-2xs text-text-tertiary uppercase mb-1">Reaction per 1 s.d. surprise — {s.events} events ({horizon === 'h0' ? 'first close after the release' : 'five sessions later'})</div>
            {s.opinion && <div className="mb-2 border border-border p-2">
              <strong>ML second opinion · next release surprise</strong>
              <div>{s.opinion.status}{s.opinion.forecast != null && ` · ${f(s.opinion.forecast)} standard deviations versus the proxy expectation`}</div>
              <div className="text-text-tertiary">Earlier release surprises only · {s.opinion.evaluated} walk-forward observations · mean absolute error in standard deviations: model {f(s.opinion.model_mae)}, historical mean {f(s.opinion.baseline_mae)} · latest target release {s.opinion.through ?? 'unavailable'}</div>
            </div>}
            <label>Release surprise scenario (standard deviations) <input aria-label="Release surprise scenario" className={sel} type="number" step="0.25" value={shock} onChange={e=>setShock(e.target.value)}/></label>
            <p className="text-2xs text-text-tertiary">Scenario change from a zero-surprise release uses the historical slope × the selected surprise. Results use each asset’s displayed units.</p>
            <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label="Scrollable data table"><table className="w-full"><thead><tr className="text-2xs text-text-tertiary border-b border-border-subtle"><th className="text-left font-normal py-1">Asset</th><th className="text-right font-normal">n</th><th className="text-right font-normal">β per 1σ</th><th className="text-right font-normal">Scenario change</th><th className="text-right font-normal">t</th><th className="text-right font-normal">corr</th></tr></thead>
              <tbody>{Object.entries(s.by_asset).map(([a, v]) => (
                <tr key={a} className="border-b border-border-subtle">
                  <td className="py-0.5 font-mono">{a}</td><td className="text-right font-mono">{v.n}</td>
                  {v.mechanical ? <td colSpan={4} className="text-right text-text-tertiary">{v.note}</td> : <>
                    <td className="text-right font-mono">{v.beta_per_1sd == null ? '—' : `${f(v.beta_per_1sd, v.unit === 'bp' ? 1 : 3)} ${v.unit}`}</td>
                    <td className="text-right font-mono">{v.beta_per_1sd==null || !Number.isFinite(magnitude) ? '—' : f(v.beta_per_1sd*magnitude,3)+' '+v.unit}</td>
                    <td className={cn('text-right font-mono', v.t_stat != null && Math.abs(v.t_stat) >= 2 ? 'text-bloomberg' : '')}>{f(v.t_stat)}</td>
                    <td className="text-right font-mono">{f(v.corr, 2)}</td></>}
                </tr>))}</tbody></table></div>
            <div className="text-[10px] text-amber mt-1">{s.caveat}</div>
          </div>
          <div>
            <div className="text-2xs text-text-tertiary uppercase mb-1">Latest events ({d.count} since {d.start})</div>
            <div className="overflow-x-auto"><table className="w-full"><thead><tr className="text-2xs text-text-tertiary border-b border-border-subtle">
              <th className="text-left font-normal py-1">Released</th><th className="text-left font-normal">Period</th><th className="text-right font-normal">Actual</th><th className="text-right font-normal">Proxy exp.</th>
              <th className="text-right font-normal">Surprise</th><th className="text-right font-normal">z</th>
              {show.filter((a) => assets.includes(a)).map((a) => <th key={a} className="text-right font-normal">{a}</th>)}</tr></thead>
              <tbody>{[...d.events].reverse().slice(0, 12).map((e) => (
                <tr key={e.date + e.event} className="border-b border-border-subtle">
                  <td className="py-0.5 font-mono">{e.date} {e.time_et}</td><td className="font-mono">{e.period}</td>
                  <td className="text-right font-mono">{f(e.actual)}</td><td className="text-right font-mono">{f(e.expectation_proxy)}</td>
                  <td className="text-right font-mono">{f(e.surprise)}</td><td className="text-right font-mono">{f(e.surprise_z)}</td>
                  {show.filter((a) => assets.includes(a)).map((a) => { const r = e.reactions[a]?.[horizon]; return <td key={a} className={cn('text-right font-mono', r != null && r > 0 ? 'text-green' : r != null && r < 0 ? 'text-red' : '')}>{r == null ? '—' : `${f(r, e.reactions[a].unit === 'bp' ? 0 : 2)}${e.reactions[a].unit === 'bp' ? 'bp' : '%'}`}</td>; })}
                </tr>))}</tbody></table></div>
            <div className="text-[10px] text-text-tertiary mt-1">Surprise proxy: {d.events[0]?.proxy}. Dataset {d.version} · hash {d.hash} · built {String(d.built_at).replace('T', ' ')}{Object.keys(d.errors || {}).length ? ` · missing: ${Object.keys(d.errors).join(', ')}` : ''}.</div>
          </div>
        </>)}
      </div>
    </div>
  );
}
