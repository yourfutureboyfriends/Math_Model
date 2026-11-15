import { describe, expect, it } from 'vitest';
import { emptyTicket, estNotional, termChanges, tickFor, ticketBody, ticketErrors } from './orderTicket.lib';

const t = (p: Partial<ReturnType<typeof emptyTicket>>) => ({ ...emptyTicket('AAPL'), quantity: '10', ...p });

describe('ticket rules', () => {
  it('requires the prices each order type uses', () => {
    expect(ticketErrors(t({}))).toEqual([]);
    expect(ticketErrors(t({ order_type: 'limit' }))[0]).toMatch(/limit price/);
    expect(ticketErrors(t({ order_type: 'stop' }))[0]).toMatch(/stop price/);
    expect(ticketErrors(t({ order_type: 'stop_limit', stop_price: '100', limit_price: '99' }))[0]).toMatch(/never fill/);
    expect(ticketErrors(t({ quantity: '0' }))).toContain('quantity must be positive');
    expect(ticketErrors(t({ quantity: '1.5' }), null, 1)[0]).toMatch(/multiple of 1/);
    expect(ticketErrors(t({ take_profit: '90', stop_loss: '95' }))[0]).toMatch(/stop-loss must be below/);
  });
  it('disables what the adapter cannot do instead of downgrading', () => {
    const caps = { adapter: 'alpaca_paper', order_types: ['market', 'limit'], time_in_force: ['day'], bracket: null, bracket_reason: 'not implemented' };
    expect(ticketErrors(t({ order_type: 'stop', stop_price: '9' }), caps)).toContain('alpaca_paper does not support stop orders');
    expect(ticketErrors(t({ take_profit: '120' }), caps)[0]).toMatch(/brackets unavailable on alpaca_paper: not implemented/);
  });
  it('sends only the prices the type uses', () => {
    const b = ticketBody(t({ order_type: 'market', limit_price: '5', stop_price: '4' }));
    expect(b.limit_price).toBeNull();
    expect(b.stop_price).toBeNull();
    expect(ticketBody(t({ order_type: 'limit', limit_price: '5' })).limit_price).toBe(5);
  });
  it('labels the notional basis', () => {
    expect(estNotional(t({ order_type: 'limit', limit_price: '5' }), 6)).toEqual({ value: 50, basis: 'at the limit' });
    expect(estNotional(t({ order_type: 'stop', stop_price: '4' }), 6).basis).toMatch(/not a guaranteed price/);
    expect(estNotional(t({}), null).value).toBeNull();
  });
  it('lists exact changes for an amendment', () => {
    expect(termChanges({ quantity: 10, order_type: 'limit', limit_price: 99 }, { limit_price: '100.5' })).toEqual([['limit_price', 99, 100.5]]);
    expect(termChanges({ quantity: 10 }, { quantity: '10' })).toEqual([]);
  });
});

describe('increment rules', () => {
  const r612 = { available: true, tick_rule: 'rule_612' };
  it('applies price-dependent ticks and reports unavailable metadata', () => {
    expect(tickFor(r612, 1)).toBe(0.01);
    expect(tickFor(r612, 0.5)).toBe(0.0001);
    expect(ticketErrors(t({ order_type: 'limit', limit_price: '12.345' }), null, 1, r612)[0]).toMatch(/0.01 increment/);
    expect(ticketErrors(t({ order_type: 'limit', limit_price: '0.1234' }), null, 1, r612)).toEqual([]);
    expect(ticketErrors(t({}), null, 1, { available: false, reason: 'no asset' })[0]).toMatch(/increments unavailable: no asset/);
  });
});
