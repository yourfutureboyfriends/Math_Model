/** Query strings for the OVML and SWPT screens; blank optional inputs are left out so the server uses its defaults. */
function qs(params: Record<string, string | number | undefined>): string {
  return Object.entries(params).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&');
}

export function ovmlUrl(p: { base: string; quote: string; days: number; strike?: number; type: 'call' | 'put'; notional: number; vol?: number; src: 'auto' | 'etf' }): string {
  return `/api/v1/mkt/ovml?${qs({ base: p.base, quote: p.quote, days: p.days, strike: p.strike, type: p.type, notional: p.notional, vol: p.vol, vol_source: p.src })}`;
}

export function swptUrl(p: { ccy: string; expiry: number; tenor: number; strike?: number; type: 'payer' | 'receiver'; notional: number; vol_bp?: number }): string {
  return `/api/v1/mkt/swpt?${qs({ ccy: p.ccy, expiry: p.expiry, tenor: p.tenor, strike: p.strike, type: p.type, notional: p.notional, vol_bp: p.vol_bp })}`;
}
