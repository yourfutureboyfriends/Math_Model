# Acceptance and reliability round — 2026-11-14

Follows [APP_AUDIT_NEXT_STAGE.md](APP_AUDIT_NEXT_STAGE.md) (commit 5e1cef81). Scope: dependable daily use, not new
features. Software correctness, operational reliability and predictive performance are kept apart throughout.

## 1. Baseline and the test record

**The 5e1cef81 backend result cannot be recovered.** That run's output was piped through `tail -15`, which kept only
deprecation warnings (`scratchpad/backend_suite.txt`); the summary line is lost. Earlier logs on earlier code exist
(e.g. 68bfd3e0: 2,090 passed, 29 skipped) but are not the 5e1cef81 result and are not used as one.

Re-run of the same command on 5e1cef81 (started 2026-11-14 10:48 UTC):

```
MACRO_TEST_OFFLINE=1 ../.venv/bin/python -m pytest -p no:cacheprovider api/tests --ignore=api/tests/integration \
  --ignore=api/tests/test_advanced_autonomous.py --ignore=api/tests/test_autonomous_application.py \
  --ignore=api/tests/test_institutional_pipeline.py --ignore=api/tests/test_institutional_components.py -q -rsfE --junitxml=…
```
Environment: macOS 15 (Darwin 24.6), Python 3.12.1 (`.venv`), offline mode (`MACRO_TEST_OFFLINE=1`), no deselection.
Result: **2,121 collected · 2,092 passed · 29 skipped · 0 failed · 0 errors · 0 deselected** (1,044.7 s).
Caveat: this round's edits began about two minutes into that run, so modules imported lazily later in the run may have
loaded edited code. It is a near-baseline, not a clean one; §7 is the authoritative result on the final code.

Skip reasons (both runs): 15 need the network (offline mode); 10 need the live dashboard (HTTP 503 in offline mode);
2 opt-in full scans (`MACRO_FULL_SCAN=1`); 1 regime classification unavailable offline; 1 FRED unreachable. None
hides a failing assertion; all are environment gates.

## 2. Issues found and fixed this round

| ID | Sev | Finding (evidence) | Fix | Files | Tests |
|---|---|---|---|---|---|
| R1 | P1 | VaR/CVaR: the API clamped a gain to 0 and the panel forced a minus with `Math.abs`, so an all-positive tail read "−0.00% loss"; missing returns were not handled; a short sample made `/api/risk/full` fail validation (fields typed non-null) | `tail_risk()` returns the signed quantile and tail mean, unclamped; missing values dropped pairwise (count reported); <20 returns → unavailable with a reason; schema fields optional; the panel takes the sign from the data ("1.03% loss" / "+0.20% gain"), names the sample ("worst 12 of 250 days") and shows the method and limits | `api/calculations/risk_analytics.py`, `api/handlers/risk_handler.py`, `api/schemas/models.py`, `frontend/…/risk/RiskAnalyticsSection.tsx`, `…/risk/tailRisk.lib.ts` | `api/tests/test_tail_risk_semantics.py` (9, hand-computed), `tailRisk.lib.test.ts` (5) |
| R2 | P1 | Watchlists hold 200 symbols but quotes were fetched for the first 100; rows 101–200 showed "…" forever and exported blank | Quote cap = the watchlist cap; a symbol with no quote shows "—" once the answer is in | `api/marketdata/usertools.py`, `frontend/…/markets/MyTools.tsx` | `test_every_symbol_a_watchlist_can_hold_is_quoted` |
| R3 | P2 | Live crypto rows kept yesterday's bar date; "daily close" mislabelled today's in-progress bar; cache age and freshness rule unstated | Rows carry `feed` (`daily_bar`/`live_spot`), `price_time` (live only; unknown stays null) and `fetched_at`; live rows dated by their fetch; route states cache seconds and the freshness rule ("age rule, not an exchange holiday calendar"); export gains Feed and Fetched-at columns | `usertools.py`, `api/providers/crypto_live.py`, `api/routers/marketdata.py`, `MyTools.tsx`, `MyTools.lib.ts` | 3 quote tests, `fmtLocalTime` test |
| R4 | P2 | The table CSV (hover / Tables) exported decorations ("67,226.02live"), ignored export labels/skips, said nothing when cut at 5,000 rows; the formula guard prefixed signed numbers ("+1.03%") with an apostrophe | Snapshot honours `data-export-skip`/`data-export-label`; a `# Truncated` row when capped; guard keeps signed numbers, also guards tab/CR-led text | `frontend/src/lib/tableData.ts`, `tableActions.ts`, `TableExplorer.tsx` | 3 tests in `tableData.test.ts` |
| R5 | P1 | PE LBO: when exit net debt + fees exceed exit EV, equity proceeds went negative (MOIC −0.1×, the sponsor "paying in" at exit), no warning | Limited liability: equity floored at 0, shortfall reported, bridge carries it, warning + plain-language IRR note; cash-flow timing stated | `api/pe/lbo.py`, `frontend/…/pe/Workbench.tsx` | `api/tests/test_pe_independent_fixtures.py` (8, hand-computed) |
| R6 | P1 | `useApiData` (18 dashboard panels): no tests; on a 5xx the panel showed "Loading…" for up to ~2 min and hid the reason; a non-JSON body was retried; a failed background poll was silent | Reason shown from the second failure while retrying; non-JSON and all 4xx (incl. 429) final; `refreshError`/`updatedAt` exposed, data kept | `frontend/src/hooks/useApiData.ts` | `useApiData.test.tsx` (10) |
| R7 | P1 | Commodities replaced its own good data with "Store data unavailable" whenever the shared dashboard store failed; its Retry reloaded the page. Fixed income showed empty tables on failure | Panels decide on their own data; Retry refetches; Fixed income shows the reason and Retry; both show a stale note when a refresh fails | `CommoditiesDashboardSection.tsx`, `FixedIncomeDashboardSection.tsx`, `components/ui/StaleNote.tsx` | `ratesPanels.failure.test.tsx` (2) |
| R8 | P2 | ML loaders: no request timeout (hung request = endless spinner); 401/403 retried 16–30 s behind a spinner | 20 s timeout; 4xx (not 408/429) and non-JSON final; 401 says "sign in again" | `frontend/src/components/ml/mlShared.ts` | `mlLoaders.test.tsx` (5) |
| R9 | P1 | EXTH: Benzinga answers **401 (endpoint not in the key's plan)** in ~0.2 s, but the API turned it into HTTP 502 "try again shortly", which the page retried — the "slow page" was the app retrying a permanent refusal | Provider refusals marked permanent → HTTP 424 with the real reason; Markets pages do not retry 424 | `api/providers/benzinga.py`, `api/routers/marketdata.py` | `test_provider_refusal.py` (2), `shared.test.tsx` (+1) |
| R10 | P1 | Sidebar navigation (A1 fix) re-aligned for only 1.5 s; live after a backend restart, Fund Overview finished loading later, grew to 1,139 px and pushed Risk Analytics below the fold | Re-align until the layout is quiet for 1.5 s (hard stop 10 s); any wheel/touch/key/mouse press hands control back | `frontend/src/lib/scrollToPanel.ts` | `scrollToPanel.test.ts` (6) |

Also added: isolated auth/permission tests (`api/tests/test_user_isolation.py`, 5) and a repeatable latency probe
(`scripts/measure_markets_latency.py`).

## 3. Verified semantics

**VaR / CVaR** (`/api/risk/full`): simple daily returns of the book (or a labelled 60/40 SPY/TLT reference when the
book is empty), 1-day, 95%, historical. k = ⌊5%·n⌋ (min 1); VaR = −(k-th worst), CVaR = −mean(k worst). Fractions of
portfolio value (the panel shows percent); no currency conversion on this panel. Positive = loss, negative = gain —
never clamped or forced. ⌊·⌋ makes k at or one observation beyond the type-1 empirical quantile (conservative). Ties
are taken by sorted position. Not covered here: the book-level dollar VaR in `api/calculations/var_model.py`
(VaR & Stress panel) floors at zero and returns 0.0 for an empty series; it is labelled "potential loss" and the book
is empty today, so it is deferred (§6), not changed.

**Watchlist freshness**: a Yahoo daily bar has a date and no trade time; `fetched_at` is when the server asked the
provider (cached ≤ 60 s). Live crypto is a Coinbase exchange-rate spot (Binance fallback) with no provider timestamp —
the time shown is the fetch time and the row says so. "old" is an age rule (> 4 calendar days, > 2 for crypto), stated
as not an exchange calendar; no holiday calendar exists in this code path and none was built. Verified on Saturday
2026-11-14: Friday's bars were not flagged, BTC showed live 11:20 UTC.

**Exports**: *97) Export* writes the declared main table's underlying values (all symbols, list order, no filter, no
row cap) plus `#` notes on units, dates, feed and freshness; the table CSV writes what is on screen (filtered by the
Tables search, 5,000-row cap now stated). Both use the same quoting and formula guard. An empty watchlist shows
"Empty — add tickers" and has no table to export; missing quotes export as empty cells, never 0 or "…".

**PE**: two hand-worked LBOs reproduce to the cent — sources = uses (1,042.5), interest on opening balances, tax with
deductible fee amortisation, mandatory amortisation then 100% sweep, exit EV − net debt − fees, MIP, MOIC 1.353249,
IRR 6.23694% (annual flows, year 0 and year 5) and the value bridge summing to the gain. Fund XIRR uses actual/365
dates (−100 → +121 over 731 days = 9.986%, not 10%). Invalid inputs (no EBITDA, debt above the price) are refused
with reasons; IRR without a sign change is undefined (`None`).

## 4. Browser pass (signed in as the existing admin account, normal session, no credential changes)

| Workflow | Result |
|---|---|
| Trading → sidebar → Risk Analytics after a backend restart | Before R10: landed on Fund Overview (target 1,039 px below). After: panel at the top for 8 s of sampling |
| Risk Analytics → Returns | "VaR 95% · 1-day · historical: 1.03% loss — worst 12 of 250 days"; CVaR 1.45%; method and limits expand |
| Markets → W (desktop) | Price dates, BTC live with time, footer with source/response time/freshness rule; export attributes include Source, Feed, Fetched at |
| Markets → W (375 px) | No horizontal overflow; live tag visible |
| Markets → EXTH | "Benzinga refused the request (401) — this endpoint is not in the key's plan." within ~0.5 s, no retries |
| PE → LBO workbench, illustrative case | 16.5% / 2.14× (matches the engine); timing note shown; exit multiple 3× → −22.4% / 0.28×. The 1× wipe-out was checked through the same `/api/v1/pe/lbo` call in the session (equity 0, shortfall 142.1, MOIC 0, IRR −100%, warning) — the form field did not accept a scripted 1× edit, so the on-screen wipe-out banner itself is unit-tested, not seen live |
| ML → ops status / reliability (GET) | See §5 |
| Restore | URL back to `?mode=markets#mkt/wei`; 4 changed keys restored from a snapshot; 52 keys, identical |

Not exercised live: refresh under the real account (needs a deliberate refresh of live data; covered in isolation by
`test_data_refresh_isolated.py`), a non-admin browser session (no non-admin credentials available; enforced and
isolated in `test_user_isolation.py`), PE save-to-pipeline (would write to the shared pipeline), Excel download.

## 5. ML evidence collection (read-only; no gate, threshold, deadline or eligibility changed)

* Scheduled jobs run and record outcomes: last two days, 8 of 8 completed (`retrain_check`, `factor_shadow`,
  `ml_backup`, `data_receipts` × 2 days) — **all as late catch-ups, 0.2–13.6 h after due**, because the app was not
  running at the due times. Two slots were missed outright (monthly factor discovery 2026-11-03, weekly artifact
  verification 2026-11-08) and are open/acknowledged incidents; neither was re-run on later data.
* Backups: 2 verified (2026-11-13 17:21, 2026-11-14 06:56 UTC; 79 files each).
* Receipts: 38,155 observations, all recorded 2026-11-13. Both daily receipt runs recorded **0 new receipts, 0
  revisions, identical input digest**. Today's run (06:56:38) finished before its input caches were refreshed
  (06:57–07:01), so any new values are only receipted next run: receipt times are late, never early. **Fixed (R11,
  on request):** the receipt slot now waits while any supervisor-refreshed input it reads is due or refreshing
  (`operations.receipt_inputs_pending`; tick decision `waiting_for_inputs`). Bounded: a provider in failure backoff
  is not waited for, a crashed refresh stops counting after its timeout, and it never waits inside the last hour of
  the 18 h catch-up window. Schedule times, catch-up windows and all gates are unchanged.
* Visibility: ops status shows the 2 missed schedules, 2 failing data contracts (`sent_d6`, `x_rrp`) and verified
  backups. The sentiment-dependent tasks (`spx_drawdown_6m`, `unemployment_up_6m`) remain blocked via the open
  `sent_d6` incident.
* Reliability: 1.05 days observed of the required 30 days and 20 scheduled runs; the API reports `sufficient: false`.
  9 scheduled runs, success rate 1.0 — insufficient evidence, and 30 calendar days would not be enough by itself:
  the app must be running at due times for runs to count as on schedule.
* Forecast issue times: not re-audited this round; the previous record (96 rows, original issue times kept,
  late reference rows marked ineligible) stands.

## 6. Performance (one session — not a multi-day result)

| Page | API (backend) | Browser: page switch → all feeds shown | Upstream |
|---|---|---|---|
| FSRC | 28 ms median (n=3); 32 ms in the browser | 1.10 s (n=1) | Yahoo fund lookup 376 ms (n=1) |
| TRA | 93 ms median (n=3); 1,211 ms first browser call after a restart | 1.95 s (n=1) | — |
| WPE | 11 ms median (n=3); 14 ms in the browser | 1.04 s (n=1) | — |
| EXTH | 0.7–1.0 s to an error (n=4) | message ~0.5 s, no retries | Benzinga 220 ms, HTTP 401 (n=1) |

All warm (disk-persisted, single-flight, stale-while-revalidate caches); no cache was flushed and no true cold build
was observed. Sample sizes do not support percentiles. The browser figures include lazy code loading and the
indicator's 100 ms polling. Demonstrated application bottleneck fixed: EXTH's retry of a permanent refusal (R9).
Pending: cold builds (first visit after the 12 h / 30 min / 6 h TTLs lapse) — use the probe in
[DAILY_USE_PILOT.md](DAILY_USE_PILOT.md).

## 7. Failure-state coverage matrix

Mechanisms: **D** = `useApiData` (Macro/Trading/Quant panels), **M** = Markets `useJSON`, **L** = ML `getJSON`
loaders, **P** = PE `api()` (user-triggered), **S** = dashboard store (top bar).
✔ automated test · ◐ partial · ✗ not covered.

| State | D | M | L | P | S |
|---|---|---|---|---|---|
| Initial loading | ✔ | ✔ | ✔ | ◐ | ✔ |
| Empty result | ◐ (Fixed income: no data ⇒ reason) | ✔ | ◐ | ◐ | ✗ |
| Partial data | ✗ | ✔ (quotes: missing stays missing) | ✗ | ✗ | ✗ |
| Stale cached data kept + labelled | ✔ (`refreshError`, StaleNote) | ✔ | ◐ (`useTasks` keeps tasks) | ✗ | ✔ |
| Timeout | ✔ (12 s) | ◐ | ✔ (20 s) | ✗ (no timeout) | ✗ |
| 401 / 403 | ✔ final | ✔ | ✔ final | ◐ (shows server message) | ✗ |
| 429 | ✔ final | ✔ (bounded, 3 retries) | ✔ (retried, bounded) | ✗ | ✗ |
| 5xx + retry + recovery | ✔ | ✔ | ✔ | ✗ | ✔ (ERROR state) |
| Provider refusal (424) | — | ✔ | — | — | — |
| Malformed body | ✔ final | ✔ | ✔ final | ✗ | ✗ |
| Navigation away mid-request | ✔ abort | ✔ abort | ◐ (ignored, not aborted) | ✗ | ✗ |
| Shared error does not blank unrelated panel | ✔ (Commodities vs store) | ✔ (per-request) | — | — | — |

Highest-risk panels with explicit tests: Risk Analytics (semantics), Commodities, Fixed income, Watchlist, EXTH,
ML task cards. Gaps (✗) are listed as deferred work, not claimed.

## 8. Automated results on the final code

Tested code: commit 5e1cef81 plus this round's uncommitted changes (the files in §2; `data/us_economic_data.csv` was
also modified in the working tree by the user and is not part of this round). No code was edited while these ran.

| Check | Command | Result |
|---|---|---|
| Backend (offline) | the §1 command, started 2026-11-14 11:45 UTC | **2,148 collected · 2,119 passed · 29 skipped · 0 failed · 0 errors · 0 deselected** (595.7 s). +27 tests vs §1, all new this round. Skips: same 29 environment gates as §1 |
| Frontend unit/component | `npx vitest run` | **118 files, 792 passed, 0 failed** (762 last round + 30 new) |
| Type check | `npx tsc --noEmit -p .` | 0 errors |
| Lint | `npx eslint src` | 0 errors, 2,322 warnings (mostly `no-explicit-any`; not a gate) |
| Production build | `npx vite build` (to a scratch outDir) | built, exit 0 (chunk-size advisory only) |

## 9. Remaining limitations and deferred items

* Book-level dollar VaR (`var_model.py`) floors at zero and treats an empty series as 0.0 — revisit before the book
  holds positions.
* PE `api()` has no request timeout; PE save/reload and Excel export not re-exercised live this round.
* Markets EXTH keeps polling every 60 s while open and each poll meets the same 401 (cheap, but needless).
* Non-admin journeys verified only in isolated tests; live refresh under the real account not exercised.
* Cold-load behaviour and multi-day reliability need observation, not more code.
