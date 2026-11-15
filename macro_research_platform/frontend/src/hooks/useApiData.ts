// Hook: GET an endpoint with loading / error state (the app's standard data fetch).
import { useEffect, useState } from 'react';

interface UseApiDataResult<T> {
  data: T | null;
  loading: boolean;
  /** Why the first load failed (also set, with loading false, while it is still retrying). */
  error: Error | null;
  /** A background refresh failed: `data` is the last good answer and is now stale. */
  refreshError: Error | null;
  /** When `data` was last received (ms since epoch). */
  updatedAt: number | null;
  refetch: () => void;
}

const MAX_ATTEMPTS = 6;

/**
 * Reusable hook for fetching API data with loading/error states.
 *
 * Replaces direct fetch() calls in components.
 *
 * @param endpoint - API endpoint (e.g., '/api/risk/full')
 * @param dependencies - Re-fetch when these change
 * @param options.refreshMs - Optional silent re-poll interval (only while the tab is visible).
 *   Without it the data is fetched once per mount, so a live-market panel would sit on its
 *   page-load snapshot and (correctly) turn STALE.
 * @returns Object with data, loading, error, refetch
 *
 * @example
 * const { data, loading, error } = useApiData<RiskData>('/api/risk/full');
 */
export function useApiData<T>(
  endpoint: string,
  dependencies: unknown[] = [],
  options: { refreshMs?: number } = {}
): UseApiDataResult<T> {
  const refreshMs = options.refreshMs ?? 0;
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<Error | null>(null);
  const [refreshError, setRefreshError] = useState<Error | null>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [refetchTrigger, setRefetchTrigger] = useState<number>(0);
  // One stable dependency instead of spreading a caller array (whose length may change
  // between renders, which React does not allow).
  const depKey = JSON.stringify(dependencies);

  useEffect(() => {
    let cancelled = false;
    let inflight: AbortController | null = null;
    let lastError: Error = new Error('Request failed');
    const timeoutMs = 12000;

    // One fetch attempt with a bounded timeout (Sweep 5 — no unbounded loading states): a hung
    // request always resolves rather than spinning forever. Returns true on success.
    const attempt = async (): Promise<boolean> => {
      const controller = new AbortController();
      inflight = controller;
      const timer = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const response = await fetch(endpoint, { signal: controller.signal });
        clearTimeout(timer);
        if (!response.ok) {                       // keep "HTTP <status>" first (4xx is final, below) and add the server's reason
          const body = await response.json().catch(() => null);
          const why = typeof body?.detail === 'string' ? body.detail : response.statusText;
          throw new Error(`HTTP ${response.status}${why ? `: ${why}` : ''}`);
        }
        let json: T;
        try { json = await response.json(); }
        catch { throw Object.assign(new Error(`Invalid response from the server (HTTP ${response.status}, not JSON)`), { final: true }); }
        if (!cancelled) { setData(json); setLoading(false); setRefreshError(null); setUpdatedAt(Date.now()); }
        return true;
      } catch (err) {
        clearTimeout(timer);
        if (cancelled) return true;  // unmounted — stop, don't touch state
        const isAbort = err instanceof DOMException && err.name === 'AbortError';
        lastError = isAbort ? new Error(`Request timed out after ${timeoutMs / 1000}s`)
                            : (err instanceof Error ? err : new Error(String(err)));
        return false;
      }
    };

    // Retries: a request that fails while the server is busy or restarting (timeout, network error, 5xx) backs off
    // 2 → 4 → 8 → 16 → 30 s, then keeps trying every 30 s in the background until it lands — so a panel heals itself
    // once the backend is back instead of staying "unavailable". A 4xx is final (it won't fix itself).
    let healer: ReturnType<typeof setInterval> | null = null;
    // 4xx (including 429 — retrying a rate limit only makes it worse) and malformed bodies are final.
    const final = () => /^HTTP 4\d\d/.test(lastError.message) || (lastError as { final?: boolean }).final === true;
    const run = async () => {
      setLoading(true);
      setError(null);
      for (let k = 0; k < MAX_ATTEMPTS; k++) {
        if (await attempt()) { if (!cancelled) setError(null); return; }
        if (cancelled || final()) break;
        // The first failure may be a blip and retries behind the spinner; from the second on, the panel leaves
        // "Loading…" and says why while it keeps retrying (it used to spin for up to two minutes).
        if (k >= 1 && k < MAX_ATTEMPTS - 1) {
          setError(new Error(`${lastError.message} — retrying automatically (attempt ${k + 2} of ${MAX_ATTEMPTS})`));
          setLoading(false);
        }
        if (k === MAX_ATTEMPTS - 1) break;
        await new Promise((r) => setTimeout(r, Math.min(30_000, 2000 * 2 ** k)));
        if (cancelled) return;
      }
      if (cancelled) return;
      setError(lastError); setLoading(false);
      if (!final()) healer = setInterval(async () => {
        if (document.visibilityState !== 'visible') return;
        if (await attempt()) { setError(null); if (healer) clearInterval(healer); healer = null; }
      }, 30_000);
    };

    run();

    // Background refresh: no loading flicker, and a failed poll keeps the last good data.
    const poll = refreshMs > 0
      ? setInterval(async () => {
          if (document.visibilityState !== 'visible') return;
          if (!(await attempt()) && !cancelled) setRefreshError(lastError);   // keep the data, say it is stale
        }, refreshMs)
      : null;

    return () => { cancelled = true; inflight?.abort(); if (poll) clearInterval(poll); if (healer) clearInterval(healer); };   // stop the request, not just ignore it
  }, [endpoint, refetchTrigger, depKey, refreshMs]);

  const refetch = () => {
    setRefetchTrigger(prev => prev + 1);
  };

  return { data, loading, error, refreshError, updatedAt, refetch };
}
