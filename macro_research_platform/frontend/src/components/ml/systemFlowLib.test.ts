import { describe, expect, it } from 'vitest';
import { type SystemResponse, flowOption, frameCount, frameLabel, isNow, membersAt, modelAt, modelOrder, servedAt, summaryAt, timelineOption } from './systemFlowLib';

const theme = { series: ['#3987e5', '#d95926', '#199e70', '#c98500'], muted: 'rgba(190,190,190,.28)', outcome: 'rgba(200,200,200,.1)', text: '#9aa0a6',
  textStrong: '#e5e7eb', mutedText: '#6b7280', border: '#2a2f37', borderStrong: '#2f3640', surface: '#15181d', surface1: '#0f1216',
  red: 'rgb(239,68,68)', green: 'rgb(34,197,94)', amber: 'rgb(245,158,11)', accent: 'rgb(251,139,30)', mono: 'mono', sans: 'sans' };

const sys: SystemResponse = {
  task: 'recession_12m', title: 'Recession', question: 'q', months: ['2019-12', '2020-01', '2020-02'], outcome: [0, 1, null],
  inputs: [{ id: 'core', label: 'Core inputs', kind: 'raw', size: 7 }, { id: 'panel', label: 'Data panel', kind: 'raw', size: 70 },
    { id: 'activity', label: 'Activity composite', kind: 'derived', from: 'panel', size: 4 }],
  models: {
    forest: { name: 'Forest', family: 'trees', inputs: ['core', 'panel'], history: [0.2, 0.6, 0.7], now: 0.3, skill: 0.03, auc: 0.75, in_mcs: true, mcs_p: 0.6, value_peak: 0.4 },
    champion: { name: 'Logistic', family: 'linear', inputs: ['core'], history: [0.1, 0.4, 0.5], now: 0.08, skill: 0.23, auc: 0.87, in_mcs: true, mcs_p: 0.8, value_peak: 0.6 },
    regime_switch: { name: 'Regime', family: 'regime', inputs: ['activity'], history: [0.05, 0.9, 0.2], now: 0.1, skill: -0.05, auc: 0.4, in_mcs: false, mcs_p: 0.02, value_peak: 0.1 },
  },
  combos: { average: { name: 'Average', history: [0.12, 0.63, 0.47], now: 0.16, skill: 0.27, in_mcs: true },
    top5: { name: 'Best five', history: [0.15, 0.5, 0.6], now: 0.19, skill: 0.3, in_mcs: true } },
  top5_members: { '2019': ['champion'], '2020': ['champion', 'forest'] },
  served: { model: 'champion', probability: 0.08, month: '2026-12', as_of_inputs: '2026-10' }, base_rate: 0.17, mcs_members: null, basis: '',
};

describe('system flow', () => {
  it('orders models by family and adds a final "now" frame', () => {
    expect(modelOrder(sys)).toEqual(['champion', 'forest', 'regime_switch']);
    expect(frameCount(sys)).toBe(4);
    expect(isNow(sys, 3) && frameLabel(sys, 3)).toBe('2026-12 (now)');
    expect(modelAt(sys, 'forest', 3)).toBe(0.3);
    expect(modelAt(sys, 'top5', 1)).toBe(0.5);
  });

  it('uses the best-five members of the frame year, and the latest year for now', () => {
    expect(membersAt(sys, 0)).toEqual(['champion']);
    expect(membersAt(sys, 1)).toEqual(['champion', 'forest']);
    expect(membersAt(sys, 3)).toEqual(['champion', 'forest']);
  });

  it('summarises the frame: served, model range, count above base, outcome', () => {
    expect(servedAt(sys, 1)).toBe(0.4);
    expect(servedAt(sys, 3)).toBe(0.08);
    expect(summaryAt(sys, 1)).toEqual({ label: '2020-01', served: 0.4, low: 0.4, high: 0.9, above: 3, total: 3, outcome: 'yes' });
    expect(summaryAt(sys, 2).outcome).toBe('unknown');
  });

  it('wires inputs, best-five membership and the served path into the graph', () => {
    const opt = flowOption(sys, 1, theme, null, false);
    const g = opt.series[0];
    const ids = g.data.map((n) => n.id);
    expect(ids).toEqual(expect.arrayContaining(['in:core', 'in:panel', 'in:activity', 'm:champion', 'm:forest', 'm:regime_switch', 'c:average', 'c:top5', 'served']));
    const has = (a: string, b: string) => g.links.some((l) => l.source === a && l.target === b);
    expect(has('in:panel', 'in:activity') && has('in:activity', 'm:regime_switch') && has('m:champion', 'served')).toBe(true);
    expect(has('m:forest', 'c:top5') && !has('m:regime_switch', 'c:top5')).toBe(true);
    expect(has('m:regime_switch', 'c:average')).toBe(true);
    expect(g.data.find((n) => n.id === 'm:regime_switch')!.itemStyle.borderType).toBe('dashed');   // worse than the best
    expect(flowOption(sys, 1, theme, null, true).animation).toBe(false);
  });

  it('dims other models when one is selected and draws its line on the timeline', () => {
    const g = flowOption(sys, 1, theme, 'forest', false).series[0];
    const op = (a: string, b: string) => g.links.find((l) => l.source === a && l.target === b)!.lineStyle.opacity as number;
    expect(op('in:core', 'm:forest')).toBeGreaterThan(op('in:core', 'm:champion'));
    const tl = timelineOption(sys, 1, theme, 'forest');
    expect(tl.series.map((x) => x.name)).toContain('Forest');
    const spread = tl.series.find((x) => x.name === 'Model spread')!.data as number[];   // max − min of the models each month
    [0.15, 0.5, 0.5].forEach((v, k) => expect(spread[k]).toBeCloseTo(v, 9));
  });

  it('places nodes in pixel coordinates so boxes keep their size at any width', () => {
    const narrow = flowOption(sys, 1, theme, null, false, { w: 700, h: 440 }).series[0].data;
    const wide = flowOption(sys, 1, theme, null, false, { w: 1280, h: 440 }).series[0].data;
    const served = (d: typeof narrow) => d.find((n) => n.id === 'served')!;
    expect(served(wide).x).toBeCloseTo(1280 * 0.95) && expect(served(narrow).x).toBeCloseTo(700 * 0.95);
    expect(served(wide).y).toBe(served(narrow).y);
    const m = (d: typeof narrow) => d.find((n) => n.id === 'm:forest')!;
    expect(m(wide).symbolSize[0]).toBeGreaterThan(m(narrow).symbolSize[0]);              // compact boxes when narrow
    expect(String(m(narrow).label.formatter)).toContain('\n');                         // name and value on two lines
    expect(String(m(wide).label.formatter)).not.toContain('\n');
    expect(flowOption(sys, 1, theme, null, false, { w: 1100, h: 440 }).series[0].data.find((n) => n.id === 'm:forest')!.symbolSize)
      .toEqual(m(wide).symbolSize);                                                      // fixed size above the breakpoint
  });

  it('draws frequent outcomes as a bottom strip and rare ones as full-height shading', () => {
    const area = (base: number) => (timelineOption({ ...sys, base_rate: base }, 1, theme, null).series.find((x) => x.name === 'Served') as unknown as { markArea: { data: [{ yAxis?: number }, { yAxis?: number }][] } }).markArea.data[0];
    expect(area(0.5)[1].yAxis).toBe(0.035);
    expect(area(0.17)[1].yAxis).toBeUndefined();
  });
});
