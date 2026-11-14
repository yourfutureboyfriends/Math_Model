/** Private-company discovery from an official register (UK: Companies House). Never calls the public-stock screener;
 *  listed companies live in their own, explicitly separate section. Every classification shows its evidence. */
import { useState } from 'react';
import { ArrowUpRight, Building2, Search } from 'lucide-react';
import { useJSON } from '../markets/shared.lib';
import { Card } from './peShared';

export type RegistryCompany = {
  identity: { jurisdiction: string; registry: string; number: string; key: string };
  name: string; number: string; legal_type: string; status: string; incorporated_on?: string; ceased_on?: string;
  sic_codes: string[]; registered_office: { lines: string[]; locality?: string; label: string };
  classification: Record<string, { value: string; label: string; source: string | null; retrieved_at: string; url?: string | null; controllers?: string[] }>;
  target: { status: 'private_business_identified' | 'needs_review'; reasons: string[]; caveats: string[] };
  source_url: string; retrieved_at: string;
};
type Coverage = { jurisdictions: { jurisdiction: string; name: string; status: string; note: string }[];
  adapters: Record<string, { configured: boolean; how: string; env: string; company_types: Record<string, string>; default_types: string[];
    company_statuses: Record<string, string>; default_statuses: string[]; limits: { page_size_max: number; start_max: number };
    financial_filters: boolean; financial_note: string }>; unsupported_note: string };

const PAGE = 20;
const btn = 'px-3 py-2 rounded-md border border-border text-xs hover:bg-surface-2 disabled:opacity-40';
const input = 'w-full min-w-0 rounded-md border border-border bg-bg/40 p-2 text-xs';
const COUNTRIES: [string, string][] = [['GB', 'United Kingdom (Companies House)'], ['DE', 'Germany'], ['FR', 'France'], ['NL', 'Netherlands'],
  ['IE', 'Ireland'], ['US', 'United States'], ['CA', 'Canada'], ['AU', 'Australia'], ['JP', 'Japan'], ['SG', 'Singapore'], ['HK', 'Hong Kong']];
const TARGET_LABEL = { private_business_identified: 'Private business identified', needs_review: 'Needs review' } as const;

export function searchUrl(j: string, f: { name: string; number: string; location: string; sic: string; status: string[]; types: string[]; from: string; to: string }, start: number) {
  const q = new URLSearchParams({ start: String(start), size: String(PAGE) });
  if (f.number.trim()) q.set('number', f.number.trim());
  else {
    if (f.name.trim()) q.set('name', f.name.trim());
    if (f.location.trim()) q.set('location', f.location.trim());
    if (f.sic.trim()) q.set('sic', f.sic.replace(/\s+/g, ''));
    if (f.from) q.set('incorporated_from', f.from);
    if (f.to) q.set('incorporated_to', f.to);
    q.set('status', f.status.join(',')); q.set('types', f.types.join(','));
  }
  return `/api/v1/pe/registry/${j}/search?${q}`;
}

function Evidence({ c }: { c: RegistryCompany }) {
  return <dl className="grid sm:grid-cols-2 gap-x-4 gap-y-1 text-[11px]">
    {Object.entries(c.classification).map(([k, v]) => <div key={k}><dt className="text-text-tertiary">{k.replace(/_/g, ' ')}</dt>
      <dd>{v.label}{v.controllers?.length ? ` (${v.controllers.join(', ')})` : ''}
        <span className="block text-text-tertiary">{v.source ? `${v.source} · retrieved ${v.retrieved_at.slice(0, 16).replace('T', ' ')} UTC` : 'no source — unknown'}</span></dd></div>)}
  </dl>;
}

function Profile({ j, number, onShortlist }: { j: string; number: string; onShortlist: (c: RegistryCompany, profile: any) => void }) {
  const p = useJSON<any>(`/api/v1/pe/registry/${j}/company/${encodeURIComponent(number)}`);
  if (p.loading) return <p role="status" className="text-xs">Loading the registry profile…</p>;
  if (p.error || !p.data) return <p role="alert" className="text-xs text-red">{p.error ?? 'No profile returned.'} <button className={btn} onClick={p.retry}>Retry</button></p>;
  const d = p.data, s: RegistryCompany = d.summary;
  return <section aria-label={`Registry profile for ${s.name}`} className="border border-border rounded-lg p-3 space-y-3 text-xs">
    <div className="flex flex-wrap gap-2 items-start justify-between"><div><h3 className="text-sm font-semibold">{s.name}</h3>
      <p className="text-text-tertiary">Company number {s.number} · {s.classification.legal_type.label} · incorporated {s.incorporated_on ?? 'unknown'} · {s.classification.operating_status.label}</p></div>
      <div className="flex gap-2"><a className={btn + ' inline-flex gap-1 items-center'} href={d.source_url} target="_blank" rel="noopener noreferrer">Register entry <ArrowUpRight size={12} /></a>
        <button className={btn + ' bg-bloomberg/10'} onClick={() => onShortlist(s, d)}>Research this company</button></div></div>
    <p className={s.target.status === 'needs_review' ? 'text-amber' : 'text-green'}>{TARGET_LABEL[s.target.status]}{s.target.reasons.length ? `: ${s.target.reasons.join('; ')}` : ''}. <span className="text-text-tertiary">Caveats: {s.target.caveats.join('; ')}.</span></p>
    <Evidence c={s} />
    <div><h4 className="font-medium">{s.registered_office.label}</h4><p>{s.registered_office.lines.join(', ') || '—'}</p></div>
    <div><h4 className="font-medium">SIC codes (as filed)</h4><p>{s.sic_codes.join(', ') || 'none filed'}</p></div>
    <div><h4 className="font-medium">Accounts</h4><p>Last made up to {d.accounts.last_made_up_to ?? '—'} ({d.accounts.last_type ?? 'type not stated'}) · next due {d.accounts.next_due ?? '—'}{d.accounts.overdue ? ' · OVERDUE' : ''}</p><p className="text-text-tertiary">{d.accounts.note}</p></div>
    <details><summary className="cursor-pointer">Filing history ({d.filings?.total ?? 0}){d.filings?.error ? ` — ${d.filings.error}` : ''}</summary>
      <ul className="mt-1 space-y-0.5">{(d.filings?.items ?? []).map((f: any, i: number) => <li key={i}>{f.date} · {f.type} · {f.description}{f.url && <> · <a className="underline" href={f.url} target="_blank" rel="noopener noreferrer">filing</a></>}</li>)}</ul></details>
    <details><summary className="cursor-pointer">Persons with significant control ({d.control?.items?.length ?? 0}){d.control?.error ? ` — ${d.control.error}` : ''}</summary>
      <ul className="mt-1 space-y-0.5">{(d.control?.items ?? []).map((x: any, i: number) => <li key={i}>{x.name} · {x.kind?.replace(/-/g, ' ')} · {x.natures_of_control.join(', ')}{x.ceased_on ? ` · ceased ${x.ceased_on}` : ''}</li>)}</ul>
      <p className="text-text-tertiary">{d.control?.note}</p></details>
    <details><summary className="cursor-pointer">Charges ({d.charges?.total ?? 0}, {d.charges?.outstanding ?? 0} outstanding){d.charges?.error ? ` — ${d.charges.error}` : ''}</summary>
      <ul className="mt-1 space-y-0.5">{(d.charges?.items ?? []).map((x: any, i: number) => <li key={i}>{x.created_on} · {x.status} · {x.persons_entitled.join(', ')}</li>)}</ul></details>
    <p className="text-text-tertiary">Source: {d.source} · retrieved {d.retrieved_at.replace('T', ' ').slice(0, 16)} UTC. Filed information is as registered — not audited or verified by this application. No revenue, EBITDA, employees, valuation or asking price is inferred.</p>
  </section>;
}

export function PrivateCompanyDiscovery({ onPick, ListedTool }: { onPick: (c: RegistryCompany, profile: any) => void; ListedTool: () => JSX.Element }) {
  const [j, setJ] = useState('GB');
  const [f, setF] = useState({ name: '', number: '', location: '', sic: '', status: ['active'], types: ['ltd'], from: '', to: '' });
  const [listed, setListed] = useState(false);
  const [start, setStart] = useState(0), [url, setUrl] = useState<string | null>(null), [open, setOpen] = useState<string | null>(null);
  const cov = useJSON<Coverage>('/api/v1/pe/registry/coverage');
  const res = useJSON<{ items: RegistryCompany[]; total: number; start: number; size: number; retrieved_at: string; source: string }>(url);
  const ad = cov.data?.adapters?.[j];
  const go = (s: number) => { setStart(s); setOpen(null); const u = searchUrl(j, f, s); if (u === url) res.retry(); else setUrl(u); };
  const canSearch = !!(f.number.trim() || f.name.trim() || f.location.trim() || f.sic.trim() || f.from || f.to);
  const total = res.data?.total ?? 0;
  return <Card title="Discover private companies" right={<Building2 size={15} className="text-bloomberg" />}>
    <div className="space-y-3">
      <p className="text-xs text-text-secondary">Searches an official company register. Default: active private limited companies. Registration shows a business exists — not that it is independent, unlisted or for sale.</p>
      <label className="text-xs block sm:max-w-xs">Jurisdiction<select aria-label="Registry jurisdiction" className={input} value={j} onChange={e => { setJ(e.target.value); setUrl(null); setOpen(null); }}>{COUNTRIES.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select></label>
      {cov.error && <p role="alert" className="text-xs text-red">{cov.error} <button className={btn} onClick={cov.retry}>Retry</button></p>}
      {cov.data && !ad && <p role="status" className="text-xs text-amber">No registry adapter for this jurisdiction. {cov.data.unsupported_note} Use “Develop a research case” below with the company’s registration number and a link to its official record.</p>}
      {ad && !ad.configured && <div role="status" className="text-xs border border-amber/40 bg-amber/5 rounded p-2"><b>Set-up needed:</b> {ad.how} <span className="block text-text-tertiary">Until then no search is run — nothing is substituted from the stock screener.</span></div>}
      {ad && <form className="grid sm:grid-cols-2 xl:grid-cols-4 gap-2 items-end" onSubmit={e => { e.preventDefault(); if (canSearch) go(0); }}>
        <label className="text-xs">Company name contains<input className={input} value={f.name} onChange={e => setF({ ...f, name: e.target.value })} maxLength={160} /></label>
        <label className="text-xs">Company number<input className={input} value={f.number} placeholder="e.g. 00445790" onChange={e => setF({ ...f, number: e.target.value })} maxLength={12} /></label>
        <label className="text-xs">Registered-office location<input className={input} value={f.location} placeholder="town or postcode" onChange={e => setF({ ...f, location: e.target.value })} maxLength={120} /></label>
        <label className="text-xs">SIC codes (comma-separated)<input className={input} value={f.sic} inputMode="numeric" placeholder="e.g. 62012,62020" onChange={e => setF({ ...f, sic: e.target.value })} /></label>
        <label className="text-xs">Status<select className={input} value={f.status[0]} onChange={e => setF({ ...f, status: [e.target.value] })}>{Object.entries(ad.company_statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label className="text-xs">Legal form<select className={input} value={f.types[0]} onChange={e => setF({ ...f, types: [e.target.value] })}>{Object.entries(ad.company_types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label className="text-xs">Incorporated from<input type="date" className={input} value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></label>
        <label className="text-xs">Incorporated to<input type="date" className={input} value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></label>
        <button className={btn + ' inline-flex gap-1 items-center'} disabled={!ad.configured || !canSearch || res.loading}><Search size={13} />Search register</button>
        <p className="text-[11px] text-text-tertiary sm:col-span-2 xl:col-span-3">No market-cap, P/E, revenue or employee filters: {ad.financial_note}</p>
      </form>}
      {res.loading && <p role="status" className="text-xs">Searching the register…</p>}
      {res.error && <p role="alert" className="text-xs text-red">{res.error} <button className={btn} onClick={res.retry}>Retry</button></p>}
      {res.data && <div className="overflow-x-auto">
        <p className="text-[11px] text-text-tertiary mb-1" aria-live="polite">{total === 0 ? 'No companies match these registry filters.' : `${start + 1}–${start + res.data.items.length} of ${total.toLocaleString()} registry matches`} · {res.data.source} · retrieved {res.data.retrieved_at.replace('T', ' ').slice(0, 16)} UTC</p>
        {res.data.items.length > 0 && <table className="w-full text-xs"><caption className="sr-only">Registry search results</caption><thead><tr><th className="text-left">Company</th><th className="text-left">Legal form</th><th className="text-left">Status</th><th className="text-left">Incorporated</th><th className="text-left">SIC</th><th className="text-left">Registered office</th><th className="text-left">Classification</th><th /></tr></thead>
          <tbody>{res.data.items.map(c => <tr key={c.identity.key} className="border-t border-border-subtle align-top"><td>{c.name}<small className="block text-text-tertiary">{c.number}</small></td><td>{c.classification.legal_type.label}</td><td>{c.classification.operating_status.label}</td><td>{c.incorporated_on ?? '—'}</td><td>{c.sic_codes.join(', ') || '—'}</td><td>{c.registered_office.locality ?? '—'}</td>
            <td className={c.target.status === 'needs_review' ? 'text-amber' : ''}>{TARGET_LABEL[c.target.status]}</td><td><button className={btn} aria-expanded={open === c.number} onClick={() => setOpen(open === c.number ? null : c.number)}>{open === c.number ? 'Hide' : 'Profile'}</button></td></tr>)}</tbody></table>}
        {total > PAGE && <div className="flex gap-2 items-center mt-2"><button className={btn} disabled={start === 0 || res.loading} onClick={() => go(Math.max(0, start - PAGE))}>Previous</button>
          <button className={btn} disabled={start + PAGE >= Math.min(total, (ad?.limits.start_max ?? 5000) + PAGE) || res.loading} onClick={() => go(start + PAGE)}>Next</button>
          {total > (ad?.limits.start_max ?? 5000) && <span className="text-[11px] text-text-tertiary">Only the first {(ad?.limits.start_max ?? 5000).toLocaleString()} matches can be paged; narrow the filters.</span>}</div>}
        {open && <div className="mt-3"><Profile j={j} number={open} onShortlist={onPick} /></div>}
      </div>}
      {/* Mounted only when opened, so the default page never calls the stock screener. */}
      <details className="border-t border-border pt-2" onToggle={e => setListed((e.target as HTMLDetailsElement).open)}><summary className="cursor-pointer text-xs">Listed companies — public comparables and take-private analysis (separate tool)</summary>{listed && <ListedTool />}</details>
    </div>
  </Card>;
}
