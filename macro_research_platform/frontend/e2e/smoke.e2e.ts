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

function watch(page: Page) {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(`uncaught: ${e.message}`));
  return errors;
}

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
