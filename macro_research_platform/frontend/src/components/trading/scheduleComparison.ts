import type { ReplayBar } from '@/types/oms';

// Compare the last six completed five-minute bars at the simulated clock.
export function compareSchedules(history: ReplayBar[], quantity: number, side: string, costBps: number, limit?: number) {
  if (!Number.isSafeInteger(quantity) || quantity < 1) throw Error('Enter a positive whole-share quantity.');
  if (!Number.isFinite(costBps) || costBps < 0 || (limit !== undefined && !(Number.isFinite(limit) && limit > 0))) throw Error('Check simulated costs and limit price.');
  const window = history.slice(-6);
  if (window.length < 6 || window.some((b, i) => b.t.slice(0, 10) !== window[0].t.slice(0, 10) ||
    (i > 0 && Date.parse(b.t) - Date.parse(window[i - 1].t) !== 300000))) throw Error('Advance to six consecutive five-minute bars in one session.');
  const prior = history.slice(0, -6).filter(b => b.t.slice(0, 10) < window[0].t.slice(0, 10));
  const profile = window.map(bar => {
    const matches = prior.filter(b => b.t.slice(11, 16) === bar.t.slice(11, 16) && Number.isFinite(b.v) && b.v >= 0);
    return matches.length ? matches.reduce((s, b) => s + b.v, 0) / matches.length : NaN;
  });
  const prices = window.map(b => (b.h + b.l + b.c) / 3);
  if (prices.some(p => !Number.isFinite(p) || p <= 0) || window.some(b => !Number.isFinite(b.v) || b.v <= 0)) throw Error('Positive prices and reported volume are required throughout the window.');
  const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);
  const benchmarks = [sum(prices) / 6, sum(prices.map((p, i) => p * window[i].v)) / sum(window.map(b => b.v))];
  const sign = side === 'BUY' ? 1 : -1;
  return [Array(6).fill(1) as number[], profile].map((weights, k) => {
    const total = sum(weights);
    if (!(total > 0)) return null;
    let filled = 0, spend = 0, cumulative = 0;
    for (const [i, weight] of weights.entries()) {
      cumulative += weight;
      const target = i === 5 ? quantity : Math.floor(quantity * cumulative / total);
      const price = prices[i] * (1 + sign * costBps / 10000);
      if (limit !== undefined && sign * (price - limit) > 0) continue;
      const slice = Math.min(target - filled, Math.floor(window[i].v * 0.1));
      filled += slice;
      spend += price * slice;
    }
    const average = filled ? spend / filled : null;
    return { filled, average, benchmark: benchmarks[k], bps: average === null ? null : sign * (average / benchmarks[k] - 1) * 10000 };
  });
}
