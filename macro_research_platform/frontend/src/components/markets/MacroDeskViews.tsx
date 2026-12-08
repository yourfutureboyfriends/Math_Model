// Institutional Bloomberg Macro / Rates / Credit Desk Workstations:
//   DLV    — Treasury Futures Cheapest-to-Deliver (CTD), Net Basis & Implied Repo Rate
//   SWPM   — Vanilla IRS / OIS Swap Manager (Zero-Curve Bootstrap, DV01, KRD & Shock Grid)
//   CDSW   — ISDA CDS Pricer, Hazard-Rate Calibration & Default Probability Curve
//   GWIRP  — Global G10 Central Bank Meeting-by-Meeting OIS Implied Path
//   FXWB   — FX-Hedged World Sovereign 10Y Yields
//   FIATTR — Unified Multi-Asset PORT Attribution (Campisi FI + FX + Equity/Commodity)
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { Surface3D } from '@/components/charts/Visuals3D';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { ErrorBox, Loading, Panel } from './shared';
import {
  CdswDefaultChart,
  DlvIrrChart,
  FiattrWaterfallChart,
  FxwbComparisonChart,
  GwirpPathChart,
  RepoRatesChart,
  SwpmKrdChart,
  SwpmShockChart,
  VolTermCurveChart,
} from './MacroDeskCharts';

const inp = 'bg-surface-1 border border-border px-2 py-1 text-[11px] text-text-primary font-mono w-28';
const btn = 'px-3 py-1 text-[11px] font-mono border border-bloomberg text-bloomberg hover:bg-bloomberg/10';

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="mkt-stat-card border border-border bg-surface-1 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wide text-text-tertiary">{label}</div>
      <div className="text-base font-mono text-text-primary tabular-nums">{value}</div>
      {sub ? <div className="text-[10px] text-text-tertiary">{sub}</div> : null}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="flex flex-col gap-0.5 text-[10px] text-text-tertiary">{label}{children}</label>;
}

const fmtMoney = (v: number) =>
  Math.abs(v) >= 1e6 ? `${fixedDp(v / 1e6, 2)}M` : Math.abs(v) >= 1e3 ? `${fixedDp(v / 1e3, 1)}k` : fixedDp(v, 2);

// ── 1. DLV — Treasury Futures CTD & Basis ────────────────────────────────────
interface DlvRow {
  rank: number; is_ctd: boolean; cusip: string; coupon_pct: number; maturity_date: string;
  clean_price: number; conversion_factor: number; gross_basis_32nds: number; carry: number;
  net_basis_32nds: number; implied_repo_pct: number; repo_spread_bps: number;
  hedge_ratio_contracts_per_100k: number | null;
}
interface DlvResponse {
  available: boolean; contract: string; delivery_date: string; days_to_delivery: number;
  futures_price: number; repo_rate_pct: number; futures_dv01_per_100: number | null;
  ctd: DlvRow; basket: DlvRow[];
}

const DEFAULT_DLV_BASKET = [
  { cusip: '912828A', coupon_rate: 0.0425, maturity_date: '2034-05-15', clean_price: 98.20, accrued_today: 0.30, dv01: 0.062 },
  { cusip: '912828B', coupon_rate: 0.0275, maturity_date: '2033-11-15', clean_price: 89.10, accrued_today: 0.20, dv01: 0.056 },
  { cusip: '912828C', coupon_rate: 0.0475, maturity_date: '2036-02-15', clean_price: 102.50, accrued_today: 1.10, dv01: 0.078 },
];

export function DlvView() {
  const [contract, setContract] = useState('ZN');
  const [futPx, setFutPx] = useState('110.50');
  const [deliv, setDeliv] = useState('2027-03-31');
  const [repo, setRepo] = useState('4.50');
  const [data, setData] = useState<DlvResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const res = await apiCall<DlvResponse>('/api/v1/desk/dlv', 'POST', {
        futures_contract: contract, futures_price: Number(futPx) || 110.5,
        delivery_date: deliv, repo_rate: (Number(repo) || 4.5) / 100, basket: DEFAULT_DLV_BASKET,
      });
      setData(res);
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [contract, futPx, deliv, repo]);

  const [liveNote, setLiveNote] = useState<string | null>(null);
  const loadLive = useCallback(async () => {
    setLoading(true); setErr(null); setLiveNote(null);
    try {
      const live = await apiCall<{ available: boolean; source?: string; delivery_date?: string; repo_rate?: number; dlv?: DlvResponse; error?: string }>(
        `/api/v1/desk/dlv/live?contract=${encodeURIComponent(contract)}&futures_price=${encodeURIComponent(futPx)}`,
      );
      if (!live.available) {
        setLiveNote(`Live feed unavailable (${live.error ?? 'offline'}) — using editable parameters.`);
      } else {
        if (live.delivery_date) setDeliv(live.delivery_date);
        if (live.repo_rate != null) setRepo(fixedDp(live.repo_rate * 100, 3));
        if (live.dlv) setData(live.dlv);
        setLiveNote(`Hydrated from ${live.source ?? 'official Treasury feed'}`);
      }
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [contract, futPx]);

  // Run initial seed computation once on mount; never overwrite Load Live results when form inputs sync
  useEffect(() => { void run(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <Field label="Contract"><input className={cn(inp, 'w-16')} value={contract} onChange={(e) => setContract(e.target.value.toUpperCase())} /></Field>
        <Field label="Futures Price"><input className={cn(inp, 'w-24')} value={futPx} onChange={(e) => setFutPx(e.target.value)} /></Field>
        <Field label="Delivery Date"><input className={inp} value={deliv} onChange={(e) => setDeliv(e.target.value)} /></Field>
        <Field label="Term Repo %"><input className={cn(inp, 'w-20')} value={repo} onChange={(e) => setRepo(e.target.value)} /></Field>
        <button type="submit" className={btn}>Compute CTD</button>
        <button type="button" className={btn} onClick={() => void loadLive()}>Load Live Official Basket</button>
      </form>
      {liveNote && <div className="text-[11px] font-mono text-text-tertiary">{liveNote}</div>}
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Computing deliverable basket…" />}
      {data && data.available && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <Stat label="Cheapest to Deliver" value={data.ctd.cusip} sub={`${fixedDp(data.ctd.coupon_pct, 3)}% · ${data.ctd.maturity_date}`} />
            <Stat label="CTD Implied Repo" value={`${fixedDp(data.ctd.implied_repo_pct, 3)}%`} sub={`${data.ctd.repo_spread_bps >= 0 ? '+' : ''}${fixedDp(data.ctd.repo_spread_bps, 1)} bp vs repo`} />
            <Stat label="CTD Net Basis" value={`${fixedDp(data.ctd.net_basis_32nds, 2)} /32`} sub={`Gross ${fixedDp(data.ctd.gross_basis_32nds, 2)} /32`} />
            <Stat label="Futures DV01 / 100" value={data.futures_dv01_per_100 != null ? fixedDp(data.futures_dv01_per_100, 4) : '—'} sub={`${data.days_to_delivery}d to delivery`} />
          </div>
          <Panel title={`${data.contract} Implied Repo vs Term Repo Rate`}>
            <DlvIrrChart basket={data.basket} repoRatePct={data.repo_rate_pct} />
          </Panel>
          <Panel title={`${data.contract} Deliverable Basket (ranked by Implied Repo Rate)`}>
            <div className="overflow-x-auto">
              <table className="w-full text-[11px] font-mono tabular-nums">
                <thead><tr className="border-b border-border text-text-tertiary text-left">
                  <th className="py-1 pr-2">Rank</th><th className="py-1 pr-2">CUSIP</th><th className="py-1 pr-2">Cpn %</th>
                  <th className="py-1 pr-2">Maturity</th><th className="py-1 pr-2 text-right">Clean</th><th className="py-1 pr-2 text-right">CF</th>
                  <th className="py-1 pr-2 text-right">Gross (/32)</th><th className="py-1 pr-2 text-right">Net (/32)</th>
                  <th className="py-1 pr-2 text-right">IRR %</th><th className="py-1 text-right">Hedge Ratio</th>
                </tr></thead>
                <tbody>{data.basket.map((r) => (
                  <tr key={r.cusip} className={cn('border-b border-border-subtle', r.is_ctd && 'bg-bloomberg/10 font-semibold')}>
                    <td className="py-1 pr-2">{r.is_ctd ? 'CTD' : r.rank}</td>
                    <td className="py-1 pr-2">{r.cusip}</td>
                    <td className="py-1 pr-2">{fixedDp(r.coupon_pct, 3)}</td>
                    <td className="py-1 pr-2">{r.maturity_date}</td>
                    <td className="py-1 pr-2 text-right">{fixedDp(r.clean_price, 3)}</td>
                    <td className="py-1 pr-2 text-right">{fixedDp(r.conversion_factor, 4)}</td>
                    <td className="py-1 pr-2 text-right">{fixedDp(r.gross_basis_32nds, 2)}</td>
                    <td className="py-1 pr-2 text-right">{fixedDp(r.net_basis_32nds, 2)}</td>
                    <td className="py-1 pr-2 text-right text-bloomberg">{fixedDp(r.implied_repo_pct, 3)}%</td>
                    <td className="py-1 text-right">{r.hedge_ratio_contracts_per_100k != null ? fixedDp(r.hedge_ratio_contracts_per_100k, 4) : '—'}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </Panel>
        </>
      )}
    </div>
  );
}

// ── 2. SWPM — Vanilla IRS / OIS Swap Manager ─────────────────────────────────
interface SwpmResponse {
  currency: string; notional: number; pay_receive: string; fixed_rate_pct: number;
  par_swap_rate_pct: number; spread_to_par_bps: number; fixed_leg_pv: number; floating_leg_pv: number;
  npv: number; dv01: number; pv01_abs: number; convexity_1bp2: number;
  key_rate_dv01: Record<string, number>; shock_grid_pnl: Record<string, number>;
}

export function SwpmView() {
  const [notional, setNotional] = useState('10000000');
  const [fixedPct, setFixedPct] = useState('4.45');
  const [tenor, setTenor] = useState('10');
  const [ccy, setCcy] = useState('USD');
  const [dir, setDir] = useState<'receive_fixed' | 'pay_fixed'>('receive_fixed');
  const [data, setData] = useState<SwpmResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const res = await apiCall<SwpmResponse>('/api/v1/desk/swpm', 'POST', {
        notional: Number(notional) || 10_000_000,
        fixed_rate: (Number(fixedPct) || 4.45) / 100,
        maturity_years: Number(tenor) || 10,
        currency: ccy, pay_receive: dir,
        par_curve: { 1: 0.042, 2: 0.041, 5: 0.0425, 10: 0.0445, 30: 0.0465 },
      });
      setData(res);
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [notional, fixedPct, tenor, ccy, dir]);

  const [liveNote, setLiveNote] = useState<string | null>(null);
  const loadLive = useCallback(async () => {
    setLoading(true); setErr(null); setLiveNote(null);
    try {
      const live = await apiCall<{ available: boolean; curve_source?: string; curve_as_of?: string; swap?: SwpmResponse; error?: string }>(
        `/api/v1/desk/swpm/live?currency=${encodeURIComponent(ccy)}&maturity_years=${encodeURIComponent(tenor)}&notional=${encodeURIComponent(notional)}&pay_receive=${encodeURIComponent(dir)}`,
      );
      if (!live.available || !live.swap) {
        setLiveNote(`Live DTCC/Treasury curve unavailable (${live.error ?? 'offline'}).`);
      } else {
        setFixedPct(fixedDp(live.swap.par_swap_rate_pct, 3));
        setData(live.swap);
        setLiveNote(`Live curve: ${live.curve_source ?? 'official'} (${live.curve_as_of ?? 'latest'})`);
      }
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [ccy, tenor, notional, dir]);

  // Run initial seed computation once on mount; never overwrite Load Live results when form inputs sync
  useEffect(() => { void run(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <Field label="Currency"><input className={cn(inp, 'w-16')} value={ccy} maxLength={3} onChange={(e) => setCcy(e.target.value.toUpperCase())} /></Field>
        <Field label="Notional"><input className={inp} value={notional} onChange={(e) => setNotional(e.target.value)} /></Field>
        <Field label="Fixed Rate %"><input className={cn(inp, 'w-20')} value={fixedPct} onChange={(e) => setFixedPct(e.target.value)} /></Field>
        <Field label="Tenor (Y)"><input className={cn(inp, 'w-16')} value={tenor} onChange={(e) => setTenor(e.target.value)} /></Field>
        <Field label="Direction">
          <select className={cn(inp, 'w-32')} value={dir} onChange={(e) => setDir(e.target.value as 'receive_fixed' | 'pay_fixed')}>
            <option value="receive_fixed">Receive Fixed</option>
            <option value="pay_fixed">Pay Fixed</option>
          </select>
        </Field>
        <button type="submit" className={btn}>Price Swap</button>
        <button type="button" className={btn} onClick={() => void loadLive()}>Load Live DTCC Curve</button>
      </form>
      {liveNote && <div className="text-[11px] font-mono text-text-tertiary">{liveNote}</div>}
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Bootstrapping zero curve…" />}
      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <Stat label={`NPV (${data.currency})`} value={fmtMoney(data.npv)} sub={`${data.pay_receive.replace('_', ' ')}`} />
            <Stat label="Par Swap Rate" value={`${fixedDp(data.par_swap_rate_pct, 3)}%`} sub={`Spread ${data.spread_to_par_bps >= 0 ? '+' : ''}${fixedDp(data.spread_to_par_bps, 1)} bp`} />
            <Stat label="Signed DV01" value={fmtMoney(data.dv01)} sub={`PV01 ${fmtMoney(data.pv01_abs)}`} />
            <Stat label="Convexity (1bp²)" value={fixedDp(data.convexity_1bp2, 2)} sub={`Fixed PV ${fmtMoney(data.fixed_leg_pv)}`} />
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <Panel title="Key-Rate DV01 Profile">
              <SwpmKrdChart krd={data.key_rate_dv01} />
              <div className="mt-2 grid grid-cols-4 gap-2 text-xs font-mono">
                {Object.entries(data.key_rate_dv01).map(([k, v]) => (
                  <div key={k} className="rounded border border-border-subtle p-2"><div className="text-text-tertiary">{k}</div><div>{fmtMoney(v)}</div></div>
                ))}
              </div>
            </Panel>
            <Panel title="Curve Shock Grid (P&L)">
              <SwpmShockChart shocks={data.shock_grid_pnl} />
              <div className="mt-2 grid grid-cols-3 sm:grid-cols-4 gap-2 text-xs font-mono">
                {Object.entries(data.shock_grid_pnl).map(([k, v]) => (
                  <div key={k} className="rounded border border-border-subtle p-2">
                    <div className="text-text-tertiary">{k}</div>
                    <div className={v >= 0 ? 'text-green' : 'text-red'}>{fmtMoney(v)}</div>
                  </div>
                ))}
              </div>
            </Panel>
          </div>
          {Object.keys(data.key_rate_dv01).length >= 2 && (
            <Surface3D
              title="3D Swap Key-Rate Convexity & Shock Surface"
              subtitle="Tenor Pillar × Rate Shock (bp) → Nonlinear Pillar P&L ($k)"
              xLabels={['-100bp', '-50bp', '-25bp', '0bp', '+25bp', '+50bp', '+100bp']}
              yLabels={Object.keys(data.key_rate_dv01)}
              zMatrix={Object.values(data.key_rate_dv01).map((krd) =>
                [-100, -50, -25, 0, 25, 50, 100].map(
                  (bp) => (krd * bp + 0.5 * (data.convexity_1bp2 / Math.max(1, Object.keys(data.key_rate_dv01).length)) * bp * bp) / 1000,
                ),
              )}
              xTitle="Rate Shock"
              yTitle="KRD Pillar"
              zUnit="k"
              zDecimals={1}
              palette="diverging"
              height={260}
            />
          )}
        </>
      )}
    </div>
  );
}

// ── 3. CDSW — ISDA CDS Pricer & Default Curve ────────────────────────────────
interface CdswResponse {
  direction: string; notional: number; quoted_spread_bps: number; coupon_bps: number;
  hazard_rate_pct: number; risky_pv01: number; upfront_pct: number; upfront_cash: number;
  cs01: number; jump_to_default_pnl: number; cds_cash_basis_bps: number | null;
  default_curve: Array<{ tenor: string; survival_prob: number; cum_default_prob: number }>;
}

export function CdswView() {
  const [notional, setNotional] = useState('10000000');
  const [spread, setSpread] = useState('150');
  const [coupon, setCoupon] = useState('100');
  const [rec, setRec] = useState('40');
  const [dir, setDir] = useState<'buy_protection' | 'sell_protection'>('buy_protection');
  const [data, setData] = useState<CdswResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const res = await apiCall<CdswResponse>('/api/v1/desk/cdsw', 'POST', {
        notional: Number(notional) || 10_000_000, quoted_spread_bps: Number(spread) || 150,
        coupon_bps: Number(coupon) || 100, recovery_rate: (Number(rec) || 40) / 100, direction: dir,
      });
      setData(res);
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [notional, spread, coupon, rec, dir]);

  const [liveNote, setLiveNote] = useState<string | null>(null);
  const loadLive = useCallback(async () => {
    setLoading(true); setErr(null); setLiveNote(null);
    try {
      const live = await apiCall<{ available: boolean; as_of?: string; total_trades?: number; benchmarks?: Array<{ underlier: string; median_spread_bps: number; suggested_coupon_bps: number }>; top_benchmark_priced?: CdswResponse; error?: string }>(
        `/api/v1/desk/cdsw/live?notional=${encodeURIComponent(notional)}`,
      );
      if (!live.available || !live.top_benchmark_priced) {
        setLiveNote(`Live DTCC Credit tape unavailable (${live.error ?? 'offline'}).`);
      } else {
        const top = live.benchmarks?.[0];
        if (top) { setSpread(String(top.median_spread_bps)); setCoupon(String(top.suggested_coupon_bps)); }
        setData(live.top_benchmark_priced);
        setLiveNote(`DTCC SDR Credit Tape (${live.as_of ?? 'latest'}): ${top?.underlier ?? 'CDX'} (${live.total_trades ?? 0} prints)`);
      }
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [notional]);

  // Run initial seed computation once on mount; never overwrite Load Live results when form inputs sync
  useEffect(() => { void run(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <Field label="Notional"><input className={inp} value={notional} onChange={(e) => setNotional(e.target.value)} /></Field>
        <Field label="Spread (bps)"><input className={cn(inp, 'w-20')} value={spread} onChange={(e) => setSpread(e.target.value)} /></Field>
        <Field label="Coupon (bps)"><input className={cn(inp, 'w-20')} value={coupon} onChange={(e) => setCoupon(e.target.value)} /></Field>
        <Field label="Recovery %"><input className={cn(inp, 'w-16')} value={rec} onChange={(e) => setRec(e.target.value)} /></Field>
        <Field label="Direction">
          <select className={cn(inp, 'w-36')} value={dir} onChange={(e) => setDir(e.target.value as 'buy_protection' | 'sell_protection')}>
            <option value="buy_protection">Buy Protection</option>
            <option value="sell_protection">Sell Protection</option>
          </select>
        </Field>
        <button type="submit" className={btn}>Price CDS</button>
        <button type="button" className={btn} onClick={() => void loadLive()}>Load Live DTCC CDX</button>
      </form>
      {liveNote && <div className="text-[11px] font-mono text-text-tertiary">{liveNote}</div>}
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Calibrating hazard rate…" />}
      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <Stat label="Upfront Cash" value={fmtMoney(data.upfront_cash)} sub={`${fixedDp(data.upfront_pct, 3)}% of notional`} />
            <Stat label="Implied Hazard Rate" value={`${fixedDp(data.hazard_rate_pct, 3)}%`} sub={`RPV01 ${fixedDp(data.risky_pv01, 4)}`} />
            <Stat label="CS01 (+1bp)" value={fmtMoney(data.cs01)} sub={data.direction.replace('_', ' ')} />
            <Stat label="Jump-to-Default P&L" value={fmtMoney(data.jump_to_default_pnl)} />
          </div>
          <Panel title="Implied Survival & Cumulative Default Probability Curve">
            <CdswDefaultChart curve={data.default_curve} />
            <table className="mt-2 w-full text-[11px] font-mono tabular-nums">
              <thead><tr className="border-b border-border text-text-tertiary text-left">
                <th className="py-1">Tenor</th><th className="py-1 text-right">Survival Prob</th><th className="py-1 text-right">Cum. Default Prob</th>
              </tr></thead>
              <tbody>{data.default_curve.map((r) => (
                <tr key={r.tenor} className="border-b border-border-subtle">
                  <td className="py-1">{r.tenor}</td>
                  <td className="py-1 text-right">{fixedDp(r.survival_prob * 100, 2)}%</td>
                  <td className="py-1 text-right text-bloomberg">{fixedDp(r.cum_default_prob * 100, 2)}%</td>
                </tr>
              ))}</tbody>
            </table>
          </Panel>
        </>
      )}
    </div>
  );
}

// ── 4. GWIRP — Global G10 Central Bank OIS Implied Path ──────────────────────
interface GwirpMeeting {
  meeting_date: string; implied_rate_pct: number; move_bps: number; cumulative_bps: number;
  prob_hike_pct: number; prob_cut_pct: number; prob_hold_pct: number;
}
interface GwirpResponse {
  available: boolean; central_bank: string; current_rate_pct: number;
  terminal_rate_pct: number; total_priced_bps: number; meetings: GwirpMeeting[];
}

const CB_DEFAULTS: Record<string, { rate: number; curve: Record<number, number>; dates: string[] }> = {
  ECB: { rate: 2.50, curve: { 0.08: 2.45, 0.25: 2.25, 0.5: 2.05, 1.0: 1.90 }, dates: ['2027-01-28', '2027-03-11', '2027-04-29', '2027-06-10'] },
  FED: { rate: 4.375, curve: { 0.08: 4.30, 0.25: 4.10, 0.5: 3.90, 1.0: 3.65 }, dates: ['2027-01-27', '2027-03-17', '2027-04-28', '2027-06-16'] },
  BOE: { rate: 4.25, curve: { 0.08: 4.18, 0.25: 4.00, 0.5: 3.80, 1.0: 3.60 }, dates: ['2027-02-04', '2027-03-18', '2027-05-06', '2027-06-17'] },
  BOJ: { rate: 0.50, curve: { 0.08: 0.55, 0.25: 0.68, 0.5: 0.80, 1.0: 0.95 }, dates: ['2027-01-22', '2027-03-19', '2027-04-30', '2027-06-18'] },
  BOC: { rate: 3.00, curve: { 0.08: 2.95, 0.25: 2.80, 0.5: 2.70, 1.0: 2.65 }, dates: ['2027-01-27', '2027-03-10', '2027-04-14', '2027-06-02'] },
  RBA: { rate: 4.10, curve: { 0.08: 4.05, 0.25: 3.85, 0.5: 3.70, 1.0: 3.55 }, dates: ['2027-02-16', '2027-03-30', '2027-05-18', '2027-07-06'] },
};

export function GwirpView() {
  const [bank, setBank] = useState('ECB');
  const [data, setData] = useState<GwirpResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = useCallback(async (cb: string) => {
    setLoading(true); setErr(null);
    const cfg = CB_DEFAULTS[cb] ?? CB_DEFAULTS.ECB;
    try {
      const res = await apiCall<GwirpResponse>('/api/v1/desk/global-wirp', 'POST', {
        central_bank: cb, current_rate_pct: cfg.rate, meeting_dates: cfg.dates, ois_curve_pct: cfg.curve,
      });
      setData(res);
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { void run(bank); }, [bank, run]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1">
        {Object.keys(CB_DEFAULTS).map((cb) => (
          <button key={cb} type="button" onClick={() => setBank(cb)}
            className={cn('px-2.5 py-1 text-xs font-mono border', bank === cb ? 'border-bloomberg text-bloomberg bg-bloomberg/10' : 'border-border text-text-secondary')}>
            {cb}
          </button>
        ))}
      </div>
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Bootstrapping OIS policy path…" />}
      {data && data.available && (
        <>
          <div className="grid grid-cols-3 gap-2">
            <Stat label={`${data.central_bank} Current`} value={`${fixedDp(data.current_rate_pct, 3)}%`} />
            <Stat label="Implied Terminal" value={`${fixedDp(data.terminal_rate_pct, 3)}%`} />
            <Stat label="Total Priced" value={`${data.total_priced_bps >= 0 ? '+' : ''}${fixedDp(data.total_priced_bps, 1)} bp`} />
          </div>
          <Panel title={`${data.central_bank} Meeting-by-Meeting OIS Implied Path`}>
            <GwirpPathChart meetings={data.meetings} currentRatePct={data.current_rate_pct} bank={data.central_bank} />
            <table className="mt-2 w-full text-[11px] font-mono tabular-nums">
              <thead><tr className="border-b border-border text-text-tertiary text-left">
                <th className="py-1">Meeting</th><th className="py-1 text-right">Implied %</th><th className="py-1 text-right">Move (bp)</th>
                <th className="py-1 text-right">Cum (bp)</th><th className="py-1 text-right">P(Hike)</th><th className="py-1 text-right">P(Cut)</th><th className="py-1 text-right">P(Hold)</th>
              </tr></thead>
              <tbody>{data.meetings.map((m) => (
                <tr key={m.meeting_date} className="border-b border-border-subtle">
                  <td className="py-1">{m.meeting_date}</td>
                  <td className="py-1 text-right">{fixedDp(m.implied_rate_pct, 3)}%</td>
                  <td className={cn('py-1 text-right', m.move_bps > 0 ? 'text-red' : m.move_bps < 0 ? 'text-green' : '')}>{m.move_bps >= 0 ? '+' : ''}{fixedDp(m.move_bps, 1)}</td>
                  <td className="py-1 text-right">{m.cumulative_bps >= 0 ? '+' : ''}{fixedDp(m.cumulative_bps, 1)}</td>
                  <td className="py-1 text-right">{fixedDp(m.prob_hike_pct, 1)}%</td>
                  <td className="py-1 text-right">{fixedDp(m.prob_cut_pct, 1)}%</td>
                  <td className="py-1 text-right">{fixedDp(m.prob_hold_pct, 1)}%</td>
                </tr>
              ))}</tbody>
            </table>
          </Panel>
        </>
      )}
    </div>
  );
}

// ── 5. FXWB — FX-Hedged World Sovereign 10Y Yields ───────────────────────────
interface FxwbRow {
  country: string; currency: string; unhedged_10y_pct: number; fx_hedge_pickup_bps: number;
  hedged_10y_pct: number; spread_vs_domestic_bps: number | null; hedge_basis: string;
}
interface FxwbResponse { base_currency: string; sovereigns: FxwbRow[]; }

const SOVEREIGNS_SEED = [
  { country: 'United States', currency: 'USD', yield_10y_pct: 4.30, short_rate_pct: 4.50 },
  { country: 'Japan', currency: 'JPY', yield_10y_pct: 1.15, short_rate_pct: 0.50 },
  { country: 'Germany', currency: 'EUR', yield_10y_pct: 2.40, short_rate_pct: 2.50 },
  { country: 'United Kingdom', currency: 'GBP', yield_10y_pct: 4.45, short_rate_pct: 4.25 },
  { country: 'Canada', currency: 'CAD', yield_10y_pct: 3.35, short_rate_pct: 3.00 },
  { country: 'Australia', currency: 'AUD', yield_10y_pct: 4.40, short_rate_pct: 4.10 },
  { country: 'Switzerland', currency: 'CHF', yield_10y_pct: 0.45, short_rate_pct: 0.75 },
];
const BASE_RATES: Record<string, { short: number; y10: number }> = {
  USD: { short: 4.50, y10: 4.30 }, GBP: { short: 4.25, y10: 4.45 }, EUR: { short: 2.50, y10: 2.40 }, JPY: { short: 0.50, y10: 1.15 },
};

export function FxwbView() {
  const [base, setBase] = useState('USD');
  const [data, setData] = useState<FxwbResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = useCallback(async (ccy: string) => {
    setLoading(true); setErr(null);
    const b = BASE_RATES[ccy] ?? BASE_RATES.USD;
    try {
      const res = await apiCall<FxwbResponse>('/api/v1/desk/fx-hedged-wb', 'POST', {
        base_currency: ccy, base_short_rate_pct: b.short, base_10y_yield_pct: b.y10, sovereigns: SOVEREIGNS_SEED,
      });
      setData(res);
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, []);

  const [liveNote, setLiveNote] = useState<string | null>(null);
  const loadLive = useCallback(async (ccy: string) => {
    setLoading(true); setErr(null); setLiveNote(null);
    try {
      const live = await apiCall<FxwbResponse & { available?: boolean; sources_ok?: string[]; error?: string }>(
        `/api/v1/desk/fx-hedged-wb/live?base_currency=${encodeURIComponent(ccy)}`,
      );
      if (!live.available) {
        setLiveNote(`Live sovereign feeds unavailable (${live.error ?? 'offline'}).`);
      } else {
        setData(live);
        setLiveNote(`Live official curves: ${(live.sources_ok ?? []).join(', ')}`);
      }
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { void run(base); }, [base, run]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] text-text-tertiary">Investor Base Currency:</span>
        {Object.keys(BASE_RATES).map((c) => (
          <button key={c} type="button" onClick={() => setBase(c)}
            className={cn('px-2.5 py-1 text-xs font-mono border', base === c ? 'border-bloomberg text-bloomberg bg-bloomberg/10' : 'border-border text-text-secondary')}>
            {c}
          </button>
        ))}
        <button type="button" className={btn} onClick={() => void loadLive(base)}>Load Live G7/G10 Curves</button>
      </div>
      {liveNote && <div className="text-[11px] font-mono text-text-tertiary">{liveNote}</div>}
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Calculating FX-hedged yields…" />}
      {data && (
        <Panel title={`10Y Sovereign Yields Hedged into ${data.base_currency}`}>
          <FxwbComparisonChart sovereigns={data.sovereigns} baseCurrency={data.base_currency} />
          <table className="mt-2 w-full text-[11px] font-mono tabular-nums">
            <thead><tr className="border-b border-border text-text-tertiary text-left">
              <th className="py-1">Country</th><th className="py-1">CCY</th><th className="py-1 text-right">Unhedged 10Y</th>
              <th className="py-1 text-right">FX Hedge (bp)</th><th className="py-1 text-right">Hedged 10Y</th>
              <th className="py-1 text-right">vs {data.base_currency} 10Y</th><th className="py-1 pl-3">Basis</th>
            </tr></thead>
            <tbody>{data.sovereigns.map((r) => (
              <tr key={r.country} className="border-b border-border-subtle">
                <td className="py-1">{r.country}</td>
                <td className="py-1">{r.currency}</td>
                <td className="py-1 text-right">{fixedDp(r.unhedged_10y_pct, 2)}%</td>
                <td className={cn('py-1 text-right', r.fx_hedge_pickup_bps >= 0 ? 'text-green' : 'text-red')}>{r.fx_hedge_pickup_bps >= 0 ? '+' : ''}{fixedDp(r.fx_hedge_pickup_bps, 0)}</td>
                <td className="py-1 text-right font-semibold text-bloomberg">{fixedDp(r.hedged_10y_pct, 2)}%</td>
                <td className="py-1 text-right">{r.spread_vs_domestic_bps != null ? `${r.spread_vs_domestic_bps >= 0 ? '+' : ''}${fixedDp(r.spread_vs_domestic_bps, 0)} bp` : '—'}</td>
                <td className="py-1 pl-3 text-text-tertiary">{r.hedge_basis.replace(/_/g, ' ')}</td>
              </tr>
            ))}</tbody>
          </table>
        </Panel>
      )}
    </div>
  );
}

// ── 6. FIATTR — Unified Multi-Asset PORT Attribution ─────────────────────────
interface FiattrResponse {
  nav: number; total_pnl: number; total_return_bps: number | null; reconciles_exactly: boolean;
  components_pnl: Record<string, number>; components_bps: Record<string, number | null>;
}

const SAMPLE_ATTRIBUTION_BOOK = [
  { symbol: 'UST10Y', asset_class: 'bond', market_value: 4_000_000, total_pnl: 65_000, yield_pct: 4.4, period_days: 30, duration: 8.0, convexity: 75, roll_down_bps: -2, parallel_shift_bps: -15 },
  { symbol: 'EUR_BUND', asset_class: 'bond', market_value: 2_000_000, total_pnl: 18_000, yield_pct: 2.4, period_days: 30, duration: 8.5, parallel_shift_bps: -5, fx_spot_return: -0.01, fx_hedge_pnl: 21_000 },
  { symbol: 'SPY', asset_class: 'etf', market_value: 3_000_000, total_pnl: 90_000, market_beta: 1.0, benchmark_return: 0.028 },
  { symbol: 'CL_FUT', asset_class: 'commodity', market_value: 1_000_000, total_pnl: 25_000, roll_yield_return: 0.008 },
];

export function FiattrView() {
  const [nav, setNav] = useState('10000000');
  const [data, setData] = useState<FiattrResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const res = await apiCall<FiattrResponse>('/api/v1/desk/port-attribution', 'POST', {
        nav: Number(nav) || 10_000_000, positions: SAMPLE_ATTRIBUTION_BOOK,
      });
      setData(res);
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, [nav]);

  // Run initial seed computation once on mount; never overwrite Load Live results when form inputs sync
  useEffect(() => { void run(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <Field label="Fund NAV"><input className={inp} value={nav} onChange={(e) => setNav(e.target.value)} /></Field>
        <button type="submit" className={btn}>Run Multi-Asset Attribution</button>
      </form>
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Decomposing multi-asset P&L…" />}
      {data && (
        <>
          <div className="grid grid-cols-3 gap-2">
            <Stat label="Total P&L" value={fmtMoney(data.total_pnl)} />
            <Stat label="Total Return" value={data.total_return_bps != null ? `${fixedDp(data.total_return_bps, 1)} bp` : '—'} />
            <Stat label="Reconciliation" value={data.reconciles_exactly ? 'EXACT' : 'CHECK'} sub="Sum of legs == Total P&L" />
          </div>
          <Panel title="Campisi Fixed-Income + FX + Equity / Commodity Attribution">
            <FiattrWaterfallChart componentsPnl={data.components_pnl} />
            <table className="mt-2 w-full text-[11px] font-mono tabular-nums">
              <thead><tr className="border-b border-border text-text-tertiary text-left">
                <th className="py-1">Component</th><th className="py-1 text-right">P&L</th><th className="py-1 text-right">Contribution (bp)</th>
              </tr></thead>
              <tbody>{Object.entries(data.components_pnl).map(([k, v]) => (
                <tr key={k} className="border-b border-border-subtle">
                  <td className="py-1">{k.replace(/_/g, ' ')}</td>
                  <td className={cn('py-1 text-right', v >= 0 ? 'text-green' : 'text-red')}>{fmtMoney(v)}</td>
                  <td className="py-1 text-right">{data.components_bps[k] != null ? `${fixedDp(data.components_bps[k]!, 2)} bp` : '—'}</td>
                </tr>
              ))}</tbody>
            </table>
          </Panel>
        </>
      )}
    </div>
  );
}

// ── 7. REPO — OFR Short-Term Funding Monitor & Primary Dealer Stress ─────────
interface RepoSeriesPoint { mnemonic: string; as_of: string; value: number; change: number | null; }
interface RepoStressResponse {
  available: boolean; source: string; as_of?: string; error?: string;
  stress_regime?: string; stress_flags?: string[];
  spreads_bps?: { sofr_minus_effr: number | null; sofr_minus_tgcr: number | null; gcf_minus_triparty: number | null };
  series?: Record<string, RepoSeriesPoint>;
}

export function RepoStressView() {
  const [data, setData] = useState<RepoStressResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      setData(await apiCall<RepoStressResponse>('/api/v1/desk/funding-stress/live'));
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="text-[11px] font-mono text-text-tertiary">Official US Treasury OFR Short-Term Funding Monitor + NY Fed Primary Dealer Fails</div>
        <button type="button" className={btn} onClick={() => void load()}>Refresh OFR Feed</button>
      </div>
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Fetching OFR STFM funding & repo series…" />}
      {data && !data.available && <ErrorBox msg={`OFR feed unavailable: ${data.error ?? 'offline'}`} />}
      {data && data.available && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <Stat label="Funding Stress Regime" value={data.stress_regime ?? 'NORMAL'} sub={data.as_of ?? ''} />
            <Stat label="SOFR − EFFR" value={data.spreads_bps?.sofr_minus_effr != null ? `${fixedDp(data.spreads_bps.sofr_minus_effr, 1)} bp` : '—'} />
            <Stat label="GCF − TriParty Repo" value={data.spreads_bps?.gcf_minus_triparty != null ? `${fixedDp(data.spreads_bps.gcf_minus_triparty, 1)} bp` : '—'} />
            <Stat label="SOFR − TGCR" value={data.spreads_bps?.sofr_minus_tgcr != null ? `${fixedDp(data.spreads_bps.sofr_minus_tgcr, 1)} bp` : '—'} />
          </div>
          {data.stress_flags && data.stress_flags.length > 0 && (
            <div className="border border-red/50 bg-red/10 px-3 py-2 text-xs font-mono text-red">
              Active Alerts: {data.stress_flags.join(' · ')}
            </div>
          )}
          {data.series && Object.keys(data.series).length > 0 && (
            <Panel title="Overnight & Term Money-Market Funding Ladder (%)">
              <RepoRatesChart series={data.series} />
            </Panel>
          )}
          <Panel title={`OFR Funding & Primary Dealer Series (${data.source})`}>
            <table className="w-full text-[11px] font-mono tabular-nums">
              <thead><tr className="border-b border-border text-text-tertiary text-left">
                <th className="py-1">Metric</th><th className="py-1">OFR Mnemonic</th><th className="py-1">As Of</th>
                <th className="py-1 text-right">Level</th><th className="py-1 text-right">1d Chg</th>
              </tr></thead>
              <tbody>{Object.entries(data.series ?? {}).map(([k, pt]) => (
                <tr key={k} className="border-b border-border-subtle">
                  <td className="py-1">{k.replace(/_/g, ' ')}</td>
                  <td className="py-1 text-text-tertiary">{pt.mnemonic}</td>
                  <td className="py-1">{pt.as_of}</td>
                  <td className="py-1 text-right text-bloomberg">{fixedDp(pt.value, 3)}</td>
                  <td className="py-1 text-right">{pt.change != null ? `${pt.change >= 0 ? '+' : ''}${fixedDp(pt.change, 3)}` : '—'}</td>
                </tr>
              ))}</tbody>
            </table>
          </Panel>
        </>
      )}
    </div>
  );
}

// ── 8. VOLS — CBOE Cross-Asset Implied Vol Term Structure & Tail Skew ────────
interface VolQuote { as_of: string; close: number; change_1d: number | null; pctile_1y: number; min_1y: number; max_1y: number; }
interface VolSurfaceResponse {
  available: boolean; source: string;
  quotes?: Record<string, VolQuote>;
  term_structure?: { vix9d: number | null; vix_1m: number | null; vix_3m: number | null; vix_6m: number | null; vix_to_vix3m_ratio: number | null; vix3m_minus_vix: number | null; regime: string };
  tail_and_vol_of_vol?: { skew: number | null; vvix: number | null; tail_regime: string };
  errors?: Record<string, string>;
}

export function VolSurfaceView() {
  const [data, setData] = useState<VolSurfaceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      setData(await apiCall<VolSurfaceResponse>('/api/v1/desk/vol-surface/live'));
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="text-[11px] font-mono text-text-tertiary">Official CBOE Implied Volatility Term Structure, Tail Skew & Commodity Vol</div>
        <button type="button" className={btn} onClick={() => void load()}>Refresh CBOE Surface</button>
      </div>
      {err && <ErrorBox msg={err} />}
      {loading && !data && <Loading label="Loading CBOE cross-asset volatility indices…" />}
      {data && !data.available && <ErrorBox msg="CBOE volatility surface currently unreachable." />}
      {data && data.available && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <Stat label="Term Regime" value={data.term_structure?.regime.replace(/_/g, ' ') ?? 'UNKNOWN'}
              sub={data.term_structure?.vix_to_vix3m_ratio != null ? `VIX/VIX3M ${fixedDp(data.term_structure.vix_to_vix3m_ratio, 3)}` : ''} />
            <Stat label="VIX3M − VIX" value={data.term_structure?.vix3m_minus_vix != null ? `${data.term_structure.vix3m_minus_vix >= 0 ? '+' : ''}${fixedDp(data.term_structure.vix3m_minus_vix, 2)}` : '—'} />
            <Stat label="CBOE SKEW" value={data.tail_and_vol_of_vol?.skew != null ? fixedDp(data.tail_and_vol_of_vol.skew, 1) : '—'}
              sub={data.tail_and_vol_of_vol?.tail_regime.replace(/_/g, ' ') ?? ''} />
            <Stat label="VVIX (Vol of Vol)" value={data.tail_and_vol_of_vol?.vvix != null ? fixedDp(data.tail_and_vol_of_vol.vvix, 1) : '—'} />
          </div>
          {data.term_structure && (
            <Panel title="CBOE VIX Implied Volatility Term Structure (9D → 6M)">
              <VolTermCurveChart term={data.term_structure} />
            </Panel>
          )}
          <Panel title="Cross-Asset Implied Volatility Matrix (1Y Percentile & Range)">
            <table className="w-full text-[11px] font-mono tabular-nums">
              <thead><tr className="border-b border-border text-text-tertiary text-left">
                <th className="py-1">Index</th><th className="py-1">As Of</th><th className="py-1 text-right">Close</th>
                <th className="py-1 text-right">1d Chg</th><th className="py-1 text-right">1Y Pctile</th><th className="py-1 text-right">1Y Range</th>
              </tr></thead>
              <tbody>{Object.entries(data.quotes ?? {}).map(([sym, q]) => (
                <tr key={sym} className="border-b border-border-subtle">
                  <td className="py-1 font-semibold">{sym}</td>
                  <td className="py-1 text-text-tertiary">{q.as_of}</td>
                  <td className="py-1 text-right text-bloomberg">{fixedDp(q.close, 2)}</td>
                  <td className={cn('py-1 text-right', (q.change_1d ?? 0) > 0 ? 'text-red' : 'text-green')}>
                    {q.change_1d != null ? `${q.change_1d >= 0 ? '+' : ''}${fixedDp(q.change_1d, 2)}` : '—'}
                  </td>
                  <td className="py-1 text-right">
                    <div className="inline-flex items-center justify-end gap-1.5">
                      <div className="hidden sm:block h-1.5 w-14 overflow-hidden rounded-full bg-surface-3">
                        <div
                          className={cn('h-full rounded-full', q.pctile_1y >= 80 ? 'bg-red' : q.pctile_1y >= 55 ? 'bg-amber' : 'bg-green')}
                          style={{ width: `${Math.max(4, Math.min(100, q.pctile_1y))}%` }}
                        />
                      </div>
                      <span>{fixedDp(q.pctile_1y, 0)}%</span>
                    </div>
                  </td>
                  <td className="py-1 text-right text-text-tertiary">{fixedDp(q.min_1y, 1)} – {fixedDp(q.max_1y, 1)}</td>
                </tr>
              ))}</tbody>
            </table>
          </Panel>
        </>
      )}
    </div>
  );
}

// ── 9. MRSK — Institutional Macro Risk, Cash Ledger, Feeds & Reg Ops ─────────
interface MacroSensResp { total_dv01?: number; total_cs01?: number; net_fx_notional_base?: number; net_option_delta?: number; gross_margin_util_pct?: number; }
interface FeedStatusResp { configured_count: number; domains?: Record<string, { configured: boolean; provider?: string; mode?: string }>; }
interface CashResp { cash_balances?: Record<string, number>; }

export function MacroRiskOpsView() {
  const [risk, setRisk] = useState<MacroSensResp | null>(null);
  const [feeds, setFeeds] = useState<FeedStatusResp | null>(null);
  const [cash, setCash] = useState<CashResp | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [opsNote, setOpsNote] = useState<string | null>(null);
  const [flowAmt, setFlowAmt] = useState('100000');
  const [flowCcy, setFlowCcy] = useState('USD');
  const [alphaOut, setAlphaOut] = useState<Record<string, unknown> | null>(null);
  const [cotRows, setCotRows] = useState<Array<{ contract?: string; name?: string; asset_class?: string; z_score?: number; pctile_3y?: number; net_spec?: number; as_of?: string }>>([]);
  const [cashStatus, setCashStatus] = useState<'ok' | 'restricted' | 'error'>('ok');
  const theme = useChartTheme();

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    const errors: string[] = [];
    try {
      const [r, f, c] = await Promise.all([
        apiCall<MacroSensResp>('/api/v1/risk/macro-sensitivities').catch((e) => { errors.push(`Risk: ${errorMessage(e)}`); return null; }),
        apiCall<FeedStatusResp>('/api/v1/data/institutional-feeds').catch((e) => { errors.push(`Feeds: ${errorMessage(e)}`); return null; }),
        apiCall<CashResp>('/api/v1/accounting/cash')
          .then((res) => { setCashStatus('ok'); return res; })
          .catch((e) => {
            const msg = errorMessage(e);
            setCashStatus(/401|403|forbidden|unauth|role/i.test(msg) ? 'restricted' : 'error');
            return null;
          }),
      ]);
      setRisk(r); setFeeds(f); setCash(c);
      if (errors.length && !r && !f) setErr(errors.join(' · '));
    } catch (e) { setErr(errorMessage(e)); } finally { setLoading(false); }
  }, []);

  const recordFlow = useCallback(async () => {
    setErr(null); setOpsNote(null);
    try {
      const r = await apiCall<{ id?: number; amount_base?: number; currency?: string }>('/api/v1/accounting/capital-flows', 'POST', {
        flow_date: new Date().toISOString().slice(0, 10),
        kind: 'subscription',
        amount_base: Number(flowAmt) || 100_000,
        currency: flowCcy,
      });
      setOpsNote(`Recorded capital flow #${r.id ?? ''} (${r.currency ?? flowCcy} ${fmtMoney(r.amount_base ?? 0)}).`);
      void load();
    } catch (e) { setErr(errorMessage(e)); }
  }, [flowAmt, flowCcy, load]);

  const verifyAudit = useCallback(async () => {
    setErr(null); setOpsNote(null);
    try {
      const r = await apiCall<{ ok?: boolean; verified?: boolean; entries?: number; count?: number }>('/api/v1/audit/verify');
      const ok = Boolean(r.ok ?? r.verified ?? false);
      setOpsNote(`Audit hash-chain integrity: ${ok ? 'VERIFIED' : 'MISMATCH / UNVERIFIED'} (${r.entries ?? r.count ?? 0} entries).`);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);

  const runAlphaSleeve = useCallback(async (sleeve: 'fx-carry' | 'rates-carry' | 'commodity-carry') => {
    setErr(null);
    const payloads: Record<string, Record<string, unknown>> = {
      'fx-carry': { short_rates: { USD: 0.045, EUR: 0.025, JPY: 0.005, MXN: 0.095, AUD: 0.041 }, vols: { EUR: 0.08, JPY: 0.11, MXN: 0.14, AUD: 0.10 } },
      'rates-carry': { curves: { USD: { cash: 0.045, '2y': 0.041, '5y': 0.043, '10y': 0.045 }, EUR: { cash: 0.025, '2y': 0.021, '5y': 0.023, '10y': 0.026 } } },
      'commodity-carry': { term_structures: { CL: { front_price: 72, deferred_price: 69.5, dte_diff_days: 90 }, NG: { front_price: 2.8, deferred_price: 3.2, dte_diff_days: 90 } }, vols: { CL: 0.30, NG: 0.45 } },
    };
    try {
      setAlphaOut(await apiCall<Record<string, unknown>>(`/api/v1/desk/macro-alpha/${sleeve}`, 'POST', payloads[sleeve]));
    } catch (e) { setErr(errorMessage(e)); }
  }, []);

  const runLiveAlpha = useCallback(async () => {
    setErr(null); setOpsNote(null);
    try {
      const r = await apiCall<Record<string, unknown>>('/api/v1/desk/macro-alpha/live?base_currency=USD');
      setAlphaOut(r);
      const srcs = Array.isArray(r.sources_ok) ? (r.sources_ok as string[]).join(', ') : '';
      setOpsNote(r.available ? `Hydrated live FX & Rates carry sleeves (${srcs}).` : `Live alpha sleeves unavailable: ${String(r.reason ?? 'offline')}`);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);

  const runMasterAllocator = useCallback(async () => {
    setErr(null); setOpsNote(null);
    try {
      const r = await apiCall<Record<string, unknown>>('/api/v1/desk/multi-sleeve-allocator?base_currency=USD');
      setAlphaOut(r);
      setOpsNote(`Master Multi-Sleeve Allocator computed (gross ${String(r.gross_exposure ?? '—')}×, net ${String(r.net_exposure ?? '—')}×).`);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);

  const runTimeMachine = useCallback(async () => {
    setErr(null); setOpsNote(null);
    try {
      const r = await apiCall<{ snapshots?: unknown[]; entries?: unknown[]; count?: number }>('/api/v1/audit/time-machine');
      const n = r.count ?? r.snapshots?.length ?? r.entries?.length ?? 0;
      setOpsNote(`PIT Audit Time-Machine verified (${n} historical state snapshots available).`);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);

  const alphaChartOption = useMemo<EChartsCoreOption | null>(() => {
    if (!alphaOut) return null;
    // Extract numeric weights map from either live payload (fx_carry.weights) or single-sleeve payload (weights)
    const fxW = (alphaOut.fx_carry as { weights?: Record<string, number> } | undefined)?.weights;
    const directW = alphaOut.weights as Record<string, number> | undefined;
    const weights = fxW ?? directW;
    if (!weights || typeof weights !== 'object') return null;
    const entries = Object.entries(weights).filter(([, v]) => typeof v === 'number' && Number.isFinite(v));
    if (!entries.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 44, top: 8, bottom: 16, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      yAxis: { ...ax, type: 'category', inverse: true, data: entries.map(([k]) => k), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        type: 'bar',
        barMaxWidth: 14,
        data: entries.map(([, v]) => {
          const pctVal = Number(fixedDp(v * 100, 1));
          return { value: pctVal, itemStyle: { borderRadius: pctVal >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4], color: pctVal >= 0 ? alpha(theme.green, 0.82) : alpha(theme.red, 0.82) } };
        }),
        label: { show: true, position: 'right', formatter: '{c}%', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.borderStrong }, label: { show: false }, data: [{ xAxis: 0 }] },
      }],
    };
  }, [alphaOut, theme]);

  const cotChartOption = useMemo<EChartsCoreOption | null>(() => {
    const scored = cotRows
      .filter((r) => typeof r.z_score === 'number' && Number.isFinite(r.z_score))
      .sort((a, b) => Math.abs(b.z_score ?? 0) - Math.abs(a.z_score ?? 0))
      .slice(0, 10);
    if (!scored.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 40, top: 8, bottom: 18, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}σ` },
      xAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}σ', color: theme.mutedText, fontSize: 10 } },
      yAxis: { ...ax, type: 'category', inverse: true, data: scored.map((r) => r.name ?? r.contract ?? '—'), axisLine: { show: false }, splitLine: { show: false } },
      series: [{
        name: 'Net Spec Z-Score',
        type: 'bar',
        barMaxWidth: 14,
        data: scored.map((r) => {
          const z = Number(fixedDp(r.z_score ?? 0, 2));
          return { value: z, itemStyle: { borderRadius: z >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4], color: z >= 1.5 ? alpha(theme.red, 0.82) : z <= -1.5 ? alpha(theme.green, 0.82) : alpha(theme.series[0], 0.75) } };
        }),
        label: { show: true, position: 'right', formatter: '{c}σ', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.borderStrong }, label: { show: false }, data: [{ xAxis: 0 }] },
      }],
    };
  }, [cotRows, theme]);

  const loadCot28 = useCallback(async () => {
    setErr(null); setOpsNote(null);
    try {
      const r = await apiCall<{ contracts?: Array<{ contract?: string; name?: string; asset_class?: string; z_score?: number; pctile_3y?: number; net_spec?: number; as_of?: string }>; rows?: Array<{ contract?: string; name?: string; asset_class?: string; z_score?: number; pctile_3y?: number; net_spec?: number; as_of?: string }> }>('/api/v1/desk/cot-institutional');
      const rows = r.contracts ?? r.rows ?? [];
      setCotRows(rows);
      setOpsNote(`Loaded 28-contract institutional CFTC TFF + Disaggregated COT (${rows.length} contracts).`);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[11px] font-mono text-text-tertiary">Institutional Macro Sensitivities, Accounting Ledger, Audit Chain &amp; Alpha Sleeves</div>
        <div className="flex flex-wrap gap-1.5">
          <button type="button" className={btn} onClick={() => void verifyAudit()}>Verify Audit Chain</button>
          <button type="button" className={btn} onClick={() => void runTimeMachine()}>Audit Time-Machine</button>
          <button type="button" className={btn} onClick={() => void loadCot28()}>Load 28-COT{cotRows.length > 0 ? ` (${cotRows.length})` : ''}</button>
          <button type="button" className={btn} onClick={() => void load()}>Refresh Ops Snapshot</button>
        </div>
      </div>
      {opsNote && <div role="status" className="border border-green/40 bg-green/10 px-3 py-1.5 text-xs font-mono text-green">{opsNote}</div>}
      {err && <ErrorBox msg={err} />}
      {loading && !risk && !feeds && <Loading label="Loading macro risk & operational telemetry…" />}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <Stat label="Portfolio DV01" value={risk?.total_dv01 != null ? fmtMoney(risk.total_dv01) : '—'} />
        <Stat label="Portfolio CS01" value={risk?.total_cs01 != null ? fmtMoney(risk.total_cs01) : '—'} />
        <Stat label="Configured Feeds" value={feeds ? `${feeds.configured_count} / ${Object.keys(feeds.domains ?? {}).length}` : '—'} />
        <Stat
          label="Cash Currencies"
          value={cash ? String(Object.keys(cash.cash_balances ?? {}).length) : cashStatus === 'restricted' ? 'Restricted' : 'Unavailable'}
          sub={cashStatus === 'error' ? 'Feed/API error' : 'PM / Risk RBAC'}
        />
      </div>
      {feeds?.domains && (
        <Panel title="Institutional Data Feed Domains">
          <table className="w-full text-[11px] font-mono tabular-nums">
            <thead><tr className="border-b border-border text-text-tertiary text-left">
              <th className="py-1">Domain</th><th className="py-1">Provider</th><th className="py-1">Status</th>
            </tr></thead>
            <tbody>{Object.entries(feeds.domains).map(([dom, st]) => (
              <tr key={dom} className="border-b border-border-subtle">
                <td className="py-1">{dom}</td>
                <td className="py-1 text-text-tertiary">{st.provider ?? 'unconfigured'}</td>
                <td className={cn('py-1', st.configured ? 'text-green' : 'text-text-tertiary')}>{st.configured ? 'ACTIVE' : 'UNCONFIGURED'}</td>
              </tr>
            ))}</tbody>
          </table>
        </Panel>
      )}
      {cash?.cash_balances && Object.keys(cash.cash_balances).length > 0 && (
        <Panel title="Multi-Currency Cash Ledger">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono">
            {Object.entries(cash.cash_balances).map(([ccy, amt]) => (
              <div key={ccy} className="border border-border-subtle p-2"><div className="text-text-tertiary">{ccy}</div><div>{fmtMoney(amt)}</div></div>
            ))}
          </div>
        </Panel>
      )}
      {cotRows.length > 0 && (
        <Panel title={`28-Contract Institutional CFTC COT Positioning (${cotRows.length} contracts)`}>
          {cotChartOption && <div className="mb-2"><EChart height={210} ariaLabel="Top extreme CFTC COT positioning z-scores" option={cotChartOption} /></div>}
          <div className="max-h-64 overflow-auto">
            <table className="w-full text-[11px] font-mono tabular-nums">
              <thead className="sticky top-0 bg-surface-1">
                <tr className="border-b border-border text-text-tertiary text-left">
                  <th className="py-1">Contract</th><th className="py-1">Asset Class</th>
                  <th className="py-1 text-right">Net Spec</th><th className="py-1 text-right">Z-Score</th>
                  <th className="py-1 text-right">3Y Pctile</th><th className="py-1 text-right">As Of</th>
                </tr>
              </thead>
              <tbody>
                {cotRows.map((c, idx) => (
                  <tr key={c.contract ?? c.name ?? idx} className="border-b border-border-subtle">
                    <td className="py-1 font-medium text-text-primary">{c.name ?? c.contract ?? '—'}</td>
                    <td className="py-1 text-text-tertiary">{c.asset_class ?? '—'}</td>
                    <td className="py-1 text-right">{c.net_spec != null ? c.net_spec.toLocaleString() : '—'}</td>
                    <td className={cn('py-1 text-right', (c.z_score ?? 0) >= 1.5 ? 'text-red' : (c.z_score ?? 0) <= -1.5 ? 'text-green' : '')}>
                      {c.z_score != null ? `${c.z_score >= 0 ? '+' : ''}${fixedDp(c.z_score, 2)}σ` : '—'}
                    </td>
                    <td className="py-1 text-right">{c.pctile_3y != null ? `${fixedDp(c.pctile_3y, 0)}%` : '—'}</td>
                    <td className="py-1 text-right text-text-tertiary">{c.as_of ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <Panel title="Multi-Asset Accounting Operations (PM / Risk RBAC)">
          <div className="flex flex-wrap gap-2 items-end">
            <Field label="Currency"><input className={cn(inp, 'w-16')} value={flowCcy} maxLength={3} onChange={(e) => setFlowCcy(e.target.value.toUpperCase())} /></Field>
            <Field label="Subscription"><input className={inp} value={flowAmt} onChange={(e) => setFlowAmt(e.target.value)} /></Field>
            <button type="button" className={btn} onClick={() => void recordFlow()}>Post Capital Flow</button>
          </div>
        </Panel>
        <Panel title="Macro Quant Alpha Sleeves (Live Official &amp; Simulator)">
          <div className="flex flex-wrap gap-1.5 mb-2">
            <button type="button" className={btn} onClick={() => void runMasterAllocator()}>Master Multi-Sleeve Allocator</button>
            <button type="button" className={btn} onClick={() => void runLiveAlpha()}>Live G7 FX &amp; Rates Carry</button>
            <button type="button" className={btn} onClick={() => void runAlphaSleeve('fx-carry')}>FX Carry/Value</button>
            <button type="button" className={btn} onClick={() => void runAlphaSleeve('rates-carry')}>Rates Curve Carry</button>
            <button type="button" className={btn} onClick={() => void runAlphaSleeve('commodity-carry')}>Commodity Roll Carry</button>
          </div>
          {alphaChartOption && (
            <div className="mb-2">
              <EChart height={155} ariaLabel="Macro alpha sleeve target weights" option={alphaChartOption} />
            </div>
          )}
          {alphaOut && (
            <details className="text-[10px] font-mono text-text-tertiary">
              <summary className="cursor-pointer hover:text-text-primary">Inspect raw sleeve payload</summary>
              <pre className="mt-1 max-h-36 overflow-auto border border-border-subtle bg-surface-2 p-2 text-text-secondary">
                {JSON.stringify(alphaOut, null, 2)}
              </pre>
            </details>
          )}
        </Panel>
      </div>
    </div>
  );
}
