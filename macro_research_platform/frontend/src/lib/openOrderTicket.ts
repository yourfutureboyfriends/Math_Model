import { openPanel } from './commands';

let pendingSymbol: string | undefined;
export function openOrderTicket(symbol: string) {
  pendingSymbol = symbol;
  openPanel('trading-workstation');
}

export function takeOrderSymbol() {
  const symbol = pendingSymbol;
  pendingSymbol = undefined;
  return symbol;
}
