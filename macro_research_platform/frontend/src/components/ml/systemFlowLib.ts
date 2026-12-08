/** Whole-system flow for one ML task: inputs → every model → combinations → served forecast (api/ml/system_view.py).
 *  Pure option builders and helpers; the component is SystemFlow.tsx. */
import { useQuery } from '@tanstack/react-query';
import { fixedDp } from '@/lib/format';
import { get } from '@/components/ml/api';
import { type ChartTheme, alpha, over } from '@/components/charts/EChart.lib';

export type SystemInput = { id: string; label: string; kind: 'raw' | 'derived'; from?: string; size: number | null };
export type SystemModel = {
  name: string; family: string; inputs: string[]; history: number[]; now: number | null;
  skill: number | null; auc: number | null; in_mcs: boolean | null; mcs_p: number | null; value_peak: number | null;
};
export type SystemCombo = { name: string; history: number[] | null; now: number | null; skill: number | null; in_mcs: boolean | null };
export type SystemResponse = {
  task: string; title: string | null; question: string | null; months: string[]; outcome: (number | null)[];
  inputs: SystemInput[]; models: Record<string, SystemModel>; combos: Record<string, SystemCombo>;
  top5_members: Record<string, string[]>;
  served: { model: string | null; probability: number | null; month: string | null; as_of_inputs: string | null };
  base_rate: number | null; mcs_members: string[] | null; basis: string;
};

export const useSystemQ = (task: string) => useQuery({
  queryKey: ['ml', 'system', task], queryFn: () => get<SystemResponse>(`/api/v1/ml/system/${task}`), staleTime: 10 * 60_000, retry: 1,
});

/** Display order of models: by family, so related models sit together. */
const FAMILY_ORDER = ['linear', 'neural', 'trees', 'experts', 'regime', 'other'];
export function modelOrder(s: SystemResponse): string[] {
  return Object.keys(s.models).sort((a, b) => FAMILY_ORDER.indexOf(s.models[a].family) - FAMILY_ORDER.indexOf(s.models[b].family) || a.localeCompare(b));
}

/** Frames are every walk-forward month plus a final "now" frame with today's readings. */
export const frameCount = (s: SystemResponse) => s.months.length + 1;
export const isNow = (s: SystemResponse, i: number) => i >= s.months.length;
export const frameLabel = (s: SystemResponse, i: number) => (isNow(s, i) ? `${s.served.month ?? 'Now'} (now)` : s.months[i]);

export function modelAt(s: SystemResponse, key: string, i: number): number | null {
  const m = s.models[key] ?? s.combos[key];
  if (!m) return null;
  return isNow(s, i) ? m.now : (m.history?.[i] ?? null);
}

/** Best-five members for the frame's year (the latest known year for "now"). */
export function membersAt(s: SystemResponse, i: number): string[] {
  const years = Object.keys(s.top5_members).sort();
  if (!years.length) return [];
  const year = isNow(s, i) ? years[years.length - 1] : s.months[i].slice(0, 4);
  return s.top5_members[year] ?? s.top5_members[years.filter((y) => y <= year).pop() ?? years[0]] ?? [];
}

export function servedAt(s: SystemResponse, i: number): number | null {
  if (isNow(s, i)) return s.served.probability;
  return s.served.model ? modelAt(s, s.served.model, i) : null;
}

export type FrameSummary = { label: string; served: number | null; low: number | null; high: number | null; above: number; total: number; outcome: 'yes' | 'no' | 'unknown' };
export function summaryAt(s: SystemResponse, i: number): FrameSummary {
  const ps = modelOrder(s).map((k) => modelAt(s, k, i)).filter((v): v is number => v != null);
  const o = isNow(s, i) ? null : s.outcome[i];
  return { label: frameLabel(s, i), served: servedAt(s, i), low: ps.length ? Math.min(...ps) : null, high: ps.length ? Math.max(...ps) : null,
    above: s.base_rate == null ? 0 : ps.filter((p) => p > s.base_rate!).length, total: ps.length,
    outcome: o === 1 ? 'yes' : o === 0 ? 'no' : 'unknown' };
}

const pctText = (v: number | null) => (v == null ? '—' : `${fixedDp(v * 100, 1)}%`);
const POS = { raw: 4, derived: 22, model: 50, combo: 76, served: 95 };
/** Short names that fit the diagram boxes; full names stay in tooltips and the detail card. */
const SHORT: Record<string, string> = { champion: 'Logistic', network: 'Neural net', factor_logit: 'Factor model', factor_network: 'Factor NN',
  forest: 'Forest', boosting: 'Boosting', regime_switch: 'Regime switch', deep_sequence: 'Deep sequence', sections: 'Section experts',
  autonomous_tft: 'Autonomous TFT', average: 'Average', top5: 'Best five' };
export const shortName = (key: string, fallback: string) => SHORT[key] ?? fallback;

type Node = { id: string; name: string; value: [number, number, number | null]; symbol: string; symbolSize: number[];
  itemStyle: Record<string, unknown>; label: Record<string, unknown>; tip: string; kind: string; half: number };
export type FlowEdge = { source: string; target: string; tip: string; coords: [number, number][]; lineStyle: Record<string, unknown> };

const GRID = { left: 62, right: 62, top: 30, bottom: 30 };

/** The whole-system diagram for frame i, drawn on a fixed 0–100 grid (so boxes keep their pixel size at any width):
 *  boxes are a scatter series whose numbers count to each new value, links are `lines` series along which small
 *  pulses travel — fastest and brightest on the served path, gold along this year's best-five links, faint on input
 *  links — and the served box carries a slow ripple. `selected` lights one model's paths; `still` (reduced motion)
 *  removes every moving effect. `size` is the chart's pixel size. */
export function flowOption(s: SystemResponse, i: number, t: ChartTheme, selected: string | null, still: boolean,
  size: { w: number; h: number } = { w: 1000, h: 440 }) {
  const order = modelOrder(s);
  const members = new Set(membersAt(s, i));
  // Narrow panels: smaller boxes with the name and probability on two lines, so columns never overlap.
  const compact = size.w < 900;
  const W = compact ? { raw: 96, der: 128, model: 112, combo: 96, served: 96, h: 36 } : { raw: 112, der: 142, model: 150, combo: 130, served: 112, h: 30 };
  const sep = compact ? '\n' : '  ';
  const gridW = Math.max(200, size.w - GRID.left - GRID.right);
  const served = s.served.model;
  const nodes: Node[] = [];
  const rich = { n: { color: t.text, fontSize: compact ? 10 : 10.5 }, p: { color: t.textStrong, fontSize: 11, fontWeight: 600, fontFamily: t.mono },
    big: { color: t.textStrong, fontSize: 17, fontWeight: 600, fontFamily: t.mono, lineHeight: 24 } };
  const box = (id: string, name: string, x: number, y: number, w: number, fill: string, border: string,
    text: (p: number | null) => string, p: number | null, tip: string, kind: string, dashed = false, h = W.h): Node => ({
    id, name, value: [x, y, p], symbol: 'roundRect', symbolSize: [w, h], kind, tip, half: ((w / 2 + 2) / gridW) * 100,
    // opaque fill (the tint flattened onto the panel) so connecting lines never show through the labels
    itemStyle: { color: fill.startsWith('rgba') ? over(fill, t.surface) : fill, borderColor: border, borderWidth: 1.2, borderType: dashed ? 'dashed' : 'solid' },
    label: { show: true, position: 'inside', align: 'center', color: t.textStrong, fontSize: compact ? 10 : 11, fontFamily: t.sans,
      overflow: 'truncate', width: w - 12, lineHeight: 14, rich, valueAnimation: !still,
      // counts to the new value as the month changes (ECharts interpolates the value it passes in)
      formatter: (params: { value: [number, number, number | null] }) => text(params.value[2]) },
  });
  const raw = s.inputs.filter((x) => x.kind === 'raw'), der = s.inputs.filter((x) => x.kind === 'derived');
  raw.forEach((inp, k) => nodes.push(box(`in:${inp.id}`, inp.label, POS.raw, 20 + k * 30, W.raw, t.surface1, t.border,
    () => `${inp.label}${inp.size ? ` (${inp.size})` : ''}`, null, `${inp.label}${inp.size ? `: ${inp.size} series` : ''}`, 'input')));
  der.forEach((inp, k) => nodes.push(box(`in:${inp.id}`, inp.label, POS.derived, 35 + k * 30, W.der, t.surface1, t.border,
    () => `${inp.label}${inp.size ? ` (${inp.size})` : ''}`, null, `${inp.label}, built from the data panel`, 'input')));
  const ys = (n: number, k: number) => 6 + (88 * (k + 0.5)) / n;
  order.forEach((key, k) => {
    const m = s.models[key], p = modelAt(s, key, i);
    const strength = p == null ? 0.08 : 0.12 + 0.6 * p;
    const dim = selected != null && selected !== key;
    const label = shortName(key, m.name);
    nodes.push(box(`m:${key}`, m.name, POS.model, ys(order.length, k), W.model, rgba(t.series[0], dim ? 0.06 : strength),
      m.in_mcs === false ? t.mutedText : t.series[0], (v) => `{n|${label}}${sep}{p|${pctText(v)}}`, p,
      `${m.name}: ${pctText(p)}<br/>Skill ${m.skill == null ? '—' : fixedDp(m.skill, 3)} · ${m.in_mcs == null ? 'not tested' : m.in_mcs ? 'tied for best (MCS)' : 'statistically worse than the best'}${members.has(key) ? '<br/>In this year’s best five' : ''}`,
      'model', m.in_mcs === false));
  });
  const comboY: Record<string, number> = { average: 36, top5: 64 };
  Object.entries(s.combos).forEach(([key, c]) => {
    const p = modelAt(s, key, i), label = shortName(key, c.name);
    nodes.push(box(`c:${key}`, c.name, POS.combo, comboY[key] ?? 50, W.combo, rgba(t.series[3], 0.12 + 0.6 * (p ?? 0)), t.series[3],
      (v) => `{n|${label}}${sep}{p|${pctText(v)}}`, p,
      `${c.name}: ${pctText(p)}${key === 'top5' ? `<br/>Members: ${[...members].map((k) => s.models[k]?.name ?? k).join(', ')}` : '<br/>Every model, equal weights'}`, 'combo'));
  });
  const sp = servedAt(s, i), sum = summaryAt(s, i);
  const servedName = served ? (s.models[served]?.name ?? s.combos[served]?.name ?? served) : '—';
  const outcomeText = sum.outcome === 'unknown' ? (compact ? 'pending' : 'outcome pending') : `answer: ${sum.outcome}`;
  const servedBox = box('served', 'Served forecast', POS.served, 50, W.served, rgba(t.accent, 0.18 + 0.6 * (sp ?? 0)), t.accent,
    (v) => `{n|Served: ${shortName(served ?? '', servedName)}}\n{big|${pctText(v)}}\n{n|${outcomeText}}`, sp,
    `Served forecast from ${servedName}: ${pctText(sp)}`, 'served', false, 74);
  nodes.push(servedBox);

  const at = Object.fromEntries(nodes.map((n) => [n.id, n]));
  // links run from the right edge of one box to the left edge of the next, so arrowheads stay visible
  const edge = (a: string, b: string, tip: string, lineStyle: Record<string, unknown>): FlowEdge | null => {
    const A = at[a], B = at[b];
    if (!A || !B) return null;
    return { source: a, target: b, tip, lineStyle, coords: [[A.value[0] + A.half, A.value[1]], [B.value[0] - B.half, B.value[1]]] };
  };
  const keep = (e: FlowEdge | null): e is FlowEdge => e != null;
  const derived = der.map((inp) => edge(`in:${inp.from}`, `in:${inp.id}`, `${inp.label} is built from the panel`,
    { color: t.mutedText, width: 1, opacity: 0.45, curveness: 0.2 })).filter(keep);
  const inputs = order.flatMap((key) => {
    const m = s.models[key], on = selected == null || selected === key;
    // input lines stay faint until a model is followed, so the combination layer reads first
    return m.inputs.map((inp) => edge(`in:${inp}`, `m:${key}`, `${m.name} reads ${inp}`,
      { color: t.series[0], width: on && selected ? 1.6 : 0.7, opacity: on ? (selected ? 0.8 : 0.14) : 0.04, curveness: 0.12 }));
  }).filter(keep);
  const toAverage = order.map((key) => {
    const p = modelAt(s, key, i) ?? 0, on = selected == null || selected === key;
    return edge(`m:${key}`, 'c:average', `${s.models[key].name} → average`, { color: t.mutedText, width: 0.6 + 1.6 * p, opacity: on ? 0.35 : 0.06, curveness: 0.06 });
  }).filter(keep);
  const toTop5 = order.filter((k) => members.has(k)).map((key) => {
    const p = modelAt(s, key, i) ?? 0, on = selected == null || selected === key;
    return edge(`m:${key}`, 'c:top5', `${s.models[key].name} is in this year’s best five`, { color: t.series[3], width: 1.2 + 3 * p, opacity: on ? 0.85 : 0.15, curveness: 0.06 });
  }).filter(keep);
  const servedEdge = served ? [edge(s.models[served] ? `m:${served}` : `c:${served}`, 'served', `${servedName} is the served model`,
    { color: t.accent, width: 2 + 3 * (sp ?? 0), opacity: 0.95, curveness: 0.04 })].filter(keep) : [];
  const selectedInputs = selected ? inputs.filter((e) => e.target === `m:${selected}`) : [];

  // Trails are kept short and only on the paths that matter: a trail draws onto a layer that accumulates along every
  // link, which turned the many faint input links bright.
  const flow = (name: string, data: FlowEdge[], speed: number, dot: number, color: string, trail = 0, z = 1) => ({
    id: name, name, type: 'lines', coordinateSystem: 'cartesian2d', z, silent: false, data,
    symbol: ['none', 'arrow'], symbolSize: 6,
    effect: { show: !still && data.length > 0, constantSpeed: speed, symbol: 'circle', symbolSize: dot, trailLength: trail, color, loop: true },
  });
  const quiet = (name: string, data: FlowEdge[]) => ({ ...flow(name, data, 1, 0, t.mutedText), effect: { show: false } });
  return {
    animation: !still, animationDurationUpdate: still ? 0 : 450, animationEasingUpdate: 'cubicOut' as const,
    grid: { ...GRID }, legend: { show: false },
    xAxis: { type: 'value', min: 0, max: 100, show: false }, yAxis: { type: 'value', min: 0, max: 100, inverse: true, show: false },
    tooltip: { trigger: 'item', confine: true, formatter: (p: { data?: { tip?: string } }) => p.data?.tip ?? '' },
    series: [
      // every layer is always present (empty when unused) with a fixed id: the chart updates in merge mode, which
      // would otherwise keep a layer that a later frame leaves out
      quiet('Built from the panel', derived),
      selected ? quiet('Inputs', inputs.filter((e) => e.target !== `m:${selected}`)) : flow('Inputs', inputs, 26, 1.4, alpha(t.series[0], 0.45), 0),
      flow('Followed model inputs', selectedInputs, 55, 2.6, t.series[0], 0.08, 2),
      flow('Into the average', toAverage, 34, 1.6, alpha(t.textStrong, 0.4), 0),
      flow('Into the best five', toTop5, 60, 2.6, t.series[3], 0.08, 2),
      flow('Served path', servedEdge, 95, 3.6, t.accent, 0.14, 3),
      { id: 'Served pulse', name: 'Served pulse', type: 'effectScatter', coordinateSystem: 'cartesian2d', z: 3, silent: true,
        data: still ? [] : [{ value: servedBox.value, symbol: 'roundRect', symbolSize: servedBox.symbolSize }],
        showEffectOn: 'render', rippleEffect: { brushType: 'stroke', scale: 1.12, period: 3.2, number: 2, color: t.accent },
        itemStyle: { color: 'transparent', borderColor: 'transparent' } },
      { id: 'Boxes', name: 'Boxes', type: 'scatter', z: 4, data: nodes, animationDurationUpdate: still ? 0 : 450 },
    ],
  };
}

/** Boxes and links of a flow option (for tests and the click handler). */
export function flowParts(opt: ReturnType<typeof flowOption>) {
  const nodes = (opt.series.find((x) => x.name === 'Boxes') as { data: Node[] }).data;
  const edges = opt.series.filter((x) => x.type === 'lines').flatMap((x) => (x as { data: FlowEdge[] }).data);
  return { nodes, edges };
}

/** Timeline strip: served forecast, average, best five, a selected model and the spread of all models, with yes-months shaded. */
export function timelineOption(s: SystemResponse, i: number, t: ChartTheme, selected: string | null) {
  const order = modelOrder(s);
  const lo = s.months.map((_, k) => Math.min(...order.map((m) => s.models[m].history[k])));
  const hi = s.months.map((_, k) => Math.max(...order.map((m) => s.models[m].history[k])));
  const bands: [{ xAxis: string }, { xAxis: string }][] = [];
  let start: number | null = null;
  s.outcome.forEach((y, k) => {
    if (y === 1 && start == null) start = k;
    if ((y !== 1 || k === s.outcome.length - 1) && start != null) { bands.push([{ xAxis: s.months[start] }, { xAxis: s.months[y === 1 ? k : k - 1] }]); start = null; }
  });
  const cursor = s.months[Math.min(i, s.months.length - 1)];
  // Rare events (recessions) read best as full-height shading; when the answer is yes a third of the time or more,
  // full-height columns cover the chart, so they become a thin strip along the bottom.
  const frequent = (s.base_rate ?? 0) >= 0.3;
  const line = (name: string, data: (number | null)[] | null | undefined, color: string, width: number, extra: Record<string, unknown> = {}) =>
    ({ name, type: 'line', data: data ?? [], showSymbol: false, lineStyle: { color, width }, itemStyle: { color }, ...extra });
  const served = s.served.model ? (s.models[s.served.model]?.history ?? s.combos[s.served.model]?.history) : null;
  return {
    animation: false,
    tooltip: { trigger: 'axis', valueFormatter: (v: number) => (v == null ? '—' : `${fixedDp(v * 100, 1)}%`) },
    legend: { top: 0, left: 0, data: ['Served', 'Best five', 'Average', ...(selected ? [s.models[selected]?.name ?? selected] : [])], textStyle: { color: t.text } },
    grid: { left: 44, right: 14, top: 28, bottom: 26 },
    xAxis: { type: 'category', data: s.months, boundaryGap: false, axisLine: { lineStyle: { color: t.border } }, axisLabel: { color: t.mutedText, fontSize: 10 } },
    yAxis: { type: 'value', min: 0, max: 1, splitLine: { lineStyle: { color: t.border, type: 'dashed' } }, axisLabel: { color: t.mutedText, fontSize: 10, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [
      line('spread-low', lo, 'transparent', 0, { stack: 'spread', silent: true, tooltip: { show: false } }),
      line('Model spread', hi.map((h, k) => h - lo[k]), 'transparent', 0, { stack: 'spread', silent: true, areaStyle: { color: t.muted, opacity: 0.35 }, tooltip: { show: false } }),
      line('Average', s.combos.average?.history, t.mutedText, 1),
      line('Best five', s.combos.top5?.history, t.series[3], 1.4),
      ...(selected ? [line(s.models[selected]?.name ?? selected, s.models[selected]?.history, t.series[0], 1.4)] : []),
      line('Served', served, t.accent, 2, { markLine: { silent: true, symbol: 'none', lineStyle: { color: t.textStrong, type: 'dashed', width: 1.5, opacity: 0.9 }, label: { show: true, formatter: cursor, color: t.textStrong, fontSize: 10, position: 'insideEndTop' }, data: [{ xAxis: cursor }] },
        markArea: { silent: true, itemStyle: { color: frequent ? t.mutedText : t.outcome, opacity: frequent ? 0.55 : 1 },
          data: frequent ? bands.map(([a, b]) => [{ ...a, yAxis: 0 }, { ...b, yAxis: 0.035 }]) : bands } }),
    ],
  };
}

const rgba = (color: string, a: number) => alpha(color, Math.max(0, Math.min(1, a)));
