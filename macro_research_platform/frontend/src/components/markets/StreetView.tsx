/** Analysts' price targets voted across panels, beside the model's value (votes.street_view). Context, not a check. */
import type { StreetView as Street } from '@/types/markets/valuation';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';
import { fmtPct, fmtPrice } from './shared.lib';

export function StreetView({ street, ccy }: { street: Street; ccy: string }) {
  const mix = street.rating_mix;
  const rev = street.revisions;
  const revRow = rev?.next_year ?? rev?.this_year;
  return (
    <div className="text-xs text-text-secondary border border-border-subtle p-2" data-testid="street-view">
      <div>
        <b className="text-text-primary">Street view:</b> analysts' target {fmtPrice(street.target)} {ccy}
        {street.upside_to_target != null && ` (${fmtPct(street.upside_to_target)} from the quote)`}
        {street.low != null && street.high != null && ` · range ${fmtPrice(street.low)}–${fmtPrice(street.high)}`}
        {street.model_vs_target != null && ` · the model's value is ${fmtPct(street.model_vs_target)} against the target`}
        {street.model_position && `, ${street.model_position}`}.
      </div>
      <div className="text-2xs text-text-tertiary">
        Votes: {street.votes.map((v) => `${v.source} ${fmtPrice(v.value)}${v.analysts ? ` (${v.analysts} analysts)` : ''}${v.kept ? '' : ' — set aside'}`).join(' · ')}
        {' '}· agreement {street.agreement}
        {street.rating && ` · rating ${street.rating.replace('_', ' ')}${street.rating_mean != null ? ` (${fixedDp(street.rating_mean, 2)} on 1 strong buy – 5 sell)` : ''}`}
        {mix && ` · ${mix.buy} buy / ${mix.hold} hold / ${mix.sell} sell (${mix.source})`}
      </div>
      {street.recent_changes.length > 0 && <div className="text-2xs text-text-tertiary">
        Recent: {street.recent_changes.slice(0, 3).map((g) => `${g.date} ${g.firm} ${g.action} ${g.to}`).join(' · ')}
      </div>}
      {rev && revRow && <div className={cn('text-2xs', rev.direction === 'rising' ? 'text-green' : rev.direction === 'falling' ? 'text-red' : 'text-text-tertiary')}>
        Estimate revisions: {rev.direction} — {rev.next_year ? 'next' : 'this'} year's EPS consensus {fmtPct(revRow.change_90d ?? null, 1)} over 90 days ({fmtPct(revRow.change_30d ?? null, 1)} over 30)
        {revRow.up_30d != null && revRow.down_30d != null && `, ${revRow.up_30d} analysts up / ${revRow.down_30d} down in 30 days`}
      </div>}
      <div className="text-2xs text-text-tertiary">{street.note}</div>
    </div>
  );
}
