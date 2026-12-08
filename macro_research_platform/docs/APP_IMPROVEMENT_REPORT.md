# Cross-application improvement report (non-ML) — 2026-11-13

Scope: the non-ML workspaces of the Macro Terminal (`frontend/`, `api/`). The ML platform was not changed by this
pass except for two leftover stabilisation fixes, committed separately (`fa3ca436`).

## 1. Inventory

| Workspace (`?mode=`) | Structure | Main user task | Data / endpoints | Notes from the audit |
|---|---|---|---|---|
| Macro (`macro`) | one dashboard page of registered panels (`lib/navigation.ts`, 90 panel ids across the three dashboard areas) | regime, signals, forecasts, the cycle, morning brief | `/api/dashboard`, `/api/morning-brief` (5-min cache, single-flight), `/api/v1/health/sources`, … | steady-state polling modest (5 calls / 30 s); morning brief first build ≈ 8 s, then cached |
| Trading (`trading`) | same dashboard, trading panels | ideas, pre-trade checks, positions, risk, governance | `/api/v1/desk/*`, `/api/v1/auto/backtest`, … | portfolio backtest panel polled every 8 s indefinitely while unavailable (fixed) |
| Quant (`quant`) | same dashboard, quant panels | strategy lab, backtests, validation, data | `/api/v1/strategies`, … | strategy lab: same unbounded 8 s polling (fixed) |
| Markets (`markets`, `#mkt/<CODE>/<SYMBOL>`) | 125 functions in 7 groups (Markets 34, Security 38, Rates & FX 18, Economy & policy 12, Research 11, Alternative data 8, My tools 5) incl. ship/flight trackers, China data, valuation hub, screener, watch/monitor | instrument research, cross-asset, events, tracking | `/api/v1/mkt/*` via the shared `useJSON` hook (source/stale registry, retry, keep-last-value) | all 125 pages crawled (§3) |
| PE (`pe`) | 8 tabs (companies, deal pipeline, precedents, carry waterfall, fund performance, …) | deal evaluation, LBO, fund analytics | `/api/v1/pe/*` | fund tool showed a carry cost with missing IRRs treated as 0 (fixed) |
| ML (`ml`) | out of scope (see ML docs) | — | — | tab state now also linkable (shared navigation fix) |

Already in good shape (verified, not changed): DCF equity bridge flags missing cash/debt and currency conversion
(`api/marketdata/dcf.py`); shared Markets data hook keeps the last value while refreshing, separates refresh errors,
retries transient failures and shows 404s as "not applicable"; dashboard polling pauses in hidden tabs; the morning
brief is cached and single-flight; the panel/shortcut registries are unique (existing tests).

## 2. Findings and changes

P0 (misleading or broken) — fixed
* Options strategy builder (`OSA`, `AnalyticsViews.tsx`): a leg with no bid/ask and no last trade was priced at **0**,
  and a missing implied volatility silently became **30 %** for the "today" curve and the chance of profit. Now an
  unquoted leg is flagged and cost / profit / loss / breakevens are withheld; without an implied vol the today curve
  and chance of profit are shown as not computed; the footnote states the rate, dividend yield and IV used.
* PE fund tool: "carry costs" = net IRR − gross IRR used 0 for a missing IRR; now shown as "—".
* Ownership donut (`HDS`): unreported insider share was drawn as 0 %, so institutions filled the ring; now the
  unknown remainder is labelled as such.

P1 (workflow, clarity) — implemented
* Navigation: the workspace is always in the address (`?mode=`); switching adds a history entry, so Back/Forward move
  between workspaces and links/reloads open the same workspace. ML (`mltab`, `task`) and PE (`petab`) tabs are in the
  address too (`lib/urlState.ts`, one shared helper). Markets `#mkt/...` routes were already history-based.
* Data-failure classification, centrally in the Markets data hook: sign-in required (401), not permitted (403), rate
  limited (429), unsupported request (400/422), source unavailable (5xx) and source unreachable (network) are worded
  differently; 404 stays a neutral "not applicable" note; last values are still kept during a failed refresh.
* Typography: the base font tokens named Geist / Geist Mono / DM Sans, which are never loaded; the terminal skin fell
  through to them. All stacks now use the two loaded families (Inter, JetBrains Mono) with system fallbacks.
* Polling: panels waiting for unavailable results back off from 8 s to once a minute (`hooks/usePollWhile.ts`).

## 3. Verification

* **Markets, all 125 pages, signed in (admin, real data):** an in-browser crawl opened every `#mkt/<CODE>` page in a
  background tab and recorded failed API calls (status ≥ 400 or network), requests slower than 5 s, error boundaries,
  console errors and empty pages. Result: **0 of each** on all 125 pages. (Two runs were cut by hot reloads from my own
  edits and resumed from where they stopped; only hot-reload noise was excluded.)
* **Macro, Trading, Quant, PE, signed in (after you signed in again):** each workspace was opened from the top bar
  and scrolled through. Error boundaries 0, console errors 0 in every one. Requests that showed status 0 were requests
  cancelled as panels unmounted: each of those endpoints answered 200 when called directly (`/api/risk/full`,
  `/api/horizon`, `/api/business/trade-ideas`, `/api/business/recommendations`, `/api/v1/quant/decay`,
  `/api/v1/pe/sourcing/catalogue`). One real finding: `/api/v1/quant/proof` took 4–15 s on every request (it re-read
  and re-scored every strategy file) — now cached on the identity (path, size, mtime) of every file it reads; measured
  7.9 s first call, 3 ms after, and any changed or new input file recomputes it (`test_proof.py`).
* **Back / Forward and deep links, live:** Trading → Quant → PE by clicking, then Back → Quant → Trading and Forward →
  Quant, with the URL (`?mode=`) and the highlighted workspace in agreement at every step; PE sub-tabs
  (`petab=pipeline` → `precedents`, Back → `pipeline`) likewise. Your page and remembered PE tab were restored after.
* Coverage, stated exactly: Markets all 125 pages; the Macro, Trading and Quant dashboards and the PE workspace as
  whole pages (not every panel interaction); the ML area was verified in the previous pass.
* **Automated tests:** frontend 110 files / 744 tests pass (new: `urlState.test.ts` navigation and deep links,
  `OsaView.test.tsx` unquoted legs / missing vol / failure classification, `usePollWhile.test.tsx` backoff; existing
  `WorkspaceTools`, PE sidebar, Markets 362 tests unchanged and passing); TypeScript 0 errors; ESLint 0; production
  build ok. Backend valuation, PE and portfolio suites (202 tests) pass; the only backend change is the quant scorecard cache.
* Performance: steady-state polling measured in the signed-in browser (Macro: 5 API calls in 30 s); the only unbounded
  polling found (two panels at 8 s while unavailable) now backs off to 60 s. No page in the Markets crawl had a request
  over 5 s.

## 4. Remaining limitations

* Data limits are the providers': delayed quotes (15 min), options chains without quotes for illiquid strikes,
  ownership splits not reported for some listings, and the tracking coverage already explained on those pages.

## 5. Deferred (deliberately out of this pass)

* A unified data-state component for the dashboard panels (the Markets hook already does this; the ~90 dashboard
  panels use several older patterns). Worth doing panel by panel, not as a rewrite.
* Watchlist ↔ research ↔ valuation hand-offs beyond the existing `openInMarkets` link.
* Research-note template fields (thesis, counter-evidence, invalidation, review date) — the note system supports free
  text today; adding structured fields needs a backend schema change.
* Chart standardisation (export / expanded view) across all ECharts panels.

## 6. Release acceptance — 2026-11-13 (whole application, including ML regression)

**Verdict: accepted for local research use.** No release-blocking defect remains open. Three defects found during
acceptance were fixed (below). This is engineering acceptance only: it makes no claim about predictive skill, and
the ML promotion gates, campaigns and policies were not changed.

### Defects found and fixed during acceptance
* **DCF sensitivity grid did not match the headline value.** The WACC × terminal-growth grid passed one flat
  discount rate, while the headline moves today's WACC to the long-run rate over the fade years. So even the centre
  cell was a different model: AAPL showed $132.96 in the centre against a $139.15 headline. Each row now shifts the
  whole discount path; the centre reproduces the headline (live: AAPL 139.15 = 139.15, MSFT 371.05 = 371.05), and
  the grid states its basis. A hand-set discount rate is still varied as a single rate. Tests:
  `test_dcf_three_stage.py` (centre = headline for three- and two-stage; hand-set rate).
* **Back after entering Markets landed on an empty Markets page.** Markets opened its default screen as a second
  history entry. The default screen now replaces the arrival entry; one Back returns to the previous workspace.
* **Phone width (375 px): the active workspace was off-screen** in the top bar's scrolling strip. It is now
  scrolled into view on every change. In the same area, addresses no longer carry another workspace's view
  parameters (e.g. `mltab` while in Markets), and the first sub-tab change adds a history entry.

### Exactly what was tested (signed in as admin, real data, in-app browser)
| Area | Pages / workflow | Result |
|---|---|---|
| Calculation | DCF for AAPL and MSFT: EV = PV explicit + PV terminal; equity = EV − debt + cash + investments − minority; per share = equity ÷ diluted shares; upside = per share ÷ price − 1; grid centre = headline | all reconcile (AAPL: EV $1.965 tn, equity $2.022 tn, $139.15/share vs $356.27, −61%) |
| Cross-tab | DES/MSFT "DCF value 371.05" → DCF/MSFT (same figure) → Back to DES; Macro → `#mkt/rdesk` link → Markets → Back → Macro → Forward; ML → Markets → Back → ML | all correct, URL and highlighted workspace in agreement |
| Navigation | Trading → Quant → PE, Back, Back, Forward; PE sub-tabs pipeline → precedents → Back | correct (previous pass, re-confirmed after the fixes for ML ↔ Markets) |
| Provenance / freshness | DES/AAPL source bar ("as of 2026-11-13", "delayed", datasets without provider metadata stated); W source table | shown; watchlist quotes carry no provider metadata and say so |
| Exports | ML candidates CSV (870 rows = 870 shown, provenance columns); W page export (`W_2026-11-13.csv`); W source-table CSV | produced (downloads intercepted, nothing saved) |
| Saved state | reload on W: sign-in, workspace, screen and the 6-symbol watchlist restored | identical before/after |
| ML regression | task list (6 fresh, no refit after two restarts), ops status, incidents, readiness, maturity eligibility, native-fit history | unchanged from the stabilisation acceptance |
| Responsive | 375 px: DES/MSFT, W, ML, Macro, PE — no page-level horizontal scroll; workspace strip fixed as above | pass after fix |
| Permissions | automated: anonymous 401 / role 403 across ML routes, data refresh, sensitive reads, auth (`test_ml_lifecycle_routes`, `test_data_refresh_isolated`, `test_access_sensitive_reads`, `test_auth_access`) | pass; only the admin role was used in the browser |

### Automated results on the final code
Backend offline suite 2084 passed, 29 skipped, 0 failed (run before the DCF fix; the valuation, PE, portfolio,
permission and proof tests were rerun after it: 246 + 6 passed). Torch 68 passed. Isolated operations drill 34/34.
Live integration 231 passed, 1 skipped (signed-in provider refresh needs test credentials). Frontend: 110 files, 746
tests; TypeScript 0; ESLint 0; production build ok.

### Remaining limitations
* The live signed-in data-refresh test still needs dedicated test credentials (isolated coverage exists).
* ML reliability evidence is below its 30-day / 20-run requirement; the two sentiment-dependent ML tasks stay blocked
  by genuine source gaps; no reference forecast is eligible yet (first possible: 2026-12, if fitted by 8 December).
* Watchlist quotes come without provider metadata (labelled as such). The W page export is the raw data-inspector
  dump (capped at 100 fields), not the watchlist table; use the table's own CSV button.
* Only the admin role was exercised in the browser; other roles are covered by automated tests.
* Coverage is the pages and workflows named above plus the 125-page Markets crawl; panel-level interactions across
  the ~90 dashboard panels were not individually exercised.

### Daily-use checklist
1. Start: `python3 scripts/dev_local.py` (API :8000, UI :5173); sign in.
2. ML → Jobs & health: worker healthy; open incidents read and acknowledged or acted on.
3. Check that the backup and receipt-collection jobs completed today (Jobs & health → Schedules / Backups).
4. In the views you rely on, read the source bar: "as of" date and delayed/stale flags before using a number.
5. For valuations, read the assumptions and the sensitivity grid together; the centre cell is the headline.
6. Leave the machine awake (or start the app early) in the first week of each month so reference forecasts can be
   issued on time.

### Deferred until usage shows a need
Unified data-state treatment for the older dashboard panels; structured research-note fields; chart export /
expanded view everywhere; provider metadata for watchlist quotes; a watchlist-table export on the W page.

## 7. Final acceptance close-out — 2026-11-14

Three things are reported separately throughout:
* **Verified software behaviour**: tested here, by the commands and browser checks below.
* **Operational history still being collected**: ML reliability (well under the 30-day / 20-run requirement), reference
  forecasts (none eligible yet; first possible cohort 2026-12 if fitted by 8 December), receipt vintages (0 months
  recorded for revised-and-lagged inputs). Only time can supply these.
* **Predictive performance: unproven.** No candidate has passed the multiplicity-corrected screen; nothing was
  promoted; no gate, threshold, forecast-eligibility rule or blocked-task state was changed in this close-out.

### Defects fixed in this close-out
| # | Area | Defect | Fix | Evidence |
|---|---|---|---|---|
| 1 | Watchlist (W) | The page's main Export wrote the largest table on the page (the 100-field data-inspector dump), not the watchlist | Views can declare their primary export table, column labels with units, skipped decorative columns, raw cell values and limits; W declares its table. Missing quotes export empty, never "…" or 0 | `exportMainTable.test.ts` (3); live: `W_2026-11-14.csv`, 6 of 6 rows match the table (order, price, date, day %); 5 of 6 also equal the quotes API, BTC differs only by its live overlay between two calls |
| 2 | Watchlist quotes | When Yahoo rate-limited every symbol, the API returned 200 with empty prices (cached 60 s) and the page showed bare dashes | All-empty provider answer → 503 "Quotes unavailable … may be rate-limiting", not cached; rows show "—" beside the error | `test_quotes_outage.py` (3) |
| 3 | Positions | A refused add / remove / import (403) or failure was silent | Each write reports "not saved — not permitted for your role …" or the reason | `PanelStates.test.tsx`; isolated browser as analyst |
| 4 | Positions | A failed load said "No positions yet" | Says the book's contents are unknown | `PanelStates.test.tsx`; isolated browser (503) |
| 5 | VaR & stress | A failed load (503) showed "The book has no positions yet" | Failure shown with reason and Retry; last VaR kept on a failed refresh | `PanelStates.test.tsx`; isolated browser (503) |
| 6 | Yield curve | Failure drew an empty chart after ~90 s of anonymous loading; no data dates shown | Says why while retrying and after; shows per-curve "data as of" and retrieval time (UK 10Y was 2026-09-01 while SONIA was 2026-11-11) | isolated browser (503, stale) |
| 7 | Shared `useApiData` | Errors were reported only after ~90 s of retries, without the server's reason | Reports the latest error (with the server's `detail`) while retrying | all panels using the hook |
| 8 | Event calendar | No empty-state message; a saved (stale) copy looked current | "No releases ahead for …" naming the filters; "Showing a saved copy from N h ago" | isolated browser (empty, stale) |
| 9 | Top-bar data status | Refresh reconnects the price socket, whose connect set the status back to LIVE after a failed dashboard load; "error" displayed as "UNK" | A socket connect keeps "error"; label reads ERROR | `macroStore.test.ts` (opens a real store socket stub). **Not observable in the in-app browser**: the pane reported the tab hidden and the label did not repaint, so this one is verified by unit test only |
| 10 | Data pipeline | A test refresh could only write the working `data/us_economic_data.csv` | `MACRO_PIPELINE_CSV` points the writer elsewhere (isolated instances and tests) | live CSV checksum unchanged after a real isolated refresh |

### Exact commands and results (final code)
```
# backend offline suite
MACRO_TEST_OFFLINE=1 ../.venv/bin/python -m pytest -q -p no:cacheprovider api/tests --ignore=api/tests/integration \
  --ignore=api/tests/test_advanced_autonomous.py --ignore=api/tests/test_autonomous_application.py \
  --ignore=api/tests/test_institutional_pipeline.py --ignore=api/tests/test_institutional_components.py -rfs
# frontend
npx tsc --noEmit -p . ; npx eslint src --quiet ; npx vitest run ; npx vite build --outDir <scratch>
# previously skipped signed-in refresh, against the isolated instance (port 8040)
MACRO_API_URL=http://127.0.0.1:8040 MACRO_TEST_USER=iso_pm MACRO_TEST_PASSWORD=<generated, scratch only> MACRO_LIVE_BACKEND=1 \
  ../.venv/bin/python -m pytest -q tests/test_data_integrity.py::TestDataPipeline::test_refresh_endpoint_exists
```
| Check | Result |
|---|---|
| Backend offline suite | **2090 passed, 29 skipped, 0 failed** (9 m 30 s) |
| Frontend | vitest 754 / 754 (112 files); TypeScript 0; ESLint 0; build ok |
| Signed-in refresh test (previously skipped) | **1 passed** on the isolated instance; anonymous POST 401 |
| Isolated real refresh | 36 fields fetched from the live free providers in 10.5 s, written to the scratch CSV only; `shasum -a 256 -c` on the working CSV: OK (unchanged) |
| Duplicate refresh | analyst started one; a pm request during it got `refresh_already_running` |

**Isolated instance**: `uvicorn api.main:socket_app` on 127.0.0.1:8040 with `DATABASE_URL` = scratch app DB,
`ML_RESEARCH_ROOT` = empty scratch root, `MACRO_PIPELINE_CSV` = scratch copy, `MACRO_NO_BACKGROUND=1`,
`ML_SCHEDULES=0`; disposable accounts `iso_analyst` (analyst) and `iso_pm` (pm) with generated passwords in a
0600 scratch file; seeded default accounts in the scratch DB require a password change. A second Vite server
(port 5180, `VITE_API_PORT=8040`) served the UI. Both stopped after the checks; no production credential was used.

### Browser coverage (exact)
**Signed in as `iso_analyst` (non-admin) on the isolated instance, real market data, empty book:**
| Panel (priority) | Why selected | Loading | Empty | Stale | Failure (503) | Permission |
|---|---|---|---|---|---|---|
| VaR & stress (`var-stress`) | loss maths, holdings + prices | "Computing VaR…" | "The book has no positions yet" (real) | — (no as-of in this panel; holdings-based) | fixed: reason + Retry | reads allowed; writes via positions (below) |
| Positions (`portfolio-positions`) | the book every risk panel reads | — | "No positions yet" (real) | — | fixed: "contents are unknown" + error | **fixed**: add refused 403 shown to the analyst; API: 403 naming admin/pm |
| Risk analytics (`risk-analytics`) | ratios and VaR on the book | "Loading risk analytics..." | reference 60/40 portfolio, labelled, when the book is empty | — | loading during retries, then recovered when the outage ended | read allowed |
| Yield curve (`yield-curve`) | daily use, unit risk (bp / %) | labelled skeleton | "No curve data for US" with dashes | fixed: data as-of and retrieval time shown | fixed: reason while retrying and after | read allowed |
| Economic calendar (`economic-calendar`) | daily use, several sources | "Loading the calendar…" | fixed: "No releases ahead for …" | fixed: "Showing a saved copy from 72 h ago" | "Source unavailable (HTTP 503) — …" | read allowed |
| Master signal (`master-signal`) | headline composite | lazy placeholder | — | keeps the last composite on a failed dashboard refresh (status: see defect 9) | as stale | read allowed |
Simulated responses came from an interceptor installed only in the isolated tab, each labelled "ISOLATED TEST".
Permission checks at the API as the analyst: positions, ML refit, job submit, incident acknowledge and campaign
creation → **403**; reads → 200; anonymous → 401; nothing was written.

**Signed in as admin on the live app:** watchlist export content check (above); earlier passes in §3 and §6.

Not covered: the other ~84 dashboard panels' state handling individually; risk / quant roles in the browser
(automated tests cover them); the live provider refresh under the real account (only the isolated instance).

### Remaining limitations
* Top-bar status fix (defect 9) is verified by unit test, not visually.
* Yahoo Finance rate-limits this machine at times; quotes then show as unavailable (correctly) until it lifts.
* Risk analytics labels VaR / CVaR of the reference portfolio with a "+" sign (a loss magnitude); wording only.
* Operational history and predictive evidence: see the top of this section.

### Daily-use checklist (bounded, about 5 minutes)
1. Start `python3 scripts/dev_local.py`; sign in.
2. Top bar shows LIVE (not STALE / ERROR). If not, press Refresh once; if it persists, check `logs/dev-api.log`.
3. ML → Jobs & health: worker healthy; today's backup and receipt jobs completed; read new incidents.
4. Open the two or three panels you will act on and read their "as of" dates; treat any "saved copy" / "unavailable"
   note as a reason not to act on that number today.
5. Before using a valuation, read its assumptions; the sensitivity grid's centre is the headline.
6. Record anything that looks wrong in the defect log below; do not work around it silently.

### Defect log template
```
ID:            YYYY-MM-DD-NN
Found by / on: <name> / <date, time, timezone>
Workspace / page / panel: <e.g. Markets › W, Trading › VaR & stress>
Account role:  <admin / pm / analyst / risk / quant>
Data as of:    <the panel's as-of / retrieval time, if shown>
Steps:         1. … 2. … 3. …
Expected:      <what should happen, with the number or state>
Actual:        <what happened; paste the exact message>
Evidence:      <screenshot / export file / job id / request id>
Severity:      P0 wrong or misleading number · P1 workflow blocked · P2 polish
Category:      calculation · provenance/freshness · permission · navigation · export · performance · ML evidence
Workaround:    <none / describe>
Status:        open · fixed in <commit> · won't fix (<reason>)
```

## 8. Next-stage audit — 2026-11-14
See `docs/APP_AUDIT_NEXT_STAGE.md` (whole-app live sweep, five P1 fixes, top-bar ERROR verified on screen).

## 9. Acceptance and reliability round — 2026-11-14

See [ACCEPTANCE_RELIABILITY_ROUND.md](ACCEPTANCE_RELIABILITY_ROUND.md) (fixes R1–R10, exact test results, browser pass,
ML evidence check, performance and the failure-state matrix) and the two-week pilot checklist and defect-log template
in [DAILY_USE_PILOT.md](DAILY_USE_PILOT.md).
