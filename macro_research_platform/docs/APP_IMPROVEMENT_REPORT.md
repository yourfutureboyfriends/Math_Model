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
