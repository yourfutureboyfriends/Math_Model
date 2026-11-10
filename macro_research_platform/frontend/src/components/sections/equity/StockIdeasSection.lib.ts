/** Open a symbol in the Stock Entry Signals panel. */

export function openStockAnalysis(symbol: string) {
  window.dispatchEvent(new CustomEvent('stock-analyse', { detail: symbol }));
}
