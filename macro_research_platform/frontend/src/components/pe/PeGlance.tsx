// PE "Deals at a glance": where the pipeline stands, at the top of the PE landing and pipeline pages.
import { useJSON } from '@/components/markets/shared.lib';
import { GlanceStrip } from '@/components/ui/GlanceStrip';
import { openDeal, setPeTab } from './peShared.lib';
import { type Deal, peTiles } from './PeGlance.lib';

export function PeGlance() {
  const deals = useJSON<{ deals: Deal[] }>('/api/v1/pe/deals', 120_000);
  const prec = useJSON<{ precedents: unknown[] }>('/api/v1/pe/precedents', 600_000);
  const tiles = peTiles(deals.data?.deals, prec.data?.precedents);
  const status = deals.loading && !deals.data ? 'loading…' : deals.error ? 'deal pipeline unavailable' : null;
  // An empty pipeline is one sentence and a next step, not six tiles of zeros.
  if (deals.data && !deals.data.deals.length) {
    const n = prec.data?.precedents.length;
    return (
      <div className="pe-glance-empty" role="status">
        <span><b>No deals in the pipeline yet.</b> Model a buyout in the LBO workbench and save it to track it here
          {n ? ` — ${n} precedent transaction${n === 1 ? '' : 's'} on file to price it against` : ''}.</span>
        <button type="button" onClick={() => setPeTab('workbench')}>Open the LBO workbench</button>
      </div>
    );
  }
  return (
    <GlanceStrip label="Deals at a glance" status={status}
      tiles={tiles.map((t) => ({ ...t, open: () => ('deal' in t.target ? openDeal(t.target.deal) : setPeTab(t.target.tab)) }))} />
  );
}
