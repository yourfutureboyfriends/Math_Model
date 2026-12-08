import { useEffect, useState } from 'react';
import { type EChartsCoreOption } from 'echarts/core';

export const resolved = new Map<string, string>();
/** Any CSS colour expression the app uses, resolved to a colour ECharts can draw (cached per theme). A `scope` element
 *  resolves custom properties defined on it or its ancestors (e.g. a page's own palette); a variable that is not
 *  defined there falls back instead of silently inheriting the text colour. */
export let probe: HTMLSpanElement | null = null;
/** ECharts parses only legacy colour syntax: turn `rgb(r g b / a)` into `rgba(r,g,b,a)`. */
export const legacy = (c: string) => c.replace(/rgba?\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*(?:\/\s*([\d.]+%?))?\s*\)/g,
  (_m, r, g, b, a) => (a ? `rgba(${r},${g},${b},${a.endsWith('%') ? parseFloat(a) / 100 : a})` : `rgb(${r},${g},${b})`));
export function color(c: string | undefined, fallback = '#3987e5', scope?: Element | null): string {
  if (!c) return fallback;
  if (!c.includes('var(') && !/\s\/\s/.test(c) && !/rgba?\(\s*\d+\s+\d+/.test(c)) return c;
  if (typeof document === 'undefined') return fallback;
  const host = scope ?? document.documentElement;
  const vars = [...c.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]);
  if (vars.some((v) => !getComputedStyle(host).getPropertyValue(v).trim())) return fallback;
  const key = scope ? '' : c;
  const hit = key && resolved.get(key);
  if (hit) return hit;
  if (!probe) { probe = document.createElement('span'); probe.style.display = 'none'; }
  (scope ?? document.body).appendChild(probe);
  probe.style.color = '';
  probe.style.color = c;
  const out = legacy(getComputedStyle(probe).color || '') || fallback;
  if (key) resolved.set(key, out);
  return out;
}
/** A drawable colour at the given opacity (hex, rgb() or rgba() in; rgba() out). */

export function alpha(c: string, a: number): string {
  const h = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(c);
  if (h) {
    const x = h[1].length === 3 ? h[1].split('').map((d) => d + d).join('') : h[1];
    return `rgba(${parseInt(x.slice(0, 2), 16)},${parseInt(x.slice(2, 4), 16)},${parseInt(x.slice(4, 6), 16)},${a})`;
  }
  const m = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/i.exec(c);
  return m ? `rgba(${m[1]},${m[2]},${m[3]},${a})` : c;
}
/** A translucent colour flattened onto a background, as an opaque rgb() — for fills that sit on other fills. */

export function over(c: string, bg: string): string {
  const m = /rgba?\(([\d.]+),([\d.]+),([\d.]+)(?:,([\d.]+))?/.exec(alpha(c, 1) === c ? c : c.replace(/\s/g, ''));
  const b = /rgba?\(([\d.]+),([\d.]+),([\d.]+)/.exec(alpha(bg, 1));
  if (!m || !b) return c;
  const a = m[4] == null ? 1 : Number(m[4]);
  const mix = (i: number) => Math.round(Number(m[i]) * a + Number(b[i]) * (1 - a));
  return `rgb(${mix(1)},${mix(2)},${mix(3)})`;
}
/** Dark or light text, whichever reads on the given background colour. */

export function inkOn(bg: string): string {
  const x = alpha(bg, 1), m = /rgba\(([\d.]+),([\d.]+),([\d.]+)/.exec(x);
  if (!m) return '#fff';
  const [r, g, b] = [m[1], m[2], m[3]].map((v) => { const c = Number(v) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.45 ? '#111418' : '#ffffff';
}
export const css = (name: string, fallback: string) => {
  const v = typeof document === 'undefined' ? '' : getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return legacy(v || fallback);
};
export const rgb = (name: string, fallback: string) => { const v = css(name, ''); return v ? `rgb(${v.split(/[\s,]+/).join(',')})` : fallback; };
/** Colours and text styles from the app's tokens, so charts follow the theme. */

export function chartTheme() {
  const text = css('--text-secondary', '#9aa0a6'), muted = css('--text-tertiary', '#6b7280'), border = css('--border-subtle', '#2a2f37');
  return {
    series: [css('--viz-1', '#3987e5'), css('--viz-2', '#d95926'), css('--viz-3', '#199e70'), css('--viz-4', '#c98500')],
    muted: css('--viz-muted', 'rgba(190,190,190,.28)'), outcome: css('--viz-outcome', 'rgba(200,200,200,.1)'),
    text, textStrong: css('--text-primary', '#e5e7eb'), mutedText: muted, border, borderStrong: css('--border', '#2f3640'),
    surface: css('--surface-2', '#15181d'), surface1: css('--surface-1', '#0f1216'),
    red: rgb('--c-red', '#ef4444'), green: rgb('--c-green', '#22c55e'), amber: rgb('--c-amber', '#f59e0b'), accent: rgb('--c-bloomberg', '#f59e0b'),
    mono: css('--font-data', "'Geist Mono', 'JetBrains Mono', Menlo, monospace"), sans: css('--font-ui', "'Geist', Inter, system-ui, sans-serif"),
  };
}
export type ChartTheme = ReturnType<typeof chartTheme>;
/** Re-render on a light/dark switch so options built from the theme pick up the new colours. */

export function useChartTheme(): ChartTheme {
  const [, bump] = useState(0);
  useEffect(() => {
    const mo = new MutationObserver(() => { resolved.clear(); bump((n) => n + 1); });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] });
    return () => mo.disconnect();
  }, []);
  return chartTheme();
}
export const axisStyle = (t = chartTheme()) => ({
  axisLine: { lineStyle: { color: t.border } }, axisTick: { show: false },
  axisLabel: { color: t.mutedText, fontSize: 10 }, splitLine: { lineStyle: { color: t.border, type: 'dashed' as const } },
  nameTextStyle: { color: t.mutedText, fontSize: 10 },
});

export function baseOption(t = chartTheme()): EChartsCoreOption {
  return {
    backgroundColor: 'transparent',
    animationDuration: 450,
    animationEasing: 'cubicOut',
    animationDurationUpdate: 280,
    textStyle: { color: t.text, fontFamily: t.sans, fontSize: 11 },
    grid: { left: 48, right: 16, top: 36, bottom: 34, containLabel: false },
    tooltip: {
      backgroundColor: alpha(t.surface, 0.92),
      borderColor: alpha(t.accent, 0.38),
      borderWidth: 1,
      textStyle: { color: t.textStrong, fontSize: 11, fontFamily: t.mono },
      confine: true,
      extraCssText: 'backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);box-shadow:0 12px 32px rgba(0,0,0,.38),0 0 0 1px rgba(255,255,255,.04) inset;border-radius:10px;padding:8px 10px;',
    },
    legend: { top: 4, left: 0, textStyle: { color: t.text, fontSize: 11 }, itemWidth: 14, itemHeight: 3, icon: 'roundRect', inactiveColor: t.mutedText },
    toolbox: { right: 0, top: 0, itemSize: 12, iconStyle: { borderColor: t.mutedText }, emphasis: { iconStyle: { borderColor: t.textStrong } },
      feature: { dataZoom: { yAxisIndex: 'none', title: { zoom: 'Zoom', back: 'Reset zoom' } }, restore: { title: 'Restore' },
        dataView: { readOnly: true, title: 'Data', lang: ['Data', 'Close', 'Refresh'], backgroundColor: t.surface, textColor: t.textStrong, textareaColor: t.surface },
        saveAsImage: { title: 'Save PNG', backgroundColor: t.surface, pixelRatio: 2 } } },
  };
}
