// Automated browser smoke tests (Playwright) against a fresh isolated copy of the platform: its own temporary
// database and ports, a test account with a password generated for this run, and the installed Google Chrome.
// Never the live app or its data. Run: `make test-e2e` (or `npx playwright test` in frontend/).
import { execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { defineConfig } from '@playwright/test';

const API = process.env.E2E_API_PORT ?? '8031';
const WEB = process.env.E2E_WEB_PORT ?? '5191';
// once per run: the config is also loaded by each worker, which inherit these from the first load
if (!process.env.E2E_PASSWORD) {
  process.env.MACRO_ISOLATED_DIR = mkdtempSync(join(tmpdir(), 'macro-e2e-'));
  process.env.E2E_PASSWORD = `E2e-${randomBytes(12).toString('base64url')}`;
  process.env.E2E_USER = 'pm';
  execFileSync('sh', ['../scripts/isolated_env.sh', 'seed', process.env.E2E_USER], {
    env: { ...process.env, MACRO_ISOLATED_PASSWORD: process.env.E2E_PASSWORD }, stdio: 'ignore' });
}
const env = { ...process.env, MACRO_ISOLATED_API_PORT: API, MACRO_ISOLATED_WEB_PORT: WEB } as Record<string, string>;

export default defineConfig({
  testDir: './e2e',
  testMatch: /.*\.e2e\.ts$/,
  outputDir: './e2e/.results',
  globalSetup: './e2e/global-setup.ts',
  timeout: 120_000,                 // the dev server compiles each screen on its first request
  expect: { timeout: 45_000 },
  fullyParallel: false,
  workers: 2,
  retries: 1,
  reporter: [['list']],
  use: { baseURL: `http://localhost:${WEB}`, channel: 'chrome', headless: true, storageState: './e2e/.auth/state.json',
    viewport: { width: 1440, height: 900 }, trace: 'retain-on-failure' },
  webServer: [
    { command: 'sh ../scripts/isolated_env.sh backend', url: `http://127.0.0.1:${API}/api/v1/mkt/prmr`, env, timeout: 180_000, reuseExistingServer: false },
    { command: 'sh ../scripts/isolated_env.sh frontend', url: `http://localhost:${WEB}`, env, timeout: 120_000, reuseExistingServer: false },
  ],
});
