import {EventDatasetSection} from '../macro/EventDatasetSection';
/**
 * Quant Lab — write strategy code and test it (in your browser), with every cost, walk-forward
 * optimisation, Monte Carlo sizing and a deep analysis; start from the institutional strategy library;
 * save and deploy to the paper traders (Portfolios → Quant Trader). Relative value (pairs, market
 * making) lives alongside. Reads /api/v1/quant/* (api/routers/quant.py).
 */
import { useCallback, useEffect, useState } from 'react';
import { useConfirm } from '@/components/ui/useConfirm';
import { ArrowLeftRight, BookOpen, CandlestickChart, Code2, FileCode2, FlaskConical, History, Library as LibraryIcon, Save, ShieldCheck, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuth } from '@/context/AuthContext.lib';
import { CodeLab, STARTER } from './quant/CodeLab';
import { Library } from './quant/Library';
import { Notebook } from './quant/Notebook';
import { OptionsEngine } from './quant/OptionsEngine';
import { OptionsResearch } from './quant/OptionsResearch';
import { RelValue, type Meta as RelValueMeta } from './quant/RelValue';
import { Runs } from './quant/Runs';
import { ErrorNote } from './quant/shared';
import { api } from './quant/shared.lib';
import { errorMessage } from '@/lib/errors';
import { currentFund } from '@/lib/fund';
import { dismissLegacy, importLegacy, isUnsaved, legacyOffer, loadDraft, loadUi, saveDraft, saveUi, scopeKey } from './quant/drafts.lib';
import { CapabilityMatrix } from './quant/Capabilities';
import type { SavedStrategy } from '@/types/quant/codelab';

import { fixedDp } from '@/lib/format';
import { spreadReview } from '@/components/markets/spreadReview';

const TABS = [
  ['events', 'Macro event lab', BookOpen], ['code', 'Code & test', Code2], ['notebook', 'Research notebook', FileCode2], ['runs', 'Runs & compare', History], ['library', 'Strategy library', LibraryIcon], ['mine', 'My strategies', Save],
  ['options', 'Options research', CandlestickChart], ['engine', 'Options engine', ShieldCheck], ['relval', 'Arb & market making', ArrowLeftRight], ['research', 'Research', BookOpen],
] as const;
type Tab = (typeof TABS)[number][0];

const STARTER_NAME = 'Universal equity momentum with stress control';
const TAB_IDS = TABS.map(([k]) => k) as readonly string[];
// Research → Run → Diagnose → Compare → Validate → Paper track: where each step lives
const WORKFLOW: [string, string, Tab | null][] = [['Research', 'Strategy library and research notes', 'library'], ['Run', 'Write and run code', 'code'],
  ['Diagnose', 'Results, validation and deep analysis below each run', 'code'], ['Compare', 'Stored runs on a common period', 'runs'],
  ['Validate', 'Markets → What actually works (historical vs prospective evidence)', null], ['Paper track', 'Deploy → Portfolios → Quant Trader (paper simulation)', null]];

export function QuantLabSection() {
  const { user } = useAuth();
  const scope = scopeKey(user?.username, currentFund());
  // remount per account / fund: editor state of one account can never carry over into another's session
  return <QuantLab key={scope} scope={scope} />;
}

function QuantLab({ scope }: { scope: string }) {
  const { user } = useAuth();
  const canSave = ['admin', 'pm', 'quant', 'analyst'].includes(user?.role ?? '');
  const canDeploy = ['admin', 'pm', 'quant'].includes(user?.role ?? '');
  const [boot] = useState(() => ({ ...loadDraft(scope), ui: loadUi(scope) }));
  const [offer, setOffer] = useState(() => legacyOffer(scope));
  const [tab, setTabState] = useState<Tab>(() => (TAB_IDS.includes(boot.ui.tab ?? '') ? boot.ui.tab : 'code') as Tab);
  const setTab = (t: Tab) => { setTabState(t); saveUi(scope, { tab: t }); };
  const [code, setCode] = useState(boot.draft?.code ?? STARTER);
  const [name, setName] = useState(boot.draft?.name ?? STARTER_NAME);
  const [strategyId, setStrategyId] = useState<number | null>(boot.draft?.id ?? null);
  const [savedCode, setSavedCode] = useState<string | null>(boot.draft?.savedCode ?? (boot.draft ? null : STARTER));
  const [kept, setKept] = useState(true);
  const [mine, setMine] = useState<SavedStrategy[]>([]);
  const [mineErr, setMineErr] = useState<string | null>(null);
  const [meta, setMeta] = useState<RelValueMeta | null>(null);
  const [metaErr, setMetaErr] = useState<string | null>(null);

  useEffect(() => { setKept(saveDraft(scope, { code, name, id: strategyId, savedCode })); }, [scope, code, name, strategyId, savedCode]);
  const unsaved = isUnsaved({ code, savedCode });
  const loadMine = useCallback(() => { setMineErr(null); api<{ strategies: SavedStrategy[] }>('/api/v1/quant/strategies').then((j) => setMine(j.strategies)).catch((e) => setMineErr(errorMessage(e))); }, []);
  useEffect(loadMine, [loadMine]);
  useEffect(() => { if (tab === 'relval' && !meta && !metaErr) api<RelValueMeta>('/api/v1/quant/meta').then(setMeta).catch((e) => setMetaErr(errorMessage(e))); }, [tab, meta, metaErr]);

  const review = spreadReview(scope);
  const [dialog, ask] = useConfirm();
  const openCode = async (c: string, n: string, id: number | null = null) => {
    if (unsaved && c !== code && !(await ask({ title: 'Replace unsaved code?', body: `“${name || 'The editor'}” has changes that are not saved to a strategy. They are replaced by “${n}”.`, confirmLabel: 'Replace' }))) return;
    setCode(c); setName(n); setStrategyId(id); setSavedCode(id != null ? c : null); setTab('code');
  };

  return (
    <div className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><FlaskConical className="w-3 h-3" /></span>
          <h2 className="section-title">Quant Lab</h2>
          <span className="text-2xs text-text-tertiary">write it in Python · test net of every cost · Monte Carlo · deploy</span>
        </div>
      </div>
      {dialog}
      <ol className="flex flex-wrap gap-1 mb-2 text-[10px]" aria-label="Quant research workflow">
        {WORKFLOW.map(([step, hint, t], i) => (
          <li key={step}>{t ? <button type="button" onClick={() => setTab(t)} title={hint} className={cn('px-2 py-0.5 border', tab === t ? 'border-bloomberg text-bloomberg' : 'border-border text-text-tertiary hover:text-text-primary')}>{i + 1}. {step}</button>
            : <span title={hint} className="px-2 py-0.5 border border-border-subtle text-text-tertiary inline-block">{i + 1}. {step}</span>}</li>))}
      </ol>
      {offer && (
        <div className="mb-2 px-2 py-1 border border-amber/40 text-2xs flex flex-wrap items-center gap-2" role="region" aria-label="Draft from before per-account drafts">
          <span className="text-amber">This browser holds a Quant Lab draft from before drafts were kept per account (“{offer.name}”, {offer.chars.toLocaleString()} characters). Its owner is not recorded — import it only if it is yours.</span>
          <button className="px-2 py-0.5 border border-border hover:border-bloomberg" onClick={async () => {
            if (unsaved && !(await ask({ title: 'Replace the editor with the old draft?', body: 'Your current editor content is not saved as a strategy and will be replaced.', confirmLabel: 'Import' }))) return;
            const d = importLegacy(scope, offer.key);
            if (d) { setCode(d.code); setName(d.name); setStrategyId(null); setSavedCode(null); setTab('code'); }
            setOffer(null);
          }}>Import into my draft</button>
          <button className="px-2 py-0.5 border border-border" onClick={() => { dismissLegacy(scope); setOffer(null); }}>Not mine — don't show again</button>
        </div>)}
      <div className="workspace-controls flex flex-wrap gap-1 border border-border mb-3 rounded-lg p-1.5" role="tablist" aria-label="Quant Lab" data-workspace-tabs>
        {TABS.map(([k, l, Icon]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={cn('inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-[11px] font-medium transition-colors', tab === k ? 'bg-bloomberg/15 text-bloomberg border border-bloomberg/50 font-semibold' : 'text-text-secondary hover:text-text-primary hover:bg-surface-2')}>
            <Icon className="w-3.5 h-3.5" />{l}
          </button>
        ))}
      </div>
      {tab === 'code' && (
        <div className="text-[10px] mb-1" role="status" aria-live="polite">
          {unsaved ? <span className="text-amber">● Unsaved changes{strategyId ? ' (differs from the saved strategy)' : ' (not saved as a strategy)'}</span> : <span className="text-text-tertiary">Saved</span>}
          <span className="text-text-tertiary"> · {kept ? `draft kept in this browser for ${user?.username ?? 'this account'}` : 'browser storage unavailable — the draft is not kept if you leave'}</span>
        </div>)}
      {tab === 'code' && <CodeLab code={code} setCode={setCode} name={name} setName={setName} strategyId={strategyId} setStrategyId={setStrategyId}
        canSave={canSave} canDeploy={canDeploy} onSaved={() => { setSavedCode(code); loadMine(); }} scope={scope} />}
      {tab === 'notebook' && <Notebook />}
      {tab === 'runs' && <Runs onOpenCode={(c, n) => openCode(c, n)} scope={scope} />}
      {tab === 'library' && <Library onOpenCode={(c, n) => openCode(c, n)} canDeploy={canDeploy} />}
      {tab === 'mine' && <ErrorNote msg={mineErr} />}
      {tab === 'mine' && <Mine rows={mine} me={user?.username} isAdmin={user?.role === 'admin'} onOpen={(s) => openCode(s.spec.code ?? "", s.name, s.id)} onChanged={loadMine} />}
      {tab === 'relval' && (meta ? <RelValue meta={meta} /> : metaErr ? <ErrorNote msg={`Could not load the market data catalogue: ${metaErr}`} /> : <div className="text-2xs text-text-tertiary">Loading…</div>)}
      {tab === 'research' && <Research />}
      {tab === 'events' && <EventDatasetSection />}
      {tab === 'options' && <>
        {review && <section className="border border-border p-3 text-xs space-y-1">
          <h3>{review.symbol} spread · expiry {review.expiry}</h3>
          <p>Market snapshot · underlying valuation time {review.valuationTime}</p>
          {review.legs.map((leg, i) => <p key={i} className="font-mono">{leg.side === 1 ? 'Buy' : 'Sell'} {leg.qty} × {leg.contract} @ ${fixedDp(leg.premium, 2)}</p>)}
          <p>Net {review.debit >= 0 ? 'debit' : 'credit'} ${fixedDp(Math.abs(review.debit), 2)} · Breakevens {review.breakevens.map(p => fixedDp(p, 2)).join(' / ') || '—'}</p>
        </section>}
        <OptionsResearch />
      </>}
      {tab === 'engine' && <OptionsEngine />}
    </div>
  );
}

function Mine({ rows, me, isAdmin, onOpen, onChanged }: { rows: SavedStrategy[]; me?: string; isAdmin: boolean; onOpen: (s: SavedStrategy) => void; onChanged: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const [dialog, ask] = useConfirm();
  const del = async (s: SavedStrategy) => {
    if (!(await ask({ title: `Delete “${s.name}”?`, body: 'The saved code is removed. Deployments already running keep their frozen copy.', confirmLabel: 'Delete', danger: true }))) return;
    try { await api(`/api/v1/quant/strategies/${s.id}`, { method: 'DELETE' }); onChanged(); } catch (e) { setErr(errorMessage(e)); }
  };
  const code = rows.filter((s) => s.spec?.kind === 'code');
  const legacy = rows.filter((s) => s.spec?.kind !== 'code');
  return (
    <div className="space-y-2">
      {dialog}
      <ErrorNote msg={err} />
      {!code.length && <div className="text-2xs text-text-tertiary">No saved code strategies yet — write one in Code & test and press Save.</div>}
      {code.map((s) => (
        <div key={s.id} className="flex items-center gap-3 p-2 bg-surface-1 border border-border text-2xs">
          <button className="text-text-primary font-semibold hover:underline" onClick={() => onOpen(s)}>{s.name}</button>
          <span className="text-text-tertiary">{s.owner} · updated {String(s.updated_at || '').slice(0, 10)}</span>
          {(s.owner === me || isAdmin) && <button onClick={() => del(s)} className="ml-auto text-text-tertiary hover:text-red" aria-label={`Delete ${s.name}`}><Trash2 className="w-3 h-3" /></button>}
        </div>))}
      {legacy.length > 0 && (
        <details className="text-2xs text-text-tertiary">
          <summary className="cursor-pointer">{legacy.length} older formula-builder strateg{legacy.length > 1 ? 'ies' : 'y'} (still paper-trading if deployed)</summary>
          <ul className="mt-1 space-y-0.5 pl-4 list-disc">{legacy.map((s) => (
            <li key={s.id}>{s.name} <span className="font-mono">{s.spec?.signal}</span>
              {(s.owner === me || isAdmin) && <button onClick={() => del(s)} className="ml-2 underline">delete</button>}</li>))}</ul>
        </details>)}
    </div>
  );
}

function Research() {
  const notes: [string, string][] = [
    ['Costs are modelled, not assumed', 'Every trade pays commission (0.35 bp ≈ $0.0035/share), half the bid-ask spread (from each asset\'s volatility and dollar volume — ≈0.1 bp for SPY, 2–3 bp for a $50m/day stock, 15 bp for a $2m/day small cap), square-root market impact calibrated on $1.7tn of AQR live trades (11.2 bp × √% of daily volume; Frazzini, Israel & Moskowitz 2018), the SEC fee on sales, a borrow fee on shorts and margin interest above 100% long. Cash earns T-bills. Impact grows with capital, so test at the size you would trade.'],
    ['Any market, any currency', 'TRADABLE_UNIVERSE trades the platform\'s ~3,100 largest companies across 40+ markets — all of them ("GLOBAL"), a region, a listing country ("JP") or a mix ("JP+HK"); a UNIVERSE list can name any listing (VOD.L, 7203.T, 0700.HK). ACCOUNT_CURRENCY (38 currencies) sets the account: every price is converted at the FX rate known at the time (opens at the previous FX close), cash earns that currency\'s own short rate (OECD interbank, €STR, SONIA; the US bill for dollar pegs), and cross-currency trades pay an FX conversion cost on top of stamp duties and transaction taxes by venue. Each result shows the book\'s currency and country exposure — foreign stocks carry their currency risk unhedged.'],
    ['Options — modelled, then checked against the real thing', 'Free data has no history of option quotes, so OPTIONS = [...] prices listed-style contracts every day with Black–Scholes–Merton: the underlying\'s traded price and dividend yield, its currency\'s short rate, and implied volatility from CBOE\'s indices where they exist (VIX term structure for S&P 500 ETFs, VXN, VXD, GVZ, OVX; else realised volatility × the market\'s implied/realised ratio), with a put-heavy skew. Contracts are struck on expiry days, settle at intrinsic value, and roll. Weights on options are underlying notional, so −1.0 writes on 100% of NAV. The model\'s cash-secured put-write tracks CBOE\'s real PutWrite index with a 0.96 monthly correlation (2008–2026: 8.1% vs 7.2% a year, worst drawdown −37% vs −37%). It cannot show what quotes would: skew shifts, wide spreads in a crash, early exercise. Option spreads (0.75–2.5% of premium, at least half a tick) and $0.65 a contract are charged; whole contracts at your capital.'],
    ['Walk-forward, not best-fit', 'A PARAMS grid is not searched for the best backtest. Each January the parameter set with the highest long-run growth on data up to then is used for that year, so the stitched record is out-of-sample. The gap to the hindsight-best set is shown — it is the overfitting a single backtest hides (Bailey & López de Prado 2014). Keep grids small and economically motivated.'],
    ['Maximum money = maximum growth, not maximum leverage', 'Wealth compounds at the average log return, which peaks at the Kelly leverage (excess return ÷ variance) and falls beyond it — more leverage eventually means less money. Because the edge is estimated with error, the lab recommends at most half-Kelly and the largest leverage keeping P(drawdown beyond your limit) ≤ 5%, capped at your margin limit (Thorp 2006; MacLean, Thorp & Ziemba 2010).'],
    ['Monte Carlo that respects regimes', 'Futures are simulated by a stationary block bootstrap of the strategy\'s own daily net returns (blocks averaging a month), which keeps volatility clustering and crash dynamics that an independent-day simulation erases (Politis & Romano 1994). It cannot invent regimes the history never saw — a strategy tested only since 2010 has never met a 2008.'],
    ['Renaissance Technologies', 'Medallion (closed to outsiders) has compounded at ~66% a year before fees since 1988 by every public account — thousands of short-holding, market-neutral statistical bets, each right only slightly more than half the time, heavily levered and diversified, with proprietary data cleaning and execution (Zuckerman 2019). The library\'s short-horizon stat arb is the public, daily-bar version; its cost line shows why speed is the moat. Renaissance\'s 13F shows its slower institutional funds (RIEF/RIDA), cloned in "Renaissance disclosed holdings".'],
    ['Millennium and Citadel — the multi-manager model', 'Hundreds of independent pods, each with a strict risk budget: at Millennium a pod down ~5% from its peak has its capital halved and at ~7.5% it is closed (widely reported). Citadel\'s pods are run market-neutral, each targeting a few percent of pure alpha; the platform then levers the diversified whole. The "Multi-manager platform" entry applies exactly these rules to the library\'s strategies and shows what each layer (hedging, stops) adds.'],
    ['Jane Street and Citadel Securities — market making', 'They earn the bid-ask spread while controlling inventory and adverse selection, and arbitrage ETFs against their baskets as authorised participants. See Arb & market making (Avellaneda–Stoikov simulator), Markets → ETFA (premium/discount to NAV) and the "ETF relative value" library entry — the daily, public relatives of those businesses.'],
    ['Two Sigma, D. E. Shaw, AQR — factors and diversification', 'Two Sigma publishes its Factor Lens: every portfolio decomposed into core macro (equity, rates, credit, commodities), secondary macro and style factors — every result here shows that lens, so you can see whether a "strategy" is just market beta. AQR publishes its trend, value/momentum, low-risk and trading-cost research; D. E. Shaw and Two Sigma run broad, diversified systematic books.'],
    ['Following the 13F filings', 'All of these firms file US long holdings quarterly (up to 45 days late). Goldman\'s Hedge Fund VIP basket (fundamental funds\' most common top-10 holdings) beat the S&P 500 in ~60% of quarters since 2001; Cohen, Polk & Silli find managers\' best ideas beat the market by ~3–4% a year. The library tests both point-in-time from the filing date, and also tests whether the quant firms\' buying can be followed at all.'],
    ['What the institutions publish','Trend (AQR: positive in every decade since 1880; Man AHL: EWMA crossovers for ~30 years), risk parity (Bridgewater All Weather; AQR leverage aversion), low risk (Robeco Conservative Formula; AQR Betting Against Beta), volatility management (Moreira & Muir 2017), seasonality (McConnell & Xu 2008). Their real edge is mostly breadth (hundreds of futures and stocks), execution and cost control — ETF-only versions are weaker by construction.'],
    ['Remaining biases', 'Signals at the close traded at the next session (no intraday), no taxes, and publication decay — published anomalies lose about half their return afterwards (McLean & Pontiff 2016). Universe, delisting, corporate-action and option-price limitations are listed per run and in the capability matrix above.'],
  ];
  return (
    <div className="space-y-3">
    <CapabilityMatrix />
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-2">
      {notes.map(([t, x]) => (
        <div key={t} className="p-3 bg-surface-1 border border-border">
          <div className="text-xs font-semibold text-text-primary mb-1">{t}</div>
          <div className="text-2xs text-text-secondary leading-relaxed">{x}</div>
        </div>))}
    </div>
    </div>
  );
}
