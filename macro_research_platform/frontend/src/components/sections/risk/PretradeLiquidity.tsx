/**
 * The traded name's liquidity on the pre-trade check (api/liquidity.py): average daily volume, the order's share of
 * it and the days needed to exit the position after the order. With no volume data the order is blocked.
 */
import type { PretradeCheck } from '@/types/fund';
import { fmtPct, fmtPrice } from '@/utils/format';

export function PretradeLiquidity({ check }: { check: PretradeCheck }) {
  const l = check.liquidity;
  if (!l) return null;
  const after = (m: string) => check.checks?.find((c) => c.metric === m)?.after ?? null;
  const share = after('order_pct_adv');
  const days = after('liquidity_days');
  if (l.avg_daily_volume == null) {
    return <div className="mt-1 text-2xs text-amber">No volume data for {l.symbol}: liquidity can&apos;t be checked, so the order is blocked.</div>;
  }
  return (
    <div className="mt-1 text-2xs text-text-tertiary font-mono"
         title={`Source: ${l.source}; exit at ${fmtPct(l.participation, 0)} of daily volume`}>
      Avg daily volume {l.avg_daily_volume.toLocaleString()} · order {share == null ? '—' : fmtPct(share, 1)} of it ·{' '}
      {days == null ? '—' : `${fmtPrice(days, 1)} days`} to exit {l.after.toLocaleString()} shares
    </div>
  );
}
