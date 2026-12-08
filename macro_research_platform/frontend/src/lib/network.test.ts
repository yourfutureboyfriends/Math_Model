import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, expect, it, vi } from 'vitest';
import { getApiBaseUrl, getWebSocketUrl, getWsBaseUrl, wsBaseFor } from './network';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it('ships no unexpanded ${...} template in the production env file', () => {
  // Vite loads .env values literally, so a templated URL reaches the browser verbatim.
  // Vitest's root is frontend/, and import.meta.url is not a file: URL under the transform.
  const env = readFileSync(resolve(process.cwd(), '.env.production'), 'utf8');
  const offenders = env
    .split('\n')
    .filter((line) => !line.startsWith('#'))
    .filter((line) => line.includes('${'));
  expect(offenders).toEqual([]);
});

it('builds a same-origin socket URL from a relative API base', () => {
  vi.stubEnv('VITE_API_URL', '/api');
  vi.stubEnv('VITE_WS_URL', '');
  const { protocol, host } = window.location;
  const ws = protocol === 'https:' ? 'wss:' : 'ws:';
  expect(getWsBaseUrl()).toBe(`${ws}//${host}`);
  expect(getWebSocketUrl('/ws/prices')).toBe(`${ws}//${host}/ws/prices`);
});

it('never emits an unexpanded env template or a doubled /ws prefix', () => {
  vi.stubEnv('VITE_API_URL', '/api');
  vi.stubEnv('VITE_WS_URL', '');
  const url = getWebSocketUrl('/ws/prices');
  expect(url).not.toContain('${');
  expect(url.match(/\/ws/g)).toHaveLength(1);
});

it('upgrades an absolute API base to the matching socket scheme', () => {
  vi.stubEnv('VITE_API_URL', 'https://macro.example.com/api');
  vi.stubEnv('VITE_WS_URL', '');
  expect(getWebSocketUrl('/ws/prices')).toBe('wss://macro.example.com/api/ws/prices');
});

it('honours an explicit absolute VITE_WS_URL over derivation', () => {
  vi.stubEnv('VITE_WS_URL', 'wss://socket.example.com/');
  expect(getWsBaseUrl()).toBe('wss://socket.example.com');
  expect(getWebSocketUrl('ws/prices')).toBe('wss://socket.example.com/ws/prices');
});

it('falls back to the backend port when no API base is configured', () => {
  vi.stubEnv('VITE_API_URL', '');
  vi.stubEnv('VITE_WS_URL', '');
  expect(getApiBaseUrl()).toBe('http://localhost:8000');
  expect(getWebSocketUrl('/ws/prices')).toBe('ws://localhost:8000/ws/prices');
});

it('isolated dev frontend on a custom port streams from its own origin, never the live default backend', () => {
  // Same-origin API base (''), page served by an isolated Vite on :5180 that proxies /api and /ws to :8020.
  expect(wsBaseFor('', { protocol: 'http:', host: 'localhost:5180' })).toBe('ws://localhost:5180');
  expect(wsBaseFor('', { protocol: 'http:', host: 'localhost:5180' })).not.toContain(':8000');
});

it('uses wss on an https page and for an https configured origin', () => {
  expect(wsBaseFor('', { protocol: 'https:', host: 'macro.example.com' })).toBe('wss://macro.example.com');
  expect(wsBaseFor('https://api.example.com:8443/', null)).toBe('wss://api.example.com:8443');
});

it('a configured absolute API origin drives both transports to the same host and port', () => {
  expect(wsBaseFor('http://127.0.0.1:8020', { protocol: 'http:', host: 'localhost:5180' })).toBe('ws://127.0.0.1:8020');
});

it('the Vite dev proxy forwards /ws to the same backend as /api', () => {
  const cfg = readFileSync(resolve(process.cwd(), 'vite.config.ts'), 'utf8');
  expect(cfg).toMatch(/"\/ws": \{\s*target: `ws:\/\/\$\{apiHost\}:\$\{apiPort\}`,\s*ws: true/);
  expect(cfg).toMatch(/"\/api": \{\s*target: `http:\/\/\$\{apiHost\}:\$\{apiPort\}`/);
});
