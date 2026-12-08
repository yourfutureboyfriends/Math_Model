// World markets at a glance: interactive cross-asset breadth & heatmap/bars graphic,
// equity indices, rates & volatility, currencies, commodities, crypto — last price,
// 1-day / 1-month / YTD change and a 3-month sparkline. Click any row or chart bar to open its workstation.
import { Chg, ErrorBox, Loading, Panel, Spark } from './shared';
import { fmtPrice, useJSON } from './shared.lib';
import { MarketVisualSummary } from './MarketVisualSummary';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';
import type { OverviewGroup, OverviewResponse } from '@/types/markets/misc';

function groupBreadth(g: OverviewGroup): { up: number; total: number } {
  const rows = g.rows ?? [];
  let up = 0;
  let total = 0;
  for (const r of rows) {
    if (r.is_yield) {
      if (r.change_1d_bp != null) {
        total++;
        if (r.change_1d_bp < 0) up++;
      }
    } else if (r.change_1d != null) {
      total++;
      if (r.change_1d > 0) up++;
    }
  }
  return { up, total };
}

export function OverviewView({ onOpen }: { onOpen: (s: string) => void }) {
  const { data, error, loading } = useJSON<OverviewResponse>('/api/v1/mkt/overview', 120_000);
  if (loading && !data) return <Loading label="Loading world markets…" />;
  if (error && !data) return <ErrorBox msg={error} />;
  if (!data) return null;
  return (
    <div className="space-y-3">
      <MarketVisualSummary groups={data.groups} onOpen={onOpen} />
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
        {data.groups.map((g) => {
          const b = groupBreadth(g);
          return (
            <Panel
              key={g.group}
              title={g.group}
              right={
                b.total > 0 ? (
                  <span className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-text-secondary tabular-nums">
                    <span className={b.up >= b.total / 2 ? 'text-green' : 'text-red'}>{b.up}</span>/{b.total}{' '}
                    {g.rows.every((r) => r.is_yield) ? 'bids' : '▲'}
                  </span>
                ) : null
              }
            >
              <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table">
                <table className="w-full text-2xs">
                  <thead>
                    <tr className="text-text-tertiary">
                      <th className="text-left font-normal pb-1.5">Instrument</th>
                      <th className="text-right font-normal pb-1.5">{g.is_yield ? 'Level' : 'Last'}</th>
                      <th className="text-right font-normal pb-1.5">1D</th>
                      <th className="text-right font-normal pb-1.5 hidden sm:table-cell">1M</th>
                      <th className="text-right font-normal pb-1.5">YTD</th>
                      <th className="text-right font-normal pb-1.5 hidden md:table-cell">3M</th>
                    </tr>
                  </thead>
                  <tbody>
                    {g.rows.map((r) => {
                      const bigMove = !r.is_yield && r.change_1d != null && Math.abs(r.change_1d) >= 0.015;
                      return (
                        <tr
                          key={r.symbol}
                          onClick={() => onOpen(r.symbol)}
                          className="border-t border-border-subtle cursor-pointer transition-colors hover:bg-surface-3/80"
                          title={`${r.symbol}${r.date ? ` · ${r.date}` : ''} — open workstation`}
                          tabIndex={0}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' && e.target === e.currentTarget) {
                              e.preventDefault();
                              e.currentTarget.click();
                            }
                          }}
                        >
                          <td className="py-1.5 pr-2">
                            <span className="font-medium text-text-primary">{r.name}</span>{' '}
                            <span className="font-mono text-[10px] text-text-tertiary">{r.symbol}</span>
                          </td>
                          <td className="py-1.5 text-right font-mono tabular-nums text-text-primary">
                            {r.price == null
                              ? '—'
                              : r.is_yield
                                ? `${fixedDp(r.price, 2)}%`
                                : fmtPrice(r.price, g.group === 'Currencies' ? 'FX' : undefined)}
                          </td>
                          {r.is_yield ? (
                            <>
                              <td className="py-1.5 text-right"><Bp v={r.change_1d_bp} /></td>
                              <td className="py-1.5 text-right hidden sm:table-cell"><Bp v={r.change_1m_bp} /></td>
                              <td className="py-1.5 text-right"><Bp v={r.change_ytd_bp} /></td>
                            </>
                          ) : (
                            <>
                              <td className="py-1.5 text-right">
                                <span
                                  className={cn(
                                    'inline-block rounded px-1 py-0.5',
                                    bigMove && (r.change_1d ?? 0) > 0 && 'bg-green/10',
                                    bigMove && (r.change_1d ?? 0) < 0 && 'bg-red/10',
                                  )}
                                >
                                  <Chg v={r.change_1d} />
                                </span>
                              </td>
                              <td className="py-1.5 text-right hidden sm:table-cell"><Chg v={r.change_1m} d={1} /></td>
                              <td className="py-1.5 text-right"><Chg v={r.change_ytd} d={1} /></td>
                            </>
                          )}
                          <td className="py-1.5 pl-2 text-right hidden md:table-cell"><Spark values={r.spark} /></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Panel>
          );
        })}
      </div>
      <div className="text-[10px] text-text-tertiary">
        {data.source} · daily closes, exchange delays apply · refreshed every 2 minutes. Yields in percent; their changes in basis points.
      </div>
    </div>
  );
}

function Bp({ v }: { v: number | null | undefined }) {
  // Rising yields = falling bond prices; colour by the yield move itself (neutral palette would hide it).
  return (
    <span className={v == null ? 'text-text-tertiary font-mono tabular-nums' : v > 0 ? 'text-red font-mono tabular-nums' : v < 0 ? 'text-green font-mono tabular-nums' : 'text-text-secondary font-mono tabular-nums'}>
      {v == null ? '—' : `${v >= 0 ? '+' : ''}${fixedDp(v, 0)}bp`}
    </span>
  );
}
