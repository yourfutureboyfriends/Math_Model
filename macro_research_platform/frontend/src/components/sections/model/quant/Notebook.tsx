/**
 * Research notebook — QuantConnect's QuantBook on the platform's data: Python cells run in the strategy sandbox
 * (POST /api/v1/quant/notebook/run). Running a cell replays the cells above it from the top, so a result never depends
 * on the order cells were run in. The draft is kept in this browser (per user); Save stores it on the server, private to
 * you (GET/POST/PUT/DELETE /api/v1/quant/notebooks), so it can be reopened from any browser.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { ErrorNote } from './shared';
import { api } from './shared.lib';
import { errorMessage } from '@/lib/errors';
import { fixedDp } from '@/lib/format';
import { useAuth } from '@/context/AuthContext.lib';
import { EXAMPLE, IPYNB_MAX_BYTES, fromIpynb, toIpynb } from './notebook.lib';

export interface NotebookValue { kind: 'table' | 'text'; text?: string; shape?: number[]; columns?: string[]; index?: string[]; rows?: (number | string | null)[][] }
export interface NotebookChart { name: string; series: Record<string, [string, number | null][]> }
/** images: matplotlib figures the cell left open, as base64 PNGs (rendered headless in the sandbox). */
export interface NotebookCell { stdout: string; value: NotebookValue | null; charts: NotebookChart[]; images?: string[]; error: string | null }
export interface SavedNotebook { id: number; name: string; n_cells: number; updated_at: string; cells?: string[] }
interface Current { id: number | null; name: string }
export interface NotebookResult { cells: NotebookCell[]; data: { tickers: string[]; resolution: string; from: string; to: string; where: string } }


const key = (user?: string | null) => `quant_notebook_v1:${user ?? 'anon'}`;
const load = (user?: string | null): string[] => {
  try { const v = JSON.parse(localStorage.getItem(key(user)) ?? 'null'); return Array.isArray(v) && v.length ? v.map(String) : EXAMPLE; } catch { return EXAMPLE; }
};
const metaKey = (user?: string | null) => `quant_notebook_meta_v1:${user ?? 'anon'}`;
const loadMeta = (user?: string | null): Current => {
  try {
    const v = JSON.parse(localStorage.getItem(metaKey(user)) ?? 'null') as Partial<Current> | null;
    return { id: typeof v?.id === 'number' ? v.id : null, name: typeof v?.name === 'string' ? v.name : '' };
  } catch { return { id: null, name: '' }; }
};
const NB = '/api/v1/quant/notebooks';

function Chart({ c }: { c: NotebookChart }) {
  const W = 640, H = 160;
  const series = Object.entries(c.series);
  const vals = series.flatMap(([, p]) => p.map(([, v]) => v)).filter((v): v is number => v != null);
  if (!vals.length) return null;
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const colours = ['var(--bloomberg, #f0a020)', '#3987e5', '#40c040', '#e05050'];
  return (
    <figure className="mt-2">
      <figcaption className="text-2xs text-text-tertiary">{c.name} <span className="font-mono">({fixedDp(lo, 3)} – {fixedDp(hi, 3)})</span></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-40 bg-surface-2" role="img" aria-label={c.name}>
        {series.map(([name, pts], k) => {
          const n = Math.max(pts.length - 1, 1);
          const d = pts.map(([, v], i) => (v == null ? null : `${(i / n) * W},${H - ((v - lo) / span) * (H - 8) - 4}`)).filter(Boolean).join(' ');
          return <polyline key={name} points={d} fill="none" stroke={colours[k % colours.length]} strokeWidth={1.5} />;
        })}
      </svg>
    </figure>
  );
}

function Value({ v }: { v: NotebookValue }) {
  if (v.kind === 'text') return <pre className="mt-1 text-2xs font-mono whitespace-pre-wrap text-text-secondary">{v.text}</pre>;
  return (
    <div className="mt-1 workspace-table-scroll max-h-72 overflow-auto" tabIndex={0} role="group" aria-label="Cell result">
      <table className="text-2xs font-mono">
        <thead><tr><th className="pr-3 text-left text-text-tertiary" />{v.columns?.map((c) => <th key={c} className="pr-3 text-right text-text-tertiary">{c}</th>)}</tr></thead>
        <tbody>{v.rows?.map((row, i) => (
          <tr key={i}><td className="pr-3 text-text-tertiary">{v.index?.[i]}</td>{row.map((x, j) => <td key={j} className="pr-3 text-right">{x == null ? '—' : String(x)}</td>)}</tr>))}
        </tbody>
      </table>
      {v.shape && v.rows && v.shape[0] > v.rows.length && <div className="text-2xs text-text-tertiary">first {v.rows.length} of {v.shape[0]} rows</div>}
    </div>
  );
}

export function Notebook() {
  const { user } = useAuth();
  const [cells, setCells] = useState<string[]>(() => load(user?.username));
  const [out, setOut] = useState<NotebookResult | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [cur, setCur] = useState<Current>(() => loadMeta(user?.username));
  const [saved, setSaved] = useState<SavedNotebook[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { try { localStorage.setItem(key(user?.username), JSON.stringify(cells)); } catch { /* storage off: in-memory only */ } }, [cells, user?.username]);
  useEffect(() => { try { localStorage.setItem(metaKey(user?.username), JSON.stringify(cur)); } catch { /* storage off */ } }, [cur, user?.username]);

  const refresh = useCallback(async () => {
    try { setSaved((await api<{ notebooks: SavedNotebook[] }>(NB)).notebooks ?? []); }
    catch (e) { setSaved([]); setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  const save = async (asNew: boolean) => {
    setErr(null); setNote(null);
    try {
      const body = { name: cur.name, cells };
      const nb = cur.id != null && !asNew ? await api<SavedNotebook>(`${NB}/${cur.id}`, { method: 'PUT', json: body }) : await api<SavedNotebook>(NB, { json: body });
      setCur({ id: nb.id, name: nb.name }); setDirty(false); setNote(`Saved “${nb.name}”.`);
      await refresh();
    } catch (e) { setErr(errorMessage(e)); }
  };
  const open = async (id: number) => {
    if (dirty && !window.confirm('Discard the unsaved changes in this notebook?')) return;
    setErr(null); setNote(null);
    try {
      const nb = await api<SavedNotebook>(`${NB}/${id}`);
      setCells(nb.cells?.length ? nb.cells : ['']); setCur({ id: nb.id, name: nb.name }); setOut(null); setDirty(false);
    } catch (e) { setErr(errorMessage(e)); }
  };
  const removeSaved = async () => {
    if (cur.id == null || !window.confirm(`Delete the saved notebook “${cur.name || 'Untitled notebook'}”? The cells stay open here.`)) return;
    setErr(null); setNote(null);
    try { await api(`${NB}/${cur.id}`, { method: 'DELETE' }); setCur({ id: null, name: cur.name }); setDirty(true); await refresh(); }
    catch (e) { setErr(errorMessage(e)); }
  };
  const fileRef = useRef<HTMLInputElement>(null);
  const exportFile = () => {
    const url = URL.createObjectURL(new Blob([toIpynb(cells, cur.name)], { type: 'application/x-ipynb+json' }));
    const a = document.createElement('a');
    a.href = url; a.download = `${cur.name.replace(/[^\w -]/g, '').trim().slice(0, 70) || 'notebook'}.ipynb`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };
  const importFile = async (f: File | undefined) => {
    if (!f) return;
    setErr(null); setNote(null);
    if (f.size > IPYNB_MAX_BYTES) { setErr(`That file is ${fixedDp(f.size / 1e6, 1)} MB; notebooks up to ${IPYNB_MAX_BYTES / 1e6} MB can be imported.`); return; }
    if (dirty && !window.confirm('Discard the unsaved changes in this notebook?')) return;
    try {
      const text = await new Promise<string>((ok, fail) => {
        const r = new FileReader();
        r.onload = () => ok(String(r.result ?? '')); r.onerror = () => fail(new Error(`Could not read ${f.name}.`));
        r.readAsText(f);
      });
      const nb = fromIpynb(text);
      setCells(nb.cells); setCur({ id: null, name: nb.name ?? f.name.replace(/\.ipynb$/i, '') }); setOut(null); setDirty(true);
      setNote(`Imported ${nb.cells.length} cells from ${f.name}${nb.commented ? ` (${nb.commented} IPython magic or shell line${nb.commented > 1 ? 's' : ''} commented out)` : ''}. Save to keep it on the server.`);
    } catch (e) { setErr(errorMessage(e)); }
  };
  const fresh = () => {
    if (dirty && !window.confirm('Discard the unsaved changes in this notebook?')) return;
    setCells(EXAMPLE); setCur({ id: null, name: '' }); setOut(null); setDirty(false); setNote(null);
  };

  const run = useCallback(async (upto: number) => {
    setBusy(upto); setErr(null);
    try { setOut(await api<NotebookResult>('/api/v1/quant/notebook/run', { json: { cells, upto }, timeoutMs: 240_000 })); }
    catch (e) { setErr(errorMessage(e)); }
    finally { setBusy(null); }
  }, [cells]);
  const edit = (i: number, v: string) => { setCells((c) => c.map((x, k) => (k === i ? v : x))); setDirty(true); };
  const add = (i: number) => { setCells((c) => [...c.slice(0, i + 1), '', ...c.slice(i + 1)]); setOut(null); setDirty(true); };
  const remove = (i: number) => { setCells((c) => (c.length > 1 ? c.filter((_, k) => k !== i) : c)); setOut(null); setDirty(true); };

  return (
    <section className="space-y-3" aria-label="Research notebook">
      <div className="flex flex-wrap items-center gap-2 text-2xs">
        <input aria-label="Notebook name" value={cur.name} placeholder="Untitled notebook" maxLength={120}
          onChange={(e) => { setCur((c) => ({ ...c, name: e.target.value })); setDirty(true); }}
          className="px-2 py-1 bg-surface-2 border border-border font-mono text-xs w-56" />
        <button type="button" onClick={() => void save(false)} className="px-2 py-1 border border-border hover:border-bloomberg">{cur.id != null ? 'Save' : 'Save to server'}</button>
        {cur.id != null && <button type="button" onClick={() => void save(true)} className="px-2 py-1 border border-border hover:border-bloomberg">Save as new</button>}
        <select aria-label="Open a saved notebook" value="" onChange={(e) => { if (e.target.value) void open(Number(e.target.value)); }}
          className="px-2 py-1 bg-surface-2 border border-border text-xs" disabled={!saved?.length}>
          <option value="">{saved == null ? 'Loading saved…' : saved.length ? `Open saved (${saved.length})…` : 'No saved notebooks'}</option>
          {saved?.map((n) => <option key={n.id} value={n.id}>{n.name} · {n.n_cells} cells · {n.updated_at.slice(0, 10)}</option>)}
        </select>
        <button type="button" onClick={fresh} className="px-2 py-1 border border-border hover:border-bloomberg">New</button>
        <button type="button" onClick={() => fileRef.current?.click()} className="px-2 py-1 border border-border hover:border-bloomberg">Import .ipynb</button>
        <input ref={fileRef} type="file" accept=".ipynb,application/x-ipynb+json,application/json" aria-label="Import a Jupyter notebook" className="hidden"
          onChange={(e) => { void importFile(e.target.files?.[0]); e.target.value = ''; }} />
        <button type="button" onClick={exportFile} className="px-2 py-1 border border-border hover:border-bloomberg">Export .ipynb</button>
        {cur.id != null && <button type="button" onClick={() => void removeSaved()} className="px-2 py-1 border border-border hover:border-red">Delete saved</button>}
        <span className="text-text-tertiary">{cur.id != null ? (dirty ? 'Unsaved changes' : 'Saved on the server') : 'Draft in this browser only'}</span>
        {note && <span role="status" className="text-text-secondary">{note}</span>}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-2xs">
        <button type="button" onClick={() => run(cells.length - 1)} disabled={busy != null} className="px-2 py-1 border border-border hover:border-bloomberg disabled:opacity-40">{busy != null ? 'Running…' : 'Run all'}</button>
        <button type="button" onClick={() => add(cells.length - 1)} className="px-2 py-1 border border-border hover:border-bloomberg">Add cell</button>
        <button type="button" onClick={() => { setCells(EXAMPLE); setOut(null); setDirty(true); }} className="px-2 py-1 border border-border hover:border-bloomberg">Reset to example</button>
        <span className="text-text-tertiary">QuantBook: <code>qb.add_equity("SPY")</code>, <code>qb.history(symbols, 252)</code>, <code>qb.chart(name, series)</code>. Literal tickers load before the cells run; <code>Resolution.HOUR</code> loads hourly bars.</span>
      </div>
      {out && <div className="text-2xs text-text-tertiary">Data: {out.data.tickers.join(', ')} · {out.data.resolution} · {out.data.from} → {out.data.to} · ran in {out.data.where}</div>}
      <ErrorNote msg={err} />
      {cells.map((src, i) => {
        const r = out?.cells[i];
        return (
          <div key={i} className="border border-border bg-surface-1 p-2">
            <div className="flex items-center gap-2 mb-1 text-2xs text-text-tertiary">
              <span className="font-mono">[{i + 1}]</span>
              <button type="button" onClick={() => run(i)} disabled={busy != null} className="px-2 py-0.5 border border-border hover:border-bloomberg disabled:opacity-40">{busy === i ? 'Running…' : 'Run'}</button>
              <button type="button" onClick={() => add(i)} className="px-2 py-0.5 border border-border hover:border-bloomberg">+ below</button>
              <button type="button" onClick={() => remove(i)} disabled={cells.length < 2} className="px-2 py-0.5 border border-border hover:border-red disabled:opacity-40">Delete</button>
            </div>
            <textarea aria-label={`Cell ${i + 1}`} value={src} onChange={(e) => edit(i, e.target.value)} spellCheck={false}
              rows={Math.max(3, src.split('\n').length + 1)} className="w-full font-mono text-xs bg-surface-2 p-2 border border-border" />
            {r?.stdout && <pre className="mt-1 text-2xs font-mono whitespace-pre-wrap">{r.stdout}</pre>}
            {r?.value && <Value v={r.value} />}
            {r?.charts.map((c) => <Chart key={c.name} c={c} />)}
            {r?.images?.map((b, k) => <img key={k} src={`data:image/png;base64,${b}`} alt={`Figure ${k + 1} of cell ${i + 1}`} className="mt-2 max-w-full bg-white" />)}
            {r?.error && <div className="mt-1 text-2xs text-red font-mono">{r.error}</div>}
          </div>
        );
      })}
    </section>
  );
}
