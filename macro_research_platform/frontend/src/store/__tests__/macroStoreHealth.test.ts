// Macro store: connection / request / freshness kept apart, zero preservation, superseded responses, retained data.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/lib/apiClient';
import { DASHBOARD_TIMEOUT_MS, FIRST_LOAD_TIMEOUT_MS, initialHealth, useMacroStore } from '../macroStore';
import { finiteOrNull, parseChange, rollup, seriesFreshness, serverFreshness, takeOrRetain } from '@/lib/macroFreshness';

type Dash = Awaited<ReturnType<typeof api.dashboard.get>>;
const payload = (over: Record<string, unknown> = {}, km: Record<string, unknown> = {}, meta: Record<string, unknown> = {}) => ({
  regime: { current: 'recovery', confidenceScore: 0, duration: 0 },
  keyMetrics: { spxLevel: 6000, vix: 19.3, tenYearYield: 4.1, tenYearChange: 0, ...km },
  signals: { growth: { latestScore: 0, threeMonthChange: '+0.0', state: 'flat' } },
  metadata: { latestDate: '2026-11-13', lastRefreshed: '2026-11-15T00:39:44+00:00', dataStatus: 'current', ...meta },
  ...over,
}) as unknown as Dash;

const reset = () => useMacroStore.setState({
  fullDashboard: null, health: initialHealth(), wsConnected: false, wsError: null,
  meta: { latestDate: null, dataStatus: 'loading', lastUpdated: null },
  prices: { ...useMacroStore.getState().prices, SPX: null, VIX: null, TENYR: null },
  changes: {},
});

beforeEach(reset);
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

describe('macroFreshness helpers', () => {
  it('keeps valid zeros and rejects non-finite values', () => {
    expect(finiteOrNull(0)).toBe(0);
    expect(finiteOrNull('0')).toBe(0);
    expect(parseChange('+0.0')).toBe(0);
    expect(parseChange('-0.3')).toBe(-0.3);
    for (const bad of [null, undefined, NaN, Infinity, 'abc', '', true]) expect(finiteOrNull(bad)).toBeNull();
  });
  it('maps release-calendar states and rolls up worst-first', () => {
    expect(seriesFreshness('CURRENT')).toBe('current');
    expect(seriesFreshness('DUE')).toBe('delayed');
    expect(seriesFreshness('LATE')).toBe('stale');
    expect(seriesFreshness('MISSING_PERIODS')).toBe('stale');
    expect(seriesFreshness(undefined)).toBe('unavailable');
    expect(rollup(['current', 'delayed', 'stale'])).toBe('stale');
    expect(serverFreshness({ dataStatus: 'stale' })).toBe('stale');
  });
  it('retains a missing field with its ORIGINAL timestamp', () => {
    const r = takeOrRetain(undefined, 5, { asOf: '2026-11-14T10:00:00Z', retained: false, source: 'response' }, '2026-11-15T10:00:00Z');
    expect(r).toEqual({ value: 5, stamp: { asOf: '2026-11-14T10:00:00Z', retained: true, source: 'retained' } });
  });
});

describe('fetchDashboard', () => {
  it('preserves zero model outputs (regime duration 0 is "under a month", not missing)', async () => {
    vi.spyOn(api.dashboard, 'get').mockResolvedValue(payload());
    await useMacroStore.getState().fetchDashboard();
    const s = useMacroStore.getState();
    expect(s.regime.duration).toBe(0);
    expect(s.regime.confidence).toBe(0);
    expect(s.signals.growth.score).toBe(0);
    expect(s.signals.growth.threeMonth).toBe(0);
    expect(s.changes.TENYR_BP).toBe(0);
    expect(s.meta.dataStatus).toBe('live');
    expect(s.health.request).toBe('ok');
    expect(s.meta.lastUpdated).toBe('2026-11-15T00:39:44+00:00');   // server build time, not client clock
  });

  it('does not call a server-flagged stale snapshot live', async () => {
    vi.spyOn(api.dashboard, 'get').mockResolvedValue(payload({}, {}, { dataStatus: 'stale', validationWarnings: 'Warming up — showing the snapshot from 09:00' }));
    await useMacroStore.getState().fetchDashboard();
    const s = useMacroStore.getState();
    expect(s.meta.dataStatus).toBe('stale');
    expect(s.health.freshness).toBe('stale');
    expect(s.health.serverWarning).toContain('Warming up');
  });

  it('flags fields absent from the response as retained with their original timestamp', async () => {
    const get = vi.spyOn(api.dashboard, 'get').mockResolvedValueOnce(payload());
    await useMacroStore.getState().fetchDashboard();
    get.mockResolvedValueOnce(payload({}, { vix: null }, { lastRefreshed: '2026-11-15T01:00:00+00:00' }));
    await useMacroStore.getState().fetchDashboard();
    const s = useMacroStore.getState();
    expect(s.prices.VIX).toBe(19.3);
    expect(s.health.retainedFields).toContain('VIX');
    expect(s.health.fieldStamps.VIX).toEqual({ asOf: '2026-11-15T00:39:44+00:00', retained: true, source: 'retained' });
    expect(s.health.fieldStamps.SPX.asOf).toBe('2026-11-15T01:00:00+00:00');
    expect(s.health.freshness).toBe('delayed');                     // mixed snapshot disclosed, not "current"
  });

  it('ignores an older response that arrives after a newer one', async () => {
    let resolveOld: (d: Dash) => void = () => {};
    const get = vi.spyOn(api.dashboard, 'get')
      .mockImplementationOnce(() => new Promise<Dash>((r) => { resolveOld = r; }))
      .mockResolvedValueOnce(payload({}, { spxLevel: 6100 }, { lastRefreshed: '2026-11-15T02:00:00+00:00' }));
    const first = useMacroStore.getState().fetchDashboard();
    await useMacroStore.getState().fetchDashboard();
    resolveOld(payload({}, { spxLevel: 5000 }, { lastRefreshed: '2026-11-14T00:00:00+00:00' }));
    await first;
    const s = useMacroStore.getState();
    expect(get).toHaveBeenCalledTimes(2);
    expect(s.prices.SPX).toBe(6100);
    expect(s.meta.lastUpdated).toBe('2026-11-15T02:00:00+00:00');
    expect(s.health.generation).toBe(useMacroStore.getState().health.generation);
  });

  it('aborts the superseded request', async () => {
    const signals: AbortSignal[] = [];
    vi.spyOn(api.dashboard, 'get').mockImplementation((_m, signal) => {
      signals.push(signal!);
      return new Promise<Dash>((resolve) => setTimeout(() => resolve(payload()), 5));
    });
    const a = useMacroStore.getState().fetchDashboard();
    const b = useMacroStore.getState().fetchDashboard();
    await Promise.all([a, b]);
    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);
  });

  it('times out by cancelling the request, and keeps the last good data marked retained', async () => {
    const get = vi.spyOn(api.dashboard, 'get').mockResolvedValueOnce(payload());
    await useMacroStore.getState().fetchDashboard();
    const good = useMacroStore.getState().health.lastSuccessfulRefresh;
    vi.useFakeTimers();
    let seen: AbortSignal | undefined;
    get.mockImplementationOnce((_m, signal) => {
      seen = signal;
      return new Promise<Dash>((_r, reject) => signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))));
    });
    const p = useMacroStore.getState().fetchDashboard();
    await vi.advanceTimersByTimeAsync(DASHBOARD_TIMEOUT_MS + 10);
    await p;
    const s = useMacroStore.getState();
    expect(seen?.aborted).toBe(true);
    expect(s.health.request).toBe('timeout');
    expect(s.health.retained).toBe(true);
    expect(s.health.freshness).toBe('retained');
    expect(s.health.lastSuccessfulRefresh).toBe(good);
    expect(s.prices.SPX).toBe(6000);
    expect(s.meta.dataStatus).toBe('error');
  });
});

describe('WebSocket connectivity vs macro freshness', () => {
  class FakeWS {
    static last: FakeWS | null = null;
    static OPEN = 1; static CONNECTING = 0;
    readyState = 0;
    onopen: (() => void) | null = null; onclose: ((e: unknown) => void) | null = null;
    onmessage: ((e: unknown) => void) | null = null; onerror: ((e: unknown) => void) | null = null;
    send = vi.fn();
    constructor() { FakeWS.last = this; }
    close() { this.readyState = 3; }
  }
  it('a connected socket does not make stale macro data current', async () => {
    vi.stubGlobal('WebSocket', FakeWS as unknown as typeof WebSocket);
    vi.spyOn(api.dashboard, 'get').mockResolvedValue(payload({}, {}, { dataStatus: 'stale' }));
    await useMacroStore.getState().fetchDashboard();
    useMacroStore.getState().startWebSocket();
    FakeWS.last!.readyState = 1;
    FakeWS.last!.onopen?.();
    expect(FakeWS.last!.send).toHaveBeenCalledOnce();
    const s = useMacroStore.getState();
    expect(s.health.connection).toBe('connected');
    expect(s.wsConnected).toBe(true);
    expect(s.meta.dataStatus).toBe('stale');
    expect(s.health.freshness).toBe('stale');
    useMacroStore.getState().stopWebSocket();
    vi.unstubAllGlobals();
  });
});

describe('first-load deadline', () => {
  it('gives a cold first load the longer deadline, then still cancels it', async () => {
    vi.useFakeTimers();
    let seen: AbortSignal | undefined;
    vi.spyOn(api.dashboard, 'get').mockImplementation((_m, signal) => {
      seen = signal;
      return new Promise<Dash>((_r, reject) => signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))));
    });
    const p = useMacroStore.getState().fetchDashboard();
    await vi.advanceTimersByTimeAsync(DASHBOARD_TIMEOUT_MS + 10);
    expect(seen?.aborted).toBe(false);                       // a slow cold build is not cut off at 8 s
    await vi.advanceTimersByTimeAsync(FIRST_LOAD_TIMEOUT_MS);
    await p;
    expect(seen?.aborted).toBe(true);
    expect(useMacroStore.getState().health.request).toBe('timeout');
    expect(useMacroStore.getState().health.freshness).toBe('unavailable');   // nothing to retain on a first load
  });
});
