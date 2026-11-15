/**
 * Cost sensitivity as a LABELLED APPROXIMATION: the realised daily cost drag (gross − net return) is scaled by a
 * multiple k and subtracted from the gross return: net_k = gross − k·(gross − net). It does NOT re-run the backtest,
 * so it ignores how higher costs would change fills, turnover, no-trade bands, capacity limits or position sizes —
 * those need a re-run with the cost settings changed. Days where either series is unknown stay unknown.
 */
import { periodsPerYear } from './compare.lib';

export const COST_MULTIPLES = [0, 0.5, 1, 1.5, 2, 3];

export interface CostRow { multiple: number; cagr: number | null; returnToVol: number | null; observations: number; incomplete: boolean }

const fin = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

export function costSensitivity(dates: string[], gross: (number | null)[] | null | undefined, net: (number | null)[]): CostRow[] {
  if (!gross || gross.length !== net.length || dates.length !== net.length || dates.length < 2) return [];
  const ppy = periodsPerYear(dates);
  const years = Math.max((Date.parse(dates[dates.length - 1]) - Date.parse(dates[0])) / 864e5 / 365.25, 1 / 365.25);
  return COST_MULTIPLES.map((k) => {
    const xs: number[] = [];
    let unknown = 0;
    for (let i = 0; i < net.length; i++) {
      const g = gross[i], n = net[i];
      if (fin(g) && fin(n)) xs.push(g - k * (g - n)); else unknown++;
    }
    let w = 1;
    xs.forEach((x) => { w *= 1 + x; });
    const mean = xs.reduce((a, b) => a + b, 0) / Math.max(xs.length, 1);
    const sd = xs.length > 1 ? Math.sqrt(xs.reduce((a, b) => a + (b - mean) ** 2, 0) / (xs.length - 1)) : 0;
    return { multiple: k, observations: xs.length, incomplete: unknown > 0,
      cagr: unknown || !(w > 0) ? (w > 0 ? null : -1) : w ** (1 / years) - 1,
      returnToVol: sd > 1e-12 && xs.length >= 20 ? (mean * ppy) / (sd * Math.sqrt(ppy)) : null };
  });
}
