// Order-ticket rules on the client — a mirror of api/oms/ticket.py so the ticket can explain problems before
// submission. The server re-checks everything at creation and again at submission; this is guidance, not the gate.

export type Side = 'BUY' | 'SELL';
export type OrderType = 'market' | 'limit' | 'stop' | 'stop_limit' | 'twap' | 'vwap';
export interface Ticket {
  symbol: string; side: Side; quantity: string; order_type: OrderType; limit_price: string; stop_price: string;
  tif: 'day' | 'gtc'; session: 'regular'; take_profit: string; stop_loss: string; book: string; thesis: string;
}
export interface Capabilities { adapter?: string; order_types?: string[]; time_in_force?: string[]; bracket?: string | null; bracket_reason?: string }

export const ORDER_TYPES: OrderType[] = ['market', 'limit', 'stop', 'stop_limit', 'twap', 'vwap'];
export const emptyTicket = (symbol = ''): Ticket => ({ symbol, side: 'BUY', quantity: '', order_type: 'market', limit_price: '', stop_price: '',
  tif: 'day', session: 'regular', take_profit: '', stop_loss: '', book: 'Macro', thesis: '' });

const num = (s: string): number | null => (s.trim() === '' ? null : Number(s));
export const needsLimit = (t: OrderType) => t === 'limit' || t === 'stop_limit' || t === 'twap' || t === 'vwap';
export const needsStop = (t: OrderType) => t === 'stop' || t === 'stop_limit';

/** Price increment at `price` under the provider / simulation rules (mirror of api/oms/instruments.tick_for). */
export function tickFor(rules: { price_increment?: number | null; tick_rule?: string | null } | null | undefined, price: number): number | null {
  if (!rules) return null;
  if (rules.price_increment) return rules.price_increment;
  if (rules.tick_rule === 'rule_612' || rules.tick_rule === 'sim_split') return price >= 1 ? 0.01 : 0.0001;
  if (rules.tick_rule === 'fixed_0.01') return 0.01;
  return null;
}

export function ticketErrors(t: Ticket, caps?: Capabilities | null, increment?: number | null,
  rules?: { available?: boolean; reason?: string; price_increment?: number | null; tick_rule?: string | null } | null): string[] {
  const e: string[] = [];
  const q = num(t.quantity), lim = num(t.limit_price), stp = num(t.stop_price), tp = num(t.take_profit), sl = num(t.stop_loss);
  if ((t.order_type === 'twap' || t.order_type === 'vwap') && t.tif !== 'day') e.push('Broker algorithms require day time in force');
  if (!t.symbol.trim()) e.push('choose an instrument');
  if (q == null || !Number.isFinite(q) || q <= 0) e.push('quantity must be positive');
  else if (increment && Math.abs(q / increment - Math.round(q / increment)) > 1e-9) e.push(`quantity must be a multiple of ${increment}`);
  if (needsLimit(t.order_type) && !(lim && lim > 0)) e.push(`a ${t.order_type.replace('_', '-')} order needs a positive limit price`);
  if (needsStop(t.order_type) && !(stp && stp > 0)) e.push(`a ${t.order_type.replace('_', '-')} order needs a positive stop price`);
  if (t.order_type === 'stop_limit' && lim && stp) {
    if (t.side === 'BUY' && lim < stp) e.push('buy stop-limit: limit below the stop can never fill after triggering');
    if (t.side === 'SELL' && lim > stp) e.push('sell stop-limit: limit above the stop can never fill after triggering');
  }
  if (tp != null && sl != null) {
    if (t.side === 'BUY' && !(sl < tp)) e.push('bracket on a buy: stop-loss must be below take-profit');
    if (t.side === 'SELL' && !(sl > tp)) e.push('bracket on a sell: stop-loss must be above take-profit');
  }
  if (rules && rules.available === false) e.push(`increments unavailable: ${rules.reason ?? 'no provider metadata'} — the server will refuse submission`);
  if (rules?.available) {
    for (const [k, v] of [['limit price', lim], ['stop price', stp], ['take-profit', tp], ['stop-loss', sl]] as const) {
      const tick = v ? tickFor(rules, v) : null;
      if (v && tick && Math.abs(v / tick - Math.round(v / tick)) > 1e-6) e.push(`${k} ${v} is not on the ${tick} increment at that price`);
    }
  }
  if (caps) {
    if (caps.order_types && !caps.order_types.includes(t.order_type)) e.push(`${caps.adapter} does not support ${t.order_type} orders`);
    if (caps.time_in_force && !caps.time_in_force.includes(t.tif)) e.push(`${caps.adapter} does not support ${t.tif}`);
    if ((tp != null || sl != null) && !caps.bracket) e.push(`brackets unavailable on ${caps.adapter}: ${caps.bracket_reason ?? 'not supported'}`);
  }
  return e;
}

/** The order body for POST /api/v1/orders (only the fields the order type uses). */
export function ticketBody(t: Ticket): Record<string, unknown> {
  const n = (s: string) => (s.trim() === '' ? null : Number(s));
  return {
    symbol: t.symbol.trim().toUpperCase(), side: t.side, quantity: Number(t.quantity), book: t.book || 'Macro', thesis: t.thesis || null,
    order_type: t.order_type, tif: t.tif, session: t.session,
    limit_price: needsLimit(t.order_type) ? n(t.limit_price) : null, stop_price: needsStop(t.order_type) ? n(t.stop_price) : null,
    take_profit: n(t.take_profit), stop_loss: n(t.stop_loss),
  };
}

/** Indicative notional: quantity × the price the order type implies (limit, else stop, else the last price). */
export function estNotional(t: Ticket, last?: number | null): { value: number | null; basis: string } {
  const q = Number(t.quantity);
  if (!(q > 0)) return { value: null, basis: '—' };
  const lim = Number(t.limit_price), stp = Number(t.stop_price);
  if (needsLimit(t.order_type) && lim > 0) return { value: q * lim, basis: 'at the limit' };
  if (needsStop(t.order_type) && stp > 0) return { value: q * stp, basis: 'at the stop (not a guaranteed price)' };
  return last ? { value: q * last, basis: 'at the last price' } : { value: null, basis: 'no price' };
}

/** Material changes between an order and a proposed amendment, for the confirmation dialog. */
export function termChanges(before: Record<string, unknown>, after: Record<string, unknown>): [string, unknown, unknown][] {
  const keys = ['quantity', 'order_type', 'limit_price', 'stop_price', 'tif', 'take_profit', 'stop_loss'];
  const norm = (v: unknown) => (v === '' || v === undefined ? null : typeof v === 'string' && v.trim() !== '' && !Number.isNaN(Number(v)) ? Number(v) : v);
  return keys.filter((k) => k in after && norm(before[k]) !== norm(after[k])).map((k) => [k, norm(before[k]), norm(after[k])]);
}

export const STATE_TONE: Record<string, string> = {
  submitting: 'text-amber', submission_unknown: 'text-red', acknowledged: 'text-blue', partially_filled: 'text-blue',
  cancel_pending: 'text-amber', filled: 'text-green', cancelled: 'text-text-tertiary', rejected: 'text-red', expired: 'text-text-tertiary',
};
export const STATE_LABEL: Record<string, string> = {
  submitting: 'submitting…', submission_unknown: 'UNCERTAIN — reconciling', acknowledged: 'working', partially_filled: 'partially filled',
  cancel_pending: 'cancel requested (not confirmed)', filled: 'filled', cancelled: 'cancelled', rejected: 'rejected', expired: 'expired',
};
export const MODE_LABEL: Record<string, string> = {
  local_simulation: 'LOCAL SIMULATION', broker_paper: 'BROKER PAPER', fixture_broker: 'TEST FIXTURE BROKER', live_refused: 'LIVE (refused)',
};
