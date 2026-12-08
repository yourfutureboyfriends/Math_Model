// ESG — evidence from free, checkable sources, each labelled with its source and limits: ISS governance deciles,
// industry involvement flags, EPA-reported US direct emissions by ownership share (supplied fuels kept apart),
// annual-report disclosure depth, and E/S/G headlines; plus the same across this fund's holdings.
// No single ESG score: free data supports evidence, not a rating. Data: /api/v1/mkt/esg, /api/v1/esg/portfolio.
import { useState } from 'react';
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { type EsgResponse, type PortfolioResponse, decileTone, tonnes, trend } from './EsgViews.lib';

const pc = (v: number | null | undefined, dp = 0) => (v == null ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v * 100, dp)}%`);
const PILLAR: Record<string, string> = { E: 'Environmental', S: 'Social', G: 'Governance' };

function Stat({ label, value, sub, cls }: { label: string; value: React.ReactNode; sub?: React.ReactNode; cls?: string }) {
  return <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
    <div className={cn('text-lg font-mono text-text-primary', cls)}>{value}</div>{sub && <div className="text-[10px] text-text-tertiary">{sub}</div>}</div>;
}

export function EsgView({ symbol }: { symbol: string }) {
  const [mode, setMode] = useState<'company' | 'fund'>('company');
  return (
    <div className="space-y-3">
      <div className="flex gap-1 text-[11px]" role="tablist" aria-label="ESG view">
        {([['company', symbol], ['fund', "This fund's holdings"]] as const).map(([k, l]) => (
          <button key={k} type="button" role="tab" aria-selected={mode === k} onClick={() => setMode(k)}
            className={cn('px-2 py-0.5 border', mode === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{l}</button>))}
        <span className="text-[10px] text-text-tertiary self-center ml-2">Evidence from free sources, not a rating — each part says what it covers.</span>
      </div>
      {mode === 'company' ? <Company symbol={symbol} /> : <Fund />}
    </div>
  );
}

function Company({ symbol }: { symbol: string }) {
  const [parent, setParent] = useState('');
  const [applied, setApplied] = useState('');
  const url = `/api/v1/mkt/esg/${encodeURIComponent(symbol)}${applied ? `?epa_parent=${encodeURIComponent(applied)}` : ''}`;
  const { data: d, error, loading } = useJSON<EsgResponse>(url);
  if (loading && !d) return <Loading label="Reading governance scores, EPA emissions and annual reports (the first look can take 30 s)…" />;
  if (error && !d) return <ErrorBox msg={error} />;
  if (!d) return null;
  const g = d.governance, em = d.emissions, overall = g.rows.find((r) => r.key === 'overallRisk');
  const tr = trend(em?.history);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label="Governance risk (ISS)" value={overall ? `${overall.decile} / 10` : '—'} cls={decileTone(overall?.decile)}
          sub={g.available ? `1 = lower risk · as of ${g.as_of ?? '—'}` : 'not scored'} />
        <Stat label="Involvement flags" value={d.involvement.length || 'None'} sub={d.involvement.map((f) => f.label).join(' · ') || `industry: ${d.industry ?? '—'}`}
          cls={d.involvement.length ? 'text-amber' : ''} />
        <Stat label={`US direct emissions${em?.latest_year ? ` · ${em.latest_year}` : ''}`} value={em?.covered ? tonnes(em.direct_t) : '—'}
          sub={em?.covered ? `${em.intensity_t_per_musd != null ? `${Math.round(em.intensity_t_per_musd)} t per $m revenue · ` : ''}${tr != null ? `${pc(tr)} since ${em.history![0].year}` : ''}` : 'no EPA-reported US site'} />
        <Stat label="Fuels supplied (customers' emissions)" value={em?.covered ? tonnes(em.supplied_t) : '—'} sub="reported separately; not the company's own" />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title={`Governance (ISS QualityScore${g.as_of ? `, ${g.as_of}` : ''})`}>
          {g.available ? <><table className="w-full text-[11px] font-mono"><tbody>{g.rows.map((r) => (
            <tr key={r.key} className="border-t border-border/50"><td className="py-0.5 font-sans text-text-secondary">{r.label}</td>
              <td className="w-48"><div className="h-1.5 bg-surface-3"><div className={cn('h-full', r.decile >= 8 ? 'bg-red' : r.decile <= 3 ? 'bg-green' : 'bg-amber')} style={{ width: `${r.decile * 10}%` }} /></div></td>
              <td className={cn('text-right w-10', decileTone(r.decile))}>{r.decile}</td></tr>))}</tbody></table>
            <div className="text-[10px] text-text-tertiary mt-1">{g.reading}</div></> : <div className="text-[11px] text-text-tertiary">No ISS governance score for this company.</div>}
          <div className="mt-3 text-[10px] uppercase tracking-wide text-text-tertiary">Product involvement</div>
          {d.involvement.length ? <ul className="text-[11px] mt-1">{d.involvement.map((f) => <li key={f.flag}><span className="text-amber">{f.label}</span> <span className="text-text-tertiary">— {f.reason}</span></li>)}</ul>
            : <div className="text-[11px] text-text-tertiary mt-1">No flag from its industry ({d.industry ?? 'unknown'}).</div>}
          <div className="text-[10px] text-text-tertiary mt-1">Industry-based: a retailer selling tobacco or a small defence unit inside a conglomerate is not caught.</div>
        </Panel>
        <Panel title="Emissions reported to the EPA (US facilities ≥ 25,000 t CO2e)">
          {em?.covered ? <>
            <table className="w-full text-[11px] font-mono"><thead className="text-text-tertiary"><tr><th className="text-left font-normal">Year</th>
              <th className="text-right font-normal">Direct (own share)</th><th className="text-right font-normal">Fuels supplied</th></tr></thead>
              <tbody>{em.history!.map((h) => <tr key={h.year} className="border-t border-border/50"><td>{h.year}</td><td className="text-right">{tonnes(h.direct_t)}</td>
                <td className="text-right text-text-tertiary">{tonnes(h.supplied_t)}</td></tr>)}</tbody></table>
            <div className="text-[10px] uppercase tracking-wide text-text-tertiary mt-2">Largest facilities, {em.latest_year} ({em.facility_count} in all)</div>
            <ul className="text-[11px]">{em.facilities!.slice(0, 6).map((f) => <li key={f.facility + f.state}>{f.facility}, {f.state} <span className="text-text-tertiary">· {f.sector}{f.share < 1 ? ` · ${Math.round(f.share * 1000) / 10}% owned` : ''}</span> <span className="font-mono">{tonnes(f.t_co2e)}</span></li>)}</ul>
            <div className="text-[10px] text-text-tertiary mt-1">Matched EPA parent: {em.parents!.join(', ')}. Scope 1 at US sites only, by ownership share; biogenic CO2 excluded; no Scope 2 or 3.</div>
          </> : <div className="text-[11px] text-text-tertiary">{em?.reason ?? d.errors.emissions ?? 'Unavailable.'}</div>}
          <form className="flex gap-1 mt-2" onSubmit={(e) => { e.preventDefault(); setApplied(parent.trim()); }}>
            <input aria-label="EPA parent company name" placeholder="EPA name if spelled differently, e.g. EXXON MOBIL CORP" value={parent} onChange={(e) => setParent(e.target.value)}
              className="flex-1 bg-surface-2 border border-border px-2 py-0.5 text-[11px] font-mono" />
            <button type="submit" className="px-2 py-0.5 text-[11px] border border-border text-text-secondary">Match</button>
          </form>
        </Panel>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <Panel title="Disclosure in annual reports (mentions per 10,000 words)">
          {d.disclosure?.available ? <><table className="w-full text-[11px] font-mono"><thead className="text-text-tertiary"><tr><th className="text-left font-normal">Report</th>
            <th className="text-right font-normal">Climate</th><th className="text-right font-normal">Workforce</th><th className="text-right font-normal">Cyber</th></tr></thead>
            <tbody>{d.disclosure.filings!.map((f) => <tr key={f.filed} className="border-t border-border/50">
              <td>{f.url ? <a className="text-bloomberg hover:underline" href={f.url} target="_blank" rel="noopener noreferrer">{f.form} {f.filed}</a> : `${f.form} ${f.filed}`}</td>
              {f.error ? <td colSpan={3} className="text-text-tertiary">{f.error}</td> : <><td className="text-right">{f.climate}</td><td className="text-right">{f.workforce}</td><td className="text-right">{f.cybersecurity}</td></>}
            </tr>)}</tbody></table><div className="text-[10px] text-text-tertiary mt-1">{d.disclosure.reading}</div></>
            : <div className="text-[11px] text-text-tertiary">{d.disclosure?.reason ?? d.errors.disclosure ?? 'Unavailable.'}</div>}
        </Panel>
        <Panel title="Headlines with E, S or G triggers">
          {d.controversies?.length ? <ul className="space-y-1 text-[11px]">{d.controversies.map((c) => <li key={c.title}>
            <span className="font-mono text-amber mr-1" title={PILLAR[c.pillar]}>{c.pillar}</span>
            {c.url ? <a className="text-text-primary hover:text-bloomberg" href={c.url} target="_blank" rel="noopener noreferrer">{c.title}</a> : c.title}
            <span className="text-text-tertiary"> · {c.source}{c.time ? ` · ${c.time.slice(0, 10)}` : ''}</span></li>)}</ul>
            : <div className="text-[11px] text-text-tertiary">None in the company's recent news.</div>}
          <div className="text-[10px] text-text-tertiary mt-1">Trigger words (spill, lawsuit, recall, probe, fine…) — a pointer to read, not a judgement.</div>
        </Panel>
      </div>
      <div className="text-[10px] text-text-tertiary">{d.source}</div>
    </div>
  );
}

function Fund() {
  const { data: d, error, loading } = useJSON<PortfolioResponse>('/api/v1/esg/portfolio');
  if (loading && !d) return <Loading label="Gathering the evidence for every holding (several minutes the first time for a large book)…" />;
  if (error && !d) return <ErrorBox msg={error} />;
  if (!d) return null;
  if (!d.positions) return <div className="text-[11px] text-text-tertiary border border-border p-3">{d.note}</div>;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
        <Stat label="Weighted governance risk (ISS)" value={d.governance_overall_weighted != null ? fixedDp(d.governance_overall_weighted, 1) : '—'}
          cls={decileTone(d.governance_overall_weighted)} sub={`covers ${pc(d.governance_coverage)} of gross value`} />
        <Stat label="In flagged industries" value={pc((d.flagged ?? []).reduce((a, f) => Math.max(a, f.weight), 0))}
          sub={(d.flagged ?? []).map((f) => `${f.label} ${pc(f.weight)}`).join(' · ') || 'none'} />
        <Stat label="Financed direct emissions" value={tonnes(d.financed_direct_t)} sub={`EPA-covered names: ${pc(d.emissions_coverage)} of gross value`} />
      </div>
      <Panel title={`Holdings (${d.positions})`}>
        <div className="overflow-x-auto"><table className="w-full text-[11px] font-mono">
          <thead className="text-text-tertiary"><tr><th className="text-left font-normal">Holding</th><th className="text-right font-normal">Weight</th>
            <th className="text-right font-normal">Governance</th><th className="text-left font-normal pl-2">Flags</th><th className="text-right font-normal">Financed emissions</th></tr></thead>
          <tbody>{d.rows.map((r) => <tr key={r.symbol} className="border-t border-border/50">
            <td className="py-0.5"><a className="text-bloomberg hover:underline" href={`#mkt/esg/${encodeURIComponent(r.symbol)}`}>{r.symbol}</a> <span className="text-text-tertiary font-sans">{r.name ?? r.error}</span></td>
            <td className="text-right">{pc(r.weight, 1)}</td><td className={cn('text-right', decileTone(r.governance_overall))}>{r.governance_overall ?? '—'}</td>
            <td className="pl-2 font-sans text-amber">{r.flags.join(', ')}</td><td className="text-right">{tonnes(r.financed_t)}</td></tr>)}</tbody>
        </table></div>
        <div className="text-[10px] text-text-tertiary mt-1">{d.reading}</div>
      </Panel>
    </div>
  );
}
