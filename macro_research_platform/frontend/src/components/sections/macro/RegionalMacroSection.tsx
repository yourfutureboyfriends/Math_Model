/**
 * Global Macro monitor — Americas, Europe, Asia-Pacific and emerging markets side by side.
 *
 * Reads /api/v1/global-macro: BIS policy rates (and every central-bank move in the last
 * 120 days), OECD/Eurostat CPI, unemployment, GDP and yields, Yahoo equity indices and FX.
 * Every number carries its reporting period and source on hover, and a dot when it is
 * behind its release calendar. Replaces the old regional table, whose FRED/OECD series had
 * stopped updating in early 2025.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BarList } from '@/components/ui/BarList';
import { CsvButton } from '@/components/ui/CsvButton';
import { useApiData } from '@/hooks/useApiData';
import { Globe, RefreshCw } from 'lucide-react';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { CentralBanksNextResponse } from '@/types/macro';
import { useStickyState } from '@/lib/stickyState';
import { Drawer } from './workspace/shared';
import { MacroSeriesChart, RangeControl } from './workspace/MacroSeriesChart';
import type { Range } from './workspace/seriesChart.lib';
import { type Cell, type Common, type Field, type Mode, type Point, commonPeriod, commonStatusText, definitionNotes, display, exportTable } from './RegionalMacroSection.lib';

interface Economy {
  code: string; name: string; region: string; cb: string; target: number | null; ccy: string; note?: string;
  policy: { available: boolean; rate?: number; as_of?: string; change_12m_bp?: number | null; stance?: string;
            last_move?: { date: string; from: number; to: number; bp: number } | null; state?: string; reason?: string };
  cpi: Cell; core_cpi: Cell; unemployment: Cell; wages?: Cell; gdp: Cell; ten_year: Cell; three_month: Cell;
  ten_year_live?: { value: number; date: string };
  real_policy_rate: number | null; policy_vs_fed_bp: number | null; inflation_gap: number | null;
  ten_year_vs_us_bp: number | null; curve_bp: number | null; ten_year_vs_us_period?: string | null; curve_period?: string | null; quadrant: string | null; trend_growth: number | null;
  history?: Partial<Record<Field | 'policy', Point[]>>;
  history_window?: { monthly_from: string; quarterly_from: string; note: string };
  real_policy_rate_basis?: string | null;
  equity: { index: string; level: number | null; as_of: string | null; change_1d: number | null;
            return_1m: number | null; return_ytd: number | null; return_ytd_usd: number | null };
  fx: { pair: string; spot: number | null; as_of: string | null; ccy_vs_usd_1m: number | null; ccy_vs_usd_ytd: number | null } | null;
}
interface GlobalMacro {
  available: boolean; as_of: string; regions: string[]; economies: Economy[];
  recent_policy_moves: { economy: string; date: string; from: number; to: number; bp: number }[];
  sources: Record<string, { source_status: string; fetched_at?: number; error?: string }>; notes: string[];
  definitions?: Record<string, string>;
  coverage?: { economies: number; indicators: string[]; missing: Record<string, string[]>; unsupported_note: string };
}
type Shown = ReturnType<typeof display>;

type Tab = 'macro' | 'rates' | 'markets';
const QUAD_TONE: Record<string, string> = {
  goldilocks: 'text-green', reflation: 'text-amber', stagflation: 'text-red', slowdown: 'text-blue',
};
const STALE_DOT: Record<string, string> = { LATE: 'bg-amber', MISSING_PERIODS: 'bg-red' };

const num = (v: number | null | undefined, d = 2, suffix = '') =>
  v == null || !Number.isFinite(v) ? '—' : `${fixedDp(v, d)}${suffix}`;
const signed = (v: number | null | undefined, d = 1, suffix = '%') =>
  v == null || !Number.isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${fixedDp(v, d)}${suffix}`;
const tone = (v: number | null | undefined) => (v == null ? 'text-text-tertiary' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : '');

const STATE_GLYPH: Record<string, string> = { LATE: '▲', MISSING_PERIODS: '▲▲', DUE: '◐' };

function V({ c, d = 1, suffix = '%', shown }: { c: Cell; d?: number; suffix?: string; shown?: Shown }) {
  const value = shown ? shown.value : c.value;
  const period = shown ? shown.period : (c.value_period ?? c.period);
  const unit = c.unit ? ` · ${c.unit.label}${c.unit.measure ? ` (${c.unit.measure})` : ''}${c.unit.adjustment && c.unit.adjustment !== 'n/a' ? `, ${c.unit.adjustment.toUpperCase()}` : ''}` : '';
  const title = value == null ? (shown?.reason ?? 'Not available for this economy')
    : `${c.source}${unit} · period ${period}${c.state !== 'CURRENT' ? ` · ${c.state.toLowerCase().replace('_', ' ')}` : ''}`
      + (c.next_expected_release ? ` · next ~${c.next_expected_release}` : '')
      + (c.note && !shown ? ` · ${c.note}` : '')
      + (c.retained ? ` · RETAINED: source ${c.retained.source} failed (${c.retained.source_status}); value from the copy fetched ${c.retained.fetched_at ? new Date(c.retained.fetched_at * 1000).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : 'at an unknown time'}` : '');
  return (
    <span title={title} aria-label={title} className="inline-flex items-center justify-end gap-1">
      {STALE_DOT[c.state] && value != null && <span className={`text-[9px] ${STALE_DOT[c.state].replace('bg-', 'text-')}`} aria-hidden>{STATE_GLYPH[c.state]}</span>}
      {c.retained && value != null && <span className="text-[9px] text-amber" aria-hidden>⟲</span>}
      <span className={value == null ? 'text-text-tertiary' : ''}>{num(value, d, value == null ? '' : suffix)}</span>
      {period && value != null && <span className="text-text-tertiary text-[10px]">{shortPeriod(period)}</span>}
      {c.note && !shown && value != null && <span className="text-amber text-[9px]" aria-hidden>*</span>}
    </span>
  );
}

function shortPeriod(p: string) {
  if (p.includes('-Q')) return p.slice(2).replace('-', '');      // 26Q2
  const [y, m] = p.split('-');
  return `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m) - 1] ?? m}${y.slice(2)}`;
}

export function RegionalMacroSection() {
  const [data, setData] = useState<GlobalMacro | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [receivedAt, setReceivedAt] = useState<string | null>(null);
  // Filters and selection persist in this browser (view.* keys).
  const [tab, setTab] = useStickyState<Tab>('globalMacro.tab', 'macro');
  const [region, setRegion] = useStickyState<string>('globalMacro.region', 'All');
  const [selected, setSelected] = useStickyState<string[]>('globalMacro.selected', []);
  const [onlySelected, setOnlySelected] = useStickyState<boolean>('globalMacro.onlySelected', false);
  const [mode, setMode] = useStickyState<Mode>('globalMacro.mode', 'latest');
  const [range, setRange] = useStickyState<Range>('globalMacro.range', '1Y');
  const inflight = useRef<AbortController | null>(null);

  // One request at a time: a refresh cancels the one in flight; a failed refresh keeps the last good data on screen.
  const load = useCallback(async () => {
    inflight.current?.abort();
    const controller = new AbortController();
    inflight.current = controller;
    setLoading(true); setError(null);
    const timer = setTimeout(() => controller.abort(), 90_000);
    try {
      const r = await fetch('/api/v1/global-macro', { signal: controller.signal });
      const j = await r.json();
      if (!r.ok) throw new Error(j?.detail || `HTTP ${r.status}`);
      if (inflight.current !== controller) return;
      setData(j); setReceivedAt(new Date().toISOString());
    } catch (e) {
      if (inflight.current !== controller) return;            // superseded
      setError(controller.signal.aborted ? 'Request timed out after 90 s' : (errorMessage(e) || 'Failed to load'));
    } finally { clearTimeout(timer); if (inflight.current === controller) setLoading(false); }
  }, []);
  useEffect(() => { load(); return () => inflight.current?.abort(); }, [load]);

  const toggle = useCallback((code: string) => setSelected(selected.includes(code) ? selected.filter((c) => c !== code) : [...selected, code]), [selected, setSelected]);
  const rows = useMemo(() => (data?.economies ?? []).filter((e) => (region === 'All' || e.region === region)
    && (!onlySelected || !selected.length || selected.includes(e.code))), [data, region, onlySelected, selected]);
  const fields: Field[] = tab === 'rates' ? ['three_month', 'ten_year'] : ['cpi', 'core_cpi', 'unemployment', 'wages', 'gdp'];
  const commons = useMemo(() => Object.fromEntries((['cpi', 'core_cpi', 'unemployment', 'wages', 'gdp', 'ten_year', 'three_month'] as Field[])
    .map((f) => [f, commonPeriod(rows, f)])) as Record<Field, Common>, [rows]);
  const degraded = data ? Object.entries(data.sources).filter(([, s]) => s.source_status !== 'ok') : [];
  const multiples = (selected.length ? rows.filter((r) => selected.includes(r.code)) : rows).slice(0, 12);

  return (
    <div id="regional-macro" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><Globe className="w-3 h-3" /></span>
          <h2 className="section-title">Global Macro</h2>
          <span className="text-2xs text-text-tertiary">Americas · Europe · Asia-Pacific · Emerging markets</span>
        </div>
        <button onClick={load} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !data && <div className="p-3 text-2xs text-text-tertiary">Loading developed-markets data…</div>}
      {error && !data && <div role="alert" className="p-3 text-xs text-amber border border-amber/30 bg-amber-dim">Unavailable — {error} <button type="button" className="underline ml-2" onClick={load}>Retry</button></div>}
      {error && data && <div role="status" className="mb-2 p-1.5 text-2xs font-mono text-amber border border-amber/30 bg-amber-dim">⟲ Refresh failed — showing the data received {receivedAt?.slice(0, 16).replace('T', ' ')} UTC. {error} <button type="button" className="underline ml-2" onClick={load}>Retry</button></div>}

      {data && (
        <div className="space-y-3">
          {/* Central-bank moves */}
          {data.recent_policy_moves.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-2xs text-text-tertiary uppercase tracking-wider mr-1">CB moves · 120d</span>
              {data.recent_policy_moves.slice(0, 10).map((m) => (
                <span key={`${m.economy}-${m.date}`} title={`${m.economy}: ${m.from}% → ${m.to}% on ${m.date}`}
                  className={`text-2xs font-mono px-1.5 py-0.5 border ${m.bp > 0 ? 'border-red/40 text-red' : 'border-green/40 text-green'}`}>
                  {m.economy} {m.bp > 0 ? '+' : ''}{m.bp}bp <span className="text-text-tertiary">{m.date.slice(5)}</span>
                </span>
              ))}
            </div>
          )}

          <NextDecisions />

          <div className="workspace-controls flex flex-wrap items-center gap-2">
            <div className="flex gap-1">
              {(['macro', 'rates', 'markets'] as Tab[]).map((t) => (
                <button key={t} onClick={() => setTab(t)}
                  className={`px-2.5 py-1 text-2xs uppercase border ${tab === t ? 'bg-bloomberg text-bg border-bloomberg' : 'bg-surface-2 text-text-secondary border-border-subtle'}`}>
                  {t}
                </button>
              ))}
            </div>
            <div className="flex gap-1 items-center text-2xs" role="radiogroup" aria-label="Comparison mode">
              {(['latest', 'common'] as Mode[]).map((m) => (
                <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
                  title={m === 'latest' ? 'Each economy\'s newest value, whatever its period' : 'Only values for the same reference period across the compared economies'}
                  className={`px-2 py-0.5 border ${mode === m ? 'border-bloomberg text-bloomberg' : 'border-border-subtle text-text-tertiary'}`}>
                  {m === 'latest' ? 'Latest available' : 'Common period'}
                </button>
              ))}
              <label className="flex items-center gap-1 ml-2 text-text-tertiary">
                <input type="checkbox" checked={onlySelected} onChange={(e) => setOnlySelected(e.target.checked)} />
                only selected ({selected.length})
              </label>
              {selected.length > 0 && <button type="button" className="underline text-text-tertiary" onClick={() => setSelected([])}>clear</button>}
              <CsvButton filename={`global-macro-${tab}-${mode}`} getData={() => exportTable(rows, fields, mode)} />
            </div>
            <div className="flex gap-1 ml-auto">
              {['All', ...data.regions].map((r) => (
                <button key={r} onClick={() => setRegion(r)} aria-pressed={region === r}
                  className={`px-2 py-0.5 text-2xs border ${region === r ? 'border-bloomberg text-bloomberg' : 'border-border-subtle text-text-tertiary hover:text-text-primary'}`}>
                  {r}
                </button>
              ))}
            </div>
          </div>

          {tab === 'macro' && rows.some((e) => e.real_policy_rate != null) && (
            <div className="grid gap-2 lg:grid-cols-2">
              <div className="p-3 bg-surface-1 border border-border">
                <BarList title="Real policy rate (policy − latest CPI y/y, pp): positive = restrictive" diverging labelWidth="7.5rem"
                  fmt={(v) => `${v >= 0 ? '+' : ''}${fixedDp(v, 2)}pp`}
                  data={rows.filter((e) => e.real_policy_rate != null).sort((a, b) => (b.real_policy_rate ?? 0) - (a.real_policy_rate ?? 0))
                    .map((e) => ({ label: e.name, value: e.real_policy_rate, sub: e.cb }))} />
              </div>
              <div className="p-3 bg-surface-1 border border-border">
                <BarList title="Inflation vs target (CPI − target): positive = above target" diverging labelWidth="7.5rem"
                  posColor="#e66767" negColor="#3987e5" fmt={(v) => `${v >= 0 ? '+' : ''}${fixedDp(v, 1)}pp`}
                  data={rows.filter((e) => e.inflation_gap != null).sort((a, b) => (b.inflation_gap ?? 0) - (a.inflation_gap ?? 0))
                    .map((e) => ({ label: e.name, value: e.inflation_gap }))} />
              </div>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-xs font-mono tabular-nums">
              <thead>
                <tr className="text-2xs text-text-tertiary uppercase tracking-wider">
                  <th className="text-left font-normal pb-1 pr-2 font-sans">Economy</th>
                  {tab === 'macro' && <>
                    <th className="text-right font-normal pb-1 px-1.5">Policy</th>
                    <th className="text-left font-normal pb-1 px-1.5">Stance</th>
                    <th className="text-right font-normal pb-1 px-1.5" title={data.definitions?.cpi}>CPI % y/y</th>
                    <th className="text-right font-normal pb-1 px-1.5" title={data.definitions?.core_cpi}>Core % y/y</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="CPI minus the central bank's target">vs tgt</th>
                    <th className="text-right font-normal pb-1 px-1.5" title={data.definitions?.real_policy_rate}>Real rate pp</th>
                    <th className="text-right font-normal pb-1 px-1.5" title={data.definitions?.unemployment}>Unemp. %</th>
                    <th className="text-right font-normal pb-1 px-1.5" title={data.definitions?.wages}>Wages % y/y</th>
                    <th className="text-right font-normal pb-1 px-1.5" title={data.definitions?.gdp}>Real GDP % y/y</th>
                    <th className="text-left font-normal pb-1 px-1.5" title="GDP vs assumed trend, CPI vs target">Quadrant</th>
                  </>}
                  {tab === 'rates' && <>
                    <th className="text-right font-normal pb-1 px-1.5">Policy</th>
                    <th className="text-right font-normal pb-1 px-1.5">12m Δ</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="Policy rate minus the Fed's">vs Fed</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="OECD monthly average">3M</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="OECD monthly average (US latest daily close shown below the table)">10Y</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="Same-month 10Y spread to US Treasuries">vs UST</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="10Y minus 3M, same month">Curve</th>
                  </>}
                  {tab === 'markets' && <>
                    <th className="text-left font-normal pb-1 px-1.5 font-sans">Index</th>
                    <th className="text-right font-normal pb-1 px-1.5">Level</th>
                    <th className="text-right font-normal pb-1 px-1.5">1D</th>
                    <th className="text-right font-normal pb-1 px-1.5">1M</th>
                    <th className="text-right font-normal pb-1 px-1.5">YTD</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="Index return translated into USD">YTD $</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="Local currency vs USD, 1 month">Ccy 1M</th>
                    <th className="text-right font-normal pb-1 px-1.5" title="Local currency vs USD, year to date">Ccy YTD</th>
                  </>}
                </tr>
              </thead>
              <tbody>
                {data.regions.filter((r) => region === 'All' || r === region).map((reg) => (
                  <RegionRows key={reg} region={reg} rows={rows.filter((e) => e.region === reg)} tab={tab} mode={mode}
                    commons={commons} selected={selected} toggle={toggle} />
                ))}
              </tbody>
            </table>
          </div>

          {mode === 'common' && (
            <p className="text-2xs text-text-tertiary" role="status">
              Common period — {fields.map((f) => `${f.replace('_', ' ')}: ${commonStatusText(commons[f])}${commons[f].excluded.length ? ` (excluded, different frequency: ${commons[f].excluded.join(', ')})` : ''}`).join(' · ')}.
              Values from another period are blank, not moved.
              {data.economies[0]?.history_window && ` History searched: monthly from ${data.economies[0].history_window.monthly_from}, quarterly from ${data.economies[0].history_window.quarterly_from}. Matching periods do not mean matching definitions.`}
            </p>
          )}
          {fields.flatMap((f) => definitionNotes(rows, f).map((n) => `${f}: ${n}`)).length > 0 && (
            <p className="text-2xs text-amber">Different definitions in this comparison — {fields.flatMap((f) => definitionNotes(rows, f).map((n) => `${f} ${n}`)).join(' · ')}</p>
          )}

          {multiples.length > 0 && (
            <section aria-label="History by economy">
              <div className="flex flex-wrap items-center gap-2 mb-1">
                <h3 className="text-2xs text-text-tertiary uppercase tracking-wider">History · {selected.length ? 'selected economies' : 'first 12 shown'} · CPI and policy rate</h3>
                <RangeControl value={range} onChange={setRange} label="Global Macro history" />
                <span className="text-[10px] text-text-tertiary">Cursors link across charts of the same indicator and frequency. OECD/BIS supply no publication timestamps here, so no release markers are drawn.</span>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4 gap-2">
                {multiples.map((e) => (
                  <div key={e.code} className="border border-border bg-surface-1 p-1.5">
                    <div className="text-2xs text-text-secondary">{e.name}</div>
                    <MacroSeriesChart title="CPI" indicator="cpi" unitLabel={e.cpi.unit?.label ?? '% y/y'} range={range} height={70}
                      points={(e.history?.cpi ?? []).map((p) => ({ period: p.period, value: p.value }))} />
                    <MacroSeriesChart title="Policy rate" indicator="policy" unitLabel="% (month-end)" range={range} height={60} digits={2}
                      points={(e.history?.policy ?? []).map((p) => ({ period: p.period, value: p.value }))} />
                  </div>
                ))}
              </div>
            </section>
          )}

          <Drawer summary="Definitions, coverage and sources">
            {Object.entries(data.definitions ?? {}).map(([k, v]) => <p key={k}><b>{k.replace('_', ' ')}</b>: {v}</p>)}
            {data.coverage && <>
              <p><b>Coverage</b>: {data.coverage.economies} economies. Missing indicators — {Object.entries(data.coverage.missing).map(([c, m]) => `${c}: ${m.join(', ')}`).join('; ') || 'none'}.</p>
              <p>{data.coverage.unsupported_note}</p>
            </>}
            <p><b>Sources</b>: {Object.entries(data.sources).map(([k, s]) => `${k} ${s.source_status}${s.fetched_at ? ` (fetched ${new Date(s.fetched_at * 1000).toISOString().slice(0, 16).replace('T', ' ')} UTC)` : ''}`).join('; ')}</p>
          </Drawer>

          <div className="text-2xs text-text-tertiary space-y-0.5">
            {data.economies.find((e) => e.code === 'US')?.ten_year_live && (
              <div>US 10Y latest daily close (FRED DGS10): {num(data.economies.find((e) => e.code === 'US')!.ten_year_live!.value)}%
                ({data.economies.find((e) => e.code === 'US')!.ten_year_live!.date}).</div>
            )}
            {data.notes.map((n) => <div key={n}>{n}</div>)}
            <div>Sources: BIS (policy rates), OECD &amp; Eurostat (macro, yields), FRED (US), Yahoo (indices, FX). Hover any value for its period and source.</div>
            {degraded.length > 0 && (
              <div className="text-amber">Using cached data for: {degraded.map(([k, s]) => `${k} (${s.source_status})`).join(', ')}</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function RegionRows({ region, rows, tab, mode, commons, selected, toggle }: {
  region: string; rows: Economy[]; tab: Tab; mode: Mode; commons: Record<Field, Common>;
  selected: string[]; toggle: (code: string) => void;
}) {
  if (!rows.length) return null;
  const span = tab === 'macro' ? 9 : 8;
  const sh = (e: Economy, f: Field) => display(e, f, mode, commons[f]);
  return (
    <>
      <tr><td colSpan={span} className="pt-2 pb-0.5 text-2xs text-bloomberg uppercase tracking-wider font-sans">{region}</td></tr>
      {rows.map((e) => (
        <tr key={e.code} className="border-t border-border-subtle">
          <td className="py-1 pr-2 font-sans text-text-primary whitespace-nowrap" title={e.note ?? `${e.cb} · ${e.ccy}`}>
            <input type="checkbox" className="mr-1 align-middle" checked={selected.includes(e.code)} onChange={() => toggle(e.code)}
              aria-label={`Select ${e.name} for comparison`} />
            {e.name} <span className="text-text-tertiary text-2xs">{e.cb}</span>
          </td>
          {tab === 'macro' && e.note && e.cpi?.value == null && e.unemployment?.value == null && (
            // No macro coverage (HK peg, SG FX-based policy): say so instead of a row of dashes.
            <>
              <td className="text-right px-1.5">{num(e.policy.rate, 2, e.policy.rate != null ? '%' : '')}</td>
              <td colSpan={9} className="px-1.5 font-sans text-2xs text-text-tertiary">{e.note}</td>
            </>
          )}
          {tab === 'macro' && !(e.note && e.cpi?.value == null && e.unemployment?.value == null) && <>
            <td className="text-right px-1.5" title={e.policy.as_of ? `BIS · ${e.policy.as_of}` : e.policy.reason}>{num(e.policy.rate, 2, e.policy.rate != null ? '%' : '')}</td>
            <td className={`px-1.5 font-sans text-2xs whitespace-nowrap ${e.policy.stance === 'hiking' ? 'text-red' : e.policy.stance === 'cutting' ? 'text-green' : 'text-text-tertiary'}`}
              title={e.policy.last_move ? `Last move ${e.policy.last_move.date}: ${e.policy.last_move.from}% → ${e.policy.last_move.to}%` : undefined}>
              {e.policy.available ? `${e.policy.stance}${e.policy.last_move ? ` ${e.policy.last_move.date.slice(2, 7)}` : ''}` : '—'}
            </td>
            <td className="text-right px-1.5"><V c={e.cpi} shown={sh(e, 'cpi')} /></td>
            <td className="text-right px-1.5">{e.core_cpi ? <V c={e.core_cpi} shown={sh(e, 'core_cpi')} /> : '—'}</td>
            <td className={`text-right px-1.5 ${e.inflation_gap == null ? 'text-text-tertiary' : e.inflation_gap > 0.5 ? 'text-red' : e.inflation_gap < -0.5 ? 'text-blue' : ''}`}>{signed(e.inflation_gap, 1, 'pp')}</td>
            <td className={`text-right px-1.5 ${tone(e.real_policy_rate)}`} title={e.real_policy_rate_basis ?? undefined}>{signed(e.real_policy_rate, 2, 'pp')}</td>
            <td className="text-right px-1.5"><V c={e.unemployment} shown={sh(e, 'unemployment')} /></td>
            <td className="text-right px-1.5">{e.wages ? <V c={e.wages} shown={sh(e, 'wages')} /> : '—'}</td>
            <td className="text-right px-1.5"><V c={e.gdp} shown={sh(e, 'gdp')} /></td>
            <td className={`px-1.5 font-sans text-2xs ${QUAD_TONE[e.quadrant ?? ''] ?? 'text-text-tertiary'}`}
              title={e.trend_growth != null ? `trend growth assumed ${e.trend_growth}%` : undefined}>{e.quadrant ?? '—'}</td>
          </>}
          {tab === 'rates' && <>
            <td className="text-right px-1.5">{num(e.policy.rate, 2, e.policy.rate != null ? '%' : '')}</td>
            <td className={`text-right px-1.5 ${tone(e.policy.change_12m_bp ?? null)}`}>{signed(e.policy.change_12m_bp ?? null, 0, 'bp')}</td>
            <td className="text-right px-1.5">{e.code === 'US' ? '·' : signed(e.policy_vs_fed_bp, 0, 'bp')}</td>
            <td className="text-right px-1.5"><V c={e.three_month} d={2} shown={sh(e, 'three_month')} /></td>
            <td className="text-right px-1.5"><V c={e.ten_year} d={2} shown={sh(e, 'ten_year')} /></td>
            <td className="text-right px-1.5" title={e.ten_year_vs_us_period ? `10-year yields, monthly averages for ${e.ten_year_vs_us_period}` : 'No month with both 10-year yields'}>{e.code === 'US' ? '·' : signed(e.ten_year_vs_us_bp, 0, 'bp')}</td>
            <td className={`text-right px-1.5 ${e.curve_bp != null && e.curve_bp < 0 ? 'text-red' : ''}`} title={e.curve_period ? `10-year less 3-month, monthly averages for ${e.curve_period}` : 'No recent month with both rates'}>{signed(e.curve_bp, 0, 'bp')}</td>
          </>}
          {tab === 'markets' && <>
            <td className="px-1.5 font-sans text-text-secondary whitespace-nowrap" title={e.equity.as_of ? `close ${e.equity.as_of}` : undefined}>{e.equity.index}</td>
            <td className="text-right px-1.5">{e.equity.level != null ? e.equity.level.toLocaleString(undefined, { maximumFractionDigits: 0 }) : '—'}</td>
            <td className={`text-right px-1.5 ${tone(e.equity.change_1d)}`}>{signed(e.equity.change_1d, 2)}</td>
            <td className={`text-right px-1.5 ${tone(e.equity.return_1m)}`}>{signed(e.equity.return_1m)}</td>
            <td className={`text-right px-1.5 ${tone(e.equity.return_ytd)}`}>{signed(e.equity.return_ytd)}</td>
            <td className={`text-right px-1.5 ${tone(e.equity.return_ytd_usd)}`}>{signed(e.equity.return_ytd_usd)}</td>
            <td className={`text-right px-1.5 ${tone(e.fx?.ccy_vs_usd_1m)}`} title={e.fx ? `${e.fx.pair} ${e.fx.spot ?? ''} (${e.fx.as_of ?? ''})` : 'USD'}>{e.fx ? signed(e.fx.ccy_vs_usd_1m) : '·'}</td>
            <td className={`text-right px-1.5 ${tone(e.fx?.ccy_vs_usd_ytd)}`}>{e.fx ? signed(e.fx.ccy_vs_usd_ytd) : '·'}</td>
          </>}
        </tr>
      ))}
    </>
  );
}


// Next central-bank decisions with the free consensus (survey forecast; fed funds futures for the Fed).
function NextDecisions() {
  const { data } = useApiData<CentralBanksNextResponse>('/api/v1/central-banks/next', [], { refreshMs: 1_800_000 });
  const banks = data?.banks ?? [];
  if (!banks.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-2xs text-text-tertiary uppercase tracking-wider mr-1">Next decisions</span>
      {banks.map((b) => {
        const mi = b.market_implied;
        const pct = mi?.probabilities && mi.most_likely ? mi.probabilities[mi.most_likely] : null;
        return (
          <span key={b.bank} title={[b.bank, (b as typeof b & { date_source?: string }).date_source && `date from ${(b as typeof b & { date_source?: string }).date_source}`, b.note, b.consensus_source,
            mi?.probabilities && `${mi.source}: ${Object.entries(mi.probabilities).map(([k, v]) => `${k} ${Math.round(v * 100)}%`).join(', ')}`,
            mi?.spread_bp != null && `${mi.tenor_years}y yield ${mi.yield}% vs policy ${mi.policy_rate}% (${mi.curve_date}) — rough read, includes term premium`].filter(Boolean).join(' · ')}
            className={`text-2xs font-mono px-1.5 py-0.5 border ${b.date ? 'border-border text-text-secondary' : 'border-border-subtle text-text-tertiary'}`}>
            {b.currency} {b.date ? b.date.slice(5) : '—'}
            {b.consensus && <span className="text-bloomberg"> cons. {b.consensus}</span>}
            {mi?.most_likely && <span className="text-text-primary"> {mi.most_likely} {pct != null ? `${Math.round(pct * 100)}%` : ''}</span>}
            {mi?.read && <span className={mi.read === 'hikes priced' ? 'text-red' : mi.read === 'cuts priced' ? 'text-green' : 'text-text-secondary'}> {mi.read} ({(mi.spread_bp ?? 0) > 0 ? '+' : ''}{mi.spread_bp}bp)</span>}
          </span>);
      })}
    </div>
  );
}
