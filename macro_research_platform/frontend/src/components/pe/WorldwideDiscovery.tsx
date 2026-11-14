/** Worldwide private-company discovery: one request per (country, provider), at most 3 in flight, results shown as each
 *  arrives, every provider's own status kept, cancellable. Never substitutes listed-stock data. */
import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, Globe2, Search, X } from 'lucide-react';
import { ApiError, api, isAbort } from './peShared.lib';
import { Card } from './peShared';

export type Rec = {
  identity: { key: string; jurisdiction: string; registry: string; authority: string; number: string };
  name: string; names: { legal: { value: string; script: string }; transliterated: { value: string; language?: string }[]; trading: { value: string }[]; former: { value: string; until?: string }[] };
  identifiers: Record<string, string>; status: string; incorporated_on?: string | null; ceased_on?: string | null;
  addresses: { incorporation_jurisdiction: string; registered_office: Addr | null; headquarters: Addr | null; operating: Addr[] };
  industries: { scheme: string; code: string; label?: string | null; shared?: { section: string; label: string; method: string; certainty: string } | null }[];
  employees: { band?: string; count?: number; as_of?: string; basis: string; source: string } | null;
  financials: { metric: string; value: number; currency: string; units: string; period: string; scope: string; accounting_basis: string; kind: string; source: string; document?: string | null; extraction: string }[];
  website?: { value: string; verified: boolean; label: string } | null;
  classification: Record<string, { value: string; label: string; source: string | null; field: string | null; retrieved_at: string; as_of?: string | null }> & { category: { value: string; label: string; caveats: string[] } };
  source: { provider: string; name: string; url?: string | null; retrieved_at: string; licence: string };
  ownership?: any; filings?: any; accounts?: any; charges?: any;
};
type Addr = { kind: string; label: string; lines: string[]; city?: string | null; postal_code?: string | null; country?: string | null };
type Prov = { id: string; name: string; jurisdictions: string[]; region: string; docs: string; licence: string; configured: boolean; setup: string | null;
  search: boolean; lookup: boolean; filters: string[]; financials: string; ownership: string; employees: string; limitations: string;
  health: { last_success: string | null; last_failure: string | null; last_error_code: string | null; state: string } };
type Coverage = { providers: Prov[]; countries: { country: string; name: string; region: string; level: string; national_discovery: string[]; national_lookup: string[]; note?: string | null }[];
  regions: Record<string, string[]>; categories: Record<string, string>; note: string };
type Job = { key: string; country: string; provider: string; state: 'queued' | 'loading' | 'ok' | 'skipped' | 'setup' | 'refused' | 'rate_limited' | 'unavailable' | 'error' | 'cancelled';
  message?: string; items: Rec[]; total_label?: string; next?: number; has_more?: boolean; hidden?: Record<string, number>; unapplied?: string[]; note?: string };

const btn = 'px-3 py-2 rounded-md border border-border text-xs hover:bg-surface-2 disabled:opacity-40';
const input = 'w-full min-w-0 rounded-md border border-border bg-bg/40 p-2 text-xs';
const CONCURRENCY = 3, PAGE = 20;
const CAT_STYLE: Record<string, string> = { private_evidence: 'text-green', private_subsidiary: 'text-amber', private_group_member: 'text-amber', unknown: 'text-text-tertiary', public_company: 'text-red', listed: 'text-red' };
const when = (s?: string | null) => (s ? s.replace('T', ' ').slice(0, 16) : '—');

export type Filters = { name: string; number: string; location: string; industry: string; status: 'active' | 'any'; form: 'private' | 'any';
  incorporated_from: string; incorporated_to: string; employees_min: string };
const blankFilters: Filters = { name: '', number: '', location: '', industry: '', status: 'active', form: 'private', incorporated_from: '', incorporated_to: '', employees_min: '' };

/** Which of the entered filters a provider cannot apply (it would refuse them). */
export function unsupported(f: Filters, p: Pick<Prov, 'filters'>): string[] {
  const used: [string, boolean][] = [['name', !!f.name.trim()], ['number', !!f.number.trim()], ['location', !!f.location.trim()],
    ['industry', !!f.industry.trim()], ['incorporated', !!(f.incorporated_from || f.incorporated_to)], ['employees', !!f.employees_min]];
  return used.filter(([k, on]) => on && !p.filters.includes(k)).map(([k]) => k);
}
export function searchQuery(f: Filters, country: string, start: number, include: string[]) {
  const q = new URLSearchParams({ country, start: String(start), size: String(PAGE), status: f.status, form: f.form, include: include.join(',') });
  for (const k of ['name', 'number', 'location', 'industry', 'incorporated_from', 'incorporated_to', 'employees_min'] as const) if (f[k].trim()) q.set(k, f[k].trim());
  return q.toString();
}
const stateOf = (e: unknown): Job['state'] => {
  if (!(e instanceof ApiError)) return 'error';
  if (e.code === 'missing_credentials') return 'setup';
  if (e.code === 'refused' || e.code === 'credentials_rejected') return 'refused';
  if (e.code === 'rate_limited' || e.status === 429) return 'rate_limited';
  if (e.code === 'unavailable' || e.code === 'timeout' || e.code === 'unreachable' || (e.status ?? 0) >= 500) return 'unavailable';
  return 'error';
};
const STATE_LABEL: Record<Job['state'], string> = { queued: 'Queued', loading: 'Searching…', ok: 'Done', skipped: 'Skipped', setup: 'Set-up needed', refused: 'Access refused',
  rate_limited: 'Rate limited', unavailable: 'Source unavailable', error: 'Error', cancelled: 'Cancelled' };

function Profile({ provider, number, onPick, onClose }: { provider: string; number: string; onPick: (r: Rec) => void; onClose: () => void }) {
  const [rec, setRec] = useState<Rec | null>(null), [err, setErr] = useState('');
  useEffect(() => { const ctl = new AbortController(); setRec(null); setErr('');
    api<Rec>(`/api/v1/pe/registry/providers/${provider}/company/${encodeURIComponent(number)}`, undefined, 'GET', { signal: ctl.signal }).then(setRec).catch((e) => { if (!isAbort(e)) setErr(e.message); });
    return () => ctl.abort(); }, [provider, number]);
  if (err) return <p role="alert" className="text-xs text-red">{err}</p>;
  if (!rec) return <p role="status" className="text-xs">Loading the source profile…</p>;
  const c = rec.classification, A = rec.addresses;
  return <section aria-label={`Profile of ${rec.name}`} className="border border-border rounded-lg p-3 space-y-2 text-xs">
    <div className="flex flex-wrap justify-between gap-2"><div><h3 className="text-sm font-semibold" lang={rec.names.legal.script === 'Latin' ? undefined : 'und'}>{rec.name}</h3>
      {rec.names.transliterated.length > 0 && <p className="text-text-tertiary">Transliterated: {rec.names.transliterated.map((n) => n.value).join('; ')}</p>}
      <p className="text-text-tertiary">{rec.identity.authority} · {rec.identity.number} · incorporated in {A.incorporation_jurisdiction}{rec.incorporated_on ? ` · ${rec.incorporated_on}` : ''} · {rec.status.replace(/_/g, ' ')}</p></div>
      <div className="flex gap-2">{rec.source.url && <a className={btn + ' inline-flex gap-1 items-center'} href={rec.source.url} target="_blank" rel="noopener noreferrer">Source <ArrowUpRight size={12} /></a>}
        <button className={btn + ' bg-bloomberg/10'} onClick={() => onPick(rec)}>Research this company</button><button className={btn} aria-label="Close profile" onClick={onClose}><X size={12} /></button></div></div>
    <p className={CAT_STYLE[c.category.value]}>{c.category.label}. <span className="text-text-tertiary">Caveats: {c.category.caveats.join('; ')}.</span></p>
    <dl className="grid sm:grid-cols-2 gap-x-4 gap-y-1">{(['legal_form', 'exchange_listing', 'ownership_control', 'parent_relationship', 'operating_status', 'deal_availability'] as const).map((k) =>
      <div key={k}><dt className="text-text-tertiary">{k.replace(/_/g, ' ')}</dt><dd>{c[k].label}<span className="block text-text-tertiary">{c[k].source ? `${c[k].source}${c[k].field ? ` · ${c[k].field}` : ''} · ${when(c[k].retrieved_at)} UTC` : 'no source — unknown'}</span></dd></div>)}</dl>
    {(rec.names.trading.length > 0 || rec.names.former.length > 0) && <p>Trading names: {rec.names.trading.map((n) => n.value).join('; ') || '—'} · Former names: {rec.names.former.map((n) => n.value + (n.until ? ` (until ${n.until.slice(0, 10)})` : '')).join('; ') || '—'}</p>}
    {Object.keys(rec.identifiers).length > 0 && <p>Identifiers: {Object.entries(rec.identifiers).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ')}</p>}
    {[A.registered_office, A.headquarters, ...A.operating].filter(Boolean).map((a, i) => <p key={i}><b>{a!.label}:</b> {[...a!.lines, a!.postal_code, a!.city, a!.country].filter(Boolean).join(', ')}</p>)}
    {rec.website && <p>{rec.website.label}: {rec.website.value}</p>}
    {rec.industries.length > 0 && <p>Industry (original codes): {rec.industries.map((i) => `${i.scheme} ${i.code}${i.label ? ` ${i.label}` : ''}${i.shared ? ` → NACE section ${i.shared.section} (${i.shared.certainty})` : ''}`).join('; ')}</p>}
    <p>Employees: {rec.employees ? `${rec.employees.count ?? rec.employees.band}${rec.employees.as_of ? ` (as of ${rec.employees.as_of})` : ''} — ${rec.employees.basis}` : 'unknown (not provided by this source)'}</p>
    <div><h4 className="font-medium">Financial evidence</h4>{rec.financials.length === 0 ? <p className="text-text-tertiary">None from this source. Missing figures stay unknown; nothing is estimated from public peers.</p> :
      <div className="overflow-x-auto"><table className="w-full"><thead><tr>{['Metric', 'Value', 'Currency', 'Period', 'Scope', 'Basis', 'Kind', 'Extraction'].map((h) => <th key={h} className="text-left">{h}</th>)}</tr></thead>
        <tbody>{rec.financials.map((f, i) => <tr key={i}><td>{f.metric.replace('_', ' ')}</td><td className="font-mono">{f.value.toLocaleString()}</td><td>{f.currency}</td><td>{f.period}</td><td>{f.scope}</td><td>{f.accounting_basis}</td><td>{f.kind.replace(/_/g, ' ')}</td><td>{f.extraction}</td></tr>)}</tbody></table></div>}</div>
    {rec.ownership && <div><h4 className="font-medium">Ownership / group</h4><pre className="whitespace-pre-wrap text-[11px]">{JSON.stringify(rec.ownership, null, 1)}</pre></div>}
    <p className="text-text-tertiary">Source: {rec.source.name} · {rec.source.licence} · retrieved {when(rec.source.retrieved_at)} UTC. Registry facts are as filed, not audited or verified here.</p>
  </section>;
}

export function CoverageView({ cov }: { cov: Coverage }) {
  return <details className="text-xs border-t border-border pt-2"><summary className="cursor-pointer">Coverage by country and source</summary>
    <p className="text-text-tertiary my-1">{cov.note}</p>
    <div className="overflow-x-auto"><table className="w-full"><caption className="sr-only">Coverage by country</caption><thead><tr>{['Country', 'Region', 'Level', 'National sources', 'Note'].map((h) => <th key={h} className="text-left">{h}</th>)}</tr></thead>
      <tbody>{cov.countries.map((c) => <tr key={c.country} className="border-t border-border-subtle"><td>{c.name}</td><td>{c.region}</td><td>{c.level}</td><td>{[...c.national_discovery, ...c.national_lookup.map((x) => `${x} (lookup)`)].join(', ') || '—'}</td><td>{c.note ?? ''}</td></tr>)}</tbody></table></div>
    <div className="overflow-x-auto mt-2"><table className="w-full"><caption className="sr-only">Sources</caption><thead><tr>{['Source', 'Search / lookup', 'Filters', 'Financials', 'Ownership', 'Configured', 'Last success', 'Last failure', 'Limitations'].map((h) => <th key={h} className="text-left">{h}</th>)}</tr></thead>
      <tbody>{cov.providers.map((p) => <tr key={p.id} className="border-t border-border-subtle align-top"><td><a className="underline" href={p.docs} target="_blank" rel="noopener noreferrer">{p.name}</a><small className="block text-text-tertiary">{p.licence}</small></td>
        <td>{p.search ? 'search' : '—'} / {p.lookup ? 'lookup' : '—'}</td><td>{p.filters.join(', ')}</td><td>{p.financials}</td><td>{p.ownership}</td><td>{p.configured ? 'yes' : <span className="text-amber">no — {p.setup}</span>}</td>
        <td>{when(p.health.last_success)}</td><td>{p.health.last_failure ? `${when(p.health.last_failure)} (${p.health.last_error_code})` : '—'}</td><td>{p.limitations}</td></tr>)}</tbody></table></div>
  </details>;
}

export function WorldwideDiscovery({ onPick, ListedTool }: { onPick: (r: Rec) => void; ListedTool: () => JSX.Element }) {
  const [cov, setCov] = useState<Coverage | null>(null), [covErr, setCovErr] = useState('');
  const [countries, setCountries] = useState<string[]>(['FR']), [gleif, setGleif] = useState(true);
  const [f, setF] = useState<Filters>(blankFilters), [include, setInclude] = useState<string[]>(['private_evidence']);
  const [jobs, setJobs] = useState<Job[]>([]), [open, setOpen] = useState<{ provider: string; number: string } | null>(null), [listed, setListed] = useState(false);
  const ctl = useRef<AbortController | null>(null);
  useEffect(() => { const c = new AbortController(); api<Coverage>('/api/v1/pe/registry/coverage', undefined, 'GET', { signal: c.signal }).then(setCov).catch((e) => { if (!isAbort(e)) setCovErr(e.message); }); return () => c.abort(); }, []);
  useEffect(() => () => ctl.current?.abort(), []);
  const provs = useMemo(() => Object.fromEntries((cov?.providers ?? []).map((p) => [p.id, p])), [cov]);
  const plan = useMemo(() => countries.flatMap((cc) => [...(cov?.countries.find((c) => c.country === cc)?.national_discovery ?? []), ...(cov?.countries.find((c) => c.country === cc)?.national_lookup ?? []), ...(gleif ? ['gleif'] : [])].map((p) => ({ country: cc, provider: p }))), [countries, gleif, cov]);
  const update = (key: string, patch: Partial<Job>, append = false) => setJobs((js) => js.map((j) => (j.key === key
    ? { ...j, ...patch, items: patch.items ? (append ? [...j.items, ...patch.items.filter((r) => !j.items.some((x) => x.identity.key === r.identity.key))] : patch.items) : j.items } : j)));
  const fetchJob = async (j: { key: string; country: string; provider: string }, start: number, signal: AbortSignal) => {
    update(j.key, { state: 'loading' });
    try {
      const r = await api<any>(`/api/v1/pe/registry/providers/${j.provider}/search?${searchQuery(f, j.country, start, include)}`, undefined, 'GET', { signal });
      update(j.key, { state: 'ok', items: r.items, total_label: r.total_label, next: start + PAGE, has_more: r.has_more, hidden: r.hidden_on_this_page, unapplied: r.unapplied_filters, note: r.note }, start > 0);
    } catch (e) { if (isAbort(e)) update(j.key, { state: 'cancelled' }); else update(j.key, { state: stateOf(e), message: e instanceof Error ? e.message : String(e) }); }
  };
  const run = async () => {
    ctl.current?.abort(); const c = new AbortController(); ctl.current = c; setOpen(null);
    const initial: Job[] = plan.map(({ country, provider }) => {
      const p = provs[provider]; const key = `${country}:${provider}`;
      const bad = p ? unsupported(f, p) : [];
      if (!p) return { key, country, provider, state: 'error', message: 'Unknown source', items: [] };
      if (!p.configured) return { key, country, provider, state: 'setup', message: p.setup ?? 'Not configured', items: [] };
      if (!p.search && !f.number.trim()) return { key, country, provider, state: 'skipped', message: 'Lookup by registration number only — enter a number to use this source.', items: [] };
      if (bad.length) return { key, country, provider, state: 'skipped', message: `Cannot filter by ${bad.join(', ')}; not searched rather than ignoring the filter.`, items: [] };
      return { key, country, provider, state: 'queued', items: [] };
    });
    setJobs(initial);
    const queue = initial.filter((j) => j.state === 'queued');
    const worker = async () => { for (let j = queue.shift(); j; j = queue.shift()) { if (c.signal.aborted) return; await fetchJob(j, 0, c.signal); } };
    await Promise.all(Array.from({ length: Math.min(CONCURRENCY, queue.length) }, worker));
  };
  const busy = jobs.some((j) => j.state === 'loading' || j.state === 'queued');
  const canRun = plan.length > 0 && !!(f.name.trim() || f.number.trim() || f.industry.trim() || f.location.trim());
  const shown = jobs.reduce((n, j) => n + j.items.length, 0);
  return <Card title="Discover private companies worldwide" right={<Globe2 size={15} className="text-bloomberg" />}>
    <div className="space-y-3 text-xs">
      <p className="text-text-secondary">Searches official registers and the global LEI index country by country. Results show each source's own count; there is no worldwide total. Registration shows a business exists — not that it is independent, unlisted or for sale.</p>
      {covErr && <p role="alert" className="text-red">{covErr}</p>}
      {!cov && !covErr && <p role="status">Loading coverage…</p>}
      {cov && <>
        <fieldset><legend className="font-medium">Countries</legend>
          <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-2 mt-1">{Object.entries(cov.regions).map(([region, ccs]) => <div key={region}><p className="text-text-tertiary">{region}</p>
            {ccs.map((cc) => { const c = cov.countries.find((x) => x.country === cc)!; return <label key={cc} className="flex items-center gap-1" title={c.note ?? c.level}>
              <input type="checkbox" checked={countries.includes(cc)} onChange={(e) => setCountries(e.target.checked ? [...countries, cc] : countries.filter((x) => x !== cc))} />{c.name} <span className="text-text-tertiary">· {c.level}</span></label>; })}</div>)}</div>
          <label className="flex items-center gap-1 mt-2"><input type="checkbox" checked={gleif} onChange={(e) => setGleif(e.target.checked)} />Also search LEI holders (GLEIF) in each selected country</label>
        </fieldset>
        <form className="grid sm:grid-cols-2 xl:grid-cols-4 gap-2 items-end" onSubmit={(e) => { e.preventDefault(); if (canRun) void run(); }}>
          <label>Company name (any language or script)<input className={input} value={f.name} maxLength={160} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
          <label>Registration number / LEI<input className={input} value={f.number} maxLength={30} onChange={(e) => setF({ ...f, number: e.target.value })} /></label>
          <label>Location (source-specific: postcode, department or municipality)<input className={input} value={f.location} maxLength={120} onChange={(e) => setF({ ...f, location: e.target.value })} /></label>
          <label>Industry code (national NACE-based scheme)<input className={input} value={f.industry} placeholder="e.g. 10.71C (FR), 10.710 (NO)" maxLength={20} onChange={(e) => setF({ ...f, industry: e.target.value })} /></label>
          <label>Status<select className={input} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as Filters['status'] })}><option value="active">Active</option><option value="any">Any</option></select></label>
          <label>Legal form<select className={input} value={f.form} onChange={(e) => setF({ ...f, form: e.target.value as Filters['form'] })}><option value="private">Private limited forms</option><option value="any">Any form</option></select></label>
          <label>Incorporated from<input type="date" className={input} value={f.incorporated_from} onChange={(e) => setF({ ...f, incorporated_from: e.target.value })} /></label>
          <label>Incorporated to<input type="date" className={input} value={f.incorporated_to} onChange={(e) => setF({ ...f, incorporated_to: e.target.value })} /></label>
          <label>Minimum employees (FR band, NO register only)<input className={input} inputMode="numeric" value={f.employees_min} onChange={(e) => setF({ ...f, employees_min: e.target.value.replace(/\D/g, '') })} /></label>
          <fieldset className="sm:col-span-2"><legend>Include</legend><div className="flex flex-wrap gap-3">{Object.entries(cov.categories).filter(([k]) => k !== 'listed').map(([k, label]) =>
            <label key={k} className="flex items-center gap-1"><input type="checkbox" checked={include.includes(k)} disabled={k === 'private_evidence' && include.length === 1 && include[0] === k}
              onChange={(e) => setInclude(e.target.checked ? [...include, k] : include.filter((x) => x !== k))} />{label}</label>)}</div>
            <p className="text-text-tertiary">Revenue / EBITDA filters are not offered: no connected register supports them. Listed companies are never mixed in.</p></fieldset>
          <div className="flex gap-2"><button className={btn + ' inline-flex gap-1 items-center'} disabled={!canRun || busy}><Search size={13} />Search {plan.length} source{plan.length === 1 ? '' : 's'}</button>
            {busy && <button type="button" className={btn} onClick={() => ctl.current?.abort()}>Cancel</button>}</div>
        </form>
        {jobs.length > 0 && <div className="space-y-3"><p aria-live="polite" className="text-text-tertiary">{busy ? 'Searching…' : `Search finished: ${shown} result${shown === 1 ? '' : 's'} shown from ${jobs.filter((j) => j.state === 'ok').length} of ${jobs.length} sources.`}</p>
          {jobs.map((j) => <section key={j.key} aria-label={`${j.country} ${provs[j.provider]?.name ?? j.provider}`} className="border border-border rounded-lg p-2">
            <p className="font-medium">{cov.countries.find((c) => c.country === j.country)?.name} · {provs[j.provider]?.name ?? j.provider} · <span className={j.state === 'ok' ? 'text-green' : ['queued', 'loading', 'skipped', 'cancelled'].includes(j.state) ? 'text-text-tertiary' : 'text-amber'}>{STATE_LABEL[j.state]}</span>
              {j.total_label && <span className="text-text-tertiary"> · {j.total_label}</span>}</p>
            {j.message && <p className={j.state === 'skipped' ? 'text-text-tertiary' : 'text-amber'}>{j.message}</p>}
            {j.note && <p className="text-text-tertiary">{j.note}</p>}
            {j.state === 'ok' && j.items.length === 0 && <p className="text-text-tertiary">No results from this source{j.hidden && Object.keys(j.hidden).length ? ' after classification filtering' : ''}.</p>}
            {j.items.length > 0 && <div className="overflow-x-auto"><table className="w-full"><thead><tr>{['Company', 'Number', 'Legal form', 'Status', 'Incorporated', 'Industry', 'Data', 'Classification', ''].map((h) => <th key={h} className="text-left">{h}</th>)}</tr></thead>
              <tbody>{j.items.map((r) => <tr key={r.identity.key} className="border-t border-border-subtle align-top"><td>{r.name}{r.names.transliterated[0] && <small className="block text-text-tertiary">{r.names.transliterated[0].value}</small>}</td>
                <td className="font-mono">{r.identity.number}</td><td>{r.classification.legal_form.label}</td><td>{r.status.replace(/_/g, ' ')}</td><td>{r.incorporated_on ?? '—'}</td>
                <td>{r.industries.map((i) => `${i.code}${i.shared ? ` (${i.shared.section})` : ''}`).join(', ') || '—'}</td>
                <td>{[r.employees && 'employees', r.financials.length > 0 && 'financials'].filter(Boolean).join(', ') || '—'}</td>
                <td className={CAT_STYLE[r.classification.category.value]}>{r.classification.category.label}</td>
                <td><button className={btn} aria-expanded={open?.number === r.identity.number && open?.provider === j.provider} onClick={() => setOpen(open?.number === r.identity.number && open?.provider === j.provider ? null : { provider: j.provider, number: r.identity.number })}>Profile</button></td></tr>)}</tbody></table></div>}
            {j.state === 'ok' && j.has_more && <button className={btn + ' mt-1'} disabled={busy} onClick={() => { const c = ctl.current ?? new AbortController(); ctl.current = c; void fetchJob(j, j.next ?? PAGE, c.signal); }}>Load more from this source</button>}
            {open && open.provider === j.provider && j.items.some((r) => r.identity.number === open.number) && <div className="mt-2"><Profile provider={open.provider} number={open.number} onPick={onPick} onClose={() => setOpen(null)} /></div>}
          </section>)}</div>}
        <p className="text-text-tertiary">Country not covered, or company not found? Use “Develop a research case” below with the registration number and a link to the official record (manual record).</p>
        <CoverageView cov={cov} />
      </>}
      <details className="border-t border-border pt-2" onToggle={(e) => setListed((e.target as HTMLDetailsElement).open)}><summary className="cursor-pointer">Listed companies — public comparables and take-private analysis (separate tool)</summary>{listed && <ListedTool />}</details>
    </div>
  </Card>;
}
