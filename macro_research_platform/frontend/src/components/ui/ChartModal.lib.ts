export const EVENT = 'open-chart';
export function openChart(symbol: string, title?: string) {
  window.dispatchEvent(new CustomEvent(EVENT, { detail: { symbol, title } }));
}
/** Yahoo ticker for an FX pair written 'EUR/USD' or 'EURUSD'. */

export function fxTicker(pair: string): string {
  return `${pair.replace('/', '').toUpperCase()}=X`;
}
