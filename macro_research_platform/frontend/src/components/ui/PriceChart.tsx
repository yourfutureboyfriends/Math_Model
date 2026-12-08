import { useResearchContext } from '@/components/markets/ResearchContext.lib';
// Interactive price chart on Apache ECharts: choose the bar interval (5m, 15m, 1H, 1D, 1W, 1M) and the period
// (1D … Max); candles / line / area; a volume pane; 20/50/200-bar moving averages, EMA 20 and session VWAP
// (intraday bars only) overlays; one indicator pane (RSI 14, MACD 12/26/9 or ATR 14 — rules in lib/chartIndicators);
// log scale; plan levels (entry / stop / target), order levels and signal markers; drawings (horizontal level, trend
// line, note) anchored to time and price with undo / redo, saved per symbol in this browser. Scroll to zoom, drag
// to pan, the slider picks a window, double-click resets; the crosshair reads out OHLC, change and volume; arrow keys
// step bar by bar. The price basis (adjusted / as traded), exchange timezone and session come from the bars API.

import { useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { Loader2, Redo2, RotateCcw, Undo2 } from 'lucide-react';
import { cn, localToday } from '@/lib/utils';
import { EChart, type ECharts } from '@/components/charts/EChart';
import { axisStyle } from '../charts/EChart.lib';
import { useChartTheme } from '../charts/EChart.lib';
import { alpha } from '../charts/EChart.lib';
import { color } from '../charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { atr, ema, macd, rsi, sessionVwap } from '@/lib/chartIndicators';
import { type ChartLink, type DrawingKind, drawingsReducer, emptyHistory, lastIndexAtOrBefore, loadDrawings, nearestIndex, newId, saveDrawings } from '@/lib/chartDrawings';
import { useStickyState } from '@/lib/stickyState';
import { useConfirm } from '@/components/ui/useConfirm';

export interface Bar { t: string; o: number; h: number; l: number; c: number; v: number }
export interface PriceRef { value: number; label: string; color?: string }
/** An order / position level drawn from the order manager's canonical state. `movable` levels can be re-placed on
 * the chart — that only PROPOSES a new price to the caller (a draft amendment), it never sends anything. */
export interface OrderLevel { id: string; price: number; label: string; kind: 'working' | 'draft' | 'position' | 'uncertain'; movable?: boolean }

const INTERVALS: { key: string; label: string }[] = [
  { key: '5m', label: '5m' }, { key: '15m', label: '15m' }, { key: '1h', label: '1H' },
  { key: '1d', label: '1D' }, { key: '1wk', label: '1W' }, { key: '1mo', label: '1M' },
];
const PERIODS: { key: string; label: string }[] = [
  { key: '1d', label: '1D' }, { key: '5d', label: '5D' }, { key: '1mo', label: '1M' }, { key: '3mo', label: '3M' },
  { key: '6mo', label: '6M' }, { key: 'ytd', label: 'YTD' }, { key: '1y', label: '1Y' }, { key: '2y', label: '2Y' },
  { key: '5y', label: '5Y' }, { key: '10y', label: '10Y' }, { key: 'max', label: 'Max' },
];
const PERIOD_DAYS: Record<string, number> = { '1d': 1, '5d': 5, '1mo': 31, '3mo': 92, '6mo': 183, ytd: 366, '1y': 366, '2y': 731, '5y': 1827, '10y': 3653, max: 1e9 };
const MAX_DAYS: Record<string, number> = { '5m': 60, '15m': 60, '1h': 730 };
const DEFAULT_PERIOD: Record<string, string> = { '5m': '5d', '15m': '1mo', '1h': '3mo', '1d': '1y', '1wk': '5y', '1mo': 'max' };
const allowed = (i: string, p: string) => PERIOD_DAYS[p] <= (MAX_DAYS[i] ?? 1e9);

// theme colours, so the Markets up/down setting (red = up in Asian markets) applies to candles too
const UP_CSS = 'rgb(var(--c-green))', DOWN_CSS = 'rgb(var(--c-red))';
const WARM = new Set(['1d', '1wk', '1mo']);     // intervals fetched with 200 extra bars so MAs start on the first bar
const MA = [{ n: 20, color: '#c98500' }, { n: 50, color: '#3987e5' }, { n: 200, color: '#d55181' }];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const LEVEL_COLOR: Record<OrderLevel['kind'], string> = { working: '#3987e5', draft: '#c98500', position: '#8b8b8b', uncertain: '#d55181' };
type Pane = 'none' | 'rsi' | 'macd' | 'atr';
type Opt = Record<string, unknown>;
type Ser = (number | null)[];
type PaneData = { rsi?: Ser; atr?: Ser; macd?: Ser; signal?: Ser; hist?: Ser };
interface Settings { interval: string; period: string; kind: 'candle' | 'line' | 'area'; mas: Record<number, boolean>; showVol: boolean;
  logScale: boolean; ema20: boolean; vwap: boolean; pane: Pane }

function sma(c: number[], n: number): (number | null)[] {
  const out: (number | null)[] = new Array(c.length).fill(null);
  let s = 0;
  for (let i = 0; i < c.length; i++) {
    s += c[i];
    if (i >= n) s -= c[i - n];
    if (i >= n - 1) out[i] = s / n;
  }
  return out;
}

function fmtPx(v: number): string {
  // Precision follows the price level: FX (1.1234) and sub-$10 prices need 4-5 decimals.
  const a = Math.abs(v);
  const dp = a >= 1000 ? 0 : a >= 10 ? 2 : a >= 1 ? 4 : 5;
  return v.toLocaleString(undefined, { minimumFractionDigits: dp, maximumFractionDigits: dp });
}
function fmtVol(v: number): string {
  return v >= 1e9 ? `${fixedDp((v / 1e9), 2)}B` : v >= 1e6 ? `${fixedDp((v / 1e6), 2)}M` : v >= 1e3 ? `${fixedDp((v / 1e3), 1)}K` : String(Math.round(v));
}
function parseT(t: string): Date { return new Date(t.length === 10 ? `${t}T00:00:00` : t); }
function fmtTime(t: string, interval: string, full = false): string {
  const d = parseT(t);
  if (MAX_DAYS[interval]) {
    const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    return full ? `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()} ${hm}` : hm;
  }
  if (interval === '1mo') return full ? `${MONTHS[d.getMonth()]} ${d.getFullYear()}` : `${MONTHS[d.getMonth()]} ${String(d.getFullYear()).slice(2)}`;
  return full ? `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}` : `${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

interface Props {
  symbol: string;
  refs?: PriceRef[];
  markers?: Record<string, boolean>;       // daily-bar dates to flag (e.g. past BUY signals)
  height?: number;
  defaultInterval?: string;
  defaultPeriod?: string;
  /** Saves interval, period, overlays and indicator pane under this key (per browser). Omit: nothing is saved. */
  settingsKey?: string;
  /** Charts sharing a group share the crosshair and zoom by bar POSITION (echarts.connect) — only for charts of the same
   * bars; for charts of different symbols / intervals use `link` (time-based). */
  group?: string;
  /** Time-based linking of the visible window and the crosshair (lib/chartDrawings ChartLink). */
  link?: ChartLink;
  orderLevels?: OrderLevel[];
  /** A movable order level was re-placed on the chart: propose the new price (the caller confirms the change). */
  onLevelMove?: (id: string, price: number) => void;
  /** A price was picked on the chart (e.g. to fill the ticket's limit price). */
  onPricePick?: (price: number) => void;
  /** Reports the bars and their metadata (for the ticket / replay). */
  onBars?: (bars: Bar[], meta: BarsMeta) => void;
  drawings?: boolean;
}
export interface BarsMeta { currency?: string; timezone?: string; adjusted?: boolean; price_basis?: string; session?: string; source?: string; intraday?: boolean;
  fallback?: { source: string; reason: string } }

export function PriceChart({ symbol, refs = [], markers, height = 340, defaultInterval = '1d', defaultPeriod = '1y', settingsKey,
  group, link, orderLevels = [], onLevelMove, onPricePick, onBars, drawings: drawingsOn = true }: Props) {
  const linkedContext = useResearchContext();
  const defaults: Settings = { interval: defaultInterval, period: defaultPeriod, kind: 'candle', mas: { 20: false, 50: true, 200: true },
    showVol: true, logScale: false, ema20: false, vwap: false, pane: 'none' };
  const [stored, setStored] = useStickyState<Settings>(`chart.${settingsKey ?? '_'}`, defaults);
  const [local, setLocal] = useState<Settings>(defaults);
  const cfg: Settings = settingsKey ? { ...defaults, ...stored } : local;
  const set = (patch: Partial<Settings>) => (settingsKey ? setStored({ ...cfg, ...patch }) : setLocal({ ...cfg, ...patch }));
  const { interval, period, kind, mas, showVol, logScale, ema20, vwap, pane } = cfg;
  const [range, setRange] = useState<{ start: string; end: string } | null>(null);   // custom dates override the preset
  const [data, setData] = useState<Bar[] | null>(null);
  const [meta, setMeta] = useState<BarsMeta | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [revision,retry]=useState(0);
  const [win, setWin] = useState<[number, number] | null>(null);       // visible [start, end] in bars, null = the chosen window
  const [base, setBase] = useState(0);                                  // first bar of the chosen window (earlier bars warm up the MAs)
  const [hover, setHover] = useState<number | null>(null);              // bar under the crosshair
  const [tool, setTool] = useState<DrawingKind | 'none' | 'pick'>('none');
  const [moving, setMoving] = useState<string | null>(null);            // order level being re-placed
  const pending = useRef<{ t: string; p: number } | null>(null);        // first click of a trend line
  const [hist, dispatch] = useReducer(drawingsReducer, undefined, () => emptyHistory(loadDrawings(symbol)));
  // The history belongs to one symbol: on a switch the load runs first and the save of that same commit is skipped, so
  // the previous symbol's drawings are never written under the new one (not even transiently).
  const histOwner = useRef(symbol);
  useEffect(() => { if (histOwner.current !== symbol) { histOwner.current = symbol; dispatch({ type: 'load', drawings: loadDrawings(symbol) }); } }, [symbol]);
  const lastSaved = useRef<{ symbol: string; present: unknown } | null>(null);
  useEffect(() => {
    if (lastSaved.current && lastSaved.current.symbol !== symbol && lastSaved.current.present === hist.present) return;   // stale history
    lastSaved.current = { symbol, present: hist.present };
    saveDrawings(symbol, hist.present);
  }, [symbol, hist.present]);
  const ctxLinked=!!linkedContext,ctxStart=linkedContext?.start,ctxEnd=linkedContext?.end;
  useEffect(()=>{if(ctxLinked)setRange(ctxStart&&ctxEnd?{start:ctxStart,end:ctxEnd}:null);},[ctxLinked,ctxStart,ctxEnd]);
  const chartRef = useRef<ECharts | null>(null);
  const [confirmDialog, ask] = useConfirm();
  const t = useChartTheme();
  const onBarsRef = useRef(onBars);
  onBarsRef.current = onBars;

  useEffect(() => {
    let cancelled = false;const controller=new AbortController();
    setData(null);setMeta(null);setHover(null);setLoading(true);setErr(null);
    fetch(`/api/v1/market/bars?${new URLSearchParams({ ...(range ? { symbol, interval, start: range.start, end: range.end } : { symbol, interval, period }),
      ...(WARM.has(interval) && (range ?? period !== 'max') ? { warmup: '200' } : {}) })}`,{signal:controller.signal})
      .then(async (r) => {
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(typeof j?.detail === 'string' ? j.detail : j?.detail?.message || `HTTP ${r.status}`);
        return j;
      })
      .then((j) => {
        if (cancelled) return;
        const m: BarsMeta = { currency: j.currency, timezone: j.timezone, adjusted: j.adjusted, price_basis: j.price_basis, session: j.session,
          source: j.source, intraday: j.intraday, fallback: j.fallback };
        setData(j.bars); setBase(j.first_visible ?? 0); setMeta(m); setWin(null); setHover(null);
        onBarsRef.current?.(j.bars, m);
      })
      .catch((e) => { if (!cancelled) { setErr(e.message); setData(null); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true;controller.abort(); };
  }, [symbol, interval, period, range,revision]);

  const pickInterval = (i: string) => set({ interval: i, ...(allowed(i, period) ? {} : { period: DEFAULT_PERIOD[i] }) });

  const all = useMemo(() => data ?? [], [data]);
  const closes = useMemo(() => all.map((b) => b.c), [all]);
  const maLines = useMemo(() => Object.fromEntries(MA.map((m) => [m.n, sma(closes, m.n)])), [closes]);
  const ema20Line = useMemo(() => (ema20 ? ema(closes, 20) : []), [closes, ema20]);
  const vw = useMemo(() => sessionVwap(all, !!meta?.intraday, meta?.timezone), [all, meta]);
  const paneData = useMemo(() => (pane === 'rsi' ? { rsi: rsi(closes, 14) } : pane === 'macd' ? macd(closes) : pane === 'atr' ? { atr: atr(all, 14) } : null),
    [pane, closes, all]);
  const n = all.length;
  const start = Math.min(base, Math.max(0, n - 1));
  const [s0, s1] = win ?? [start, n - 1];
  const UP = color(UP_CSS, '#22c55e'), DOWN = color(DOWN_CSS, '#ef4444');

  const option = useMemo(() => {
    const ax = axisStyle(t);
    const cats = all.map((b) => b.t);
    const label = (v: string) => fmtTime(v, interval);
    const osc = pane !== 'none';
    const oscBottom = 48, oscH = 60;
    const volBottom = osc ? oscBottom + oscH + 12 : 48;
    const priceBottom = showVol ? volBottom + 58 : (osc ? oscBottom + oscH + 12 : 52);
    const upDown = (b: Bar) => (b.c >= b.o ? UP : DOWN);
    const lvl = (value: number, text: string, c: string, dash = true) => ({ yAxis: value, lineStyle: { color: c, type: dash ? [4, 3] : 'solid', width: 1 },
      label: { show: true, position: 'end' as const, formatter: `${text} ${fmtPx(value)}`, color: t.surface1, backgroundColor: c,
        padding: [2, 4], borderRadius: 2, fontSize: 9, fontFamily: t.mono } });
    const levels: Opt[] = [...refs.map((r) => lvl(r.value, r.label, color(r.color, t.mutedText))),
      ...orderLevels.map((o) => lvl(o.price, o.label, LEVEL_COLOR[o.kind], o.kind !== 'working'))];
    const marks: Opt[] = markers && interval === '1d' ? all.flatMap((b, i) => (markers[b.t.slice(0, 10)] ? [{ coord: [i, b.l], value: 'BUY' }] : [])) : [];
    // drawings → mark lines / points at the nearest bar to their time anchors
    const dLines: unknown[] = [], dNotes: Opt[] = [];
    if (drawingsOn) for (const d of hist.present) {
      if (d.kind === 'hline') dLines.push({ ...lvl(d.a.p, 'level', '#9b6bd6', false), name: d.id });
      if (d.kind === 'trend' && d.b) {
        const i = nearestIndex(cats, d.a.t), j = nearestIndex(cats, d.b.t);
        if (i >= 0 && j >= 0) dLines.push([{ coord: [i, d.a.p], lineStyle: { color: '#9b6bd6', width: 1.5, type: 'solid' } }, { coord: [j, d.b.p] }]);
      }
      if (d.kind === 'note') {
        const i = nearestIndex(cats, d.a.t);
        if (i >= 0) dNotes.push({ coord: [i, d.a.p], value: d.text || 'note', itemStyle: { color: '#9b6bd6' } });
      }
    }
    const priceSeries: Opt = kind === 'candle'
      ? { name: symbol, type: 'candlestick', data: all.map((b) => [b.o, b.c, b.l, b.h]), barMaxWidth: 14,
          itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN } }
      : { name: symbol, type: 'line', data: closes, showSymbol: false, lineStyle: { width: 2, color: t.series[0] }, itemStyle: { color: t.series[0] },
          ...(kind === 'area' ? { areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: alpha(t.series[0], 0.25) }, { offset: 1, color: alpha(t.series[0], 0) }] } } } : {}) };
    const allLines = [...levels, ...dLines];
    priceSeries.markLine = allLines.length ? { symbol: 'none', silent: true, data: allLines, animation: false } : undefined;
    const pts = [...marks.map((m) => ({ ...m, symbol: 'triangle', symbolSize: 9, symbolOffset: [0, 10], itemStyle: { color: UP }, label: { show: false } })),
      ...dNotes.map((m) => ({ ...m, symbol: 'pin', symbolSize: 26, label: { show: true, fontSize: 8, color: '#fff', formatter: (p: { value?: unknown }) => String(p.value).slice(0, 6) } }))];
    priceSeries.markPoint = pts.length ? { data: pts, animation: false } : undefined;
    const xIdx: number[] = [0];
    const grids: Opt[] = [{ left: 6, right: 64, top: 6, bottom: priceBottom }];
    const extraY: Opt[] = [];
    const extraSeries: Opt[] = [];
    let gi = 0;
    if (showVol) {
      gi++; xIdx.push(gi);
      grids.push({ left: 6, right: 64, height: 46, bottom: volBottom });
      extraY.push({ type: 'value', gridIndex: gi, position: 'right', ...ax, splitNumber: 2, splitLine: { show: false },
        axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => fmtVol(v) }, axisPointer: { label: { show: false } } });
      extraSeries.push({ name: 'Volume', type: 'bar', xAxisIndex: gi, yAxisIndex: gi, data: all.map((b) => ({ value: b.v, itemStyle: { color: alpha(upDown(b), 0.45) } })), barMaxWidth: 14 });
    }
    if (osc && paneData) {
      gi++; xIdx.push(gi);
      grids.push({ left: 6, right: 64, height: oscH, bottom: oscBottom });
      extraY.push({ type: 'value', gridIndex: gi, position: 'right', scale: pane !== 'rsi', ...(pane === 'rsi' ? { min: 0, max: 100 } : {}), ...ax, splitNumber: 2,
        splitLine: { show: false }, axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => (pane === 'rsi' ? String(Math.round(v)) : fmtPx(v)) } });
      const pd = paneData as PaneData;
      if (pane === 'rsi') extraSeries.push({ name: 'RSI 14', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: pd.rsi, showSymbol: false, lineStyle: { width: 1.25, color: '#9b6bd6' },
        markLine: { symbol: 'none', silent: true, data: [{ yAxis: 30 }, { yAxis: 70 }], lineStyle: { color: t.mutedText, type: [3, 3] }, label: { show: false } } });
      if (pane === 'atr') extraSeries.push({ name: 'ATR 14', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: pd.atr, showSymbol: false, lineStyle: { width: 1.25, color: '#3987e5' } });
      if (pane === 'macd') extraSeries.push(
        { name: 'MACD', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: pd.macd, showSymbol: false, lineStyle: { width: 1.25, color: '#3987e5' } },
        { name: 'Signal', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: pd.signal, showSymbol: false, lineStyle: { width: 1.25, color: '#c98500' } },
        { name: 'Hist', type: 'bar', xAxisIndex: gi, yAxisIndex: gi, data: (pd.hist ?? []).map((v: number | null) => (v == null ? null : { value: v, itemStyle: { color: alpha(v >= 0 ? UP : DOWN, 0.5) } })), barMaxWidth: 10 });
    }
    const series: Opt[] = [priceSeries,
      ...MA.filter((m) => mas[m.n]).map((m) => ({ name: `MA${m.n}`, type: 'line', data: maLines[m.n], showSymbol: false, lineStyle: { width: 1.25, color: m.color }, itemStyle: { color: m.color }, silent: true })),
      ...(ema20 ? [{ name: 'EMA20', type: 'line', data: ema20Line, showSymbol: false, lineStyle: { width: 1.25, color: '#2a9d8f', type: [5, 2] }, silent: true }] : []),
      ...(vwap && vw.available ? [{ name: 'VWAP', type: 'line', data: vw.values, showSymbol: false, lineStyle: { width: 1.25, color: '#e76f51' }, silent: true }] : []),
      ...extraSeries];
    const xBase = { type: 'category', data: cats, boundaryGap: true, ...ax, splitLine: { show: false }, axisPointer: { label: { show: false } } };
    const last = xIdx[xIdx.length - 1];
    return {
      animation: false,
      legend: { show: false }, toolbox: { show: false },
      axisPointer: { link: [{ xAxisIndex: 'all' }], lineStyle: { color: t.mutedText, type: 'dashed' } },
      tooltip: { show: true, trigger: 'axis', axisPointer: { type: 'cross', crossStyle: { color: t.mutedText } }, showContent: false },
      grid: grids,
      xAxis: xIdx.map((g) => ({ ...xBase, gridIndex: g, axisLabel: { show: g === last, ...ax.axisLabel, fontFamily: t.mono, hideOverlap: true, formatter: label } })),
      yAxis: [{ type: logScale ? 'log' : 'value', scale: true, position: 'right', gridIndex: 0, ...ax,
          axisLabel: { ...ax.axisLabel, fontFamily: t.mono, formatter: (v: number) => fmtPx(v) },
          axisPointer: { label: { formatter: (p: { value: number }) => fmtPx(p.value), backgroundColor: t.series[0], fontFamily: t.mono } } },
        ...extraY],
      dataZoom: [{ type: 'inside', xAxisIndex: xIdx, startValue: s0, endValue: s1, minValueSpan: 10 },
        { type: 'slider', xAxisIndex: xIdx, startValue: s0, endValue: s1, height: 16, bottom: 4, borderColor: t.border,
          fillerColor: alpha(t.series[0], 0.12), handleStyle: { color: t.surface, borderColor: t.mutedText }, textStyle: { color: t.mutedText, fontSize: 9 },
          labelFormatter: (_: number, v: string) => fmtTime(v, interval), dataBackground: { lineStyle: { color: t.mutedText }, areaStyle: { color: alpha(t.series[0], 0.08) } } }],
      series,
    };
  // the zoom window is applied on load and reset only (s0/s1 left out, so panning never rebuilds the chart)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, closes, maLines, kind, mas, showVol, logScale, refs, markers, interval, symbol, t, base, UP, DOWN, ema20, ema20Line, vwap, vw, pane, paneData,
    orderLevels, hist.present, drawingsOn]);

  // clicks on the plot: place drawings, pick a price, or re-place an order level (the latest handlers via a ref)
  const clickRef = useRef<(x: number, y: number) => void>(() => {});
  clickRef.current = (x: number, y: number) => {
    const c = chartRef.current;
    if (!c || !n) return;
    let pt: number[] | undefined;
    try { pt = c.convertFromPixel({ gridIndex: 0 }, [x, y]) as number[]; } catch { return; }
    if (!pt || !Number.isFinite(pt[1])) return;
    const i = Math.max(0, Math.min(n - 1, Math.round(pt[0])));
    const p = Number(pt[1].toPrecision(8));
    const at = { t: all[i].t, p };
    if (moving) { onLevelMove?.(moving, p); setMoving(null); return; }
    if (tool === 'pick') { onPricePick?.(p); setTool('none'); return; }
    if (tool === 'hline') { dispatch({ type: 'add', d: { id: newId(), kind: 'hline', a: at } }); setTool('none'); }
    if (tool === 'note') {
      setTool('none');
      void ask({ title: 'Note on the chart', confirmLabel: 'Add note', input: { label: 'Note text' } }).then((text) => {
        if (typeof text === 'string' && text.trim()) dispatch({ type: 'add', d: { id: newId(), kind: 'note', a: at, text: text.trim().slice(0, 80) } });
      });
    }
    if (tool === 'trend') {
      if (!pending.current) { pending.current = at; return; }
      dispatch({ type: 'add', d: { id: newId(), kind: 'trend', a: pending.current, b: at } });
      pending.current = null; setTool('none');
    }
  };
  // time-based linking: what this chart did (sent to the others) vs what it is being told to show (applied silently)
  const linkRef = useRef(link);
  linkRef.current = link;
  const catsRef = useRef<string[]>([]);
  catsRef.current = all.map((b) => b.t);
  const applying = useRef(false);
  useEffect(() => {
    const r = link?.range, c = chartRef.current, cats = catsRef.current;
    if (!r || r.src === link?.id || !c || !cats.length) return;
    const i = nearestIndex(cats, r.start), j = lastIndexAtOrBefore(cats, r.end);
    if (i < 0 || j < 0 || j < i) return;                       // no bars of this chart inside the window
    applying.current = true;
    c.dispatchAction({ type: 'dataZoom', startValue: i, endValue: j });
    setTimeout(() => { applying.current = false; }, 0);
  }, [link?.range, link?.id, all]);
  useEffect(() => {
    const h = link?.hover, c = chartRef.current, cats = catsRef.current;
    if (!c || !cats.length || h?.src === link?.id) return;
    applying.current = true;
    if (!h) c.dispatchAction({ type: 'hideTip' });
    else {
      const i = lastIndexAtOrBefore(cats, h.t);
      if (i >= 0) { c.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: i }); setHover(i); }
    }
    setTimeout(() => { applying.current = false; }, 0);
  }, [link?.hover, link?.id]);
  const onReady = (c: ECharts) => {
    chartRef.current = c;
    c.on('updateAxisPointer', (e: unknown) => {
      const ev = e as { axesInfo?: { value?: unknown }[] }; const i = ev.axesInfo?.[0]?.value;
      setHover(typeof i === 'number' ? i : null);
      if (!applying.current && typeof i === 'number' && catsRef.current[i]) linkRef.current?.onHover(catsRef.current[i]);
    });
    c.on('datazoom', () => {
      const dz = (c.getOption() as { dataZoom?: { startValue?: number; endValue?: number }[] }).dataZoom?.[0];
      if (dz?.startValue == null) return;
      setWin([Number(dz.startValue), Number(dz.endValue)]);
      const cats = catsRef.current;
      if (!applying.current && cats.length) linkRef.current?.onRange(cats[Math.max(0, Number(dz.startValue))], cats[Math.min(cats.length - 1, Number(dz.endValue))]);
    });
    c.getZr().on('globalout', () => { setHover(null); if (!applying.current) linkRef.current?.onHover(null); });
    c.getZr().on('dblclick', () => resetZoom());
    c.getZr().on('click', (e: { offsetX: number; offsetY: number }) => clickRef.current(e.offsetX, e.offsetY));
  };
  const resetZoom = () => {
    setWin(null);
    chartRef.current?.dispatchAction({ type: 'dataZoom', startValue: start, endValue: n - 1 });
  };
  const step = (d: number) => {
    const i = Math.max(s0, Math.min(s1, (hover ?? s1) + d));
    setHover(i);
    chartRef.current?.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: i });
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (!n) return;
    if (e.key === 'ArrowLeft') { step(-1); e.preventDefault(); }
    if (e.key === 'ArrowRight') { step(1); e.preventDefault(); }
    if (e.key === 'Escape') { resetZoom(); setHover(null); setTool('none'); setMoving(null); pending.current = null; }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { dispatch({ type: e.shiftKey ? 'redo' : 'undo' }); e.preventDefault(); }
  };

  const hi_ = hover != null && hover < n ? hover : n - 1;
  const hb = n ? all[hi_] : undefined;
  const prev = hi_ > 0 ? all[hi_ - 1] : null;
  const chg = hb && prev ? hb.c / prev.c - 1 : null;
  const rangeChg = n > 1 && s1 > s0 ? all[s1].c / all[s0].o - 1 : null;
  const pv = paneData as PaneData | null;
  const paneVal = hb && pane !== 'none' && pv ? (pane === 'rsi' ? pv.rsi?.[hi_] : pane === 'atr' ? pv.atr?.[hi_] : pv.macd?.[hi_]) ?? null : null;
  const Btn = ({ on, disabled, onClick, children, title }: { on?: boolean; disabled?: boolean; onClick?: () => void; children: React.ReactNode; title?: string }) => (
    <button type="button" onClick={onClick} disabled={disabled} title={title} aria-pressed={on ? true : undefined}
      className={cn('px-1.5 py-0.5 text-[10px] font-mono', on ? 'bg-bloomberg text-bg' : 'text-text-secondary hover:text-text-primary', disabled && 'opacity-30 cursor-not-allowed hover:text-text-secondary')}>
      {children}
    </button>
  );
  const movable = orderLevels.filter((o) => o.movable);

  return (
    <div className="w-full select-none">
      {confirmDialog}
      {/* Controls */}
      <div className="flex flex-wrap items-center gap-1.5 mb-1.5">
        <div className="flex border border-border" role="group" aria-label="Bar interval">
          {INTERVALS.map((i) => <Btn key={i.key} on={interval === i.key} onClick={() => pickInterval(i.key)} title={`${i.label} bars`}>{i.label}</Btn>)}
        </div>
        <div className="flex border border-border" role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <Btn key={p.key} on={!range && period === p.key} disabled={!allowed(interval, p.key)} onClick={() => { setRange(null); set({ period: p.key }); }}
              title={allowed(interval, p.key) ? p.label : `${interval} bars only go back ${MAX_DAYS[interval]} days`}>{p.label}</Btn>
          ))}
        </div>
        <div className="flex items-center gap-1 text-[10px] text-text-tertiary" role="group" aria-label="Custom date range">
          <input type="date" aria-label="From" value={range?.start ?? ''} max={localToday()}
            onChange={(e) => e.target.value && setRange({ start: e.target.value, end: range?.end ?? localToday() })}
            className="bg-transparent border border-border px-1 py-0.5 font-mono text-text-secondary w-[7.6rem]" />
          <span>–</span>
          <input type="date" aria-label="To" value={range?.end ?? ''} max={localToday()}
            onChange={(e) => e.target.value && setRange({ start: range?.start ?? e.target.value, end: e.target.value })}
            className="bg-transparent border border-border px-1 py-0.5 font-mono text-text-secondary w-[7.6rem]" />
          {range && <button type="button" onClick={() => setRange(null)} className="px-1.5 py-0.5 border border-border text-text-secondary hover:text-text-primary">Reset</button>}
        </div>
        <div className="flex border border-border" role="group" aria-label="Chart type">
          {(['candle', 'line', 'area'] as const).map((k) => <Btn key={k} on={kind === k} onClick={() => set({ kind: k })}>{k === 'candle' ? 'Candles' : k === 'line' ? 'Line' : 'Area'}</Btn>)}
        </div>
        <div className="flex border border-border" role="group" aria-label="Overlays">
          {MA.map((m) => (
            <Btn key={m.n} on={mas[m.n]} onClick={() => set({ mas: { ...mas, [m.n]: !mas[m.n] } })} title={`${m.n}-bar simple moving average`}>
              <span style={{ color: mas[m.n] ? undefined : m.color }}>MA{m.n}</span>
            </Btn>
          ))}
          <Btn on={ema20} onClick={() => set({ ema20: !ema20 })} title="20-bar exponential moving average (SMA-seeded)">EMA20</Btn>
          <Btn on={vwap} disabled={!meta?.intraday} onClick={() => set({ vwap: !vwap })}
            title={meta?.intraday ? 'Session VWAP (resets each exchange session)' : 'Session VWAP needs intraday bars'}>VWAP</Btn>
          <Btn on={showVol} onClick={() => set({ showVol: !showVol })}>Vol</Btn>
          <Btn on={logScale} onClick={() => set({ logScale: !logScale })} title="Logarithmic price scale">Log</Btn>
        </div>
        <div className="flex border border-border" role="group" aria-label="Indicator pane">
          {(['none', 'rsi', 'macd', 'atr'] as Pane[]).map((p) => (
            <Btn key={p} on={pane === p} onClick={() => set({ pane: p })} title={p === 'none' ? 'No indicator pane' : p === 'rsi' ? 'RSI 14 (Wilder)' : p === 'macd' ? 'MACD 12/26/9' : 'ATR 14 (Wilder)'}>
              {p === 'none' ? 'No pane' : p.toUpperCase()}
            </Btn>))}
        </div>
        {drawingsOn && (
          <div className="flex border border-border items-center" role="group" aria-label="Drawing tools">
            {(['hline', 'trend', 'note'] as DrawingKind[]).map((k) => (
              <Btn key={k} on={tool === k} onClick={() => { pending.current = null; setTool(tool === k ? 'none' : k); }}
                title={k === 'hline' ? 'Horizontal level: click a price' : k === 'trend' ? 'Trend line: click two points' : 'Note: click a point'}>
                {k === 'hline' ? 'Level' : k === 'trend' ? 'Trend' : 'Note'}</Btn>))}
            <button type="button" aria-label="Undo drawing" title="Undo (Ctrl/Cmd+Z)" disabled={!hist.past.length} onClick={() => dispatch({ type: 'undo' })}
              className="px-1 text-text-secondary disabled:opacity-30"><Undo2 className="w-3 h-3" /></button>
            <button type="button" aria-label="Redo drawing" title="Redo (Ctrl/Cmd+Shift+Z)" disabled={!hist.future.length} onClick={() => dispatch({ type: 'redo' })}
              className="px-1 text-text-secondary disabled:opacity-30"><Redo2 className="w-3 h-3" /></button>
            <Btn disabled={!hist.present.length} onClick={() => dispatch({ type: 'clear' })} title="Remove all drawings (undoable)">Clear</Btn>
          </div>
        )}
        {onPricePick && <Btn on={tool === 'pick'} onClick={() => setTool(tool === 'pick' ? 'none' : 'pick')} title="Click the chart to set the ticket price">Pick price</Btn>}
        {win && <button type="button" onClick={resetZoom} className="inline-flex items-center gap-1 text-[10px] text-text-tertiary hover:text-bloomberg"><RotateCcw className="w-3 h-3" />reset zoom</button>}
        {loading && <Loader2 className="w-3 h-3 animate-spin text-text-tertiary" />}
      </div>
      {(tool !== 'none' || moving) && (
        <div className="text-[10px] text-bloomberg mb-1" role="status">
          {moving ? 'Click the chart at the new price for this order level (Esc cancels) — it becomes a proposed amendment to confirm.'
            : tool === 'trend' ? (pending.current ? 'Click the second point' : 'Click the first point') : tool === 'pick' ? 'Click a price on the chart' : 'Click the chart to place it'}
        </div>)}

      {/* Readout */}
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[11px] font-mono mb-1 min-h-[16px]">
        {hb && (
          <>
            <span className="text-text-tertiary">{fmtTime(hb.t, interval, true)}</span>
            <span><span className="text-text-tertiary">O</span> {fmtPx(hb.o)}</span>
            <span><span className="text-text-tertiary">H</span> {fmtPx(hb.h)}</span>
            <span><span className="text-text-tertiary">L</span> {fmtPx(hb.l)}</span>
            <span><span className="text-text-tertiary">C</span> <span className="text-text-primary">{fmtPx(hb.c)}</span></span>
            {chg != null && <span className={chg >= 0 ? 'text-green' : 'text-red'}>{chg >= 0 ? '+' : ''}{fixedDp((chg * 100), 2)}%</span>}
            {hb.v > 0 && <span><span className="text-text-tertiary">Vol</span> {fmtVol(hb.v)}</span>}
            {paneVal != null && <span><span className="text-text-tertiary">{pane.toUpperCase()}</span> {fmtPx(paneVal)}</span>}
            {rangeChg != null && hover == null && <span className="text-text-tertiary">· view {rangeChg >= 0 ? '+' : ''}{fixedDp((rangeChg * 100), 1)}%</span>}
            {meta?.fallback && <span className="text-amber" title={meta.fallback.reason}>Backup bars — Yahoo is unavailable</span>}
            {meta && <span className="text-text-tertiary ml-auto" title={`Source: ${meta.source ?? 'bars API'} · session: ${meta.session ?? 'regular'}`}>
              {[meta.currency, meta.timezone, meta.price_basis ?? (meta.adjusted ? 'adjusted' : undefined), meta.session ? `${meta.session} hours` : undefined].filter(Boolean).join(' · ')}</span>}
          </>
        )}
      </div>
      {vwap && !vw.available && <div className="text-[10px] text-amber mb-1">VWAP off: {vw.reason}</div>}

      {err && <div role="alert" className="p-2 text-xs text-amber border border-amber/30 flex justify-between gap-3"><span>{err}</span><button type="button" onClick={()=>retry(n=>n+1)} className="underline">Retry chart</button></div>}
      {!err && (
        <div tabIndex={0} onKeyDown={onKey} aria-label={`${symbol} chart — arrow keys step bars, Escape resets`}
          className={cn('outline-none focus-visible:ring-1 focus-visible:ring-bloomberg/50 rounded', (tool !== 'none' || moving) && 'cursor-crosshair')}>
          {n ? <EChart option={option} height={height + (pane !== 'none' ? 72 : 0)} onReady={onReady} group={group} ariaLabel={`${symbol} ${interval} price chart`} />
            : <div style={{ height }} className="flex items-center justify-center text-2xs text-text-tertiary">{loading ? 'Loading bars…' : 'No bars for this period.'}</div>}
        </div>
      )}
      {movable.length > 0 && onLevelMove && (
        <div className="flex flex-wrap gap-1 mt-1 text-[10px]" role="group" aria-label="Order levels">
          {movable.map((o) => (
            <button type="button" key={o.id} onClick={() => setMoving(moving === o.id ? null : o.id)} aria-pressed={moving === o.id}
              className={cn('px-1.5 py-0.5 border', moving === o.id ? 'border-bloomberg text-bloomberg' : 'border-border text-text-secondary')}>
              Move {o.label} ({fmtPx(o.price)})</button>))}
        </div>)}
      <div className="text-[10px] text-text-tertiary mt-0.5">Scroll to zoom · drag to pan · slider picks a window · double-click or Esc to reset · ← → step bars{drawingsOn ? ' · drawings saved per symbol in this browser' : ''}</div>
    </div>
  );
}
