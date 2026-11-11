/**
 * Quant Trader payloads (api/quant/trader.py): deployed algos with their locked daily record, and live intraday marking
 * (GET /quant/trader/live).
 */

/** A deployed algo as summarised for its book (trader.py deployment view). Only the fields the pages read. */
export interface TraderDeployment {
  id: number;
  name: string;
  deployed_at: string;
  capital: number;
  live_return?: number | null;
  curve?: { date: string; nav: number }[];
}

export interface LiveAlgo {
  id: number;
  name: string;
  book: string;
  /** Today's provisional return. */
  today: number;
  coverage: number;
  names_priced: number;
  first_live_session: boolean;
  path: { t: string; r: number }[];
}
/** GET /quant/trader/live: `pending` (with empty lists) while the first pricing runs. */
export interface TraderLive {
  book: string;
  pending?: boolean;
  as_of?: string;
  algos: LiveAlgo[];
  book_path: { t: string; r: number }[];
  note?: string;
}
