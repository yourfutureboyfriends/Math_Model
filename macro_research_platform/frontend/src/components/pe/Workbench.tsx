import {readLboDraft} from './peDraft';
// LBO workbench: load a listed company (filings + live credit markets) or start from the illustrative case, edit
// any assumption, and the model re-runs — three cases, returns, the value bridge, the debt paydown, credit stats and
// covenants, IRR sensitivities, the highest price that clears the hurdle. Save to the fund's pipeline; export the
// investment-committee workbook. Reads /api/v1/pe/{defaults,company,lbo,lbo/excel,deals}.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { AlertTriangle, Download, Loader2, Save, Search, Trash2 } from 'lucide-react';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { cn } from '@/lib/utils';
import { Card, IrrGrid, Kpi, NumField } from './peShared';
import { irrTone } from './peShared.lib';
import { unitFor } from './peShared.lib';
import { amt } from './peShared.lib';
import { xx } from './peShared.lib';
import { spct } from './peShared.lib';
import { pct } from './peShared.lib';
import { download } from './peShared.lib';
import { api } from './peShared.lib';
import { onOpenDeal } from './peShared.lib';
import { clearPending, peekPendingPrivate, peekPendingSymbol, privateLboInputs } from './peShared.lib';

import { DealDevelopment, UnderwritingResults } from './DealDevelopment';
import { Comparables, MacroBackdrop } from './Comparables';
import { useInputHistory } from './useInputHistory';
import { currentFund } from '@/lib/fund';
import { useAuth } from '@/context/AuthContext.lib';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { CompanyLboResponse, Deal, DealDetail, LboCase, LboDraft, LboResult, LboTranche, LboYear, PeDefaultsResponse } from '@/types/pe';

type Inputs = LboDraft;
const KIND_LABEL: Record<string, string> = { tla: 'Term loan A', tlb: 'Term loan B', notes: 'Senior notes', mezz: 'Mezzanine (PIK)' };
const NEW_TRANCHE: Record<string, LboTranche> = {
  tla: { name: 'Term Loan A', kind: 'tla', multiple: 1.0, floating: true, spread: 0.025, floor: 0, amort_pct: 0.1, tenor: 6, sweep: true },
  tlb: { name: 'Term Loan B', kind: 'tlb', multiple: 3.0, floating: true, spread: 0.0325, floor: 0, amort_pct: 0.01, tenor: 7, sweep: true },
  notes: { name: 'Senior notes', kind: 'notes', multiple: 1.5, floating: false, coupon: 0.0775, amort_pct: 0, tenor: 8, sweep: false },
  mezz: { name: 'Mezzanine', kind: 'mezz', multiple: 0.75, floating: false, coupon: 0.12, pik: true, amort_pct: 0, tenor: 9, sweep: false },
};
const asPath = (v: number | number[] | null | undefined, n: number): number[] => {
  const xs = Array.isArray(v) ? v.map(Number) : [Number(v ?? 0)];
  return Array.from({ length: n }, (_, i) => xs[Math.min(i, xs.length - 1)]);
};

export function Workbench() {
  const [inputs, setInputs, undo, redo, canUndo, canRedo] = useInputHistory<Inputs | null>(null);
  const { user } = useAuth();
  const draftKey = `pe.draft:${user?.username}:${currentFund()}`;
  const [section, setSection] = useState('deal');
  const [baseline, setBaseline] = useState<LboCase | null>(null);
  const [completedInputs, setCompletedInputs] = useState('');
  const [sources, setSources] = useState<Record<string, string> | null>(null);
  const [market, setMarket] = useState<CompanyLboResponse | null>(null);
  const [res, setRes] = useState<LboResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sym, setSym] = useState('');
  const [premium, setPremium] = useState(0.3);
  const [loadingCo, setLoadingCo] = useState(false);
  const [deal, setDeal] = useState<{ id?: number; name: string; stage?: string }>({ name: '' });
  const [note, setNote] = useState<string | null>(null);
  const runId = useRef(0);
  const dealRequest = useRef(0);

  useEffect(() => {
    // Read pending hand-offs without consuming them and ignore a superseded run: in development the effect runs twice,
    // and the second run must neither lose the pending company nor let the illustrative defaults overwrite it.
    let cancelled = false;
    const pending = peekPendingSymbol();               // opened from a Markets security page's "LBO" button
    if (pending) { setSym(pending.toUpperCase()); void Promise.resolve(loadCompany(pending.toUpperCase())).finally(clearPending); return () => { cancelled = true; }; }
    const priv = peekPendingPrivate();                 // opened from private-company discovery / the shortlist
    api<PeDefaultsResponse>('/api/v1/pe/defaults').then((j) => {
      if (cancelled || dealRequest.current) return;
      if (!priv) { setInputs(j.inputs); return; }
      clearPending();
      // Structure assumptions come from the template; company facts do not. No ticker, no market price, no
      // take-private premium, and revenue / EBITDA stay empty unless the analyst entered them with a source.
      const fig = privateLboInputs(priv);
      setInputs({ ...j.inputs, name: priv.name, currency: priv.currency || j.inputs.currency, symbol: null,
                  revenue: fig.revenue, ebitda: fig.ebitda, cash: null, debt: null });
      setSources({ company: `${priv.identity.jurisdiction} ${priv.identity.registry} ${priv.identity.number} (private; no market data)`,
                   ...fig.sources, cash: 'not entered — required', debt: 'not entered — required',
                   structure: 'template assumptions (entry multiple, leverage, rates) — replace with this deal’s terms' });
      setMarket(null); setSym(''); setDeal({ name: priv.name });
      let kept = false; try { kept = !!sessionStorage.getItem(draftKey); } catch { /* storage unavailable */ }
      setNote('Private company opened as a new, unsaved model without market data. Enter sourced LTM figures before relying on it.'
              + (kept ? ' Your kept draft is unchanged — use Restore draft to return to it. Saved pipeline deals are not touched.' : ''));
    }).catch((e) => { if (!cancelled && !dealRequest.current) setErr(errorMessage(e)); });
    return () => { cancelled = true; };
  }, []);                                                // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => onOpenDeal(async (id) => {
    const request = ++dealRequest.current;
    setErr(null);
    try {
      const d = await api<DealDetail>(`/api/v1/pe/deals/${id}`);
      if (request !== dealRequest.current) return;
      setInputs(d.inputs); setDeal({ id: d.id, name: d.name, stage: d.stage }); setSources(null); setMarket(null); setSym(d.symbol ?? '');
    } catch (e) { if (request === dealRequest.current) setErr(errorMessage(e)); }
  }), [setInputs]);

  // Re-run the model whenever an assumption changes (debounced; only the latest run is shown)
  useEffect(() => {
    if (!inputs) return;
    const id = ++runId.current;
    setBusy(true);
    const t = setTimeout(() => {
      api<LboResult>('/api/v1/pe/lbo', { inputs }).then((j) => { if (id === runId.current) { setRes(j); setCompletedInputs(JSON.stringify(inputs)); setErr(null); } })
        .catch((e) => { if (id === runId.current) { setErr(e.message); setRes(null); } })
        .finally(() => { if (id === runId.current) setBusy(false); });
    }, 350);
    // runId is a request counter, not a DOM node: reading its latest value in cleanup is the point
    // eslint-disable-next-line react-hooks/exhaustive-deps
    return () => { clearTimeout(t); if (runId.current === id) runId.current++; };
  }, [inputs]);

  const set = useCallback((patch: Partial<Inputs>) => setInputs((p) => (p ? { ...p, ...patch } : p)), [setInputs]);
  const setTr = (i: number, patch: Partial<LboTranche>) => setInputs((p) => p && ({ ...p, tranches: p.tranches.map((t, j) => (j === i ? { ...t, ...patch } : t)) }));

  const loadCompany = async (ticker?: string) => {
    const s = (ticker ?? sym).trim().toUpperCase();
    if (!s) return;
    setLoadingCo(true); setErr(null);
    try {
      const j = await api<CompanyLboResponse>(`/api/v1/pe/company/${encodeURIComponent(s)}?premium=${premium}`);
      setInputs(j.inputs); setSources(j.sources); setMarket(j); setDeal({ name: j.inputs.name });
    } catch (e) { setErr(errorMessage(e)); } finally { setLoadingCo(false); }
  };
  const saveDeal = async () => {
    if (!inputs) return;
    try {
      const body = { inputs: { ...inputs, name: deal.name || inputs.name }, name: deal.name || inputs.name };
      const d = deal.id ? await api<Deal>(`/api/v1/pe/deals/${deal.id}`, body, 'PUT') : await api<Deal>('/api/v1/pe/deals', body);
      setDeal({ id: d.id, name: d.name, stage: d.stage });
      setNote(`Saved to the pipeline (${d.stage}).`); setTimeout(() => setNote(null), 3000);
    } catch (e) { setErr(errorMessage(e)); }
  };
  const exportXlsx = async () => {
    if (!inputs) return;
    try { await download('/api/v1/pe/lbo/excel', { inputs: { ...inputs, name: deal.name || inputs.name }, sources }, `LBO - ${deal.name || inputs.name || 'deal'}.xlsx`); }
    catch (e) { setErr(errorMessage(e)); }
  };

  const n = Number(inputs?.years ?? 7);
  const unit = unitFor(inputs?.ebitda);
  const amtKind: 'm' | 'num' = unit === 1e6 ? 'm' : 'num';
  const ccy = inputs?.currency ?? '';
  const base = completedInputs === JSON.stringify(inputs) ? res?.cases?.base : null;
  const hurdle = Number(inputs?.hurdle_irr ?? 0.2);

  if (!inputs) return err ? <div className="text-xs text-red p-3">{err}</div> : <div className="p-6 text-xs text-text-tertiary"><Loader2 className="w-4 h-4 animate-spin inline mr-2" />Loading the workbench…</div>;

  return (
    <div className="space-y-3">
      {/* Load a company / name the deal */}
      <div className="workspace-controls flex flex-wrap items-end gap-2 p-3 rounded-xl border border-border bg-surface-1">
        <label className="block">
          <span className="block text-[10.5px] text-text-tertiary mb-0.5">Listed company (ticker)</span>
          <span className="flex items-center rounded-md border border-border bg-bg/40 focus-within:border-bloomberg/60">
            <Search className="w-3.5 h-3.5 ml-2 text-text-tertiary" />
            <input value={sym} onChange={(e) => setSym(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && loadCompany()} placeholder="e.g. HSY, DPZ, TSCO.L"
              className="w-40 bg-transparent px-2 py-1.5 text-xs uppercase text-text-primary outline-none" />
          </span>
        </label>
        <NumField label="Take-private premium" kind="pct" value={premium} onChange={(v) => setPremium(v ?? 0.3)} className="w-32" />
        <button onClick={() => loadCompany()} disabled={loadingCo || !sym.trim()} className="h-[30px] px-3 rounded-lg bg-bloomberg text-white text-xs font-medium disabled:opacity-50">
          {loadingCo ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Load from filings'}</button>
        <button onClick={() => api<PeDefaultsResponse>('/api/v1/pe/defaults').then((j) => { setInputs(j.inputs); setSources(null); setMarket(null); setDeal({ name: '' }); })}
          className="h-[30px] px-3 rounded-lg border border-border text-xs text-text-secondary">Illustrative case</button>
        <label className="block ml-auto">
          <span className="block text-[10.5px] text-text-tertiary mb-0.5">Deal name</span>
          <input value={deal.name} onChange={(e) => setDeal({ ...deal, name: e.target.value })} placeholder={inputs.name ?? 'Project …'}
            className="w-52 rounded-md border border-border bg-bg/40 px-2 py-1.5 text-xs text-text-primary outline-none focus:border-bloomberg/60" />
        </label>
        <button onClick={saveDeal} disabled={busy || !!err || loadingCo} className="h-[30px] px-3 rounded-lg border border-border text-xs inline-flex items-center gap-1.5"><Save className="w-3.5 h-3.5" />{deal.id ? 'Update deal' : 'Save to pipeline'}</button>
        <button onClick={exportXlsx} disabled={busy || !!err || loadingCo} className="h-[30px] px-3 rounded-lg border border-border text-xs inline-flex items-center gap-1.5"><Download className="w-3.5 h-3.5" />Excel model</button>
      </div>
      <div className="workspace-controls flex flex-wrap items-center gap-2 text-[11px] p-2 border border-border rounded-lg bg-surface-1">
        <button disabled={!canUndo} onClick={undo} className="px-2 py-1 border border-border rounded disabled:opacity-40">Undo</button>
        <button disabled={!canRedo} onClick={redo} className="px-2 py-1 border border-border rounded disabled:opacity-40">Redo</button>
        <button onClick={()=>{try{sessionStorage.setItem(draftKey,JSON.stringify({inputs,sources,deal}));setNote('Draft kept for this browser session.');}catch{setErr('Browser draft storage is unavailable.');}}} className="px-2 py-1 border border-border rounded">Keep draft</button>
        <button onClick={()=>{try{const raw=sessionStorage.getItem(draftKey);if(!raw){setNote('No draft in this session.');return;}const d=readLboDraft(raw);setInputs(d.inputs);setSources(d.sources);setDeal(d.deal);setMarket(null);setNote('Draft restored.');}catch{setErr('Could not restore this draft.');}}} className="px-2 py-1 border border-border rounded">Restore draft</button>
        <button disabled={!base||busy||!!err} onClick={()=>setBaseline(base??null)} className="px-2 py-1 border border-border rounded disabled:opacity-40">Set comparison baseline</button>
        {baseline&&base&&<span className="text-text-secondary">IRR {pct(base.returns.sponsor_irr)} vs {pct(baseline.returns.sponsor_irr)} baseline · equity {amt(base.sponsor_equity-baseline.sponsor_equity,ccy,unit)} change <button onClick={()=>setBaseline(null)} className="underline ml-1">Clear</button></span>}
        <span role="status" className="ml-auto text-text-tertiary">{busy?'Recalculating…':err?'Inputs need attention':completedInputs===JSON.stringify(inputs)?'Model up to date':'Waiting for calculation'}</span>
      </div>
      {base && <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
        <Kpi label="Sponsor IRR · current case" value={pct(base.returns.sponsor_irr)} sub={`Exit year ${base.exit_year} · hurdle ${pct(hurdle,0)}`}/>
        <Kpi label="Money multiple" value={xx(base.returns.moic)} sub="Conditional modeled return"/>
        <Kpi label="Funding through exit" value={base.calculation_checks?.funded_through_exit && base.calculation_checks?.seasonal_funded !== false ? 'Funded' : 'Review gap'} sub={res?.liquidity?.first_shortfall ? `Seasonal gap ${res?.liquidity.first_shortfall}` : 'Annual and cash-timing checks'}/>
        <Kpi label="Diligence progress" value={`${res?.diligence?.completed??0}/${res?.diligence?.total??6}`} sub="User-attested review areas"/>
      </div>}
      {note && <div className="text-xs text-green">{note}</div>}
      {err && <div className="text-xs text-red flex items-center gap-1.5"><AlertTriangle className="w-3.5 h-3.5" />{err}</div>}
      {market?.market?.offer_price && (
        <div className="text-[11px] text-text-tertiary">{inputs.name} · price {fixedDp(market.market.price, 2)} {market.market.price_currency} · offer {fixedDp(market.market.offer_price, 2)}
          ({pct(market.market.premium, 0)} premium) · {ccy} {amt(market.market.ev_at_offer, ccy, unit)}{unit === 1e6 ? 'm' : ''} EV · {market.industry?.ev_ebitda ? `industry ${xx(market.industry.ev_ebitda, 1)} (${market.industry.industry})` : ''}
          {market.credit?.base_rate != null && ` · ${market.credit.base_rate_name} ${pct(market.credit.base_rate, 2)} · B spread ${pct(market.credit.b_spread, 2)}`}</div>)}

      <div className="grid grid-cols-1 xl:grid-cols-[400px_1fr] gap-3 items-start">
        {/* ── Assumptions: on wide screens the column stays in view (its own scroll) while the results scroll ── */}
        <div className="space-y-3 xl:sticky xl:top-[calc(var(--topbar-height)+0.5rem)] xl:max-h-[calc(100vh-var(--topbar-height)-var(--dock-h,0px)-1rem)] xl:overflow-y-auto xl:pr-1 xl:pb-3">
          <div role="tablist" aria-label="Deal input sections" className="workspace-controls flex flex-wrap gap-1 sticky top-16 xl:top-0 z-20 bg-bg py-2" data-workspace-tabs>
            {[['deal','Deal'],['financing','Financing'],['plan','Plan & exit'],['diligence','Diligence']].map(([id,label])=><button key={id} role="tab" aria-selected={section===id} onClick={()=>setSection(id)} className={cn('px-3 py-1.5 rounded border text-xs',section===id?'border-bloomberg text-bloomberg':'border-border text-text-secondary')}>{label}</button>)}
          </div>
          <div hidden={section!=='deal'} className="space-y-3">
          <Card title="Target · reported base">
            <div className="grid grid-cols-2 gap-2">
              <NumField label={`Revenue (${ccy}${unit === 1e6 ? 'm' : ''})`} kind={amtKind} value={inputs.revenue} onChange={(v) => set({ revenue: v })} />
              <NumField label={`EBITDA (${ccy}${unit === 1e6 ? 'm' : ''})`} kind={amtKind} value={inputs.ebitda} onChange={(v) => set({ ebitda: v })} />
              <NumField label="Existing debt (refinanced)" kind={amtKind} value={inputs.debt} onChange={(v) => set({ debt: v ?? 0 })} />
              <NumField label="Existing cash" kind={amtKind} value={inputs.cash} onChange={(v) => set({ cash: v ?? 0 })} />
            </div>
          </Card>
          <Card title="Entry & fees">
            <div className="grid grid-cols-2 gap-2">
              <NumField label="Entry EV / EBITDA" kind="x" value={inputs.entry_multiple} onChange={(v) => set({ entry_multiple: v })} />
              <NumField label="Transaction fees (% EV)" kind="pct" value={inputs.transaction_fee_pct} onChange={(v) => set({ transaction_fee_pct: v ?? 0 })} />
              <NumField label="Financing fees (% debt)" kind="pct" value={inputs.financing_fee_pct} onChange={(v) => set({ financing_fee_pct: v ?? 0 })} />
              <NumField label="Minimum cash" kind={amtKind} value={inputs.min_cash} onChange={(v) => set({ min_cash: v ?? 0 })} />
              <NumField label="Rollover equity" kind={amtKind} value={inputs.rollover_equity} onChange={(v) => set({ rollover_equity: v ?? 0 })} hint="Management / seller equity rolled into the deal" />
            </div>
          </Card>
          </div><div hidden={section!=='financing'}>
          <Card title="Financing" right={
            <select onChange={(e) => { if (e.target.value) setInputs((p) => p && ({ ...p, tranches: [...p.tranches, { ...NEW_TRANCHE[e.target.value], name: `${NEW_TRANCHE[e.target.value].name} ${p.tranches.length+1}` }] })); e.target.value = ''; }}
              className="text-[11px] rounded-md border border-border bg-bg/40 px-1.5 py-0.5" defaultValue="">
              <option value="">+ Add tranche</option>{Object.entries(KIND_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>}>
            <div className="grid grid-cols-2 gap-2 mb-2">
              <NumField label="Base rate (SOFR / SONIA / €STR)" kind="pct" value={inputs.base_rate} onChange={(v) => set({ base_rate: v ?? 0 })} />
              <label className="block"><span className="block text-[10.5px] text-text-tertiary mb-0.5">Interest on</span>
                <select value={inputs.interest_on} onChange={(e) => set({ interest_on: e.target.value })} className="w-full rounded-md border border-border bg-bg/40 px-2 py-1 text-xs">
                  <option value="average">Average balance (iterated)</option><option value="opening">Opening balance</option></select></label>
            </div>
            <div className="space-y-2">
              {inputs.tranches.map((t, i) => (
                <div key={i} className="p-2 rounded-lg border border-border-subtle bg-bg/30">
                  <div className="flex items-center gap-2 mb-1.5">
                    <input value={t.name} onChange={(e) => setTr(i, { name: e.target.value })} className="flex-1 min-w-0 bg-transparent text-xs font-medium text-text-primary outline-none" />
                    <span className="text-[10px] text-text-tertiary">{KIND_LABEL[t.kind] ?? t.kind}</span>
                    <button onClick={() => setInputs((p) => p && ({ ...p, tranches: p.tranches.filter((_, j) => j !== i) }))} className="text-text-tertiary hover:text-red" title="Remove"><Trash2 className="w-3.5 h-3.5" /></button>
                  </div>
                  <div className="grid grid-cols-4 gap-1.5">
                    <NumField label="× EBITDA" kind="x" value={t.multiple} onChange={(v) => setTr(i, { multiple: v ?? 0 })} />
                    {t.floating ? <NumField label="Spread" kind="pct" value={t.spread} onChange={(v) => setTr(i, { spread: v ?? 0 })} />
                      : <NumField label="Coupon" kind="pct" value={t.coupon} onChange={(v) => setTr(i, { coupon: v ?? 0 })} />}
                    <NumField label="Amort / yr" kind="pct" value={t.amort_pct} onChange={(v) => setTr(i, { amort_pct: v ?? 0 })} />
                    <NumField label="Tenor (yrs)" kind="int" value={t.tenor} onChange={(v) => setTr(i, { tenor: v ?? 7 })} />
                  </div>
                  <div className="flex gap-3 mt-1.5 text-[10.5px] text-text-secondary">
                    <label className="inline-flex items-center gap-1"><input type="checkbox" checked={!!t.floating} onChange={(e) => setTr(i, { floating: e.target.checked })} />Floating</label>
                    <label className="inline-flex items-center gap-1"><input type="checkbox" checked={!!t.sweep} onChange={(e) => setTr(i, { sweep: e.target.checked })} />Cash sweep</label>
                    {t.kind === 'mezz' && <label className="inline-flex items-center gap-1"><input type="checkbox" checked={t.pik !== false} onChange={(e) => setTr(i, { pik: e.target.checked })} />PIK</label>}
                  </div>
                </div>))}
            </div>
            <div className="grid grid-cols-3 gap-2 mt-2">
              <NumField label="Revolver size" kind={amtKind} value={inputs.revolver?.commitment} onChange={(v) => set({ revolver: { ...inputs.revolver, commitment: v ?? 0 } })} />
              <NumField label="Revolver spread" kind="pct" value={inputs.revolver?.spread} onChange={(v) => set({ revolver: { ...inputs.revolver, spread: v ?? 0 } })} />
              <NumField label="Sweep share" kind="pct" value={inputs.sweep_pct} onChange={(v) => set({ sweep_pct: v ?? 1 })} />
            </div>
          </Card>
          </div><div hidden={section!=='plan'} className="space-y-3">
          <Card title="Operating plan" right={
            <select value={n} onChange={(e) => set({ years: Number(e.target.value), exit_year: Math.min(Number(inputs.exit_year), Number(e.target.value)) })} className="text-[11px] rounded-md border border-border bg-bg/40 px-1.5 py-0.5">
              {[5, 6, 7, 8, 9, 10].map((y) => <option key={y} value={y}>{y} years</option>)}</select>}>
            {(['revenue_growth', 'ebitda_margin'] as const).map((k) => (
              <div key={k} className="mb-2">
                <div className="text-[10.5px] text-text-tertiary mb-0.5">{k === 'revenue_growth' ? 'Revenue growth by year' : 'EBITDA margin by year'}</div>
                <div className="grid gap-1" style={{ gridTemplateColumns: `repeat(${Math.min(n, 7)}, minmax(0, 1fr))` }}>
                  {asPath(inputs[k], n).map((v, i) => (
                    <NumField key={i} label={`Y${i + 1}`} kind="pct" value={v} onChange={(x) => { const p = asPath(inputs[k], n); p[i] = x ?? 0; set({ [k]: p }); }} />))}
                </div>
              </div>))}
            <div className="grid grid-cols-3 gap-2">
              <NumField label="D&A (% rev)" kind="pct" value={asPath(inputs.dna_pct, n)[0]} onChange={(v) => set({ dna_pct: v ?? 0 })} />
              <NumField label="Capex (% rev)" kind="pct" value={asPath(inputs.capex_pct, n)[0]} onChange={(v) => set({ capex_pct: v ?? 0 })} />
              <NumField label="NWC (% Δ rev)" kind="pct" value={asPath(inputs.nwc_pct, n)[0]} onChange={(v) => set({ nwc_pct: v ?? 0 })} />
              <NumField label="Tax rate" kind="pct" value={inputs.tax_rate} onChange={(v) => set({ tax_rate: v ?? 0 })} />
              <NumField label="Interest cap (% EBITDA)" kind="pct" value={inputs.interest_cap_pct} onChange={(v) => set({ interest_cap_pct: v })} hint="Leave empty for no cap" />
            </div>
          </Card>
          <Card title="Cases">
            {(['upside', 'downside'] as const).map((c) => (
              <div key={c} className="grid grid-cols-4 gap-1.5 mb-1.5 items-end">
                <span className="text-[11px] font-medium capitalize text-text-secondary pb-1.5">{c}</span>
                <NumField label="Growth ±" kind="pct" value={inputs.cases?.[c]?.growth} onChange={(v) => set({ cases: { ...inputs.cases, [c]: { ...inputs.cases?.[c], growth: v ?? 0 } } })} />
                <NumField label="Margin ±" kind="pct" value={inputs.cases?.[c]?.margin} onChange={(v) => set({ cases: { ...inputs.cases, [c]: { ...inputs.cases?.[c], margin: v ?? 0 } } })} />
                <NumField label="Exit mult ±" kind="x" value={inputs.cases?.[c]?.exit_multiple} onChange={(v) => set({ cases: { ...inputs.cases, [c]: { ...inputs.cases?.[c], exit_multiple: v ?? 0 } } })} />
              </div>))}
            <div className="grid grid-cols-3 gap-1.5">
              {(['base', 'upside', 'downside'] as const).map((c) => (
                <NumField key={c} label={`Weight · ${c}`} kind="pct" value={inputs.case_weights?.[c]} onChange={(v) => set({ case_weights: { ...inputs.case_weights, [c]: v ?? 0 } })} />))}
            </div>
          </Card>
          <Card title="Exit & returns">
            <div className="grid grid-cols-3 gap-2">
              <NumField label="Exit year" kind="int" value={inputs.exit_year} onChange={(v) => set({ exit_year: Math.max(1, Math.min(n, Math.round(v ?? 5))) })} />
              <NumField label="Exit EV / EBITDA" kind="x" value={inputs.exit_multiple ?? inputs.entry_multiple} onChange={(v) => set({ exit_multiple: v })} />
              <NumField label="Exit fees" kind="pct" value={inputs.exit_fee_pct} onChange={(v) => set({ exit_fee_pct: v ?? 0 })} />
              <NumField label="MIP (% of gain)" kind="pct" value={inputs.mip_pct} onChange={(v) => set({ mip_pct: v ?? 0 })} hint="Management incentive plan" />
              <NumField label="Hurdle IRR" kind="pct" value={inputs.hurdle_irr} onChange={(v) => set({ hurdle_irr: v ?? 0.2 })} />
            </div>
          </Card>
          </div>
          <div hidden={section!=='diligence'}><DealDevelopment inputs={inputs} set={set} unit={unit} ccy={ccy}/></div>
        </div>

        {/* ── Results ── */}
        <div className="space-y-3 min-w-0">
          <MacroBackdrop currency={inputs.currency} />
          {!base || !res ? <div className="p-6 text-xs text-text-tertiary">{busy ? 'Running the model…' : 'Adjust the inputs to run the model.'}</div> : <Results res={res} unit={unit} ccy={ccy} hurdle={hurdle} busy={busy} inputs={inputs} />}
          <Comparables inputs={inputs} industry={market?.industry} onUse={set} />
          {sources && (
            <Card title="Where the assumptions come from">
              <dl className="grid grid-cols-1 gap-1.5 text-[11px]">{Object.entries(sources).map(([k, v]) => (
                <div key={k} className="grid grid-cols-[90px_1fr] gap-2"><dt className="capitalize text-text-tertiary">{k}</dt><dd className="text-text-secondary">{v}</dd></div>))}</dl>
            </Card>)}
        </div>
      </div>
    </div>
  );
}

/** Schedule lines shown in the operating table (all numeric). */
type NumericYearKey = 'revenue' | 'ebitda' | 'margin' | 'capex' | 'cash_interest' | 'tax' | 'fcf' | 'debt' | 'net_leverage' | 'interest_cover' | 'fcf_to_debt';
function Results({ res, unit, ccy, hurdle, busy, inputs }: { res: LboResult; unit: number; ccy: string; hurdle: number; busy: boolean; inputs: Inputs }) {
  const b = res.cases.base;
  const m = unit === 1e6 ? 'm' : '';
  const me = res.max_entry;
  const sch: LboYear[] = b.schedule;
  const H = b.exit_year;
  const theme = useChartTheme();
  const bridgeRows = useMemo(() => [
    ['EBITDA growth', b.bridge.ebitda_growth], ['Multiple', b.bridge.multiple], ['Debt paydown / cash', b.bridge.deleveraging],
    ['Fees and costs', b.bridge.fees_and_costs], ['Management (MIP)', b.bridge.mip]] as [string, number][], [b]);

  const bridgeOption = useMemo<EChartsCoreOption>(() => {
    const ax = axisStyle(theme);
    const items = [...bridgeRows, ['Total gain', b.bridge.total] as [string, number]];
    return {
      grid: { left: 8, right: 56, top: 8, bottom: 18, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${amt(Number(v ?? 0), ccy, unit)}${m}` },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: (v: number) => amt(v, ccy, unit), color: theme.mutedText, fontSize: 10 } },
      yAxis: { ...ax, type: 'category', inverse: true, data: items.map(([lab]) => lab), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        type: 'bar',
        barMaxWidth: 15,
        data: items.map(([lab, v]) => ({
          value: Number(fixedDp(v, 1)),
          itemStyle: {
            borderRadius: v >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
            color: lab === 'Total gain' ? theme.accent : v >= 0 ? alpha(theme.green, 0.82) : alpha(theme.red, 0.82),
          },
        })),
        label: { show: true, position: 'right', formatter: (p: { value?: unknown }) => amt(Number(p.value ?? 0), ccy, unit), fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.borderStrong }, label: { show: false }, data: [{ xAxis: 0 }] },
      }],
    };
  }, [b.bridge.total, bridgeRows, ccy, m, theme, unit]);

  const debtOption = useMemo<EChartsCoreOption>(() => {
    const pts = [{ year: 0, debt: b.debt_raised, net_leverage: b.entry.net_leverage_close }, ...sch];
    const ax = axisStyle(theme);
    return {
      grid: { left: 48, right: 42, top: 28, bottom: 24 },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis' },
      xAxis: { ...ax, type: 'category', data: pts.map((x) => (x.year === 0 ? 'Close' : `Y${x.year}`)), splitLine: { show: false } },
      yAxis: [
        { ...ax, type: 'value', axisLabel: { formatter: (v: number) => amt(v, ccy, unit), color: theme.mutedText, fontSize: 10 } },
        { ...ax, type: 'value', axisLabel: { formatter: '{value}x', color: theme.mutedText, fontSize: 10 }, splitLine: { show: false } },
      ],
      series: [
        {
          name: `Total Debt (${ccy}${m})`,
          type: 'bar',
          barMaxWidth: 26,
          data: pts.map((x) => ({
            value: Number(fixedDp(x.debt, 1)),
            itemStyle: { borderRadius: [4, 4, 0, 0], color: x.year > H ? alpha(theme.accent, 0.35) : alpha(theme.accent, 0.82) },
          })),
        },
        {
          name: 'Net Leverage (x)',
          type: 'line',
          yAxisIndex: 1,
          smooth: 0.2,
          symbolSize: 6,
          lineStyle: { width: 2.2, color: theme.series[0] },
          itemStyle: { color: theme.series[0] },
          data: pts.map((x) => (x.net_leverage != null ? Number(fixedDp(x.net_leverage, 2)) : null)),
        },
      ],
    };
  }, [H, b.debt_raised, b.entry.net_leverage_close, ccy, m, sch, theme, unit]);
  return (
    <div className={cn('space-y-3 transition-opacity', busy && 'opacity-70')}>
      <UnderwritingResults res={res} unit={unit} ccy={ccy}/>
      {b.warnings?.length > 0 && <div className="p-2.5 rounded-lg border border-amber/40 bg-amber/5 text-[11.5px] text-amber space-y-0.5">{b.warnings.map((w: string) => <div key={w}>⚠ {w}</div>)}</div>}
      {b.returns?.irr_note && <div role="note" className="p-2.5 rounded-lg border border-red/40 bg-red/5 text-[11.5px] text-red">{b.returns.irr_note}</div>}
      {b.returns?.timing && <div className="text-[10.5px] text-text-tertiary">Cash-flow timing: {b.returns.timing}</div>}
      {b.calculation_checks && <div className="text-[11px] text-text-secondary border border-border rounded-lg p-2.5">
        Calculation checks: interest {b.calculation_checks.interest_converged ? 'converged' : 'requires review'} ·
        {b.calculation_checks.funded_through_exit ? ' funded through exit' : ' funding shortfall before exit; hurdle not cleared'}.
        Scenario weights are assumptions. IRR of weighted cash flows: {pct(res.weighted.expected_cashflow_irr)}.
      </div>}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Kpi label="Sponsor IRR · base" value={pct(b.returns.sponsor_irr)} tone={irrTone(b.returns.sponsor_irr, hurdle)} sub={`hurdle ${pct(hurdle, 0)} · exit year ${H}`} />
        <Kpi label="Money multiple" value={xx(b.returns.moic)} sub={`${ccy} ${amt(b.returns.sponsor_proceeds, ccy, unit)}${m} back on ${amt(b.sponsor_equity, ccy, unit)}${m}`} />
        <Kpi label="Scenario-average IRR" value={pct(res.weighted.irr)} tone={irrTone(res.weighted.irr, hurdle)} sub={`MOIC ${xx(res.weighted.moic)}`} />
        <Kpi label={`Max price at ${pct(hurdle, 0)} IRR`} value={me?.multiple ? xx(me?.multiple, 1) : '—'}
          sub={me?.price_per_share ? `${fixedDp(me?.price_per_share, 2)} / share (${spct(me?.premium_to_price, 0)} vs today)` : me?.note ?? `EV ${amt(me?.ev, ccy, unit)}${m}`} />
        <Kpi label="Equity cheque" value={`${amt(b.sponsor_equity, ccy, unit)}${m}`} sub={`${pct(b.entry.equity_pct, 0)} of the total cost`} />
        <Kpi label="Closing leverage" value={xx(b.entry.leverage_close, 1)} sub={`net ${xx(b.entry.net_leverage_close, 1)} EBITDA`} />
        <Kpi label="EBITDA cushion" value={res.cushion.to_covenant_breach != null ? pct(res.cushion.to_covenant_breach, 0) : '> 95%'}
          sub={`to a covenant breach · ${res.cushion.to_liquidity_gap != null ? pct(res.cushion.to_liquidity_gap, 0) : '> 95%'} to running out of cash`} />
        <Kpi label="Exit equity" value={`${amt(b.exit.equity_net, ccy, unit)}${m}`} sub={`EV ${amt(b.exit.ev, ccy, unit)}${m} at ${xx(b.exit.multiple, 1)}`} />
      </div>

      <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">
        <Card title="Cases">
          <div className="workspace-table-scroll" tabIndex={0} role="group" aria-label="Scrollable data table"><table className="w-full text-[11.5px] tabular-nums">
            <thead><tr className="text-text-tertiary text-left"><th className="font-normal" /><th className="font-normal text-right">IRR</th><th className="font-normal text-right">MOIC</th>
              <th className="font-normal text-right">Exit EBITDA</th><th className="font-normal text-right">Exit EV</th><th className="font-normal text-right">Net lev. at exit</th></tr></thead>
            <tbody>{(['upside', 'base', 'downside'] as const).map((c) => { const r = res.cases[c]; const ex = r.schedule[r.exit_year - 1]; return (
              <tr key={c} className="border-t border-border-subtle"><td className="py-1 capitalize text-text-secondary">{c} <span className="text-text-tertiary">· {pct(res.weighted.weights?.[c], 0)}</span></td>
                <td className={cn('text-right font-semibold', irrTone(r.returns.sponsor_irr, hurdle))}>{pct(r.returns.sponsor_irr)}</td><td className="text-right">{xx(r.returns.moic)}</td>
                <td className="text-right">{amt(r.exit.ebitda, ccy, unit)}</td><td className="text-right">{amt(r.exit.ev, ccy, unit)}</td><td className="text-right">{xx(ex.net_leverage, 1)}</td></tr>); })}</tbody>
          </table></div>
        </Card>
        <Card title="Value creation (equity gain)" right={<span className="text-[11px] text-text-tertiary">{ccy}{m}</span>}>
          <EChart height={195} ariaLabel="LBO equity value creation bridge" option={bridgeOption} />
        </Card>
      </div>

      <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3">
        <Card title="Sources & uses" right={<span className="text-[11px] text-text-tertiary">{ccy}{m}</span>}>
          <div className="grid grid-cols-2 gap-4 text-[11.5px] tabular-nums">
            <div>{Object.entries(b.sources).filter(([, v]) => (v as number) > 0).map(([k, v]) => (
              <div key={k} className="flex justify-between py-0.5"><span className="text-text-secondary">{k}</span><span>{amt(v as number, ccy, unit)} <span className="text-text-tertiary">{xx((v as number) / b.entry.ebitda, 1)}</span></span></div>))}
              <div className="flex justify-between py-0.5 border-t border-border-subtle font-semibold"><span>Total</span><span>{amt(b.total_uses, ccy, unit)}</span></div></div>
            <div>{Object.entries(b.uses).filter(([, v]) => Math.abs(v as number) > 0).map(([k, v]) => (
              <div key={k} className="flex justify-between py-0.5"><span className="text-text-secondary">{k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())}</span><span>{amt(v as number, ccy, unit)}</span></div>))}
              <div className="flex justify-between py-0.5 border-t border-border-subtle font-semibold"><span>Total</span><span>{amt(b.total_uses, ccy, unit)}</span></div></div>
          </div>
        </Card>
        <Card title="Debt paydown" right={<span className="text-[11px] text-text-tertiary">total debt · net leverage</span>}>
          <EChart height={195} ariaLabel="LBO debt paydown and net leverage trajectory" option={debtOption} />
        </Card>
      </div>

      <Card title="Operating model, credit and covenants" right={<span className="text-[11px] text-text-tertiary">{ccy}{m} · base case</span>}>
        <div className="overflow-x-auto">
          <table className="w-full text-[11px] tabular-nums">
            <thead><tr className="text-text-tertiary"><th className="text-left font-normal" />{sch.map((x) => <th key={x.year} className={cn('text-right font-normal px-1', x.year === H && 'text-bloomberg')}>Y{x.year}{x.year === H ? ' · exit' : ''}</th>)}</tr></thead>
            <tbody>
              {([['Revenue', 'revenue', 'amt'], ['EBITDA', 'ebitda', 'amt'], ['Margin', 'margin', 'pct'], ['Capex', 'capex', 'amt'], ['Cash interest', 'cash_interest', 'amt'],
                ['Tax', 'tax', 'amt'], ['Levered FCF', 'fcf', 'amt'], ['Debt repaid', null, 'repaid'], ['Total debt', 'debt', 'amt'], ['Net debt / EBITDA', 'net_leverage', 'x'],
                ['EBITDA / cash interest', 'interest_cover', 'x'], ['FCF / debt', 'fcf_to_debt', 'pct']] as [string, NumericYearKey | null, string][]).map(([lab, k, f]) => (
                <tr key={lab} className="border-t border-border-subtle"><td className="py-1 pr-2 text-text-secondary whitespace-nowrap">{lab}</td>
                  {sch.map((x) => <td key={x.year} className="text-right px-1">{f === 'repaid' ? amt(x.mandatory + x.sweep, ccy, unit) : f === 'pct' ? pct(x[k!]) : f === 'x' ? xx(x[k!], 1) : amt(x[k!], ccy, unit)}</td>)}</tr>))}
              <tr className="border-t border-border-subtle"><td className="py-1 pr-2 text-text-secondary">Covenants</td>
                {b.covenants.map((c) => <td key={c.year} className="text-right px-1">{c.leverage_ok && c.cover_ok ? <span className="text-green">pass</span> : <span className="text-red font-semibold">breach</span>}
                  <div className="text-[10px] text-text-tertiary">≤ {xx(c.max_net_leverage, 2)}</div></td>)}</tr>
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="IRR sensitivities" right={<span className="text-[11px] text-text-tertiary">green clears the {pct(hurdle, 0)} hurdle</span>}>
        <div className="grid grid-cols-1 2xl:grid-cols-3 gap-4">
          <IrrGrid g={res.sensitivity.entry_exit} hurdle={hurdle} colFmt={(v) => xx(v, 1)} rowFmt={(v) => xx(v, 1)} />
          <IrrGrid g={res.sensitivity.leverage_growth} hurdle={hurdle} colFmt={(v) => spct(v, 0)} rowFmt={(v) => xx(v, 2)} />
          <IrrGrid g={res.sensitivity.year_exit} hurdle={hurdle} colFmt={(v) => xx(v, 1)} rowFmt={(v) => `Y${v}`} />
        </div>
      </Card>
      <div className="text-[10.5px] text-text-tertiary">Modelled returns are analysis — never a fund track record. {inputs.symbol ? '' : 'Illustrative inputs.'}</div>
    </div>
  );
}
