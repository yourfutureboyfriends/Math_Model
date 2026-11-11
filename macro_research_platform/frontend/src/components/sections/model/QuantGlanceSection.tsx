// Quant at a glance — what the research has established, at the top of the Quant area. Each tile opens the full
// scorecard ("What actually works") or the stock signal lab on the Markets page.
import { useJSON } from '@/components/markets/shared.lib';
import { GlanceStrip } from '@/components/ui/GlanceStrip';
import { goMarkets } from '@/lib/marketsRoute';
import { type Decay, type Proof, quantTiles } from './QuantGlanceSection.lib';

export function QuantGlanceSection() {
  const proof = useJSON<Proof>('/api/v1/quant/proof', 600_000);
  const decay = useJSON<Decay>('/api/v1/quant/decay', 600_000);
  const tiles = quantTiles(proof.data, decay.data);
  const failed = [proof.error && 'strategy scorecard', decay.error && 'signal health'].filter(Boolean).join(' and ');
  const status = proof.loading || decay.loading ? 'loading…' : failed ? `${failed} unavailable` : null;
  return <GlanceStrip label="Research at a glance" tiles={tiles.map((t) => ({ ...t, open: () => goMarkets(t.target) }))} status={status} />;
}
