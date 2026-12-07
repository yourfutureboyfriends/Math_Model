// US net liquidity card for the Financial Conditions panel: Fed total assets − Treasury General Account − overnight
// reverse repo ($bn, H.4.1 Wednesdays), with reserves, 4/13/52-week changes and a one-year history.
// Data: dashboard payload liquidity.netLiquidity (api/handlers/dashboard_sections.net_liquidity).
import { Sparkline } from '@/components/ui/Sparkline';
import { type NetLiquidity, bnChange, bnLabel } from './NetLiquidityCard.lib';

const TREND_TONE: Record<string, string> = { Expanding: 'text-green', Contracting: 'text-red', Stable: 'text-text-secondary' };

export function NetLiquidityCard({ data }: { data: NetLiquidity | null | undefined }) {
  if (!data?.available) {
    return <div className="p-2 bg-surface-1 border border-border text-2xs text-text-tertiary">US net liquidity unavailable (Fed H.4.1 series not loaded).</div>;
  }
  const tone = (v: number | null) => (v == null ? 'text-text-tertiary' : v >= 0 ? 'text-green' : 'text-red');
  return (
    <div className="p-3 bg-surface-1 border border-border" aria-label="US net liquidity">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-2xs text-text-tertiary" title={data.formula}>US net liquidity (Fed assets − TGA − reverse repo)</div>
          <div className="text-xl font-mono font-bold text-text-primary">{bnLabel(data.net)}</div>
          <div className="text-2xs text-text-tertiary">week of {data.asOf}</div>
        </div>
        {data.trend && <span className={`text-xs font-medium ${TREND_TONE[data.trend]}`} title={data.trendRule}>{data.trend}</span>}
      </div>
      <div className="grid grid-cols-3 gap-2 mt-2 text-2xs font-mono">
        <div><div className="text-text-tertiary">4 weeks</div><div className={tone(data.change4w)}>{bnChange(data.change4w)}</div></div>
        <div><div className="text-text-tertiary">13 weeks</div><div className={tone(data.change13w)}>{bnChange(data.change13w)}</div></div>
        <div><div className="text-text-tertiary">52 weeks</div><div className={tone(data.change52w)}>{bnChange(data.change52w)}</div></div>
      </div>
      {data.history.length > 1 && (
        <div className="mt-2">
          <Sparkline data={data.history.map((h) => h.net)} labels={data.history.map((h) => h.date)} height={40}
            direction={(data.change13w ?? 0) >= 0 ? 'up' : 'down'} format={(v) => bnLabel(v)} />
        </div>
      )}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mt-2 text-2xs">
        <div><div className="text-text-tertiary">Fed assets</div><div className="font-mono">{bnLabel(data.assets)}</div></div>
        <div><div className="text-text-tertiary">TGA</div><div className="font-mono">{bnLabel(data.tga)}</div></div>
        <div><div className="text-text-tertiary">Reverse repo</div><div className="font-mono">{bnLabel(data.rrp)}</div></div>
        <div><div className="text-text-tertiary">Bank reserves</div><div className="font-mono">{bnLabel(data.reserves)}
          {data.reservesChange13w != null && <span className={`ml-1 ${tone(data.reservesChange13w)}`}>{bnChange(data.reservesChange13w)} 13w</span>}</div></div>
      </div>
      <p className="mt-1 text-[10px] text-text-tertiary">{data.source}. {data.trendRule}.</p>
    </div>
  );
}
