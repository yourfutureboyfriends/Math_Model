/**
 * Network utilities — centralized API and WebSocket URL resolution
 *
 * Rules:
 * - HTTP calls are same-origin (relative) unless VITE_API_URL says otherwise: the dev proxy forwards /api
 * - WebSockets use the same origin as HTTP (the dev proxy forwards /ws too), so REST and the price stream always reach
 *   the same backend
 * - Respect VITE_API_URL and VITE_WS_URL environment variables
 * - The hard-coded default backend is used only outside a browser page (Node tests/tooling)
 * - Normalize paths to avoid double slashes
 */

const DEFAULT_API_PORT = 8000;

/**
 * Get the discovered backend API port
 * Tries .api_port file first, then falls back to default
 */
function getDiscoveredPort(): number | null {
  // In a real app, this could read from a file or localStorage
  // For now, check if we have a global variable or fallback to null
  const discovered = (window as unknown as { __API_PORT__?: unknown }).__API_PORT__;
  if (discovered && typeof discovered === 'number') {
    return discovered;
  }
  return null;
}

/**
 * Get the base URL for HTTP API calls
 *
 * Priority:
 * 1. VITE_API_URL environment variable
 * 2. Discovered backend port
 * 3. Default localhost:8000
 *
 * In production, this should be configured via env var
 */
export function getApiBaseUrl(): string {
  // Check for explicit env var first
  const envUrl = import.meta.env.VITE_API_URL as string | undefined;
  if (envUrl) {
    return envUrl.replace(/\/$/, ''); // Remove trailing slash
  }

  // An explicitly discovered backend port (a global set by the host page) still wins
  const port = getDiscoveredPort();
  if (port) return `http://localhost:${port}`;
  // Otherwise same origin: the Vite dev proxy (or the production host) forwards /api to the backend. An absolute
  // http://localhost:8000 was cross-origin from any frontend port but 5173 and failed CORS.
  if (typeof window !== 'undefined' && import.meta.env.MODE !== 'test') return '';   // Node tests: absolute
  return `http://localhost:${DEFAULT_API_PORT}`;
}

/**
 * The socket base for a given API base and page location — pure, so every environment is testable.
 *
 *   explicit VITE_WS_URL                → used as given (caller handles it)
 *   absolute API base (http/https)      → same host, ws/wss to match
 *   same-origin API base ('' or '/x')   → the PAGE's own origin with ws/wss to match its scheme. In dev the Vite proxy
 *                                         forwards /ws to whichever backend /api goes to (VITE_API_PORT/.api_port), so
 *                                         an isolated frontend can never stream from a different backend than its REST.
 * There is no fallback to a hard-coded backend port from a browser page.
 */
export function wsBaseFor(apiBase: string, page: { protocol: string; host: string } | null): string {
  if (/^https?:\/\//i.test(apiBase)) return apiBase.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:').replace(/\/$/, '');
  if (page) return `${page.protocol === 'https:' ? 'wss:' : 'ws:'}//${page.host}`;
  // No page (Node tooling/tests only): the default backend.
  return `ws://localhost:${getDiscoveredPort() || DEFAULT_API_PORT}`;
}

/**
 * Get the base URL for WebSocket connections: VITE_WS_URL if set, otherwise derived from the SAME base the REST calls
 * use (see wsBaseFor).
 */
export function getWsBaseUrl(): string {
  const envWsUrl = import.meta.env.VITE_WS_URL as string | undefined;
  if (envWsUrl) return envWsUrl.replace(/\/$/, '');
  const apiBase = getApiBaseUrl();
  const inBrowser = typeof window !== 'undefined';
  // A relative base ('/api') is same-origin everywhere; an empty base is same-origin in the browser app.
  const page = inBrowser && (apiBase.startsWith('/') || import.meta.env.MODE !== 'test') ? window.location : null;
  return wsBaseFor(apiBase, page);
}

/**
 * Build a full API endpoint URL
 *
 * @param path - API path (e.g., '/api/dashboard')
 * @returns Full URL (e.g., 'http://localhost:8000/api/dashboard')
 */
export function getEndpointUrl(path: string): string {
  const base = getApiBaseUrl();
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${base}${normalizedPath}`;
}

/**
 * Build a full WebSocket URL
 *
 * @param path - WebSocket path (e.g., '/ws/prices')
 * @returns Full URL (e.g., 'ws://localhost:8000/ws/prices')
 */
export function getWebSocketUrl(path: string): string {
  const base = getWsBaseUrl();
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${base}${normalizedPath}`;
}

/**
 * Get just the API path for use with Vite proxy
 * Returns the path without the base URL
 *
 * @param path - API path
 * @returns Normalized path starting with /
 */
export function getApiPath(path: string): string {
  return path.startsWith('/') ? path : `/${path}`;
}
