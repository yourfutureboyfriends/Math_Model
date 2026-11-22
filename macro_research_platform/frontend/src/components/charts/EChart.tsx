/**
 * Apache ECharts in React — the platform's one chart engine. Themed from the app's CSS tokens (re-themed when the
 * light/dark theme changes), resized with its container, optionally linked to other charts in a `group` (shared
 * crosshair and zoom via echarts.connect), with a toolbox (zoom, data view, save PNG) on charts that have room.
 * Colours may be passed as the app's CSS expressions (`rgb(var(--c-blue))`, `var(--text-tertiary)`); `color()`
 * resolves them, since ECharts draws on a canvas and cannot read CSS variables.
 */
import { useEffect, useRef, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { echarts } from '@/components/charts/echartsCore';
import { baseOption } from '@/components/charts/EChart.lib';

export type { ECharts } from '@/components/charts/echartsCore';


/** The chart's option over the base: legend, tooltip and toolbox merge one level deep so a chart keeps the theme. */
function withBase(option: EChartsCoreOption): EChartsCoreOption {
  // Options are plain objects merged by key; the component keys read here are objects, so they are indexed loosely.
  type Opt = Record<string, Record<string, unknown> | undefined> & { yAxis?: { type?: string }; grid?: { top?: number } & Record<string, unknown> };
  const base = baseOption() as Opt, o = option as Opt;
  const out: Opt = { ...base, ...o };
  for (const k of ['legend', 'tooltip', 'toolbox']) if (o[k] && !Array.isArray(o[k])) out[k] = { ...base[k], ...o[k] };
  if (o.yAxis?.type === 'category') out.grid = { ...o.grid, left: 8, containLabel: true };   // size the label column to the labels
  if ((o.grid?.top ?? 36) < 28) out.toolbox = { ...out.toolbox, show: false };   // compact chart: no room above the plot
  return out;
}

// Canvas where the browser has one, SVG otherwise, so a chart never throws; test DOMs get the labelled container only.
const isTestDom = () => typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent);
let drawable: boolean | null = null;
const canDraw = () => {
  if (drawable == null) {
    try { drawable = !isTestDom() && !!document.createElement('canvas').getContext('2d'); } catch { drawable = false; }
  }
  return drawable;
};

export function EChart({ option, height = 300, group, onReady, ariaLabel, className, merge = false, renderer }: {
  option: EChartsCoreOption; height?: number; group?: string; onReady?: (c: echarts.ECharts) => void; ariaLabel?: string; className?: string;
  /** 'svg' suits many small charts (sparklines); default canvas. */
  renderer?: 'canvas' | 'svg';
  /** Update in place instead of redrawing (keeps running effects such as moving particles continuous between frames). */
  merge?: boolean;
}) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const latest = useRef(option);
  latest.current = option;
  const sig = useRef('');
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!el.current) return;
    if (isTestDom()) return;                      // jsdom: keep the labelled container, skip drawing
    let c: echarts.ECharts;
    try { c = echarts.init(el.current, undefined, { renderer: renderer ?? (canDraw() ? 'canvas' : 'svg') }); } catch { setFailed(true); return; }
    chart.current = c;
    if (group) { c.group = group; echarts.connect(group); }
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => { try { c.resize(); } catch { /* chart mid-update */ } }) : null;
    ro?.observe(el.current);
    // re-theme when the app's theme changes
    const draw = () => {
      try {
        c.setOption(withBase(latest.current), { notMerge: true });
        sig.current = JSON.stringify(latest.current);
        setFailed(false);
      } catch { setFailed(true); }
    };
    const mo = new MutationObserver(draw);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] });
    draw();
    onReady?.(c);
    return () => { ro?.disconnect(); mo.disconnect(); c.dispose(); chart.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [group, renderer, attempt]);
  // Parents often rebuild an identical option (inline formatters); redraw only when its content changed, so a
  // re-render never resets the user's zoom or replays the animation. Functions are left out of the comparison.
  useEffect(() => {
    let next = '';
    try { next = JSON.stringify(option); } catch { next = String(Math.random()); }
    if (next === sig.current) return;
    if (!chart.current) return;
    try {
      chart.current.setOption(withBase(option), merge ? { notMerge: false, lazyUpdate: true } : { notMerge: true });
      sig.current = next;
      setFailed(false);
    } catch { sig.current = ''; setFailed(true); }
  }, [option, merge]);
  return <><div ref={el} className={className} style={{ height, width: '100%', display: failed ? 'none' : undefined }} role="img" aria-label={ariaLabel} />
    {failed && <div role="status" className="p-3 text-xs text-text-secondary">Chart unavailable. <button className="underline" onClick={() => { setFailed(false); setAttempt(n => n + 1); }}>Retry chart</button></div>}</>;
}
