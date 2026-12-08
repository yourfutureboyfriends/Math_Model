// Sign in once with the run's generated test account and keep the session for every test.
import { mkdirSync, writeFileSync } from 'node:fs';
import { type FullConfig, chromium } from '@playwright/test';

export default async function globalSetup(config: FullConfig) {
  const { baseURL } = config.projects[0].use;
  mkdirSync('./e2e/.auth', { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome' });
  const page = await browser.newPage();
  await page.goto(`${baseURL}/?mode=markets`);
  await page.getByPlaceholder('Your username').fill(process.env.E2E_USER ?? 'pm');
  await page.getByPlaceholder('Your password').fill(process.env.E2E_PASSWORD ?? '');
  await page.getByRole('button', { name: 'Sign In' }).click();
  await page.getByPlaceholder('Your password').waitFor({ state: 'detached', timeout: 60_000 });
  // warm-up: the dev server builds the Markets and Trading pages on first request; do it once here, not in every test
  await page.goto(`${baseURL}/?mode=markets#mkt/wei`);
  await page.getByRole('heading', { name: /World markets/i }).first().waitFor({ timeout: 180_000 });   // until it has really rendered
  await page.goto(`${baseURL}/?mode=trading`);
  await page.waitForTimeout(15_000);
  await page.context().storageState({ path: './e2e/.auth/state.json' });
  // the app keeps its sign-in in sessionStorage, which storageState doesn't save: keep it for the tests to restore
  const session = await page.evaluate(() => JSON.stringify(Object.fromEntries(Object.entries(sessionStorage))));
  writeFileSync('./e2e/.auth/session.json', session);
  await browser.close();
}
