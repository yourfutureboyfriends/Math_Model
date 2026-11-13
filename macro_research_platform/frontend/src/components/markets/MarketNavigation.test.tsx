import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { FUNCTIONS, findFunction } from './functions';
import { MARKET_AREAS, marketAreaFor, marketAreaFunctions } from './MarketNavigation.lib';
import { MarketNavigation } from './MarketNavigation';

it('places every standalone function in exactly one area and each area opens a valid home', () => {
  const codes = MARKET_AREAS.flatMap(area => marketAreaFunctions(area.id).map(fn => fn.code));
  expect(new Set(codes).size).toBe(codes.length);
  expect([...codes].sort()).toEqual(FUNCTIONS.filter(fn => !fn.security).map(fn => fn.code).sort());
  for (const area of MARKET_AREAS) {
    expect(findFunction(area.home)?.security).not.toBe(true);
    expect(marketAreaFor(findFunction(area.home)!)).toBe(area.id);
  }
});

it('keeps a deep-linked page visible and navigates to related pages and areas', () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const host = document.createElement('div'), root = createRoot(host), go = vi.fn();
  document.body.append(host);
  try {
    act(() => root.render(<MarketNavigation current={findFunction('BORROW')!} onGo={go} />));
    expect(host.querySelector('[aria-current="page"]')?.textContent).toBe('Short borrow');
    expect(host.querySelector('[aria-current="true"]')?.textContent).toBe('Equities & funds');
    const rates = Array.from(host.querySelectorAll('button')).find(button => button.textContent === 'Rates & FX')!;
    act(() => rates.click()); expect(go).toHaveBeenLastCalledWith('GC');
    const screener = Array.from(host.querySelectorAll('button')).find(button => button.textContent === 'Equity screener')!;
    act(() => screener.click()); expect(go).toHaveBeenLastCalledWith('EQS');
    const overflow = host.querySelector('details')!; overflow.open = true;
    const memberReturns = Array.from(overflow.querySelectorAll('button')).find(button => button.textContent?.includes('Member returns'))!;
    act(() => memberReturns.click()); expect(go).toHaveBeenLastCalledWith('MRR');
    expect(overflow.open).toBe(false);
  } finally { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); }
});
