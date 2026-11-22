/**
 * Small pieces of navigation state (a workspace tab, a selected task) kept in the address so a view can be linked,
 * reloaded and reached with Back / Forward. The URL parameter wins; otherwise the last choice remembered in this
 * browser; otherwise the fallback. Changing it adds a history entry; invalid values are ignored.
 */
import { useEffect, useState } from 'react';

export function urlSticky<T extends string>(param: string, storageKey: string, evt: string, valid: (v: string | null) => v is T, fallback: T) {
  const get = (): T => {
    try {
      const q = new URLSearchParams(window.location.search).get(param);
      if (valid(q)) return q;
      const v = localStorage.getItem(storageKey);
      return valid(v) ? v : fallback;
    } catch { return fallback; }
  };
  const set = (v: T) => {
    const shown = get();                                   // what the page displays now (address or remembered)
    try { localStorage.setItem(storageKey, v); } catch { /* storage unavailable */ }
    try {
      const query = new URLSearchParams(window.location.search);
      if (query.get(param) !== v) {
        query.set(param, v);
        const url = `${window.location.pathname}?${query}${window.location.hash}`;
        // a real change adds a history entry (Back returns to the previous tab); recording the shown value doesn't
        if (shown !== v) {
          if (!new URLSearchParams(window.location.search).has(param)) {
            const previous = new URL(window.location.href);
            previous.searchParams.set(param, shown);
            history.replaceState(history.state, '', previous);
          }
          history.pushState(history.state, '', url);
        } else history.replaceState(history.state, '', url);
      }
    } catch { /* history unavailable */ }
    window.dispatchEvent(new CustomEvent(evt, { detail: v }));
  };
  const useValue = (): T => {
    const [v, setV] = useState<T>(get);
    useEffect(() => {
      const h = (e: Event) => setV((e as CustomEvent).detail as T);
      const onPop = () => setV(get());
      window.addEventListener(evt, h);
      window.addEventListener('popstate', onPop);
      return () => { window.removeEventListener(evt, h); window.removeEventListener('popstate', onPop); };
    }, []);
    return v;
  };
  return { get, set, use: useValue };
}
