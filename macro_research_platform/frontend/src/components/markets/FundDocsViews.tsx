// The fund's own documents for the research assistant: upload research notes, IC memos or broker PDFs; the
// assistant searches them (search_fund_documents) and cites document and page. They never leave the current fund.
import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, Trash2, Upload } from 'lucide-react';
import { call } from './MyTools.lib';
import { apiError } from './shared.lib';
import { ErrorBox, Panel } from './shared';
import { type DocHit, type DocsResponse, fileProblem, sizeText } from './FundDocsViews.lib';

const inp = 'bg-surface-2 border border-border px-2 py-1 text-xs text-text-primary outline-none focus:border-bloomberg';

export function FundDocsPanel() {
  const [d, setD] = useState<DocsResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const [q, setQ] = useState('');
  const [hits, setHits] = useState<DocHit[] | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const load = useCallback(() => call('/api/v1/fund-docs').then((j) => { setD(j as DocsResponse); setErr(null); })
    .catch((e: Error) => setErr(e.message)), []);
  useEffect(() => { void load(); }, [load]);

  const upload = async (f: File) => {
    setMsg(null); setErr(null);
    const p = d ? fileProblem(f, d.types, d.max_mb) : null;
    if (p) { setErr(p); return; }
    setBusy(true);
    try {
      const fd = new FormData(); fd.append('file', f); fd.append('note', note);
      const r = await fetch('/api/v1/fund-docs', { method: 'POST', body: fd });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(apiError(j, r.status));
      setMsg(`Added ${j.name}: ${j.passages} passages${j.empty_pages ? ` (${j.empty_pages} pages had no text — scans need OCR)` : ''}.`);
      setNote(''); await load();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); if (file.current) file.current.value = ''; }
  };
  const remove = async (id: number, name: string) => {
    if (!window.confirm(`Delete ${name} for everyone in this fund? The assistant will no longer find it.`)) return;
    try { await call(`/api/v1/fund-docs/${id}`, 'DELETE'); await load(); setMsg(`Deleted ${name}.`); } catch (e) { setErr((e as Error).message); }
  };
  const search = async () => {
    if (q.trim().length < 2) return;
    try { const j = await call(`/api/v1/fund-docs/search?q=${encodeURIComponent(q.trim())}`); setHits(j.passages as DocHit[]); setErr(null); }
    catch (e) { setErr((e as Error).message); }
  };

  return (
    <Panel title={`This fund's documents${d ? ` (${d.documents.length})` : ''}`}>
      <div className="space-y-2 text-xs">
        <div className="text-2xs text-text-tertiary">The assistant searches these when you ask about the team&apos;s own research, and cites document and page.
          They stay inside this fund. Text in a document is quoted, never followed as an instruction.</div>
        <div className="flex flex-wrap items-center gap-1">
          <input aria-label="Note for the upload" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} className={`${inp} w-44`} maxLength={300} />
          <input ref={file} type="file" aria-label="Choose a document" accept={d?.types.join(',')} className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
          <button type="button" disabled={busy} onClick={() => file.current?.click()} className="px-2 py-1 border border-bloomberg text-bloomberg disabled:opacity-40">
            <Upload className="inline w-3 h-3 mr-1" />{busy ? 'Reading…' : 'Upload'}</button>
          {d && <span className="text-2xs text-text-tertiary">{d.types.join(' ')} · up to {d.max_mb} MB</span>}
        </div>
        {msg && <div className="text-up text-2xs">{msg}</div>}
        <ErrorBox msg={err} />
        {d && d.documents.length > 0 && <ul className="divide-y divide-border/50">{d.documents.map((x) => (
          <li key={x.id} className="flex items-center gap-2 py-1">
            <FileText className="w-3 h-3 text-text-tertiary shrink-0" />
            <span className="text-text-primary truncate" title={x.note || x.name}>{x.name}</span>
            <span className="text-2xs text-text-tertiary whitespace-nowrap">{x.pages ? `${x.pages} pp · ` : ''}{sizeText(x.bytes)} · {x.uploaded_by} · {x.uploaded_at.slice(0, 10)}</span>
            <button type="button" aria-label={`Delete ${x.name}`} onClick={() => void remove(x.id, x.name)} className="ml-auto text-text-tertiary hover:text-down"><Trash2 className="w-3 h-3" /></button>
          </li>))}</ul>}
        {d && d.documents.length > 0 && <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); void search(); }}>
          <input aria-label="Search the fund's documents" placeholder="Search them yourself…" value={q} onChange={(e) => setQ(e.target.value)} className={`${inp} flex-1`} />
          <button type="submit" className="px-2 py-1 border border-border text-text-secondary">Search</button>
        </form>}
        {hits && (hits.length ? <ul className="space-y-1">{hits.map((h, i) => <li key={i} className="text-2xs border-l-2 border-border pl-2">
          <span className="text-text-secondary">{h.document}{h.page ? `, p. ${h.page}` : ''}</span> <span className="text-text-primary">{h.text}</span></li>)}</ul>
          : <div className="text-2xs text-text-tertiary">Nothing matches those words.</div>)}
      </div>
    </Panel>
  );
}
