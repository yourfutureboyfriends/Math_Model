// Brokerage-style right rail: a live watchlist and the AI research assistant, always at hand.
// Collapsible; the open tab and state are remembered per browser.
import { useEffect, useRef, useState } from 'react';
import { Bot, ChevronRight, List, Loader2, Send, Sparkles, Wrench } from 'lucide-react';
import { cn } from '@/lib/utils';
import { setHubMode } from '@/lib/hubMode';
import { openPanel } from '@/lib/commands';
import { ErrorBox, Loading, Spark } from './shared';
import { symType } from './shared.lib';
import { fmtPrice } from './shared.lib';
import { useJSON } from './shared.lib';
import { apiError } from './shared.lib';
import { fixedDp } from '@/lib/format';
import { errorMessage, isAbort } from '@/lib/errors';
import type { AiStatusResponse } from '@/types/markets/misc';
import type { QuoteSnapshot, QuotesResponse, WatchlistsResponse } from '@/types/markets/quote';

const KEY = 'mkt_rail';

export function RightRail({ symbol, onOpen }: { symbol?: string; onOpen: (s: string) => void }) {
  const [state, setState] = useState<{ open: boolean; tab: 'watch' | 'ai' }>(() => {
    try { const value=JSON.parse(localStorage.getItem(KEY)||'null');return {open:value?.open!==false,tab:value?.tab==='ai'?'ai':'watch'}; } catch { return { open: true, tab: 'watch' }; }
  });
  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* storage unavailable */ } }, [state]);
  if (!state.open) {
    return (
      <div className="hidden xl:flex flex-col gap-2 pt-1">
        <button onClick={() => setState({ open: true, tab: 'watch' })} title="Watchlist" className="p-2 rounded-md border border-border bg-surface-1 hover:border-bloomberg"><List className="w-4 h-4" /></button>
        <button onClick={() => setState({ open: true, tab: 'ai' })} title="AI assistant" className="p-2 rounded-md border border-border bg-surface-1 hover:border-bloomberg"><Sparkles className="w-4 h-4 text-bloomberg" /></button>
      </div>
    );
  }
  return (
    <aside className="hidden xl:flex flex-col w-[320px] shrink-0 bg-surface-1 border border-border rounded-md sticky top-[calc(var(--topbar-height)+12px)] h-[calc(100vh-var(--topbar-height)-24px)] overflow-hidden">
      <div className="flex items-center border-b border-border">
        {([['watch', 'Watchlist', List], ['ai', 'AI assistant', Sparkles]] as const).map(([k, l, Icon]) => (
          <button key={k} onClick={() => setState({ ...state, tab: k })} className={cn('flex-1 inline-flex items-center justify-center gap-1.5 py-2.5 text-xs border-b-2 -mb-px',
            state.tab === k ? 'border-bloomberg text-text-primary font-semibold' : 'border-transparent text-text-tertiary hover:text-text-primary')}>
            <Icon className={cn('w-3.5 h-3.5', k === 'ai' && 'text-bloomberg')} />{l}</button>))}
        <button onClick={() => setState({ ...state, open: false })} aria-label="Hide panel" className="px-2 text-text-tertiary hover:text-text-primary"><ChevronRight className="w-4 h-4" /></button>
      </div>
      <div className="flex-1 min-h-0">{state.tab === 'watch' ? <RailWatchlist current={symbol} onOpen={onOpen} /> : <AiChat context={symbol} compact />}</div>
    </aside>
  );
}

function RailWatchlist({ current, onOpen }: { current?: string; onOpen: (s: string) => void }) {
  const watchlists=useJSON<WatchlistsResponse>('/api/v1/mkt/watchlists',120_000);
  const lists=watchlists.data?.watchlists??[];
  const [idx,setIdx]=useState(0);
  const list=lists[Math.min(idx,lists.length-1)];
  const liveQuotes=useJSON<QuotesResponse>(list?.symbols?.length?`/api/v1/mkt/quotes?symbols=${encodeURIComponent(list.symbols.join(','))}`:null,60_000);
  const quotes:Record<string,QuoteSnapshot>=Object.fromEntries((liveQuotes.data?.quotes??[]).map(q=>[q.symbol,q]));
  if(!list)return watchlists.error?<div className="p-3"><ErrorBox msg={watchlists.error} onRetry={watchlists.retry}/></div>:watchlists.loading?<Loading label="Loading watchlists…"/>:<div className="p-4 text-xs text-text-tertiary">No watchlists yet. <button className="underline text-bloomberg" onClick={()=>{window.location.hash='#mkt/w';}}>Create a watchlist</button></div>;
  return (
    <div className="flex flex-col h-full">
      <div className="px-3 py-2 flex items-center gap-2">
        <select aria-label="Watchlist in side panel" value={idx} onChange={(e) => setIdx(Number(e.target.value))} className="flex-1 bg-surface-2 border border-border rounded px-2 py-1 text-xs text-text-primary">
          {lists.map((l, i) => <option key={l.id} value={i}>{l.name} ({l.symbols.length})</option>)}</select>
        <button onClick={() => { window.location.hash = '#mkt/w'; }} className="text-[10px] text-bloomberg hover:underline">Edit</button>
      </div>
      {(liveQuotes.error||liveQuotes.refreshError)&&<div className="px-3 pb-2"><ErrorBox msg={liveQuotes.error??liveQuotes.refreshError} onRetry={liveQuotes.retry}/></div>}
      <ul className="flex-1 overflow-y-auto">
        {list.symbols.map((s: string) => { const q = quotes[s]; return (
          <li key={s}><button onClick={() => onOpen(s)} className={cn('w-full grid grid-cols-[1fr_auto] gap-x-2 px-3 py-2 text-left border-l-2 hover:bg-surface-2',
            s === current ? 'border-bloomberg bg-surface-2' : 'border-transparent')}>
            <span className="font-mono text-xs font-semibold text-text-primary truncate">{s}</span>
            <span className="font-mono text-xs text-right text-text-primary">{q ? fmtPrice(q.price, symType(s)) : '…'}</span>
            <span className="opacity-80"><Spark values={q?.spark} w={70} h={16} /></span>
            <span className={cn('text-right text-[11px] font-mono px-1.5 rounded self-center', q?.change_1d == null ? 'text-text-tertiary' : q.change_1d >= 0 ? 'bg-green/15 text-green' : 'bg-red/15 text-red')}>
              {q?.change_1d == null ? '—' : `${q.change_1d >= 0 ? '+' : ''}${fixedDp((q.change_1d * 100), 2)}%`}</span>
          </button></li>); })}
        {!list.symbols.length && <li className="p-4 text-xs text-text-tertiary">Empty — add symbols with “+ Watch” on any instrument.</li>}
      </ul>
    </div>
  );
}

type Citation = { n: number; label: string; source: string; ok: boolean; target: { mode: string; code?: string; symbol?: string | null; panel?: string } | null;
  links?: { url: string; label: string }[] };
type Verification = { figures_checked: number; figures_supported: number; figures_uncited: number; bad_citations: number[]; method: string;
  unsupported: { figure: string; cited: number[]; sentence: string }[] };
type Turn = { role: 'user' | 'assistant'; content: string; tools?: { name: string; args: unknown; ok: boolean }[]; citations?: Citation[];
  verification?: Verification | null; meta?: string };

/** How many figures in the answer were found in the sources they cite — and which were not. */
export function CheckLine({ v }: { v: Verification }) {
  const bad = v.unsupported.length + v.bad_citations.length;
  if (v.figures_checked === 0 && v.figures_uncited === 0 && v.bad_citations.length === 0) return null;
  return (
    <details className={cn('text-[10px]', bad ? 'text-amber' : 'text-text-tertiary')}>
      <summary className="cursor-pointer select-none" title={v.method}>
        {v.figures_checked > 0 ? `Checked: ${v.figures_supported} of ${v.figures_checked} cited figures found in their sources` : 'No cited figures to check'}
        {v.figures_uncited > 0 && ` · ${v.figures_uncited} figure${v.figures_uncited === 1 ? '' : 's'} without a citation`}
        {v.bad_citations.length > 0 && ` · citation ${v.bad_citations.map((n) => `[${n}]`).join(' ')} has no source`}
      </summary>
      {v.unsupported.length > 0 && <ul className="mt-0.5 space-y-0.5 pl-3 list-disc">{v.unsupported.map((u, i) => (
        <li key={i}><b>{u.figure}</b> not found in {u.cited.map((n) => `[${n}]`).join(' ')} — “{u.sentence}”</li>))}</ul>}
    </details>);
}

/** Open the screen a citation's data comes from. */
function openCitation(c: Citation) {
  const t = c.target;
  if (!t) return;
  if (t.mode === 'markets' && t.code) {
    const code = t.code.toLowerCase();
    window.location.hash = t.symbol ? `#mkt/${code}/${encodeURIComponent(t.symbol)}` : `#mkt/${code}`;
    setHubMode('markets');
  } else if (t.mode === 'research' && t.panel) {
    openPanel(t.panel);                                // the panel's own area (Macro / Trading / Quant)
  }
}
const TOOL_LABEL: Record<string, string> = { search_instrument: 'Searched instruments', get_quote: 'Quote', get_profile: 'Profile', get_financials: 'Financials',
  get_earnings: 'Earnings', get_analyst_ratings: 'Analyst ratings', get_holders: 'Holders', get_news: 'News', run_dcf: 'DCF', get_peers: 'Peers',
  get_movers: 'Movers', screen_stocks: 'Screener', get_market_overview: 'World markets', get_macro_view: 'Macro model',
  search_filings: 'Searched filings', get_pe_history: 'P/E history', get_world_bonds: 'World bonds',
  get_fed: 'Fed', get_earnings_season: 'Earnings season', get_economic_forecasts: 'IMF forecasts',
  compare_filings: 'Compared filings', compare_calls: 'Compared calls', search_central_banks: 'Central-bank texts', get_earnings_call: 'Earnings calls' };
const SUGGEST = (s?: string) => s ? [`Summarise ${s}: business, valuation vs peers and next earnings`, `What does the price of ${s} imply about growth? Run a DCF.`,
  `What does ${s}'s latest 10-K say are its biggest risks?`, `How do ${s}'s peers describe tariff exposure in their filings?`] : ['What moved world markets today?', 'Which sectors does the macro model favour right now?',
  'How do AAPL, MSFT and GOOGL describe AI spending in their latest filings?', 'What have central bankers said about wage growth this month?'];

const bold = (line: string) => line.split(/(\*\*[^*]+\*\*)/g).map((part, j) => part.startsWith('**') && part.endsWith('**')
  ? <strong key={j} className="text-text-primary">{part.slice(2, -2)}</strong> : <span key={j}>{part}</span>);

/** Renders **bold**, bullets, ### headings and | pipe | tables safely (React elements only, no HTML from the model). */
export function Rich({ text }: { text: string }) {
  const lines = text.split('\n');
  const out: React.ReactNode[] = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith('|')) {                                  // a table: consecutive pipe lines
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        const cells = lines[i].trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
        if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) rows.push(cells);    // skip the |---|---| separator
        i++;
      }
      i--;
      out.push(<div key={i} className="overflow-x-auto my-1"><table className="text-[11px] w-full">
        {rows.length > 1 && <thead><tr>{rows[0].map((c, j) => <th key={j} className="text-left font-semibold text-text-primary pr-2 align-bottom">{bold(c)}</th>)}</tr></thead>}
        <tbody>{rows.slice(rows.length > 1 ? 1 : 0).map((r, k) => <tr key={k} className="border-t border-border-subtle align-top">
          {r.map((c, j) => <td key={j} className="pr-2 py-0.5">{bold(c)}</td>)}</tr>)}</tbody></table></div>);
      continue;
    }
    const h = line.match(/^\s*#{1,4}\s+(.*)$/);
    if (h) { out.push(<p key={i} className="font-semibold text-text-primary mt-1">{bold(h[1].replace(/\*\*/g, ''))}</p>); continue; }
    out.push(<p key={i} className={cn(line.trim().startsWith('- ') || line.trim().startsWith('* ') ? 'pl-3 -indent-3' : '', 'min-h-[0.5em]')}>
      {bold(line.replace(/^\s*[-*] /, '• '))}</p>);
  }
  return <>{out}</>;
}

export function AiChat({ context, compact }: { context?: string; compact?: boolean }) {
  const statusRequest=useJSON<AiStatusResponse>('/api/v1/ai/status');
  const status:Partial<AiStatusResponse>|null=statusRequest.data??(statusRequest.error?{available:false,note:statusRequest.error}:null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [deep, setDeep] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const end = useRef<HTMLDivElement>(null);
  const request=useRef<AbortController|null>(null),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;request.current?.abort();};},[]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [turns, busy]);
  useEffect(() => { if (!busy) return; const t0 = Date.now(); const t = setInterval(() => setElapsed(Math.round((Date.now() - t0) / 1000)), 1000); return () => clearInterval(t); }, [busy]);
  // Deep mode = a larger *local* model. On Groq the default is already the strongest available model.
  const deepModel = status?.provider !== 'ollama' ? undefined
    : status?.models?.find((m: string) => m.startsWith('qwen3.5')) ?? status?.models?.find((m: string) => m !== status?.model);
  const send = async (text: string) => {
    const q = text.trim();
    if (!q || busy) return;
    const next: Turn[] = [...turns, { role: 'user', content: q }];
    setTurns(next); setInput(''); setBusy(true); setElapsed(0);
    request.current=new AbortController();
    try {
      const r = await fetch('/api/v1/ai/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ messages: next.map(({ role, content }) => ({ role, content })), context, model: deep ? deepModel : undefined }),signal:request.current.signal });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(apiError(j, r.status));
      if(!mounted.current)return;
      setTurns([...next, { role: 'assistant', content: j.reply, tools: j.tool_calls, citations: j.citations, verification: j.verification, meta: `${j.model} · ${j.seconds}s` }]);
    } catch (e) {
      if(mounted.current)setTurns([...next,{role:'assistant',content:isAbort(e)?'Request stopped.':`⚠ ${errorMessage(e)}`}]);
    } finally { if(mounted.current)setBusy(false); }
  };
  if (status && !status.available) {
    return (
      <div className="p-4 space-y-2 text-xs text-text-secondary">
        <div className="flex items-center gap-2 text-text-primary font-semibold"><Bot className="w-4 h-4" />AI assistant is not set up</div>
        <p>{status.note}</p><button onClick={statusRequest.retry} className="underline text-bloomberg">Check connection again</button>
        <p className="text-text-tertiary">Free options: open the <b>Ollama</b> app (local models, nothing leaves your Mac), or add a free <b>GROQ_API_KEY</b> to the server's .env.</p>
      </div>
    );
  }
  return (
    <div className="flex flex-col h-full">
      <div className={cn('flex-1 overflow-y-auto space-y-3', compact ? 'p-3' : 'p-4')}>
        {turns.length === 0 && (
          <div className="space-y-2">
            <div className="text-xs text-text-secondary">Ask about any company, market or the economy — answers come from the terminal’s data{context ? <>, focused on <b className="text-text-primary">{context}</b></> : ''}.</div>
            {SUGGEST(context).map((s) => <button key={s} onClick={() => send(s)} className="block w-full text-left text-xs px-3 py-2 rounded-md border border-border hover:border-bloomberg/60 hover:bg-surface-2 text-text-secondary">{s}</button>)}
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} className={cn('text-xs leading-relaxed', t.role === 'user' ? 'ml-6 px-3 py-2 rounded-lg bg-bloomberg/10 text-text-primary' : 'text-text-secondary space-y-1')}>
            {t.role === 'assistant' && t.tools && t.tools.length > 0 && (
              <div className="flex flex-wrap gap-1 mb-1">{t.tools.map((c, k) => (
                <span key={k} className={cn('inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] border', c.ok ? 'border-border text-text-tertiary' : 'border-red/40 text-red')}
                  title={JSON.stringify(c.args)}><Wrench className="w-2.5 h-2.5" />{TOOL_LABEL[c.name] ?? c.name}{(c.args as { symbol?: string } | null)?.symbol ? ` ${(c.args as { symbol: string }).symbol}` : ''}</span>))}</div>)}
            {t.role === 'assistant' ? <Rich text={t.content} /> : t.content}
            {t.role === 'assistant' && (t.citations?.length ?? 0) > 0 && (
              <div className="mt-1 pt-1 border-t border-border-subtle space-y-0.5">
                <div className="text-[10px] uppercase tracking-wider text-text-tertiary">Sources</div>
                {t.citations!.map((c) => (
                  <div key={c.n}>
                    <button type="button" onClick={() => openCitation(c)} disabled={!c.target}
                      className={cn('block text-left text-[10px]', c.target ? 'hover:text-bloomberg' : '', c.ok ? 'text-text-tertiary' : 'text-red')}
                      title={c.target ? 'Open the screen this data comes from' : undefined}>
                      [{c.n}] {c.label} — {c.source}{!c.ok && ' (failed)'}
                    </button>
                    {(c.links?.length ?? 0) > 0 && <div className="pl-4 flex flex-col">{c.links!.map((l) => (
                      <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="text-[10px] text-text-tertiary hover:text-bloomberg truncate"
                        title={l.url}>↗ {l.label}</a>))}</div>}
                  </div>))}
                {t.verification && <CheckLine v={t.verification} />}
              </div>)}
            {t.meta && <div className="text-[10px] text-text-tertiary">{t.meta}</div>}
          </div>))}
        {busy && <div className="flex items-center gap-2 text-xs text-text-tertiary"><Loader2 className="w-3.5 h-3.5 animate-spin" />Researching… {elapsed}s <button type="button" onClick={()=>request.current?.abort()} className="underline">Stop</button>
          {status?.provider === 'ollama' && <span>(local model — {deep ? 'deep mode can take a few minutes' : 'about 20–60 s'})</span>}</div>}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); send(input); }} className="border-t border-border p-2 space-y-1.5">
        <div className="flex gap-2">
          <textarea aria-label="Question for research assistant" value={input} onChange={(e) => setInput(e.target.value)} rows={2} placeholder={context ? `Ask about ${context}…` : 'Ask about markets…'}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(input); } }}
            className="flex-1 resize-none bg-surface-2 border border-border rounded-md px-2 py-1.5 text-xs text-text-primary outline-none focus:border-bloomberg" />
          <button disabled={busy || !input.trim()} aria-label="Send" className="self-end p-2 rounded-md bg-bloomberg text-white disabled:opacity-40"><Send className="w-3.5 h-3.5" /></button>
        </div>
        <div className="flex items-center justify-between text-[10px] text-text-tertiary">
          <span>{status ? `${status.provider === 'ollama' ? 'Local' : status.provider} · ${deep && deepModel ? deepModel : status.model}` : '…'}</span>
          {deepModel && <label className="inline-flex items-center gap-1 cursor-pointer" title="A larger local model: better reasoning, much slower">
            <input type="checkbox" checked={deep} onChange={(e) => setDeep(e.target.checked)} />Deep mode</label>}
          {turns.length > 0 && <button type="button" disabled={busy} onClick={() => setTurns([])} className="hover:text-text-primary disabled:opacity-40">Clear</button>}
        </div>
      </form>
    </div>
  );
}
