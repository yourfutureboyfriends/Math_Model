// Non-component helpers for the Macro workspace panels (API bases, cancellable JSON hook, formatting).
import { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from '@/lib/http';
import { fixedDp } from '@/lib/format';

export const WS_API = '/api/v1/workflows/macro/workspace';
export const RELEASES_API = '/api/v1/workflows/macro/releases';

export type Load<T> = { data: T | null; loading: boolean; error: string | null; reload: () => void; receivedAt: string | null };

/** GET with an AbortController per request; a newer request (or unmount) cancels the older one, so a slow
 *  superseded response can never overwrite a newer one. */
export function useWorkspaceJSON<T>(url: string | null): Load<T> {
  const [state, setState] = useState<{ data: T | null; loading: boolean; error: string | null; receivedAt: string | null }>(
    { data: null, loading: !!url, error: null, receivedAt: null });
  const [tick, setTick] = useState(0);
  const gen = useRef(0);
  useEffect(() => {
    if (!url) { setState({ data: null, loading: false, error: null, receivedAt: null }); return; }
    const controller = new AbortController();
    const mine = ++gen.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    (async () => {
      try {
        const r = await fetch(url, { signal: controller.signal });
        const j = await r.json().catch(() => null);
        if (mine !== gen.current) return;
        if (!r.ok) throw new Error(errorMessage(j, r.status));
        setState({ data: j as T, loading: false, error: null, receivedAt: new Date().toISOString() });
      } catch (e) {
        if (controller.signal.aborted || mine !== gen.current) return;
        // keep the last good data, say why the refresh failed
        setState((s) => ({ ...s, loading: false, error: e instanceof Error ? e.message : String(e) }));
      }
    })();
    return () => controller.abort();
  }, [url, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, reload };
}

export async function send<T = unknown>(url: string, method: 'POST' | 'DELETE', body?: unknown): Promise<T> {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
                               body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(errorMessage(j, r.status));
  return j as T;
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
}

export function fmtNum(v: number | null | undefined, dp = 2): string {
  return v == null || !Number.isFinite(v) ? '—' : fixedDp(v, dp);
}


/** A wall-clock time ('YYYY-MM-DDTHH:mm') in an IANA timezone → UTC ISO. DST-aware via Intl (two-pass offset fix),
 *  so 08:30 America/New_York is 13:30Z in winter and 12:30Z in summer, whatever the browser's own timezone. */
export function zonedWallTimeToUtc(wall: string, timeZone: string): string {
  const [d, t = '00:00'] = wall.split('T');
  const [y, mo, da] = d.split('-').map(Number);
  const [h, mi] = t.split(':').map(Number);
  const asUtc = Date.UTC(y, mo - 1, da, h, mi);
  const offset = (at: number) => {
    const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit' }).formatToParts(new Date(at)).map((p) => [p.type, p.value]));
    const local = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
    return local - at;
  };
  let guess = asUtc - offset(asUtc);
  guess = asUtc - offset(guess);
  return new Date(guess).toISOString();
}
