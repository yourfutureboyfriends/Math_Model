/**
 * Regulatory Return — a draft of the AIFMD Annex IV transparency return compiled from the fund's own data: NAV and
 * assets under management, main instruments and exposures, geography, investor concentration, portfolio and investor
 * liquidity periods, leverage, and every gap the draft couldn't fill. The PM prepares a finished period; compliance
 * approves it for filing (never the preparer). Filing happens on the regulator's system.
 * Backend: /api/v1/regulatory/annex-iv (api/annex_iv.py). PM and compliance only.
 */
import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';
import { useAuth } from '@/context/AuthContext.lib';

type Row = { pct_nav?: number | null; pct?: number | null };
type Draft = { period: string; period_end: string; compiled_at: string;
  identification: { fund: string; base_currency: string; nav: number; aum: number; positions: number };
  instruments: ({ asset_class: string; value: number } & Row)[]; principal_exposures: ({ symbol: string; position: string; value: number } & Row)[];
  geography: ({ region: string } & Row)[]; investors: { count: number; top5_share: number | null };
  portfolio_liquidity: ({ period: string } & Row)[]; investor_liquidity: ({ period: string } & Row)[];
  leverage: { gross: number | null; commitment: number | null }; gaps: string[] };
type Saved = { period: string; status: 'draft' | 'approved'; prepared_by: string; prepared_at: string; approved_by: string | null; note: string | null };
type Overview = { returns: Saved[]; preview: Draft | null };

const input = 'bg-surface-1 border border-border px-2 py-1 text-xs';
const button = 'px-2 py-1 text-xs border border-bloomberg/60 text-bloomberg disabled:opacity-40';
const pct = (v: number | null | undefined) => (v == null ? '—' : `${(v * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`);
const amt = (v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 0 });
const lastQuarter = () => { const d = new Date(); const q = Math.floor(d.getMonth() / 3); return q === 0 ? `${d.getFullYear() - 1}-Q4` : `${d.getFullYear()}-Q${q}`; };

function DraftView({ d }: { d: Draft }) {
  const id = d.identification;
  const cell = 'text-right font-mono';
  return (
    <div className="space-y-2 text-xs">
      <div>{id.fund} · {id.base_currency} · period ending {d.period_end} · NAV {amt(id.nav)} · assets under management {amt(id.aum)} · {id.positions} position(s)
        · leverage gross {pct(d.leverage.gross)}, commitment {pct(d.leverage.commitment)}</div>
      <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))' }}>
        <table><thead><tr className="text-2xs text-text-tertiary text-left"><th>Main instruments</th><th className="text-right">% NAV</th></tr></thead>
          <tbody>{d.instruments.map((r) => <tr key={r.asset_class}><td>{r.asset_class}</td><td className={cell}>{pct(r.pct_nav)}</td></tr>)}</tbody></table>
        <table><thead><tr className="text-2xs text-text-tertiary text-left"><th>Principal exposures</th><th className="text-right">% NAV</th></tr></thead>
          <tbody>{d.principal_exposures.map((r) => <tr key={r.symbol}><td>{r.symbol} <span className="text-text-tertiary">{r.position}</span></td>
            <td className={cell}>{pct(r.pct_nav)}</td></tr>)}</tbody></table>
        <table><thead><tr className="text-2xs text-text-tertiary text-left"><th>Geography (by listing)</th><th className="text-right">% NAV</th></tr></thead>
          <tbody>{d.geography.map((r) => <tr key={r.region}><td>{r.region}</td><td className={cell}>{pct(r.pct_nav)}</td></tr>)}</tbody></table>
        <table><thead><tr className="text-2xs text-text-tertiary text-left"><th>Liquidity period</th><th className="text-right">Portfolio</th><th className="text-right">Investors</th></tr></thead>
          <tbody>{d.portfolio_liquidity.map((r, i) => <tr key={r.period}><td>{r.period}</td><td className={cell}>{pct(r.pct)}</td>
            <td className={cell}>{pct(d.investor_liquidity[i]?.pct)}</td></tr>)}</tbody></table>
      </div>
      <div>Investors: {d.investors.count} · the five largest hold {pct(d.investors.top5_share)}</div>
      {!!d.gaps.length && <div><div className="text-2xs uppercase tracking-wider text-amber">Gaps to resolve before filing</div>
        <ul className="text-2xs text-text-secondary list-disc pl-4">{d.gaps.map((g) => <li key={g}>{g}</li>)}</ul></div>}
    </div>
  );
}

export function RegulatoryReturnSection() {
  const { user } = useAuth();
  const compliance = user?.role === 'risk' || user?.role === 'admin';
  const [d, setD] = useState<Overview | null>(null);
  const [view, setView] = useState<{ period: string; data: Draft; status: string; approved_by?: string | null; note?: string | null } | null>(null);
  const [period, setPeriod] = useState(lastQuarter());
  const [note, setNote] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [denied, setDenied] = useState(false);
  const load = useCallback(() => apiCall<Overview>('/api/v1/regulatory/annex-iv').then((r) => { setD(r); setErr(null); }).catch((e) => {
    const m = errorMessage(e);
    if (/cannot do this|read-only|forbidden/i.test(m)) setDenied(true); else setErr(m);
  }), []);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setErr(null); setMsg(null);
    try { setMsg(await fn()); await load(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const open = (p: string) => run(async () => {
    const r = await apiCall<{ period: string; data: Draft; status: string }>(`/api/v1/regulatory/annex-iv/${p}`);
    setView(r); return `Showing ${p} (${r.status}).`;
  });
  const prepare = () => run(async () => {
    const r = await apiCall<{ period: string; data: Draft; status: string }>(`/api/v1/regulatory/annex-iv/${period.trim()}/prepare`, 'POST');
    setView(r); return `${r.period} prepared — compliance checks and approves it.`;
  });
  const approve = (p: string) => run(async () => {
    const r = await apiCall<{ period: string; data: Draft; status: string }>(`/api/v1/regulatory/annex-iv/${p}/approve`, 'POST', { note: note.trim() });
    setView(r);                                       // show the approved state now, without waiting for the list to reload
    setNote(''); return `${p} approved for filing.`;
  });
  const [pack, setPack] = useState<{ kind: string; data: Record<string, unknown> } | null>(null);
  const download = (data: Draft) => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const a = document.createElement('a'); a.href = url; a.download = `annex-iv-${data.period}.json`; a.click(); URL.revokeObjectURL(url);
  };
  const downloadXml = (p: string) => run(async () => {
    const r = await fetch(`/api/v1/regulatory/annex-iv/${encodeURIComponent(p)}/xml`);
    if (!r.ok) throw new Error(`XML export failed (HTTP ${r.status})`);
    const xml = await r.text();
    const url = URL.createObjectURL(new Blob([xml], { type: 'application/xml' }));
    const a = document.createElement('a'); a.href = url; a.download = `annex-iv-${p}.xml`; a.click(); URL.revokeObjectURL(url);
    return `Downloaded ESMA Annex IV XML for ${p}.`;
  });
  const loadPack = (kind: string) => run(async () => {
    const res = await apiCall<Record<string, unknown>>(`/api/v1/regulatory/packs/${encodeURIComponent(kind)}`);
    setPack({ kind, data: res });
    return `Compiled ${kind.toUpperCase()} regulatory pack.`;
  });
  return (
    <section id="regulatory-return" className="terminal-section">
      <div className="section-header"><h2 className="section-title">Regulatory Return</h2>
        <span className="text-2xs text-text-tertiary ml-2">AIFMD Annex IV transparency return — a draft from the fund&apos;s data</span></div>
      {denied && <div className="text-xs text-text-tertiary">Only the PM and compliance see the regulatory return.</div>}
      {err && <div className="text-xs text-red mb-2">{err}</div>}
      {msg && <div className="text-xs text-green mb-2">{msg}</div>}
      {d && <>
        <div className="flex flex-wrap gap-2 items-center text-xs mb-2">
          {!!d.returns.length && <span className="text-text-tertiary">Prepared:</span>}
          {d.returns.map((r) => <button key={r.period} type="button" className={cn('px-2 py-0.5 border text-2xs', r.status === 'approved' ? 'border-green/50 text-green' : 'border-amber/50 text-amber')}
            onClick={() => void open(r.period)}>{r.period} · {r.status}</button>)}
          <span className="ml-auto flex gap-1 items-center">
            <input aria-label="Return period" className={cn(input, 'w-24')} value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2026-Q3" />
            <button type="button" className={button} disabled={busy || !/^\d{4}(-H[12]|-Q[1-4])?$/.test(period.trim())} onClick={() => void prepare()}>Prepare</button>
          </span>
        </div>
        {view ? <div className="border border-border-subtle p-2">
          <div className="flex items-center gap-2 mb-1 text-xs"><b>{view.period}</b><span className={cn('uppercase text-2xs', view.status === 'approved' ? 'text-green' : 'text-amber')}>{view.status}</span>
            <button type="button" className={cn(button, 'ml-auto')} onClick={() => download(view.data)}>Download JSON</button>
            <button type="button" className={button} onClick={() => void downloadXml(view.period)}>Export ESMA XML</button>
            <button type="button" className={button} onClick={() => setView(null)}>Back to preview</button></div>
          <DraftView d={view.data} />
          {view.status === 'draft' && compliance && d.returns.find((r) => r.period === view.period)?.prepared_by !== user?.username &&
            <div className="flex gap-1 mt-2"><input aria-label="Approval note" className={cn(input, 'flex-1')} placeholder="What was checked against the regulator's form, and how the gaps were treated"
              value={note} onChange={(e) => setNote(e.target.value)} />
              <button type="button" className={button} disabled={busy || !note.trim()} onClick={() => void approve(view.period)}>Approve for filing</button></div>}
          {view.status === 'approved' && <div className="text-2xs text-text-tertiary mt-1">Approved for filing
            {view.approved_by ? ` by ${view.approved_by}` : ''}{view.note ? `: ${view.note}` : ''} — frozen.</div>}
        </div> : d.preview ? <div className="border border-border-subtle p-2">
          <div className="text-2xs uppercase tracking-wider text-text-tertiary mb-1">Preview from today&apos;s data</div>
          <DraftView d={d.preview} /></div> : <div className="text-xs text-text-tertiary">The preview took too long to compile — refresh to try again.</div>}
        <div className="mt-3 border-t border-border-subtle pt-2 space-y-2">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-2xs uppercase tracking-wider text-text-tertiary mr-1">Institutional Filing Packs:</span>
            {(['form_pf', 'cpo_pqr', 'form_13f', 'mar_surveillance'] as const).map((k) => (
              <button key={k} type="button" className={button} disabled={busy} onClick={() => void loadPack(k)}>
                {k.replace(/_/g, ' ').toUpperCase()}
              </button>
            ))}
          </div>
          {pack && (
            <pre className="max-h-48 overflow-auto border border-border bg-surface-2 p-2 text-[11px] font-mono text-text-secondary">
              {JSON.stringify(pack.data, null, 2)}
            </pre>
          )}
        </div>
        <p className="text-2xs text-text-tertiary mt-2">A draft to check against the regulator&apos;s current form — this screen files nothing. Figures are as at the
          time the period is prepared, so prepare it promptly after the period ends. Compliance approves a prepared return for filing; never the person who
          prepared it, and an approved return is frozen.</p>
      </>}
    </section>
  );
}
