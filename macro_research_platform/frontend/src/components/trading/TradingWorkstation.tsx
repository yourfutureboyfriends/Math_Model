/**
 * Trading Workstation — one connected surface for research → approval → execution, built on the order management
 * system (api/oms). Watchlist → linked chart(s) → order ticket → orders & executions → positions → risk & operations,
 * plus a separate historical replay. The account and execution mode stay visible; local simulation, broker paper and
 * replay are labelled everywhere; live execution is disabled. Research, approval (risk, four-eyes) and execution (PM)
 * keep their own permissions — the server enforces them; buttons only mirror them.
 * Backend: /api/v1/oms/*, /api/v1/orders*, /api/v1/risk/pretrade, /api/v1/blotter, /api/v1/portfolio/positions,
 * /api/v1/governance, /api/v1/replay*.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Loader2, RefreshCw, RotateCcw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { useStickyState } from '@/lib/stickyState';
import { currentFund } from '@/lib/fund';
import { useAuth } from '@/context/AuthContext.lib';
import { type OrderLevel, PriceChart } from '@/components/ui/PriceChart';
import { ReplayPanel } from './ReplayPanel';
import { EmsToolsPanel } from './EmsToolsPanel';
import { CsvButton } from '@/components/ui/CsvButton';
import { useConfirm } from '@/components/ui/useConfirm';
import type { BlotterSummary, GovernanceOverview, InstrumentInfo, ModeRow, OmsEvent, OmsExecution, OmsOrder, OmsStatus, OrderRow, PositionRow, PretradeCheck } from '@/types/oms';
import {
  type Capabilities, MODE_LABEL, ORDER_TYPES, STATE_LABEL, STATE_TONE, type Ticket, emptyTicket, estNotional, needsLimit, needsStop, termChanges,
  ticketBody, ticketErrors,
} from './orderTicket.lib';

const px = (v?: number | null, dp = 2) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { minimumFractionDigits: dp, maximumFractionDigits: Math.max(dp, 4) }));
/** A price picked on the chart, on a cent grid (sub-cent above 1 is not quotable for most equities). Tick size is not
 * known per instrument here, so the server's tick check stays authoritative. */
const chartPrice = (p: number) => String(Math.round(p * (p >= 1 ? 100 : 10000)) / (p >= 1 ? 100 : 10000));
const money = (v?: number | null) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: 0 }));
const input = 'bg-surface-2 border border-border px-2 py-1 text-xs font-mono focus:outline-none focus:border-bloomberg';
const card = 'bg-surface-1 border border-border';
const head = 'px-3 py-1.5 text-2xs text-text-tertiary uppercase tracking-wider border-b border-border flex items-center gap-2';

type BlotterView = 'all' | 'working' | 'unsettled' | 'executions' | 'rejected';
type BottomTab = 'orders' | 'executions' | 'positions' | 'risk' | 'ems' | 'replay';
interface Layout { charts: 1 | 2 | 4; linkSymbols: boolean; linkCrosshair: boolean; sideWidth: number; bottomHeight: number }
const DEFAULT_LAYOUT: Layout = { charts: 1, linkSymbols: true, linkCrosshair: false, sideWidth: 360, bottomHeight: 360 };

function useOmsStatus() {
  const [st, setSt] = useState<OmsStatus | null>(null);
  const [gov, setGov] = useState<GovernanceOverview | null>(null);
  const load = useCallback(() => {
    apiCall('/api/v1/oms/status').then((j) => setSt(j as OmsStatus)).catch((e: Error) => setSt({ error: (e as Error).message }));
    apiCall('/api/v1/governance').then((j) => setGov(j as GovernanceOverview)).catch(() => setGov(null));
  }, []);
  useEffect(() => { load(); const id = setInterval(load, 20000); return () => clearInterval(id); }, [load]);
  return { st, gov, reload: load };
}

import { takeOrderSymbol } from '@/lib/openOrderTicket';

export function TradingWorkstation() {
  const { user } = useAuth();
  const role = user?.role ?? '';
  const canApprove = role === 'risk' || role === 'admin';
  const canExecute = role === 'pm' || role === 'admin';
  const [layout, setLayout] = useStickyState<Layout>('trading.layout', DEFAULT_LAYOUT);
  const L = { ...DEFAULT_LAYOUT, ...layout };
  const [watch, setWatch] = useStickyState<string[]>('trading.watchlist', ['SPY', 'AAPL', 'MSFT', 'VOD.L']);
  const [selected, setSelected] = useStickyState<string>('trading.symbol', 'SPY');
  const [slots, setSlots] = useStickyState<string[]>('trading.slots', ['SPY', 'QQQ', 'IWM', 'TLT']);
  useEffect(() => {
    const symbol = takeOrderSymbol();
    if (!symbol) return;
    setSelected(symbol);
    setTicket(emptyTicket(symbol));
    setSlots([symbol, ...slots.slice(1)]);
  }, [setSelected, setSlots, slots]);
  const [add, setAdd] = useState('');
  const [tab, setTab] = useStickyState<BottomTab>('trading.tab', 'orders');
  const { st, gov, reload: reloadStatus } = useOmsStatus();
  const [mode, setMode] = useStickyState<string>('trading.mode', 'local_simulation');
  const [ticket, setTicket] = useState<Ticket>(() => emptyTicket(selected));
  const [orders, setOrders] = useState<OrderRow[]>([]);
  const [panelRevision, setPanelRevision] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [msg, setMsg] = useState<{ text: string; tone: string } | null>(null);
  const [amend, setAmend] = useState<{ id: number; before: OrderRow; after: Record<string, unknown> } | null>(null);
  const [confirmExec, setConfirmExec] = useState<OrderRow | null>(null);
  const [linkRange, setLinkRange] = useState<{ start: string; end: string; src: string } | null>(null);
  const [linkHover, setLinkHover] = useState<{ t: string; src: string } | null>(null);

  const loadOrders = useCallback(async () => {
    setRefreshing(true);
    try { setOrders(((await apiCall('/api/v1/orders')) as { orders?: OrderRow[] }).orders ?? []); } catch (e) { setMsg({ text: (e as Error).message, tone: 'text-red' }); }
    finally { setRefreshing(false); }
  }, []);
  useEffect(() => { loadOrders(); const id = setInterval(loadOrders, 15000); return () => clearInterval(id); }, [loadOrders]);

  const select = (s: string) => {
    const sym = s.trim().toUpperCase();
    if (!sym) return;
    setSelected(sym);
    setTicket(t => t.symbol === sym ? t : emptyTicket(sym));
    setMsg(null);
    if (L.linkSymbols) setSlots([sym, ...slots.slice(1)]);
  };

  useEffect(() => { if (st?.modes && !st.modes[mode]) setMode('local_simulation'); }, [st, mode, setMode]);
  const modeRow = st?.modes?.[mode];
  const caps: Capabilities | null = modeRow?.capabilities ?? null;
  const live = st?.live_execution;
  const halt = gov?.halt;
  const unsettled = st?.counts?.unsettled ?? 0;

  // order levels on the chart: the draft ticket (movable) + this symbol's open orders from the canonical state
  const levels: OrderLevel[] = useMemo(() => {
    const out: OrderLevel[] = [];
    const lim = Number(ticket.limit_price), stp = Number(ticket.stop_price);
    if (ticket.symbol === selected) {
      if (needsLimit(ticket.order_type) && lim > 0) out.push({ id: 'draft:limit', price: lim, label: `Draft ${ticket.side} limit`, kind: 'draft', movable: true });
      if (needsStop(ticket.order_type) && stp > 0) out.push({ id: 'draft:stop', price: stp, label: `Draft ${ticket.side} stop`, kind: 'draft', movable: true });
      if (Number(ticket.take_profit) > 0) out.push({ id: 'draft:tp', price: Number(ticket.take_profit), label: 'Draft target', kind: 'draft', movable: true });
      if (Number(ticket.stop_loss) > 0) out.push({ id: 'draft:sl', price: Number(ticket.stop_loss), label: 'Draft stop-loss', kind: 'draft', movable: true });
    }
    for (const o of orders) {
      if (String(o.symbol).toUpperCase() !== selected) continue;
      const oms = o.oms;
      const open = ['Proposed', 'Under Review', 'Approved'].includes(o.state) && (!oms || oms.terminal);
      const working = oms && !oms.terminal;
      const pxv = o.limit_price ?? o.stop_price;
      if (pxv && (open || working)) {
        out.push({ id: `order:${o.id}`, price: pxv, label: `#${o.id} ${o.side} ${o.order_type}${working ? ` · ${STATE_LABEL[oms.state] ?? oms.state}` : ` · ${o.state}`}`,
          kind: working ? (oms.state === 'submission_unknown' ? 'uncertain' : 'working') : 'draft', movable: open });
      }
    }
    return out;
  }, [ticket, selected, orders]);

  const onLevelMove = (id: string, price: number) => {
    const p = chartPrice(price);
    if (id === 'draft:limit') setTicket((t) => ({ ...t, limit_price: p }));
    else if (id === 'draft:stop') setTicket((t) => ({ ...t, stop_price: p }));
    else if (id === 'draft:tp') setTicket((t) => ({ ...t, take_profit: p }));
    else if (id === 'draft:sl') setTicket((t) => ({ ...t, stop_loss: p }));
    else if (id.startsWith('order:')) {
      const o = orders.find((x) => x.id === Number(id.slice(6)));
      if (!o) return;
      const key = o.limit_price != null ? 'limit_price' : 'stop_price';
      setAmend({ id: o.id, before: o, after: { [key]: Number(p) } });
      return;
    }
    setMsg({ text: `Draft ${id.slice(6)} moved to ${p} — not sent; submit the ticket to record it.`, tone: 'text-amber' });
  };

  const submitTicket = async () => {
    const errs = ticketErrors(ticket, caps, 1);
    if (errs.length) { setMsg({ text: errs.join(' · '), tone: 'text-red' }); return; }
    try {
      const j = (await apiCall('/api/v1/orders', 'POST', ticketBody(ticket))) as { order: { id: number }; pretrade: PretradeCheck };
      setMsg({ text: `Order #${j.order.id} recorded for approval — pre-trade ${j.pretrade.decision}${j.pretrade.reasons?.length ? ': ' + j.pretrade.reasons.join('; ') : ''}`,
        tone: j.pretrade.decision === 'BLOCK' ? 'text-red' : j.pretrade.decision === 'WARN' ? 'text-amber' : 'text-green' });
      loadOrders();
    } catch (e) { setMsg({ text: (e as Error).message, tone: 'text-red' }); }
  };

  const act = async (label: string, url: string, body?: unknown) => {
    try {
      const j = (await apiCall(url, 'POST', body ?? {})) as { oms?: OmsOrder; order?: { state?: string } };
      const s = j.oms?.state ?? j.order?.state;
      setMsg({ text: `${label}: ${s ? (STATE_LABEL[s] ?? s) : 'done'}${j.oms?.reason ? ` — ${j.oms.reason}` : ''}`, tone: s === 'submission_unknown' ? 'text-red' : 'text-green' });
    } catch (e) { setMsg({ text: `${label}: ${(e as Error).message}`, tone: 'text-red' }); }
    loadOrders(); reloadStatus();
  };

  const applyAmend = async () => {
    if (!amend) return;
    try {
      const j = (await apiCall(`/api/v1/orders/${amend.id}`, 'PATCH', amend.after)) as { approval_invalidated?: boolean };
      setMsg({ text: `Order #${amend.id} amended${j.approval_invalidated ? ' — approval invalidated, needs four-eyes again' : ''}`, tone: 'text-amber' });
    } catch (e) { setMsg({ text: (e as Error).message, tone: 'text-red' }); }
    setAmend(null); loadOrders();
  };

  // splitter: drag or arrow keys resize the side column
  const drag = useRef<{ x: number; w: number } | null>(null);
  const layoutRef = useRef(L);
  layoutRef.current = L;
  const setLayoutRef = useRef(setLayout);
  setLayoutRef.current = setLayout;
  useEffect(() => {
    const mv = (e: MouseEvent) => { if (drag.current) setLayoutRef.current({ ...layoutRef.current, sideWidth: Math.max(280, Math.min(640, drag.current.w - (e.clientX - drag.current.x))) }); };
    const up = () => { drag.current = null; };
    window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
    return () => { window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up); };
  }, []);

  const chartSymbols = L.charts === 1 ? [selected] : (L.linkSymbols ? [selected, ...slots.slice(1)] : slots).slice(0, L.charts);
  const chartHeight = L.charts === 1 ? 380 : 220;

  return (
    <div className="space-y-2" aria-label="Trading workstation">
      {/* status strip: fund, mode, account, live disabled, halts, uncertain orders */}
      <div className={cn(card, 'px-3 py-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-2xs')} role="status" aria-live="polite">
        <span><span className="text-text-tertiary">Fund</span> <span className="font-mono">{currentFund()}</span></span>
        <label className="flex items-center gap-1"><span className="text-text-tertiary">Execution mode</span>
          <select aria-label="Execution mode" value={mode} onChange={(e) => setMode(e.target.value)} className={cn(input, 'py-0.5')}>
            <option value="local_simulation">Local simulation</option>
            <option value="broker_paper" disabled={st?.modes?.broker_paper?.available === false}>Broker paper{st?.modes?.broker_paper?.available === false ? ' (unavailable)' : ''}</option>
            {st?.modes?.fixture_broker && <option value="fixture_broker">Test fixture broker</option>}
          </select></label>
        <span className={cn('px-1.5 py-0.5 font-mono border', mode === 'local_simulation' ? 'border-amber/50 text-amber' : mode === 'fixture_broker' ? 'border-red/50 text-red' : 'border-blue/50 text-blue')}>{MODE_LABEL[mode] ?? mode}</span>
        <span><span className="text-text-tertiary">Account</span> <span className="font-mono">{modeRow?.verification?.account ?? (mode === 'broker_paper' ? 'not verified' : 'LOCAL-SIM')}</span></span>
        <span><span className="text-text-tertiary">Live execution</span> <span className="text-red font-mono">{live ?? 'disabled'}</span></span>
        {modeRow?.available === false && <span className="text-red">{modeRow.reason}</span>}
        {halt && <span className="text-red inline-flex items-center gap-1"><AlertTriangle className="w-3 h-3" />Halted ({halt.kind}): {halt.reason}</span>}
        {unsettled > 0 && <span className="text-red inline-flex items-center gap-1"><AlertTriangle className="w-3 h-3" />{unsettled} order(s) with uncertain submission — reconciling</span>}
        {st?.error && <span className="text-amber">OMS status unavailable: {st.error}</span>}
        <span className="w-full lg:w-auto lg:ml-auto flex flex-wrap items-center gap-1">
          <span className="text-text-tertiary">Charts</span>
          {([1, 2, 4] as const).map((k) => (
            <button type="button" key={k} aria-pressed={L.charts === k} onClick={() => setLayout({ ...L, charts: k })}
              className={cn('px-1.5 border', L.charts === k ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>{k}</button>))}
          <label className="flex items-center gap-1 ml-2"><input type="checkbox" checked={L.linkSymbols} onChange={(e) => setLayout({ ...L, linkSymbols: e.target.checked })} />link symbol</label>
          <label className="flex items-center gap-1"><input type="checkbox" checked={L.linkCrosshair} onChange={(e) => setLayout({ ...L, linkCrosshair: e.target.checked })} />link crosshair &amp; time range</label>
          <button type="button" onClick={() => setLayout(DEFAULT_LAYOUT)} className="inline-flex items-center gap-1 px-1.5 border border-border text-text-secondary ml-2" title="Reset layout">
            <RotateCcw className="w-3 h-3" />reset layout</button>
        </span>
      </div>

      <div className="flex flex-col lg:flex-row gap-2 items-stretch">
        {/* watchlist */}
        <nav className={cn(card, 'lg:w-32 shrink-0')} aria-label="Watchlist">
          <div className={head}>Watchlist</div>
          <ul className="text-xs">
            {watch.map((s) => (
              <li key={s} className="flex items-center group">
                <button type="button" onClick={() => select(s)} aria-current={s === selected ? 'true' : undefined}
                  className={cn('flex-1 text-left px-3 py-1 font-mono', s === selected ? 'text-bloomberg bg-bloomberg/10' : 'text-text-secondary hover:text-text-primary')}>{s}</button>
                <button type="button" aria-label={`Remove ${s}`} onClick={() => setWatch(watch.filter((x) => x !== s))}
                  className="px-1 text-text-tertiary opacity-0 group-hover:opacity-100 focus:opacity-100">×</button>
              </li>))}
          </ul>
          <form className="p-2 border-t border-border" onSubmit={(e) => { e.preventDefault(); const s = add.trim().toUpperCase(); if (s && !watch.includes(s)) setWatch([...watch, s]); if (s) select(s); setAdd(''); }}>
            <input aria-label="Add ticker to watchlist" placeholder="Add ticker" value={add} onChange={(e) => setAdd(e.target.value)} className={cn(input, 'w-full')} />
          </form>
        </nav>

        {/* charts */}
        <section className={cn(card, 'flex-1 min-w-0 p-2')} aria-label="Charts">
          <div className={cn('grid gap-2', L.charts === 1 ? 'grid-cols-1' : 'grid-cols-1 xl:grid-cols-2')}>
            {chartSymbols.map((s, i) => (
              <div key={`${i}-${s}`} className={cn(L.charts > 1 && 'border border-border-subtle p-1')}>
                {L.charts > 1 && (
                  <div className="flex items-center gap-1 mb-1 text-2xs">
                    <input aria-label={`Chart ${i + 1} symbol`} defaultValue={s} disabled={L.linkSymbols && i === 0}
                      onKeyDown={(e) => { if (e.key === 'Enter') { const v = (e.target as HTMLInputElement).value.toUpperCase(); const n = [...slots]; n[i] = v; setSlots(n); if (i === 0) select(v); } }}
                      className={cn(input, 'w-24 py-0.5')} />
                    <span className="text-text-tertiary">{i === 0 ? 'linked to the ticket' : L.linkSymbols ? 'own symbol (Enter to change)' : ''}</span>
                  </div>)}
                <PriceChart symbol={s} height={chartHeight} settingsKey={`ws.${i}`}
                  link={L.linkCrosshair && L.charts > 1 ? { id: `c${i}`, range: linkRange, hover: linkHover,
                    onRange: (start, end) => setLinkRange({ start, end, src: `c${i}` }),
                    onHover: (t) => setLinkHover(t ? { t, src: `c${i}` } : null) } : undefined}
                  orderLevels={s === selected ? levels : []} onLevelMove={s === selected ? onLevelMove : undefined}
                  onPricePick={s === selected ? (p) => setTicket((t) => ({ ...t, limit_price: chartPrice(p),
                    order_type: t.order_type === 'market' ? 'limit' : t.order_type })) : undefined} />
              </div>))}
          </div>
        </section>

        {/* splitter */}
        <div role="separator" aria-orientation="vertical" aria-label="Resize order ticket" tabIndex={0} aria-valuenow={L.sideWidth} aria-valuemin={280} aria-valuemax={640}
          onMouseDown={(e) => { drag.current = { x: e.clientX, w: L.sideWidth }; }}
          onKeyDown={(e) => { if (e.key === 'ArrowLeft') setLayout({ ...L, sideWidth: Math.min(640, L.sideWidth + 20) }); if (e.key === 'ArrowRight') setLayout({ ...L, sideWidth: Math.max(280, L.sideWidth - 20) }); }}
          className="hidden lg:block w-1.5 cursor-col-resize bg-border-subtle hover:bg-bloomberg/40 focus:bg-bloomberg/60 shrink-0" />

        {/* ticket */}
        <div style={{ ['--ws-side' as string]: `${L.sideWidth}px` }} className="shrink-0 w-full lg:w-[var(--ws-side)]">
          <OrderTicket ticket={ticket} setTicket={setTicket} mode={mode} caps={caps} modeRow={modeRow} onSubmit={submitTicket} msg={msg} />
        </div>
      </div>

      {/* bottom: orders / executions / positions / risk & ops / replay */}
      <div className={cn(card, 'resize-y overflow-auto')} style={{ height: L.bottomHeight, minHeight: 200 }}
        onMouseUp={(e) => { const h = (e.currentTarget as HTMLDivElement).offsetHeight; if (Math.abs(h - L.bottomHeight) > 4) setLayout({ ...L, bottomHeight: h }); }}>
        <div className="flex border-b border-border text-xs sticky top-0 bg-surface-1 z-10" role="tablist" aria-label="Trading views">
          {(['orders', 'executions', 'positions', 'risk', 'ems', 'replay'] as BottomTab[]).map((k) => (
            <button type="button" role="tab" aria-selected={tab === k} key={k} onClick={() => setTab(k)}
              className={cn('px-3 py-1.5', tab === k ? 'text-bloomberg border-b border-bloomberg' : 'text-text-secondary hover:text-text-primary')}>
              {k === 'orders' ? 'Orders' : k === 'executions' ? 'Executions' : k === 'positions' ? 'Positions & account' : k === 'risk' ? 'Risk & operations' : k === 'ems' ? 'EMS / Algo / TCA' : 'Replay (simulated)'}
            </button>))}
          <button type="button" onClick={() => { loadOrders(); reloadStatus(); setPanelRevision(r => r + 1); }} aria-label="Refresh" className="ml-auto px-2 text-text-tertiary">
            {refreshing ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}</button>
        </div>
        <div role="tabpanel" className="p-2">
          {tab === 'orders' && <OrdersView orders={orders} canApprove={canApprove} canExecute={canExecute} user={user?.username} mode={mode} act={act}
            onExecute={(o) => setConfirmExec(o)} />}
          {tab === 'executions' && <ExecutionsView revision={panelRevision} onSelect={select} />}
          {tab === 'positions' && <PositionsView key={panelRevision} onSelect={select} />}
          {tab === 'risk' && <RiskOpsView st={st} gov={gov} act={act} />}
          {tab === 'ems' && <EmsToolsPanel symbol={selected} />}
          {tab === 'replay' && <ReplayPanel symbol={selected} />}
        </div>
      </div>

      {amend && (
        <Dialog title={`Amend order #${amend.id}`} onCancel={() => setAmend(null)} onConfirm={applyAmend} confirm="Apply amendment">
          <table className="text-xs w-full"><thead><tr className="text-text-tertiary"><th className="text-left">Term</th><th className="text-right">Before</th><th className="text-right">After</th></tr></thead>
            <tbody>{termChanges(amend.before as unknown as Record<string, unknown>, amend.after).map(([k, a, b]) => (
              <tr key={k}><td>{k}</td><td className="text-right font-mono">{String(a ?? '—')}</td><td className="text-right font-mono text-bloomberg">{String(b ?? '—')}</td></tr>))}</tbody></table>
          {amend.before.state === 'Approved' && <p className="text-amber text-2xs mt-2">This order is approved: changing its terms invalidates the approval (four-eyes again).</p>}
        </Dialog>)}
      {confirmExec && (
        <Dialog title={`Submit order #${confirmExec.id}`} onCancel={() => setConfirmExec(null)} confirm={`Submit via ${MODE_LABEL[mode] ?? mode}`}
          onConfirm={() => { const o = confirmExec; setConfirmExec(null); act(`Order #${o.id}`, `/api/v1/orders/${o.id}/execute`, { mode }); }}>
          <div className="text-xs space-y-1 font-mono">
            <div>{confirmExec.side} {confirmExec.quantity} {confirmExec.symbol} · {confirmExec.order_type.replace('_', '-')}{confirmExec.limit_price ? ` @ ${confirmExec.limit_price}` : ''}{confirmExec.stop_price ? ` (stop ${confirmExec.stop_price})` : ''} · {confirmExec.tif}</div>
            {(confirmExec.take_profit || confirmExec.stop_loss) && <div>bracket: target {confirmExec.take_profit ?? '—'} / stop-loss {confirmExec.stop_loss ?? '—'} (application-managed)</div>}
            <div>book {confirmExec.book} · mode {MODE_LABEL[mode] ?? mode} · account {modeRow?.verification?.account ?? 'verified at submission'}</div>
          </div>
          <p className="text-2xs text-text-tertiary mt-2">Risk, quote, collar and permissions are re-checked at submission. A stop order triggers at its stop but does not guarantee that price.</p>
        </Dialog>)}
    </div>
  );
}

export function Dialog({ title, children, onCancel, onConfirm, confirm }: { title: string; children: React.ReactNode; onCancel: () => void; onConfirm: () => void; confirm: string }) {
  // Modal: initial focus on Cancel (the safe choice for an order action), Tab cycles inside, Esc cancels, and focus returns
  // to the control that opened it.
  const box = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    cancelRef.current?.focus();
    return () => { opener?.focus?.(); };
  }, []);
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); onCancel(); return; }
    if (e.key !== 'Tab' || !box.current) return;
    const f = [...box.current.querySelectorAll<HTMLElement>('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')].filter((x) => !x.hasAttribute('disabled'));
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center" role="dialog" aria-modal="true" aria-label={title} onKeyDown={onKey}>
      <div ref={box} className="bg-surface-1 border border-border p-4 w-[28rem] max-w-[95vw]">
        <div className="text-sm mb-2">{title}</div>
        {children}
        <div className="flex justify-end gap-2 mt-3">
          <button type="button" ref={cancelRef} onClick={onCancel} className="px-3 py-1 text-xs border border-border focus-visible:ring-2 focus-visible:ring-bloomberg">Cancel</button>
          <button type="button" onClick={onConfirm} className="px-3 py-1 text-xs border border-bloomberg text-bloomberg focus-visible:ring-2 focus-visible:ring-bloomberg">{confirm}</button>
        </div>
      </div>
    </div>
  );
}

function OrderTicket({ ticket, setTicket, mode, caps, modeRow, onSubmit, msg }: {
  ticket: Ticket; setTicket: (f: (t: Ticket) => Ticket) => void; mode: string; caps: Capabilities | null; modeRow?: ModeRow; onSubmit: () => void;
  msg: { text: string; tone: string } | null;
}) {
  const [info, setInfo] = useState<InstrumentInfo | { error: string } | null>(null);
  const [check, setCheck] = useState<PretradeCheck | null>(null);
  const [checking, setChecking] = useState(false);
  useEffect(() => {
    if (!ticket.symbol) return;
    let off = false;
    setInfo(null); setCheck(null);
    apiCall(`/api/v1/oms/instrument/${encodeURIComponent(ticket.symbol)}?mode=${mode}`).then((j) => { if (!off) setInfo(j as InstrumentInfo); }).catch((e) => { if (!off) setInfo({ error: (e as Error).message }); });
    return () => { off = true; };
  }, [ticket.symbol, mode]);
  const ii = info && !('error' in info) ? info : null;
  const q = ii?.quote;
  const rules = ii?.rules ?? null;
  const inc = rules?.available ? (rules.quantity_increment ?? ii?.instrument.quantity_increment) : ii?.instrument.quantity_increment;
  const support = ii?.execution_support[mode];
  const errs = ticketErrors(ticket, caps, inc, rules);
  const notional = estNotional(ticket, q?.last);
  const up = (p: Partial<Ticket>) => setTicket((t) => ({ ...t, ...p }));
  const runCheck = async () => {
    setChecking(true);
    try {
      const signed = (ticket.side === 'BUY' ? 1 : -1) * Number(ticket.quantity);
      setCheck((await apiCall('/api/v1/risk/pretrade', 'POST', { symbol: ticket.symbol, quantity: signed, book: ticket.book })) as PretradeCheck);
    } catch (e) { setCheck({ decision: 'ERROR', reasons: [(e as Error).message] }); }
    finally { setChecking(false); }
  };
  const bracketOk = !!caps?.bracket;
  const field = (label: string, el: React.ReactNode, hint?: string) => (
    <label className="block"><span className="text-2xs text-text-tertiary">{label}{hint ? <span className="ml-1 normal-case">({hint})</span> : null}</span>{el}</label>);
  return (
    <form className={cn(card, 'p-3 space-y-2 text-xs')} aria-label="Order ticket" onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
      <div className="flex items-center"><span className="text-2xs text-text-tertiary uppercase tracking-wider">Order ticket</span>
        <span className={cn('ml-auto text-2xs font-mono', mode === 'local_simulation' ? 'text-amber' : 'text-blue')}>{MODE_LABEL[mode] ?? mode}</span></div>
      <div className="grid grid-cols-2 gap-2">
        {field('Instrument', <input aria-label="Ticket symbol" value={ticket.symbol} readOnly className={cn(input, 'w-full')} />, 'from the watchlist / chart')}
        {field('Book', <input aria-label="Ticket book" value={ticket.book} onChange={(e) => up({ book: e.target.value })} className={cn(input, 'w-full')} />)}
      </div>
      {/* instrument + quote */}
      <div className="p-2 bg-surface-2 border border-border-subtle text-2xs space-y-0.5 font-mono" aria-live="polite">
        {!info ? <span className="text-text-tertiary">Loading instrument…</span> : !ii ? <span className="text-amber">{'error' in info ? info.error : ''}</span> : (<>
          <div>{ii.instrument.asset_class} · {ii.instrument.currency} (quoted in {ii.instrument.quote_unit}) · ×{ii.instrument.multiplier}
            {' '}· lot {ii.instrument.quantity_increment ?? 'unknown'} · tick {ii.instrument.tick_size ?? 'unknown'}</div>
          <div className="text-text-tertiary">identity: {ii.instrument.identity_basis}</div>
          <div className={rules?.available ? 'text-text-tertiary' : 'text-red'}>{rules?.available
            ? `increments: qty ${rules.quantity_increment ?? '—'} (min ${rules.min_quantity ?? '—'}) · tick ${rules.tick_at_last ?? rules.price_increment ?? '—'} at the last price · ${rules.source}`
            : `increments unavailable: ${rules?.reason ?? 'unknown'} — submission will be refused`}</div>
          <div>last {px(q?.last)} · bid {px(q?.bid)} · ask {px(q?.ask)} · spread {q?.spread_bps != null ? `${fixedDp(q.spread_bps, 1)} bp` : '—'}</div>
          <div className={cn(q?.status === 'live' ? 'text-green' : q?.status === 'unavailable' || q?.status === 'stale' ? 'text-red' : 'text-amber')}>
            quote {q?.status}{q?.age_seconds != null ? ` · ${Math.round(q.age_seconds)} s old` : ''}{q?.session ? ` · ${q.session}` : ''} · {q?.source} · {q?.entitlement}</div>
          {mode === 'local_simulation' && <div className="text-text-tertiary">simulation fills against the last daily close + modelled costs, not this quote</div>}
          <div className={support === 'supported' ? 'text-green' : 'text-red'}>{support === 'supported' ? `executable in ${MODE_LABEL[mode] ?? mode}` : support}</div>
        </>)}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div role="radiogroup" aria-label="Side" className="flex">
          {(['BUY', 'SELL'] as const).map((s) => (
            <button type="button" role="radio" aria-checked={ticket.side === s} key={s} onClick={() => up({ side: s })}
              className={cn('flex-1 py-1 border', ticket.side === s ? (s === 'BUY' ? 'border-green text-green bg-green/10' : 'border-red text-red bg-red/10') : 'border-border text-text-secondary')}>{s}</button>))}
        </div>
        <input aria-label="Ticket quantity" inputMode="decimal" placeholder="Quantity" value={ticket.quantity} onChange={(e) => up({ quantity: e.target.value })} className={input} />
      </div>
      <div className="grid grid-cols-2 gap-2">
        {field('Order type', <select aria-label="Order type" value={ticket.order_type} onChange={(e) => up({ order_type: e.target.value as Ticket['order_type'] })} className={cn(input, 'w-full')}>
          {ORDER_TYPES.map((t) => <option key={t} value={t} disabled={!!caps?.order_types && !caps.order_types.includes(t)}>
            {t.replace('_', '-')}{caps?.order_types && !caps.order_types.includes(t) ? ' (not supported)' : ''}</option>)}</select>)}
        {field('Time in force', <select aria-label="Time in force" value={ticket.tif} onChange={(e) => up({ tif: e.target.value as Ticket['tif'] })} className={cn(input, 'w-full')}>
          <option value="day">Day</option><option value="gtc">Good till cancelled</option></select>)}
        {(ticket.order_type === 'twap' || ticket.order_type === 'vwap') && <p className="col-span-2 text-xs text-amber">Alpaca Elite limit instruction · broker default regular-session window. Paper accepts the instruction but does not simulate the execution schedule.</p>}
        {needsLimit(ticket.order_type) && field('Limit price', <input aria-label="Limit price" inputMode="decimal" value={ticket.limit_price} onChange={(e) => up({ limit_price: e.target.value })} className={cn(input, 'w-full')} />)}
        {needsStop(ticket.order_type) && field('Stop price', <input aria-label="Stop price" inputMode="decimal" value={ticket.stop_price} onChange={(e) => up({ stop_price: e.target.value })} className={cn(input, 'w-full')} />, 'triggers; not a guaranteed fill price')}
        {field('Session', <select aria-label="Trading session" value="regular" disabled className={cn(input, 'w-full')}><option value="regular">Regular hours</option></select>, 'extended hours not supported')}
      </div>
      <fieldset className="border border-border-subtle p-2" disabled={!bracketOk}>
        <legend className="text-2xs text-text-tertiary px-1">Bracket (OCO) {bracketOk ? `— ${caps?.bracket}-managed protection` : `— unavailable: ${caps?.bracket_reason ?? 'not supported by this mode'}`}</legend>
        <div className="grid grid-cols-2 gap-2">
          <input aria-label="Take-profit price" placeholder="Take-profit" value={ticket.take_profit} onChange={(e) => up({ take_profit: e.target.value })} className={input} />
          <input aria-label="Stop-loss price" placeholder="Stop-loss" value={ticket.stop_loss} onChange={(e) => up({ stop_loss: e.target.value })} className={input} />
        </div>
        {bracketOk && <p className="text-2xs text-text-tertiary mt-1">Exits are created by the application when the entry fills and are sized to the filled quantity; they are not held at a broker.</p>}
      </fieldset>
      <input aria-label="Ticket thesis" placeholder="Thesis (optional)" value={ticket.thesis} onChange={(e) => up({ thesis: e.target.value })} className={cn(input, 'w-full')} />
      <div className="grid grid-cols-2 gap-1 text-2xs font-mono">
        <span className="text-text-tertiary">Est. notional</span><span className="text-right">{money(notional.value)} {ii?.instrument.quote_unit ?? ''} <span className="text-text-tertiary">{notional.basis}</span></span>
        <span className="text-text-tertiary">Buying power</span><span className="text-right">{modeRow?.verification?.buying_power ? `${money(Number(modeRow.verification.buying_power))} (${modeRow.verification.buying_power_source})` : 'not supplied by this mode'}</span>
        <span className="text-text-tertiary">Costs</span><span className="text-right text-text-tertiary">modelled at submission; broker fees as reported</span>
      </div>
      <div className="flex items-center gap-2">
        <button type="button" onClick={runCheck} disabled={checking || !Number(ticket.quantity)} className="px-2 py-1 border border-border text-text-secondary disabled:opacity-40">
          {checking ? 'Checking…' : 'Pre-trade check'}</button>
        {check && <span className={cn('text-2xs', check.decision === 'PASS' ? 'text-green' : check.decision === 'WARN' ? 'text-amber' : 'text-red')}>{check.decision}{check.reasons?.length ? `: ${check.reasons.join('; ')}` : ''}</span>}
      </div>
      {errs.length > 0 && <ul className="text-2xs text-amber list-disc pl-4" aria-live="polite">{errs.map((e) => <li key={e}>{e}</li>)}</ul>}
      <button type="submit" disabled={errs.length > 0} className="w-full py-1.5 border border-bloomberg text-bloomberg hover:bg-bloomberg/10 disabled:opacity-40">Submit for approval</button>
      <p className="text-2xs text-text-tertiary">Recorded as Proposed: a different user (risk) approves; the PM submits it from Orders. Nothing is sent from this button.</p>
      {msg && <div className={cn('text-2xs', msg.tone)} role="status">{msg.text}</div>}
    </form>
  );
}

function OrdersView({ orders, canApprove, canExecute, user, act, onExecute }: {
  orders: OrderRow[]; canApprove: boolean; canExecute: boolean; user?: string; mode: string; act: (l: string, u: string, b?: unknown) => void; onExecute: (o: OrderRow) => void;
}) {
  const [orderSymbol, setOrderSymbol] = useState('');
  const [book, setBook] = useState('');
  const [view, setView] = useStickyState<BlotterView>('trading.blotterView', 'all');
  const [open, setOpen] = useState<number | null>(null);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const rows = orders.filter((o) => {
    if (orderSymbol.trim() && o.symbol !== orderSymbol.trim().toUpperCase()) return false;
    if (book && o.book !== book) return false;
    const s = o.oms?.state;
    if (view === 'working') return s && ['acknowledged', 'partially_filled', 'cancel_pending'].includes(s);
    if (view === 'unsettled') return s && ['submitting', 'submission_unknown'].includes(s);
    if (view === 'executions') return (o.oms?.filled_qty ?? 0) > 0;
    if (view === 'rejected') return s === 'rejected' || o.state === 'Rejected';
    return true;
  });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1 text-2xs" role="group" aria-label="Order filter">
        <label>Symbol <input className={input} placeholder="All symbols" value={orderSymbol} onChange={e => setOrderSymbol(e.target.value)} /></label>
        <label>Book <select className={input} value={book} onChange={e => setBook(e.target.value)}>
          <option value="">All books</option>{Array.from(new Set(orders.map(o => o.book))).sort().map(b => <option key={b}>{b}</option>)}
        </select></label>
        {(['all', 'working', 'unsettled', 'executions', 'rejected'] as BlotterView[]).map((v) => (
          <button type="button" key={v} aria-pressed={view === v} onClick={() => setView(v)}
            className={cn('px-2 py-0.5 border', view === v ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>
            {v === 'unsettled' ? 'uncertain / submitting' : v === 'executions' ? 'with fills' : v === 'rejected' ? 'rejected / closed' : v}</button>))}
      </div>
      {rows.length === 0 ? <div className="text-xs text-text-tertiary p-2">No orders in this view.</div> : (
        <div className="overflow-x-auto"><table className="w-full text-xs">
          <thead><tr className="text-2xs text-text-tertiary text-left">
            <th className="px-2 py-1">#</th><th>Order</th><th>Terms</th><th title="The research idea's approval workflow">Workflow (idea)</th><th title="The order management system's state for the latest attempt">Execution (OMS)</th><th className="text-right">Filled</th><th className="text-right">Avg</th><th>Mode</th><th className="text-right px-2">Actions</th></tr></thead>
          <tbody>
            {rows.map((o) => {
              const m = o.oms;
              const approvable = ['Proposed', 'Under Review'].includes(o.state);
              const executable = o.state === 'Approved' && (!m || (m.terminal && !m.filled_qty));
              const cancellable = m && ['acknowledged', 'partially_filled'].includes(m.state);
              return (
                <tr key={o.id} className={cn('border-t border-border-subtle align-top', m?.state === 'submission_unknown' && 'bg-red/5')}>
                  <td className="px-2 py-1 font-mono text-text-tertiary"><button type="button" onClick={() => setOpen(open === o.id ? null : o.id)} aria-expanded={open === o.id} className="underline">#{o.id}</button></td>
                  <td><span className={o.side === 'BUY' ? 'text-green' : 'text-red'}>{o.side}</span> <span className="font-mono">{o.quantity} {o.symbol}</span><span className="text-text-tertiary"> · {o.book}</span></td>
                  <td className="font-mono text-2xs">{o.order_type}{o.limit_price ? ` L${o.limit_price}` : ''}{o.stop_price ? ` S${o.stop_price}` : ''} · {o.tif}{(o.take_profit || o.stop_loss) ? ` · TP ${o.take_profit ?? '—'} / SL ${o.stop_loss ?? '—'}` : ''}</td>
                  <td className="text-2xs">{o.state}{o.approved_by ? ` · ${o.approved_by}` : ''}</td>
                  <td className={cn('text-2xs', (m ? STATE_TONE[m.state] : undefined) ?? 'text-text-tertiary')}>{m ? `${execLabel(m)}${m.reason ? ` — ${m.reason}` : ''}` : '—'}</td>
                  <td className="text-right font-mono">{m ? `${m.filled_qty}/${m.quantity}` : '—'}</td>
                  <td className="text-right font-mono">{px(m?.avg_fill_price)}</td>
                  <td className="text-2xs font-mono">{m ? (MODE_LABEL[m.execution_mode] ?? m.execution_mode) : ''}</td>
                  <td className="text-right px-2 whitespace-nowrap space-x-1">
                    {approvable && canApprove && (<>
                      <input aria-label={`Note for order ${o.id}`} placeholder="note" value={notes[o.id] ?? ''} onChange={(e) => setNotes({ ...notes, [o.id]: e.target.value })} className={cn(input, 'w-20 py-0')} />
                      <button type="button" disabled={o.created_by === user} title={o.created_by === user ? 'Four-eyes: you created this order' : undefined}
                        onClick={() => act(`Order #${o.id} approve`, `/api/v1/orders/${o.id}/approve`, { note: notes[o.id] || null })} className="px-1.5 border border-green/50 text-green disabled:opacity-40">Approve</button>
                      <button type="button" onClick={() => act(`Order #${o.id} reject`, `/api/v1/orders/${o.id}/reject`, { note: notes[o.id] || 'rejected' })} className="px-1.5 border border-red/50 text-red">Reject</button></>)}
                    {approvable && !canApprove && <span className="text-2xs text-text-tertiary">awaiting risk</span>}
                    {executable && canExecute && <button type="button" onClick={() => onExecute(o)} className="px-1.5 border border-bloomberg text-bloomberg">Submit…</button>}
                    {executable && !canExecute && <span className="text-2xs text-text-tertiary">awaiting PM</span>}
                    {cancellable && canExecute && <button type="button" onClick={() => act(`OMS #${m.id} cancel`, `/api/v1/oms/orders/${m.id}/cancel`)} className="px-1.5 border border-amber/50 text-amber">Request cancel</button>}
                    {m && !m.terminal && <button type="button" onClick={() => act(`OMS #${m.id} reconcile`, `/api/v1/oms/reconcile?oms_id=${m.id}`)} className="px-1.5 border border-border text-text-secondary">Reconcile</button>}
                  </td>
                </tr>);
            })}
          </tbody></table></div>)}
      <ProtectionOrders canExecute={canExecute} act={act} />
      {open != null && <OrderHistory key={open} order={rows.find((o) => o.id === open)} />}
    </div>
  );
}

/** OMS state in words; a terminal order with a remainder says so (never "filled" while quantity remains). */
function execLabel(m: OmsOrder): string {
  const rem = m.quantity - m.filled_qty;
  if (m.terminal && m.filled_qty > 0 && rem > 1e-9) return `partially filled ${m.filled_qty}/${m.quantity} — remainder ${STATE_LABEL[m.state] ?? m.state}`;
  return STATE_LABEL[m.state] ?? m.state;
}

function ProtectionOrders({ canExecute, act }: { canExecute: boolean; act: (l: string, u: string, b?: unknown) => void }) {
  const [rows, setRows] = useState<OmsOrder[]>([]);
  useEffect(() => {
    const load = () => apiCall('/api/v1/oms/orders').then((j) => setRows(((j as { orders?: OmsOrder[] }).orders ?? []).filter((o) => o.parent_id != null))).catch(() => setRows([]));
    load(); const id = setInterval(load, 15000); return () => clearInterval(id);
  }, []);
  if (!rows.length) return null;
  return (
    <div className="border border-border-subtle" aria-label="Bracket exits">
      <div className="px-2 py-1 text-2xs text-text-tertiary uppercase">Bracket exits — application-managed (not held at a broker), sized to the entry's fills</div>
      <table className="w-full text-xs"><tbody>{rows.map((k) => (
        <tr key={k.id} className="border-t border-border-subtle">
          <td className="px-2 font-mono text-text-tertiary">OMS #{k.id} ← #{k.parent_id}</td><td>{k.role.replace('_', '-')}</td>
          <td><span className={k.side === 'BUY' ? 'text-green' : 'text-red'}>{k.side}</span> <span className="font-mono">{k.quantity} {k.symbol}</span></td>
          <td className="font-mono text-2xs">{k.order_type} {k.limit_price ?? k.stop_price}</td>
          <td className={cn('text-2xs', STATE_TONE[k.state] ?? '')}>{STATE_LABEL[k.state] ?? k.state}{k.reason ? ` — ${k.reason}` : ''}</td>
          <td className="text-right font-mono">{k.filled_qty}/{k.quantity}</td>
          <td className="text-right px-2">{!k.terminal && canExecute && <button type="button" onClick={() => act(`OMS #${k.id} cancel`, `/api/v1/oms/orders/${k.id}/cancel`)} className="px-1.5 border border-amber/50 text-amber">Request cancel</button>}</td>
        </tr>))}</tbody></table>
    </div>);
}

interface FixtureOrder { coid: string; broker_id: string; symbol: string; side: string; quantity: number; status: string; filled: number }

function FixtureControls({ act }: { act: (l: string, u: string, b?: unknown) => void }) {
  const [d, setD] = useState<{ orders: FixtureOrder[]; lose_next_response: boolean } | null>(null);
  const [px, setPx] = useState('100');
  const load = useCallback(() => { apiCall('/api/v1/oms/fixture').then((j) => setD(j as { orders: FixtureOrder[]; lose_next_response: boolean })).catch(() => setD(null)); }, []);
  useEffect(() => { load(); const id = setInterval(load, 5000); return () => clearInterval(id); }, [load]);
  const go = async (label: string, url: string, body: unknown) => { await act(label, url, body); load(); };
  return (
    <div className="border-2 border-red/60 p-2 space-y-1" aria-label="Test fixture broker controls">
      <div className="text-red font-mono text-2xs">TEST FIXTURE BROKER — acceptance controls (server started with OMS_FIXTURE_BROKER=1)</div>
      <label className="flex items-center gap-1 text-2xs"><input type="checkbox" checked={!!d?.lose_next_response}
        onChange={(e) => go('Fixture', '/api/v1/oms/fixture/control', { lose_next_response: e.target.checked })} />lose the next submission's response (→ submission unknown)</label>
      <label className="flex items-center gap-1 text-2xs">fill price <input aria-label="Fixture fill price" value={px} onChange={(e) => setPx(e.target.value)} className={cn(input, 'w-20 py-0')} /></label>
      {(d?.orders ?? []).map((o) => (
        <div key={o.coid} className="flex flex-wrap items-center gap-1 text-2xs font-mono">
          <span>{o.broker_id} {o.side} {o.quantity} {o.symbol} · {o.status} · filled {o.filled}</span>
          {o.filled < o.quantity && <button type="button" className="px-1 border border-border" onClick={() => go(`Fixture ${o.broker_id} fill`, `/api/v1/oms/fixture/orders/${o.coid}`, { quantity: Math.min(Math.ceil(o.quantity * 0.4), o.quantity - o.filled), price: Number(px) })}>fill 40%</button>}
          {o.filled < o.quantity && <button type="button" className="px-1 border border-border" onClick={() => go(`Fixture ${o.broker_id} fill`, `/api/v1/oms/fixture/orders/${o.coid}`, { quantity: o.quantity - o.filled, price: Number(px) })}>fill rest</button>}
          {o.status === 'pending_cancel' && <button type="button" className="px-1 border border-border" onClick={() => go(`Fixture ${o.broker_id} cancel`, `/api/v1/oms/fixture/orders/${o.coid}`, { status: 'canceled' })}>confirm cancel</button>}
        </div>))}
      <div className="text-2xs text-text-tertiary">The OMS sees these only through reconciliation (every 20 s, or Reconcile now).</div>
    </div>);
}

function OrderHistory({ order }: { order?: OrderRow }) {
  const [d, setD] = useState<{ order?: OmsOrder; events?: OmsEvent[]; executions?: OmsExecution[]; error?: string } | null>(null);
  const omsId = order?.oms?.id;
  useEffect(() => { setD(null); if (omsId) apiCall(`/api/v1/oms/orders/${omsId}`).then((j) => setD(j as { order: OmsOrder; events: OmsEvent[]; executions: OmsExecution[] })).catch((e) => setD({ error: (e as Error).message })); }, [omsId]);
  if (!order) return null;
  return (
    <div className="border border-border-subtle p-2 text-2xs space-y-1" aria-label={`History of order ${order.id}`}>
      <div className="text-text-tertiary uppercase">Approval history</div>
      {(order.state_history ?? []).map((h, i) => <div key={i} className="font-mono">{String(h.at).slice(0, 19)} · {h.state} · {h.by}{h.note ? ` — ${h.note}` : ''}</div>)}
      {!omsId ? <div className="text-text-tertiary">Not submitted.</div> : !d ? <Loader2 className="w-3 h-3 animate-spin" /> : d.error || !d.order ? <div className="text-amber">{d.error ?? 'not found'}</div> : (<>
        <div className="text-text-tertiary uppercase mt-1">Execution (client id {d.order.client_order_id}; broker id {d.order.broker_order_id ?? '—'}; raw status {d.order.broker_status ?? '—'})</div>
        {(d.events ?? []).map((e) => <div key={e.id} className="font-mono">{String(e.ts).slice(0, 23)} · {e.kind}{e.from_state !== e.to_state ? ` ${e.from_state ?? ''} → ${e.to_state}` : ''}{e.detail?.reason ? ` — ${e.detail.reason}` : ''}</div>)}
        <div className="text-text-tertiary uppercase mt-1">Executions</div>
        {!d.executions?.length ? <div className="text-text-tertiary">none</div> : d.executions.map((x) => (
          <div key={x.id} className="font-mono">{x.kind} {x.exec_id}: {x.quantity} @ {px(x.price, 4)} · fees {x.fees ?? '—'} ({x.fee_source}) · trade #{x.trade_id}</div>))}
      </>)}
    </div>
  );
}

export function ExecutionsView({ revision, onSelect }: { revision: number; onSelect: (symbol: string) => void }) {
  const [symbol, setSymbol] = useState('');
  const [side, setSide] = useState('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [cursors, setCursors] = useState<number[]>([]);
  const [reload, setReload] = useState(0);
  const [page, setPage] = useState<{ executions: OmsExecution[]; next_before?: number | null } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setPage(null);
    setError('');
    const query = new URLSearchParams({ limit: '100' });
    if (symbol.trim()) query.set('symbol', symbol.trim().toUpperCase());
    if (side) query.set('side', side);
    if (start) query.set('start', start);
    if (end) query.set('end', end);
    if (cursors.length) query.set('before', String(cursors[cursors.length - 1]));
    const timer = setTimeout(async () => {
      try {
        const result = await apiCall<NonNullable<typeof page>>('/api/v1/oms/executions?' + query);
        if (!Array.isArray(result.executions)) throw new Error('Unexpected execution log response.');
        if (result.next_before === undefined && (symbol.trim() || side || start || end || cursors.length))
          throw new Error('Restart the terminal API to load searchable execution history.');
        if (active) setPage(result);
      } catch (e) { if (active) setError((e as Error).message); }
    }, 150);
    return () => { active = false; clearTimeout(timer); };
  }, [symbol, side, start, end, cursors, reload, revision]);
  const rows = page?.executions ?? [];
  return (<>
    <div className="flex flex-wrap items-center gap-2 mb-2 text-xs">
      <label>Symbol <input className={input} value={symbol} placeholder="All symbols" onChange={e => {setSymbol(e.target.value); setCursors([]);}} /></label>
      <label>Side <select className={input} value={side} onChange={e => {setSide(e.target.value); setCursors([]);}}>
        <option value="">Both</option><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label>
      <label>From (UTC) <input className={input} type="date" value={start} max={end || undefined} onChange={e => {setStart(e.target.value); setCursors([]);}} /></label>
      <label>Through (UTC) <input className={input} type="date" value={end} min={start || undefined} onChange={e => {setEnd(e.target.value); setCursors([]);}} /></label>
      <button onClick={() => {setCursors([]); setReload(n => n + 1);}}>Refresh executions</button>
      <button disabled={!cursors.length} onClick={() => setCursors(c => c.slice(0, -1))}>Newer</button>
      <button disabled={!page?.next_before} onClick={() => {if (page?.next_before) setCursors([...cursors, page.next_before]);}}>Older</button>
      {page && <span>Page {cursors.length + 1} · {rows.length} records</span>}
      {!!rows.length && <CsvButton filename="execution-log" label="Export page" getData={() => ({
        columns: ['Received','Execution time','Currency','Reference price','Corrects execution ID','Execution ID','OMS order ID','Trade ID','Kind','Symbol','Side','Book','Quantity','Price','Fees','Taxes','Fee source','Mode'],
        rows: rows.map(x => [x.received_at,x.exec_ts,x.currency,x.reference_price,x.corrects_exec_id,x.exec_id,x.order_id,x.trade_id,x.kind,x.symbol,x.side,x.book,x.quantity,x.price,x.fees,x.taxes,x.fee_source,x.execution_mode])
      })} />}
    </div>
    {error ? <p role="alert">{error}</p> : !page ? <Loader2 className="w-3 h-3 animate-spin" /> : !rows.length ? <p>No executions match this view.</p> :
    <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr className="text-2xs text-text-tertiary text-left">
      <th className="px-2">Received</th><th>Exec id</th><th>Kind</th><th>Order</th><th className="text-right">Qty</th><th className="text-right">Price</th><th className="text-right">Fees</th><th className="text-right">Taxes</th><th>Currency</th><th>Fee source</th><th>Mode</th></tr></thead>
      <tbody>{rows.map((x) => (
        <tr key={x.id} className="border-t border-border-subtle">
          <td className="px-2 font-mono text-text-tertiary">{String(x.received_at).slice(0, 19).replace('T', ' ')}</td>
          <td className="font-mono text-2xs">{x.exec_id}</td><td>{x.kind}</td>
          <td><span className={x.side === 'BUY' ? 'text-green' : 'text-red'}>{x.side}</span> {x.symbol && <button title="Select symbol in workstation" onClick={() => onSelect(x.symbol!)}>{x.symbol}</button>} · {x.book}</td>
          <td className="text-right font-mono">{x.quantity}</td><td className="text-right font-mono">{px(x.price, 4)}</td>
          <td className="text-right font-mono">{x.fees == null ? '—' : px(x.fees)}</td><td className="text-right font-mono">{px(x.taxes)}</td><td>{x.currency ?? '—'}</td><td className="text-2xs">{x.fee_source}</td>
          <td className="text-2xs font-mono">{MODE_LABEL[x.execution_mode ?? ''] ?? x.execution_mode}</td>
        </tr>))}</tbody></table></div>}</>);
}

function PositionsView({ onSelect }: { onSelect: (s: string) => void }) {
  const [pos, setPos] = useState<{ positions?: PositionRow[]; error?: string } | null>(null);
  const [bl, setBl] = useState<BlotterSummary | null>(null);
  useEffect(() => {
    apiCall('/api/v1/portfolio/positions').then((j) => setPos(j as { positions?: PositionRow[] })).catch((e) => setPos({ error: (e as Error).message }));
    apiCall('/api/v1/blotter?limit=1').then((j) => setBl(j as BlotterSummary)).catch(() => setBl(null));
  }, []);
  const rows = pos?.positions ?? [];
  const tot = bl?.totals;
  return (
    <div className="space-y-2 text-xs">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        {[['NAV (local estimate)', money(bl?.nav)], ['Cash (local estimate)', money(bl?.cash)], ['Realised P&L', money(bl?.realized_pnl)], ['Costs booked', money(bl?.commissions)],
          ['Unconverted fills', String(tot?.unconverted_rows ?? 0)]].map(([k, v]) => (
          <div key={k} className="p-2 bg-surface-2 border border-border-subtle"><div className="text-2xs text-text-tertiary">{k}</div><div className="font-mono">{v}</div></div>))}
      </div>
      <p className="text-2xs text-text-tertiary">Platform book values. Broker margin / buying power is separate and shown only when a broker supplies it.
        {tot?.unconverted_rows ? ` ${tot.unconverted_rows} fill(s) lack FX rates and are excluded from the totals.` : ''}</p>
      {pos?.error ? <div className="text-amber">{pos.error}</div> : !pos ? <Loader2 className="w-3 h-3 animate-spin" /> : (
        <div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr className="text-2xs text-text-tertiary text-left">
          <th className="px-2">Symbol</th><th>Book</th><th>Contract</th><th className="text-right">Qty</th><th className="text-right">Avg cost (unit)</th><th className="text-right">Price</th><th className="text-right">Value</th><th className="text-right">Unrealised</th></tr></thead>
          <tbody>{rows.map((p) => (
            <tr key={p.id} className="border-t border-border-subtle">
              <td className="px-2"><button type="button" onClick={() => onSelect(p.symbol)} className="font-mono underline">{p.symbol}</button></td><td>{p.book}</td>
              <td className="text-2xs font-mono text-text-tertiary">{p.broker_contract_id ? `conid ${p.broker_contract_id} · ${p.contract_exchange ?? '—'} · ${p.contract_currency ?? '—'}${p.broker_account ? ` · ${p.broker_account}` : ''}` : 'ticker only'}</td>
              <td className="text-right font-mono">{p.quantity}</td>
              <td className="text-right font-mono">{p.cost_basis_known === false ? <span className="text-amber" title="Broker supplied no cost basis">unknown</span> : px(p.avg_cost)}{p.price_unit ? <span className="text-text-tertiary"> {p.price_unit}</span> : null}</td>
              <td className="text-right font-mono">{p.price_available === false ? <span className="text-amber">no price</span> : px(p.current_price)}</td>
              <td className="text-right font-mono">{money(p.market_value)}</td>
              <td className={cn('text-right font-mono', (p.unrealized_pnl ?? 0) >= 0 ? 'text-green' : 'text-red')}>{p.unrealized_pnl == null ? '—' : money(p.unrealized_pnl)}</td>
            </tr>))}</tbody></table></div>)}
    </div>);
}

function RiskOpsView({ st, gov, act }: { st: OmsStatus | null; gov: GovernanceOverview | null; act: (l: string, u: string, b?: unknown) => void }) {
  const [book, setBook] = useState('Macro');
  const [confirmDialog, ask] = useConfirm();
  const [verified, setVerified] = useState<OmsStatus | null>(null);
  return (
    <div className="grid md:grid-cols-2 gap-3 text-xs">
      {confirmDialog}
      <div className="space-y-1">
        <div className="text-2xs text-text-tertiary uppercase">Execution modes</div>
        {st?.modes && Object.values(st.modes).map((m) => (
          <div key={m.mode} className="border border-border-subtle p-2">
            <div className="font-mono">{MODE_LABEL[m.mode] ?? m.mode} · {m.adapter ?? '—'} · <span className={m.available ? 'text-green' : m.available === false ? 'text-red' : 'text-amber'}>
              {m.available ? 'available' : m.available === false ? 'unavailable' : 'not verified'}</span></div>
            {m.reason && <div className="text-2xs text-text-tertiary">{m.reason}</div>}
            {m.capabilities && <div className="text-2xs text-text-tertiary">types {m.capabilities.order_types?.join(', ')} · TIF {m.capabilities.time_in_force?.join(', ')} · brackets {m.capabilities.bracket ?? 'none'}</div>}
            {(m.capabilities?.notes ?? []).map((n: string) => <div key={n} className="text-2xs text-text-tertiary">• {n}</div>)}
          </div>))}
        <div className="border border-border-subtle p-2"><span className="font-mono">READ-ONLY LIVE DATA</span> · IBKR positions, cash and reconciliation · order routing: none</div>
        <div className="border border-border-subtle p-2 text-red font-mono">LIVE EXECUTION · disabled in this build</div>
        {st?.modes?.fixture_broker && <FixtureControls act={act} />}
        <button type="button" className="px-2 py-0.5 border border-border text-text-secondary" onClick={() => apiCall('/api/v1/oms/status?verify=true').then((j) => setVerified(j as OmsStatus)).catch((e) => setVerified({ error: (e as Error).message }))}>
          Verify broker-paper account</button>
        {verified && <div className="text-2xs font-mono">{verified.error ?? JSON.stringify(verified.modes?.broker_paper?.verification ?? verified.modes?.broker_paper?.reason)}</div>}
      </div>
      <div className="space-y-2">
        <div className="text-2xs text-text-tertiary uppercase">Controls (separate actions)</div>
        <div className="border border-border-subtle p-2 space-y-1">
          <div><b>Halt new submissions</b> — {gov?.halt ? <span className="text-red">ACTIVE ({gov.halt.kind}): {gov.halt.reason}</span> : 'not halted'}.
            Managed in Fund Governance; a halt blocks new submissions and leaves working orders and positions as they are.</div>
        </div>
        <div className="border border-border-subtle p-2 space-y-1">
          <div><b>Request cancellation of working orders</b> — requests only; each order shows “cancel requested” until confirmed.</div>
          <button type="button" onClick={async () => { if (await ask({ title: 'Request cancellation of every working order?', body: 'Requests only: each order shows “cancel requested” until the broker confirms. Positions are not touched.', confirmLabel: 'Request cancel-all', danger: true })) act('Cancel-all', '/api/v1/oms/cancel-all'); }}
            className="px-2 py-0.5 border border-amber/50 text-amber">Request cancel-all</button>
        </div>
        <div className="border border-border-subtle p-2 space-y-1">
          <div><b>Flatten a book</b> — stages one closing order per position for approval; nothing executes automatically.</div>
          <div className="flex gap-1"><input aria-label="Book to flatten" value={book} onChange={(e) => setBook(e.target.value)} className={cn(input, 'w-28 py-0.5')} />
            <button type="button" onClick={async () => { if (await ask({ title: `Stage closing orders for every position in ${book}?`, body: 'Each closing order is recorded as Proposed and needs approval and an explicit submit. Nothing executes now.', confirmLabel: 'Stage flatten', danger: true })) act(`Flatten ${book}`, '/api/v1/oms/flatten/stage', { book }); }}
              className="px-2 py-0.5 border border-red/50 text-red">Stage flatten</button></div>
        </div>
        <div className="border border-border-subtle p-2">
          <div><b>Reconcile</b> — looks up every submitting / uncertain / working order with its adapter (also runs every 20 s and after restart).</div>
          <button type="button" onClick={() => act('Reconcile all', '/api/v1/oms/reconcile')} className="px-2 py-0.5 border border-border text-text-secondary">Reconcile now</button>
        </div>
      </div>
    </div>);
}
