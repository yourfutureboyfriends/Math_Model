// Feed incidents from the operations monitor as pop-ups: one per feed per poll, with the right verb, and a dip that
// already recovered shown as a passing note rather than a sticky alert beside its own all-clear.
import type { OpsEvent } from '@/types/macro';

const FEED_NAME: Record<string, string> = { fred: 'FRED (economic data)', market_data: 'Market prices', quote_freshness: 'Yahoo quotes', database: 'Database' };
const PLURAL_FEEDS = new Set(['market_data', 'quote_freshness']);
/** "FRED (economic data) is down", "Yahoo quotes are back (live)" — and, when a feed went down and came back between
 * two polls, one "was down briefly" note instead of a sticky alert next to the all-clear. */
export interface FeedPopup { id: string; sticky: boolean; tone: 'up' | 'down'; title: string; body: string; source: string }

export function feedPopupFor(events: OpsEvent[]): FeedPopup[] {
  const bySource = new Map<string, OpsEvent[]>();
  for (const e of events) if (e.kind === 'feed') bySource.set(e.source ?? '', [...(bySource.get(e.source ?? '') ?? []), e]);
  const out: FeedPopup[] = [];
  for (const [source, evs] of bySource) {
    const last = evs[evs.length - 1];                                  // events arrive oldest first
    const name = FEED_NAME[source] ?? source, verb = PLURAL_FEEDS.has(source) ? 'are' : 'is';
    const was = PLURAL_FEEDS.has(source) ? 'were' : 'was';
    if (last.severity === 'resolved') {
      const dipped = evs.find((e) => e.severity !== 'resolved');
      out.push({ id: `ops:${source}:${last.time}`, sticky: false, tone: 'up', source,
        title: dipped ? `${name} ${was} ${dipped.to} briefly` : `${name} ${verb} back (${last.to})`,
        body: dipped ? `Back (${last.to}) since ${last.time.slice(11, 16)} UTC; screens may have shown older data meanwhile.` : 'Data from this source is current again.' });
    } else {
      out.push({ id: `ops:${source}:${last.time}`, sticky: last.severity === 'critical', tone: 'down', source,
        title: `${name} ${verb} ${last.to}`, body: `Screens using it may show older data. ${last.detail ?? ''}`.trim() });
    }
  }
  return out;
}
