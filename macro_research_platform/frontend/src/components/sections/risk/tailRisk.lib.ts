import { fmtPct } from '@/utils/format';

/**
 * Describe a historical VaR / CVaR value from /api/risk/full.
 *
 * `loss` follows the API convention: a fraction of portfolio value, positive = a loss,
 * negative = even the worst-tail days were gains. The sign shown comes from the data,
 * never from Math.abs or a hard-coded minus, so a gain is never called a loss.
 */
export interface TailDescription {
  text: string;
  isLoss: boolean | null;
  note: string;
}

export function describeTail(loss: number | null | undefined): TailDescription {
  if (loss == null || !Number.isFinite(loss)) {
    return { text: '--', isLoss: null, note: 'Not available' };
  }
  if (loss > 0) {
    return { text: `${fmtPct(loss, 2)} loss`, isLoss: true, note: '' };
  }
  if (loss === 0) {
    return { text: '0.00%', isLoss: false, note: 'Flat: the tail day neither gained nor lost' };
  }
  return {
    text: `${fmtPct(-loss, 2, true)} gain`,
    isLoss: false,
    note: 'No loss at this confidence: even the worst-tail days were gains',
  };
}

/** One line naming the sample behind the figure, e.g. "worst 12 of 250 days". */
export function tailSample(tailCount?: number | null, observations?: number | null): string {
  if (!tailCount || !observations) return '';
  return tailCount === 1
    ? `worst day of ${observations}`
    : `worst ${tailCount} of ${observations} days`;
}
