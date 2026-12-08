import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { WhenNear } from './WhenNear';
import { hasPlaceholderFor, revealNear } from './WhenNear.lib';

let host: HTMLDivElement, root: ReturnType<typeof createRoot>;
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  // jsdom has no layout: a placeholder counts as on screen unless it sits inside [hidden]
  Object.defineProperty(HTMLElement.prototype, 'offsetParent', { configurable: true,
    get(this: HTMLElement) { return this.closest('[hidden]') ? null : document.body; } });
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} });
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals();
  delete (HTMLElement.prototype as unknown as Record<string, unknown>).offsetParent; });

function Page() {
  return (<>
    <WhenNear ids={['a']} label="A"><div id="a">A loaded</div></WhenNear>
    <div hidden><WhenNear ids={['b']} label="B"><div id="b">B loaded</div></WhenNear></div>
    <WhenNear ids={['c']} label="C"><div id="c">C loaded</div></WhenNear>
  </>);
}

it('waking one panel mounts only that panel', async () => {
  await act(async () => root.render(<Page />));
  expect(hasPlaceholderFor('a')).toBe(true);
  expect(hasPlaceholderFor('zzz')).toBe(false);
  await act(async () => { revealNear('a'); });
  expect(host.textContent).toContain('A loaded');
  expect(host.textContent).not.toContain('C loaded');
  expect(hasPlaceholderFor('a')).toBe(false);
});

it('the wake-everything fallback never mounts hidden panels', async () => {
  await act(async () => root.render(<Page />));
  await act(async () => { revealNear('*'); });
  expect(host.textContent).toContain('A loaded');
  expect(host.textContent).toContain('C loaded');
  expect(host.textContent).not.toContain('B loaded');          // in another workspace: stays a placeholder
  await act(async () => { revealNear('b'); });                 // asked for by name, it does load
  expect(host.textContent).toContain('B loaded');
});
