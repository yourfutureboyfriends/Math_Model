// Smoke test of the most-used screens: each one renders its heading, throws no uncaught error, and shows no
// "failed to load" error panel. Live data may be slow or missing in the isolated copy; that is not a failure here.
import { readFileSync } from 'node:fs';
import { type Page, expect, test } from '@playwright/test';

// restore the signed-in session (sessionStorage) before every page load
test.beforeEach(async ({ page }) => {
  const session = JSON.parse(readFileSync('./e2e/.auth/session.json', 'utf8')) as Record<string, string>;
  // Init scripts run in every frame, including sandboxed ones (the factsheet preview is a sandbox="" iframe, with no
  // storage): restore the session in the top-level page only, or the script itself throws an uncaught error there.
  await page.addInitScript((s: Record<string, string>) => {
    if (window !== window.top) return;
    for (const [k, v] of Object.entries(s)) window.sessionStorage.setItem(k, v);
  }, session);
});

const MARKETS: [string, string][] = [
  ['wei', 'World markets'], ['most', 'Movers'], ['imap', 'Market heatmap'], ['n', 'News'], ['eco', 'Economic calendar'],
  ['corr', 'Correlation matrix'], ['rrg', 'Relative rotation'], ['cmdty', 'Commodities'], ['brv', 'Treasury search'], ['cbw', 'central-bank'],
  ['frd', 'FX forwards'], ['ovml', 'FX option'], ['swpt', 'Swaption'], ['prmr', 'Sector primers'], ['bskt', 'Custom baskets'],
  ['desk', 'Team desk'], ['ai', 'AI research assistant'], ['w', 'Watchlists'], ['alrt', 'Alerts'], ['data', 'Data grid \\(BDP'],
];
const SECURITY: [string, string][] = [
  ['des', 'Description'], ['gp', 'Price chart'], ['hp', 'Price history'], ['fa', 'Financial'], ['csnt', 'Earnings-call sentiment'],
  ['esg', 'ESG evidence'], ['tran', 'Earnings-call transcripts'],
];
const SECTIONS: [string, string, string][] = [
  ['trading', 'fund-cockpit', 'Fund Overview'], ['trading', 'pnl-explain', "Today's P&L Explained"],
  ['trading', 'pitch-review', 'Pitch Review'], ['trading', 'pitch-scorecard', 'Pitch Scorecard'], ['trading', 'restricted-list', 'Restricted List'], ['trading', 'earnings-preview', 'Earnings Preview'], ['trading', 'post-mortems', 'Post-Mortems'], ['trading', 'factsheet', 'LP Factsheet'], ['trading', 'capital-accounts', 'Investor Capital Accounts'], ['trading', 'trade-errors', 'Trade Errors'], ['trading', 'best-execution', 'Best Execution'], ['trading', 'regulatory-return', 'Regulatory Return'], ['trading', 'personal-trading', 'Personal Trading'], ['trading', 'code-of-ethics', 'Code of Ethics'], ['trading', 'conflicts', 'Conflicts & Gifts'], ['trading', 'breaches', 'Breaches'], ['trading', 'complaints', 'Complaints'], ['trading', 'compliance-calendar', 'Compliance Calendar'], ['trading', 'compliance-report', 'Annual Compliance Report'], ['trading', 'expert-calls', 'Expert Calls'], ['trading', 'pricing-exceptions', 'Pricing Exceptions'], ['trading', 'liquidity-stress', 'Liquidity Stress Test'],
];

// E2E_AUDIT=1 also records, without failing the test, every console error and every API answer of 500 or above on
// each screen (e2e/.audit/*.json; kept across runs — Playwright empties e2e/.results) — the quieter breakages a reader still sees as a missing panel.
const AUDIT = process.env.E2E_AUDIT === '1';
const audit: { console: string[]; api5xx: string[]; api4xx: string[] } = { console: [], api5xx: [], api4xx: [] };

function watch(page: Page) {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(`uncaught: ${e.message}`));
  if (AUDIT) {
    page.on('console', (m) => { if (m.type() === 'error') audit.console.push(m.text().slice(0, 300)); });
    page.on('response', (r) => {
      if (!r.url().includes('/api/')) return;
      if (r.status() >= 500) audit.api5xx.push(`${r.status()} ${new URL(r.url()).pathname}`);
      else if (r.status() === 403 || r.status() === 404) audit.api4xx.push(`${r.status()} ${new URL(r.url()).pathname}`);
    });
  }
  return errors;
}

// Playwright requires a destructured fixtures argument here, even when none is used
// eslint-disable-next-line no-empty-pattern
test.afterEach(async ({}, info) => {
  if (!AUDIT) return;
  const { mkdirSync, writeFileSync } = await import('node:fs');
  mkdirSync('./e2e/.audit', { recursive: true });
  writeFileSync(`./e2e/.audit/${info.title.replace(/[^a-z0-9]+/gi, '_')}.json`,
    JSON.stringify({ test: info.title, status: info.status, ...audit }, null, 1));
  audit.console = []; audit.api5xx = []; audit.api4xx = [];
});

async function noErrorPanel(page: Page) {
  await expect(page.getByText(/failed to load$/)).toHaveCount(0);
}

for (const [code, title] of MARKETS) {
  test(`Markets ${code.toUpperCase()} renders`, async ({ page }) => {
    const errors = watch(page);
    await page.goto(`/?mode=markets#mkt/${code}`);
    await expect(page.getByRole('heading', { name: new RegExp(title, 'i') }).first()).toBeVisible();
    await page.waitForTimeout(1500);
    await noErrorPanel(page);
    expect(errors).toEqual([]);
  });
}

for (const [code, title] of SECURITY) {
  test(`Security ${code.toUpperCase()} AAPL renders`, async ({ page }) => {
    const errors = watch(page);
    await page.goto(`/?mode=markets#mkt/${code}/AAPL`);
    await expect(page.getByRole('heading', { name: new RegExp(title, 'i') }).first()).toBeVisible();
    await page.waitForTimeout(1500);
    await noErrorPanel(page);
    expect(errors).toEqual([]);
  });
}

for (const [mode, id, title] of SECTIONS) {
  test(`Dashboard ${id} renders`, async ({ page }) => {
    const errors = watch(page);
    await page.goto(`/?mode=${mode}#${id}`);
    const nav = page.getByRole('button', { name: title, exact: true }).first();
    if (await nav.count()) await nav.click();
    const section = page.locator(`#${id}`);
    // On a cold start the app's own scroll can give up (10 s) before the panel mounts: bring its placeholder into
    // view so it loads, as a reader scrolling would.
    for (let i = 0; i < 20 && !(await section.count()); i++) {
      await page.locator(`[data-near-ids~="${id}"]`).first().scrollIntoViewIfNeeded({ timeout: 2000 }).catch(() => undefined);
      await page.waitForTimeout(1000);
    }
    await section.scrollIntoViewIfNeeded().catch(() => undefined);
    await expect(section.getByRole('heading', { name: title }).first()).toBeVisible();
    await noErrorPanel(page);
    expect(errors).toEqual([]);
  });
}

test('the command line opens a security function', async ({ page }) => {
  const errors = watch(page);
  await page.goto('/?mode=markets#mkt/wei');
  const box = page.getByRole('combobox', { name: /Command line/i });
  await box.fill('MSFT US Equity DES');
  await box.press('Enter');
  await expect(page).toHaveURL(/#mkt\/des\/MSFT/i);
  expect(errors).toEqual([]);
});

// Dashboard sections (Macro, Trading, Quant areas): every section mounts with no uncaught error and no error panel (§110). A section outside the
// account's focus workspace is hidden until it is opened from the sidebar — as a reader would — so each test clicks it.
const MACRO: [string, string, string][] = [   // [area, section id, name in the sidebar]
  ['macro', 'morning-brief', 'Daily Brief'],
  ['macro', 'master-signal', 'Composite Signal'],
  ['macro', 'key-metrics', 'Macro Indicators'],
  ['macro', 'regime', 'Signal Regime'],
  ['macro', 'regime-playbook', 'Regime Allocation'],
  ['macro', 'regime-transition', 'Regime Transition Matrix'],
  ['macro', 'signals', 'Signal Detail'],
  ['macro', 'ensemble', 'Model Ensemble'],
  ['macro', 'signal-stack', 'Signal Breakdown'],
  ['macro', 'sector-allocation', 'Sector Allocation'],
  ['macro', 'factor-rotation', 'Factor Performance'],
  ['macro', 'cot-positioning', 'CFTC Positioning'],
  ['quant', 'model-agreement', 'Model Agreement'],
  ['macro', 'risk-indicators', 'Risk Indicators'],
  ['trading', 'risk-analytics', 'Risk Analytics'],
  ['macro', 'debt-cycle', 'Debt & Credit Cycle'],
  ['macro', 'advanced', 'Leading Indicators'],
  ['macro', 'correlation', 'Stock–Bond Correlation'],
  ['macro', 'nowcast', 'GDP Nowcast'],
  ['macro', 'liquidity', 'Financial Conditions'],
  ['macro', 'sentiment', 'Market Sentiment'],
  ['macro', 'gmo-forecasts', 'Long-Run Return Assumptions'],
  ['macro', 'valuation', 'Valuation'],
  ['macro', 'expected-returns', 'Expected Returns'],
  ['macro', 'international', 'International Macro'],
  ['macro', 'reflexivity', 'Cross-Asset Feedback Loops'],
  ['macro', 'transmission', 'Policy Transmission'],
  ['quant', 'factor-decomposition', 'Factor Decomposition'],
  ['trading', 'risk-parity', 'Risk Parity'],
  ['trading', 'momentum-veto', 'Momentum Filter'],
  ['trading', 'horizon-tension', 'Horizon Divergence'],
  ['macro', 'cta-trend', 'Trend-Following Signals'],
  ['macro', 'news-sentiment', 'News Sentiment'],
  ['trading', 'trade-ideas', 'Trade Ideas'],
  ['trading', 'portfolio', 'Model Portfolio'],
  ['trading', 'equity-research', 'Equity Research'],
  ['trading', 'investment-memo', 'Investment Memo'],
  ['trading', 'business-layer', 'Strategy Summary'],
  ['macro', 'economic-calendar', 'Economic Calendar'],
  ['quant', 'system-health', 'System Health'],
];

for (const [area, id, label] of MACRO) {
  test(`Macro ${id} renders`, async ({ page }) => {
    const errors = watch(page);
    await page.goto(`/?mode=${area}#${id}`);
    const nav = page.getByRole('button', { name: label, exact: true }).first();
    if (await nav.count()) await nav.click();
    const section = page.locator(`#${id}`);
    for (let i = 0; i < 20 && !(await section.count()); i++) {
      await page.locator(`[data-near-ids~="${id}"]`).first().scrollIntoViewIfNeeded({ timeout: 2000 }).catch(() => undefined);
      await page.waitForTimeout(1000);
    }
    await section.scrollIntoViewIfNeeded().catch(() => undefined);
    await expect(section).toBeVisible();
    await page.waitForTimeout(2500);
    await noErrorPanel(page);
    expect(errors).toEqual([]);
  });
}

test('ML page renders', async ({ page }) => {
  const errors = watch(page);
  await page.goto('/?mode=ml');
  await expect(page.getByText(/Machine learning/i).first()).toBeVisible();
  await page.waitForTimeout(2500);
  await noErrorPanel(page);
  expect(errors).toEqual([]);
});

test('Quant Lab research notebook runs its cells in the sandbox', async ({ page }) => {
  const errors = watch(page);
  await page.goto('/?mode=quant#quant-lab');
  const nav = page.getByRole('button', { name: 'Quant Lab', exact: true }).first();
  if (await nav.count()) await nav.click();
  await page.getByRole('tab', { name: /Research notebook/ }).first().click();
  await page.getByRole('button', { name: 'Run all' }).click();
  await expect(page.getByText(/SPY last close:/)).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText(/ran in /)).toBeVisible();
  await expect(page.locator('svg[role="img"] polyline').first()).toBeVisible();
  // save to the server, then reopen it from the saved list after a reload
  const name = `e2e notebook ${Date.now()}`;
  await page.getByLabel('Notebook name').fill(name);
  await page.getByRole('button', { name: 'Save to server' }).click();
  await expect(page.getByText(`Saved “${name}”.`)).toBeVisible();
  await page.reload();
  if (await nav.count()) await nav.click();
  await page.getByRole('tab', { name: /Research notebook/ }).first().click();
  await expect(page.getByText('Saved on the server')).toBeVisible();
  const option = page.getByRole('option', { name: new RegExp(name) });
  await expect(option).toHaveCount(1);
  page.once('dialog', (d) => d.accept());
  await page.getByRole('button', { name: 'Delete saved' }).click();
  await expect(page.getByText('Draft in this browser only')).toBeVisible();
  expect(errors).toEqual([]);
});
