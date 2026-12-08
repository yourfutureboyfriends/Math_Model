import { currentToken } from '../lib/sessionToken';
/**
 * Macro Store — Single Source of Truth for All Frontend Data
 *
 * Rules:
 * - This is the ONLY place that fetches market data
 * - All components read from this store (no direct fetch())
 * - WebSocket connection managed here (single connection)
 * - All values stored in natural units (rates as decimals, not bps)
 */

import { create } from 'zustand';
import { subscribeWithSelector } from 'zustand/middleware';
import { getWebSocketUrl } from '@/lib/network';
import { type DashboardData, api } from '@/lib/apiClient';
import type { DashboardData as FullDashboardData } from '@/types';
import { devLog } from '@/lib/devLog';
import type { MomentumVetoData } from '@/types/signals';
import {
  type ConnectionHealth, type DataFreshness, type FieldStamp, type RequestHealth,
  finiteOrNull, parseChange, serverFreshness, takeOrRetain,
} from '@/lib/macroFreshness';

// Types
interface Prices {
  SPX: number | null;
  NDX: number | null;
  VIX: number | null;
  TENYR: number | null;
  TWYR: number | null;
  FED: number | null;
  DXY: number | null;
  EURUSD: number | null;
  GBPUSD: number | null;
  USDJPY: number | null;
  USDCAD: number | null;
  USDCHF: number | null;
  AUDUSD: number | null;
  NZDUSD: number | null;
  GLD: number | null;
  WTI: number | null;
}

interface Changes {
  [key: string]: number | null;
}

interface Regime {
  current: string | null;
  confidence: number | null;
  duration: number | null;
  probabilities: {
    goldilocks: number | null;
    reflation: number | null;
    stagflation: number | null;
    slowdown: number | null;
  };
}

interface Signal {
  score: number | null;
  threeMonth: number | null;
  state: string | null;
}

interface Signals {
  growth: Signal;
  inflation: Signal;
  liquidity: Signal;
  risk: Signal;
}

interface Ensemble {
  score: number | null;
  conviction: string | null;
  agreement: number | null;
  riskBudget: number | null;
  mode: string | null;
}

interface Meta {
  latestDate: string | null;
  dataStatus: 'loading' | 'live' | 'stale' | 'error';
  lastUpdated: string | null;
}

/**
 * Connection, request and economic-data freshness kept apart (see lib/macroFreshness.ts). `meta.dataStatus` stays as
 * the legacy roll-up for existing consumers, but a WebSocket event never changes it.
 */
export interface MacroHealth {
  connection: ConnectionHealth;
  request: RequestHealth;
  freshness: DataFreshness;
  serverStatus: string | null;            // the response's own metadata.dataStatus ('current' | 'stale' …)
  serverWarning: string | null;           // metadata.validationWarnings (e.g. "Warming up — showing the snapshot from…")
  serverBuiltAt: string | null;           // metadata.lastRefreshed — when the server built this payload
  lastSuccessfulRefresh: string | null;   // client receipt time of the last response that was applied
  lastAttemptAt: string | null;
  lastError: string | null;
  retained: boolean;                      // showing a previous response because the latest attempt failed
  retainedFields: string[];               // fields absent from the applied response, kept from an older one
  fieldStamps: Record<string, FieldStamp>;
  generation: number;                     // id of the request whose response is applied
}

interface CorrelationRegime {
  currentRegime: string | null;
  switchTriggered: boolean;
  equityBondCorrelation: number | null;
  fallbackStrategy: string | null;
  correlations: Array<{
    assetPair: string;
    correlation60d: number;
    regime: string;
    interpretation: string;
  }>;
  riskParityAdjustment: {
    normalWeights: Record<string, number>;
    adjustedWeights: Record<string, number>;
    rationale: string;
  };
}

/** The dashboard's 12-1 momentum veto (same shape as MomentumVetoData). */
type MomentumVeto = MomentumVetoData;

interface SignalStackLayer {
  layer: string;
  priority: number;
  signal: string;
  conviction: number;
  override: string | null;
}

/** One layer's raw output in the older `layerOutputs` shape. */
export interface SignalLayerOutput { ctaSignal?: string; baseStance?: string; regime?: string; confidence?: number | null; adjustment?: number | null }

/** The dashboard's signal stack (SignalStackData), with each layer's override normalised to null. */
interface SignalStack {
  layers: SignalStackLayer[];
  finalSignal: string;
  confidence: number;
  timestamp: string;
  finalStance?: string | null;
  conviction?: number | null;
  riskBudget?: number | null;
  activeLayer?: string | null;
  reasoning?: string | null;
  overrideReason?: string | null;
  layerOutputs?: Record<string, SignalLayerOutput> | null;
  overridesApplied?: string[] | null;
  lastUpdated?: string | null;
}

interface MacroState {
  // Data
  prices: Prices;
  changes: Changes;
  regime: Regime;
  signals: Signals;
  ensemble: Ensemble;
  correlationRegime: CorrelationRegime | null;
  momentumVeto: MomentumVeto | null;
  signalStack: SignalStack | null;
  fullDashboard: FullDashboardData | null;  // Complete raw dashboard response
  meta: Meta;
  health: MacroHealth;

  // WebSocket
  wsConnected: boolean;
  wsError: string | null;

  // Actions
  fetchDashboard: () => Promise<void>;
  startWebSocket: () => void;
  stopWebSocket: () => void;
  reconnectWebSocket: () => void;

  // Getters
  getPrice: (symbol: keyof Prices) => number | null;
  getChange: (symbol: string) => number | null;
}

// Default state
const defaultPrices: Prices = {
  SPX: null,
  NDX: null,
  VIX: null,
  TENYR: null,
  TWYR: null,
  FED: null,
  DXY: null,
  EURUSD: null,
  GBPUSD: null,
  USDJPY: null,
  USDCAD: null,
  USDCHF: null,
  AUDUSD: null,
  NZDUSD: null,
  GLD: null,
  WTI: null,
};

const defaultSignal: Signal = {
  score: null,
  threeMonth: null,
  state: null,
};

// WebSocket instance (singleton)
let ws: WebSocket | null = null;

// Dashboard requests: each gets a generation id; only the newest generation may write. A new request aborts the
// one in flight, and the timeout aborts its own request (it used to only flip a flag while the fetch ran on).
let fetchGeneration = 0;
let inflight: AbortController | null = null;
export const DASHBOARD_TIMEOUT_MS = 8000;
// First load (nothing on screen yet): a cold server build can take tens of seconds; cancelling it at 8 s left the
// page on "unavailable" although the build would have landed. Background refreshes keep the short deadline.
export const FIRST_LOAD_TIMEOUT_MS = 45000;

export const initialHealth = (): MacroHealth => ({
  connection: 'disconnected', request: 'idle', freshness: 'unavailable', serverStatus: null, serverWarning: null,
  serverBuiltAt: null, lastSuccessfulRefresh: null, lastAttemptAt: null, lastError: null, retained: false,
  retainedFields: [], fieldStamps: {}, generation: 0,
});

// P4: batch WS price updates — buffer incoming ticks and flush at most every 500ms in a
// single set(), so a burst of messages coalesces into one re-render instead of N.
let priceBuffer: Record<string, number> = {};
let priceFlushTimer: ReturnType<typeof setTimeout> | null = null;
let reconnectTimeout: NodeJS.Timeout | null = null;
let reconnectAttempts = 0;
const MAX_RECONNECT_ATTEMPTS = 10;
const INITIAL_RECONNECT_DELAY = 1000; // 1 second
const MAX_RECONNECT_DELAY = 30000; // 30 seconds

// Calculate exponential backoff delay
function getReconnectDelay(): number {
  const delay = INITIAL_RECONNECT_DELAY * Math.pow(2, reconnectAttempts);
  return Math.min(delay, MAX_RECONNECT_DELAY);
}

export const useMacroStore = create<MacroState>()(
  subscribeWithSelector((set, get) => ({
    // Initial state
    prices: { ...defaultPrices },
    changes: {},
    regime: {
      current: null,
      confidence: null,
      duration: null,
      probabilities: {
        goldilocks: null,
        reflation: null,
        stagflation: null,
        slowdown: null,
      },
    },
    signals: {
      growth: { ...defaultSignal },
      inflation: { ...defaultSignal },
      liquidity: { ...defaultSignal },
      risk: { ...defaultSignal },
    },
    ensemble: {
      score: null,
      conviction: null,
      agreement: null,
      riskBudget: null,
      mode: null,
    },
    correlationRegime: null,
    momentumVeto: null,
    signalStack: null,
    fullDashboard: null,
    meta: {
      latestDate: null,
      dataStatus: 'loading',
      lastUpdated: null,
    },
    health: initialHealth(),
    wsConnected: false,
    wsError: null,

    // Fetch dashboard data from REST API
    fetchDashboard: async () => {
      // Supersede (and cancel) any request still in flight; only this generation may write from now on.
      inflight?.abort();
      const controller = new AbortController();
      inflight = controller;
      const gen = ++fetchGeneration;
      const attemptAt = new Date().toISOString();
      const hasData = get().fullDashboard !== null;
      set({
        // Keep the visible status during a background refresh (no LIVE → LOADING flicker every minute).
        meta: hasData ? get().meta : { ...get().meta, dataStatus: 'loading' },
        health: { ...(get().health ?? initialHealth()), request: 'loading', lastAttemptAt: attemptAt },
        wsError: null,
      });

      let timedOut = false;
      const deadline = hasData ? DASHBOARD_TIMEOUT_MS : FIRST_LOAD_TIMEOUT_MS;
      const timeoutId = setTimeout(() => { timedOut = true; controller.abort(); }, deadline);
      const fail = (message: string, request: RequestHealth) => {
        if (gen !== fetchGeneration) return;             // a newer request owns the state
        const h = get().health ?? initialHealth();
        const retained = get().fullDashboard !== null;
        set({
          meta: { ...get().meta, dataStatus: 'error' },
          wsError: message,
          health: { ...h, request, lastError: message, retained, freshness: retained ? 'retained' : 'unavailable' },
        });
      };

      try {
        devLog('[MacroStore] Fetching dashboard...', { gen });
        const data: DashboardData = await api.dashboard.get('live', controller.signal);
        clearTimeout(timeoutId);
        if (gen !== fetchGeneration) {
          devLog('[MacroStore] Ignoring superseded dashboard response', { gen, latest: fetchGeneration });
          return;
        }
        inflight = null;
        const receivedAt = new Date().toISOString();
        const snapshotAt = data.metadata?.lastRefreshed || null;
        const prevHealth = get().health ?? initialHealth();
        const stamps: Record<string, FieldStamp> = { ...prevHealth.fieldStamps };
        const retainedFields: string[] = [];
        const km = (data.keyMetrics ?? {}) as Record<string, unknown>;
        const take = (field: string, next: unknown, prev: number | null) => {
          const r = takeOrRetain(next, prev, stamps[field], snapshotAt);
          stamps[field] = r.stamp;
          if (r.stamp.retained) retainedFields.push(field);
          return r.value;
        };
        const p = get().prices, c = get().changes;
        const server = serverFreshness(data.metadata);

        set({
          // Prices from keyMetrics. A field the response omits keeps its previous value but is flagged retained
          // with its original timestamp (health.fieldStamps); pairs the dashboard never sends stay stream-only.
          prices: {
            SPX: take('SPX', km.spxLevel, p.SPX),
            NDX: take('NDX', km.ndxLevel, p.NDX),
            VIX: take('VIX', km.vix, p.VIX),
            TENYR: take('TENYR', km.tenYearYield, p.TENYR),
            TWYR: take('TWYR', km.twoYearYield, p.TWYR),
            FED: take('FED', km.fedRate, p.FED),
            DXY: take('DXY', km.dxy, p.DXY),
            EURUSD: take('EURUSD', km.eurusd, p.EURUSD),
            GBPUSD: p.GBPUSD,
            USDJPY: p.USDJPY,
            USDCAD: p.USDCAD,
            USDCHF: p.USDCHF,
            AUDUSD: p.AUDUSD,
            NZDUSD: p.NZDUSD,
            GLD: take('GLD', km.gold, p.GLD),
            WTI: take('WTI', km.oil, p.WTI),
          },
          changes: {
            ...c,
            SPX: take('chg:SPX', km.spxChangePct, c.SPX ?? null),
            NDX: take('chg:NDX', km.ndxChangePct, c.NDX ?? null),
            VIX: take('chg:VIX', km.vixChange, c.VIX ?? null),
            DXY: take('chg:DXY', km.dxyChangePct, c.DXY ?? null),
            EURUSD: take('chg:EURUSD', km.eurusdChangePct, c.EURUSD ?? null),
            GLD: take('chg:GLD', km.goldChangePct, c.GLD ?? null),
            WTI: take('chg:WTI', km.oilChangePct, c.WTI ?? null),
            // Basis points (yields move in bp, not %).
            TENYR_BP: take('chg:TENYR_BP', km.tenYearChange, c.TENYR_BP ?? null),
          },
          // Model outputs come only from this response — never carried over from an older one. A valid 0 (e.g. a
          // regime that has held under a month) is kept.
          regime: {
            current: data.regime?.current ? data.regime.current : null,
            confidence: finiteOrNull(data.regime?.confidenceScore),
            duration: finiteOrNull(data.regime?.duration),
            probabilities: get().regime.probabilities, // Keep existing
          },
          // Ensemble data IS part of the dashboard response — map it so the Morning
          // Brief signal bar reflects live score/agreement/conviction/mode instead of
          // showing Neutral / 0% / Static defaults.
          ensemble: data.ensemble ? {
            score: data.ensemble.score ?? null,
            conviction: data.ensemble.conviction ?? null,
            agreement: data.ensemble.agreement ?? null,
            riskBudget: data.ensemble.riskBudget ?? null,
            mode: data.ensemble.mode ?? null,
          } : get().ensemble,
          // Correlation regime data from dashboard
          correlationRegime: (data.correlationRegime as CorrelationRegime) || null,
          // Momentum veto data from dashboard
          momentumVeto: (data.momentumVeto as MomentumVeto) || null,
          // Signal stack data from dashboard
          signalStack: data.signalStack ? {
            ...data.signalStack,
            layers: (data.signalStack.layers || []).map((l) => ({
              ...l,
              override: l.override ?? null,
            })) as SignalStackLayer[],
          } as SignalStack : null,
          // Read from new field names (latestScore, threeMonthChange) with fallback to legacy
          // Parse threeMonthChange string (e.g., "+0.2") to number
          // Signals: this response only (an absent signals block → nulls, not the previous response's values).
          signals: (() => {
            const sg = (data.signals ?? {}) as Record<string, Record<string, unknown> | undefined>;
            const one = (k: string): Signal => ({
              score: finiteOrNull(sg[k]?.latestScore ?? sg[k]?.score),
              threeMonth: parseChange(sg[k]?.threeMonthChange ?? sg[k]?.threeMonth),
              state: typeof sg[k]?.state === 'string' && sg[k]?.state ? String(sg[k]?.state) : null,
            });
            return { growth: one('growth'), inflation: one('inflation'), liquidity: one('liquidity'), risk: one('risk') };
          })(),
          fullDashboard: data as unknown as FullDashboardData,
          meta: {
            latestDate: data.metadata?.latestDate || null,
            // 'live' only when the server says its build is current; a served snapshot it marks stale stays stale.
            dataStatus: server === 'current' ? 'live' : 'stale',
            // The server's build time — never the client clock dressed up as "updated".
            lastUpdated: snapshotAt,
          },
          health: {
            ...prevHealth,
            request: 'ok',
            freshness: server === 'current' ? (retainedFields.length ? 'delayed' : 'current') : server,
            serverStatus: data.metadata?.dataStatus ?? null,
            serverWarning: (data.metadata as { validationWarnings?: string | null } | undefined)?.validationWarnings ?? null,
            serverBuiltAt: snapshotAt,
            lastSuccessfulRefresh: receivedAt,
            lastError: null,
            retained: false,
            retainedFields,
            fieldStamps: stamps,
            generation: gen,
          },
        });

        devLog('[MacroStore] Dashboard fetched and validated successfully');
      } catch (e) {
        clearTimeout(timeoutId);
        if (gen !== fetchGeneration) return;                // superseded: the newer request reports its own outcome
        inflight = null;
        if (timedOut) {
          console.warn(`[MacroStore] Dashboard fetch timed out after ${deadline / 1000}s (request cancelled)`);
          fail('Data unavailable — service did not respond in time', 'timeout');
        } else {
          console.error('[MacroStore] Dashboard fetch failed:', e);
          fail(e instanceof Error ? e.message : 'Unknown error', 'failed');
        }
      }
    },

    // Start WebSocket for live price updates
    startWebSocket: () => {
      // Prevent multiple connections or if already connecting
      if (ws?.readyState === WebSocket.OPEN) {
        devLog('[MacroStore] WebSocket already connected');
        return;
      }
      if (ws?.readyState === WebSocket.CONNECTING) {
        devLog('[MacroStore] WebSocket already connecting');
        return;
      }

      // Stop any existing connection first
      get().stopWebSocket();

      const connect = () => {
        try {
          const wsUrl = getWebSocketUrl('/ws/prices');
          devLog('[MacroStore] Connecting WebSocket:', wsUrl);

          ws = new WebSocket(wsUrl);
          set({ health: { ...(get().health ?? initialHealth()), connection: 'connecting' } });

          ws.onopen = () => {
            ws?.send(JSON.stringify({ token: currentToken }));
            devLog('[MacroStore] WebSocket connected');
            reconnectAttempts = 0;
            // Connection health only. A connected price socket says nothing about whether macro observations are
            // current, so it never touches meta.dataStatus or health.freshness.
            set({
              wsConnected: true,
              wsError: null,
              health: { ...(get().health ?? initialHealth()), connection: 'connected' },
            });
          };

          ws.onmessage = (event) => {
            try {
              const update = JSON.parse(event.data);

              // Handle price updates — buffer and flush every 500ms (P4 batching)
              if (update.prices || update.data) {
                priceBuffer = { ...priceBuffer, ...(update.prices || update.data) };
                if (!priceFlushTimer) {
                  priceFlushTimer = setTimeout(() => {
                    // Stream ticks: finite numbers only, each stamped with its arrival time.
                    const at = new Date().toISOString();
                    const clean = Object.fromEntries(Object.entries(priceBuffer)
                      .map(([k, v]) => [k, finiteOrNull(v)]).filter(([, v]) => v !== null)) as Record<string, number>;
                    const h = get().health ?? initialHealth();
                    const stamps = { ...h.fieldStamps };
                    for (const k of Object.keys(clean)) stamps[k] = { asOf: at, retained: false, source: 'stream' };
                    set({ prices: { ...get().prices, ...clean },
                          health: { ...h, fieldStamps: stamps, retainedFields: h.retainedFields.filter((f) => !(f in clean)) } });
                    priceBuffer = {};
                    priceFlushTimer = null;
                  }, 500);
                }
              }

              // Handle heartbeat (connection alive; no action)
              if (update.type === 'heartbeat') {
                // no-op
              }

              // Handle regime changes
              if (update.regime) {
                set({
                  regime: { ...get().regime, ...update.regime },
                });
              }

              // Handle signal updates
              if (update.signals) {
                set({
                  signals: { ...get().signals, ...update.signals },
                });
              }
            } catch (e) {
              console.error('[MacroStore] WebSocket message parse error:', e);
            }
          };

          ws.onclose = (event) => {
            devLog('[MacroStore] WebSocket disconnected:', {
              code: event.code,
              reason: event.reason,
              wasClean: event.wasClean,
            });

            // Don't update state if we're intentionally closing
            if (ws === null) return;

            set({
              wsConnected: false,
              health: { ...(get().health ?? initialHealth()), connection: 'disconnected' },
            });

            // Auto-reconnect with exponential backoff
            // After the fast attempts, keep probing slowly instead of giving up: a backend
            // restart must not leave the terminal on REST-only prices until a page reload.
            reconnectAttempts++;
            if (reconnectAttempts === MAX_RECONNECT_ATTEMPTS) {
              console.warn('[MacroStore] WebSocket unavailable - using REST fallback, retrying every 60s');
              set({ wsError: 'WebSocket unavailable - using REST fallback',
                    health: { ...(get().health ?? initialHealth()), connection: 'unavailable' } });
            }
            const delay = reconnectAttempts >= MAX_RECONNECT_ATTEMPTS ? 60000 : getReconnectDelay();
            reconnectTimeout = setTimeout(connect, delay);
          };

          ws.onerror = (error) => {
            // A transient socket error (e.g. the backend restarting) is expected and is
            // handled by onclose's reconnect/backoff, so log at debug level to avoid
            // alarming red console errors during normal reconnect cycles. A genuine
            // give-up is surfaced as an error by the onclose handler.
            devLog('[MacroStore] WebSocket transient error (will reconnect):', error);
          };
        } catch (e) {
          console.error('[MacroStore] WebSocket setup error:', e);
          set({ wsError: e instanceof Error ? e.message : 'Setup error' });
        }
      };

      connect();
    },

    // Stop WebSocket connection
    stopWebSocket: () => {
      if (reconnectTimeout) {
        clearTimeout(reconnectTimeout);
        reconnectTimeout = null;
      }

      if (ws) {
        ws.close();
        ws = null;
      }

      reconnectAttempts = 0;
      set({ wsConnected: false, health: { ...(get().health ?? initialHealth()), connection: 'disconnected' } });
    },

    // Manually reconnect WebSocket
    reconnectWebSocket: () => {
      reconnectAttempts = 0;
      get().stopWebSocket();
      get().startWebSocket();
    },

    // Get price for a symbol
    getPrice: (symbol: keyof Prices) => {
      return get().prices[symbol];
    },

    // Get change for a symbol
    getChange: (symbol: string) => {
      return get().changes[symbol] ?? null;
    },
  }))
);

// Export selector helpers for common data access
export const selectFullDashboard = (state: MacroState) => state.fullDashboard;
export const selectPrices = (state: MacroState) => state.prices;
export const selectRegime = (state: MacroState) => state.regime;
export const selectSignals = (state: MacroState) => state.signals;
export const selectEnsemble = (state: MacroState) => state.ensemble;
export const selectMeta = (state: MacroState) => state.meta;
export const selectDataStatus = (state: MacroState) => state.meta.dataStatus;
export const selectIsLoading = (state: MacroState) => state.meta.dataStatus === 'loading';
export const selectIsLive = (state: MacroState) => state.meta.dataStatus === 'live';
export const selectWsConnected = (state: MacroState) => state.wsConnected;
export const selectHealth = (state: MacroState) => state.health;
