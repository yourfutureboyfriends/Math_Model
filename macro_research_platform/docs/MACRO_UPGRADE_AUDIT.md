# Macro workspace upgrade — audit (2026-11-15)

Scope: the Macro area of the dashboard (`frontend/src/lib/navigation.ts` `AREAS[0]`, 48 panels) and the
backend paths that feed it. Each finding was checked against the checkout on branch `fix/macro-os-repair`
before any change. Unrelated uncommitted work (Trading OMS, Quant, shared charts, IBKR) was left untouched.

Severity: **High** = a user can be shown wrong or misleadingly-current information; **Medium** = information
is incomplete or can be misread; **Low** = consistency / ergonomics.

## 1. Panel map and data flow

| Group (old) | Panels | Main source → API → UI |
|---|---|---|
| OVERVIEW | macro-glance, macro-model, morning-brief, economic-calendar, master-signal, key-metrics, event-dataset, anomalies, regime, regime-playbook, market-clock, global-markets, global-correlation, regional-macro | FRED / Yahoo / BIS / OECD → `api/handlers/dashboard_handler.py` (`/api/dashboard`, one ~200 kB payload cached + disk snapshot) → `store/macroStore.ts` → sections; Global Macro → `api/global_macro.py` (`/api/v1/global-macro`); calendar → `api/econ_calendar.py` |
| SIGNALS | ensemble, signal-stack, signal-story, signals, alt-data, stream-agreement, sector-allocation, factor-rotation, cot-positioning, cta-trend, news-sentiment | dashboard payload + per-panel endpoints |
| FORECASTS | valuation, nowcast, yield-curve, liquidity, sentiment, expected-returns, gmo-forecasts, regime-transition, regime-outlook, quadrants, event-vol | nowcast: FRED GDPNOW + NY Fed → `dashboard_sections.build_nowcast` |
| CYCLE & CROSS-ASSET | cycle-risk, risk-indicators, debt-cycle, correlation, correlation-matrix, advanced, fx-monitor, commodities-dashboard, fixed-income-dashboard, international, reflexivity, transmission | dashboard payload |

Release evidence: `api/workflows/macro_releases.py` (append-only, fund+owner scoped ledger) →
`/api/v1/workflows/macro/releases` → only surfaced in `components/markets/InstitutionalMacro.tsx` (Markets page),
not in the Macro workspace. Freshness: `api/release_calendar.py` (`assess`, frequency- and lag-aware) →
`api/data_freshness.get_live_freshness` → `/api/v1/freshness`. Vintages: `api/providers/alfred.py`
(`/workflows/macro/revisions/{series}`). Scenarios: `api/what_if.py` (linear factor model) →
`/api/v1/risk/what-if` (Trading → What-if). Alerts/inbox: `workflow_events` (fund+owner, unique fingerprint).

Registration check (script run against `navigation.ts`, `panels.ts`, `DashboardPage.tsx`): no duplicate
nav ids, no duplicate area ids, no area id missing from the nav, no anchor duplicated, every Macro panel has a
label. **The "duplicate registration" lead was not confirmed.** One label mismatch: `international` is
"International Macro" in the sidebar but "Regional Equity Regimes" in `PANEL_LABELS` (Low).

## 2. Findings

| # | Finding | Evidence | Sev | Fix | Acceptance |
|---|---|---|---|---|---|
| F1 | Successful dashboard response always marked `live`, discarding the server's own `metadata.dataStatus="stale"` (warming-up snapshot, failing refresh) | `macroStore.ts:359-363` vs `dashboard_handler.py:211,262,281` | High | Store keeps request health, connection health and data freshness separately; server `stale` becomes `retained`/`stale` | Unit test: stale server payload never yields "current" |
| F2 | WebSocket `onopen` sets `dataStatus='live'`; `onclose` sets `'stale'` — connection state overwrites data state | `macroStore.ts:404-408, 460-463` | High | Connection health is its own field; data status untouched by WS | Test: WS connect with stale macro data stays stale |
| F3 | `value \|\| null` turns a valid 0 into null (regime confidence/duration; `threeMonth` parse uses `\|\| null`, so a 0.0 change shows "—") | `macroStore.ts:307-309, 339-355` | Medium | Finite-number helper; `??` semantics | Test: zero preserved, NaN/Infinity/"abc" → null |
| F4 | Absent response fields silently keep the previous response's values (prices/changes/signals), mixing two snapshots without disclosure | `macroStore.ts:275-305, 357` | High | Each field records whether it came from this response or was retained, with the original snapshot time | Test: retained fields flagged with original timestamp |
| F5 | 8 s timer flips state to `error` but never aborts the request; a late response then overwrites; overlapping refreshes (visibility + interval + manual) can apply out of order | `macroStore.ts:255-269`, `App.tsx:54,65-66,104` | High | AbortController + monotonically increasing generation id; superseded responses ignored | Test: out-of-order responses — only the newest applies |
| F6 | `lastUpdated` falls back to `new Date()` when the server omits `lastRefreshed`, so "updated" shows client receive time | `macroStore.ts:362` | Medium | `lastSuccessfulRefresh` (client receipt) kept separate from server build time | Test |
| F7 | Release ledger truncates by **entries** (LIMIT 2001), so an event can be returned with some of its entries missing (e.g. actual without its forecasts) | `macro_releases.py:ledger` | High | Truncate by events; all entries of an included event are returned; `truncated` + counts reported | Test with >limit entries |
| F8 | Ledger has no schedule-status (verified/estimated/user-supplied), no timezone, no rescheduled/cancelled/unknown-time state; `publisher_schedule_verified` is always False | `macro_releases.py:add` | Medium | Optional `schedule_status`, `timezone`, `event_status` fields; ET calendar handled with zoneinfo (DST) | Tests for DST, unknown time, cancelled |
| F9 | Raw surprise is computed with no unit check; no standardised surprise | `macro_releases.py:ledger` | Medium | Units are part of event identity (already), so raw surprise is same-unit by construction; standardised surprise only with ≥8 prior same-source, pre-declared surprises, method + n disclosed | Test: n<8 → unavailable |
| F10 | Release ledger not reachable from the Macro workspace | only `InstitutionalMacro.tsx` | Medium | Macro "Release ledger & event detail" panel | Browser check |
| F11 | Global Macro cells carry no explicit units/transformation; GDP is y/y in the main cell and non-annualised q/q in `qoq`, US nowcast is annualised q/q — easy to compare incompatibly; CPI measure (national CPI vs HICP) not labelled | `global_macro.py:_cell`, `build_global_macro` | High | Each cell carries `units`, `transformation`, `measure`, `frequency`; definitions table; comparison mode (common period vs latest) in UI | Unit-contract tests; incompatible-comparison test |
| F12 | Real policy rate = policy rate (daily) − CPI (latest month or quarter) without saying the periods differ | `global_macro.py` real_policy_rate | Medium | Return the CPI period used and basis text | Test |
| F13 | Region filter and tab not persisted; no economy selection, no export with units/sources | `RegionalMacroSection.tsx` | Medium | Sticky filters, selection, small multiples, CSV export with units/periods/source/state | Browser check + export test |
| F14 | Nowcast "model range" correctly labelled; `revisionHistory` is actually the last 8 quarters' GDPNow values (one per quarter), not revisions | `dashboard_sections.build_nowcast` | Medium | Relabel in UI as "GDPNow by quarter (latest FRED value)", add prospective evidence from server-recorded snapshots | Test label |
| F15 | No model/version/inputs/limitations card on regime, recession, composite, nowcast | sections | Medium | Model cards from a single registry (`api/macro_workspace.py MODEL_CARDS`) | UI test |
| F16 | No "what changed" view; no stored snapshots of macro outputs, so no comparison point exists | — | High | Prospective snapshot capture (server receipt time) with explicit "history starts" date; diff separates new releases, revisions, model-output changes and model/config changes | Tests: first snapshot → no history; revision detected; config change attributed |
| F17 | What-if engine lives under Trading only; no saved hypothetical macro shocks with stated units/horizon/method | `what_if.py` | Medium | Macro scenario workbench reusing `what_if.run` for supported shocks; unsupported shocks (policy rate, inflation/growth surprise) listed, no invented impact | Tests: unsupported exposure listed, assumptions required, fund isolation |
| F18 | No macro monitoring (release, overdue source, revision, threshold, model-state) | — | Medium | Rules stored per fund+owner; events into existing `workflow_events` inbox with fingerprint dedupe + cooldown; category `data_quality` vs `economic_signal` | Dedupe/cooldown tests |
| F19 | `data_freshness.FRED_RELEASE_SCHEDULE` legacy table labels GDP "monthly" with a 30-day lag measured from the observation date (always stale) | `data_freshness.py:18-35` | Low | Not used by the Macro UI (live path uses `release_calendar.assess`); documented, left for compatibility of `/api/data/freshness` | — |
| F20 | Sidebar order mixes overview, releases, economies and models in one 14-item OVERVIEW group | `navigation.ts AREAS[0]` | Low | Regroup Overview → Releases → Economies → Models → Cross-asset → Scenarios; ids unchanged so deep links keep working | navigation test |

## 3. Out of scope / constraints recorded

* No consensus source is licensed; consensus stays "unavailable" unless an authorised value is entered with a source.
* No LLM is used for summaries; "What changed" statements are deterministic and cite their records.
* Live execution stays disabled; hand-offs create research records only.

Implementation status and results: see `docs/MACRO_WORKSPACE.md` (§ Close-out). Additional defect found during implementation: `EnsembleData.score` defaults to 0.0 in the schema, so a missing ensemble is indistinguishable from a neutral-low score (not changed here — shared schema).

## Findings added during implementation and acceptance

| # | Finding | Sev | Status |
|---|---|---|---|
| F21 | Ledger `schedule` entries were rejected as if they were actuals (publication required) | Medium | Fixed, tested |
| F22 | Ledger entry form read the scheduled time in the browser's timezone (08:30 New York stored as 03:30 ET) | High | Fixed (`zonedWallTimeToUtc`), tested, verified in browser |
| F23 | Shell kept a docked 224 px sidebar after resizing to phone width (media-query change only) | High | Fixed (`useNarrowViewport`), tested, verified 375/390/768/desktop |
| F24 | Workspace-tab indicator widened the Trading page at 768 px (833 px) | Medium | Fixed (clipped container, active tab scrolled into view) |
| F25 | "No shared period" conflated four situations; GDP/unemployment/yields had no history | High | Fixed (bounded history + four outcomes), tested |
| F26 | Dev WebSocket URL ignores `VITE_API_PORT` (isolated test frontends stream live prices) | Low | Recorded, not changed |
| F27 | `EnsembleData.score` defaults to 0.0, so a missing ensemble looks like a low score | Medium | Recorded, not changed (shared schema) |

Scope state per original request item: `docs/MACRO_SCOPE_CHECKLIST.md`.

## Round 4 findings

| # | Finding | Sev | Status |
|---|---|---|---|
| F28 | Same-origin API base (`''`) made the WebSocket fall back to `ws://localhost:8000` — isolated or proxied frontends streamed prices from a different backend than their REST | High | Fixed (`wsBaseFor`, Vite `/ws` proxy), tested, verified in browser |
| F29 | Signal cards labelled "Inflation", "Growth" showed signed scores that read as rates; `vixChange` is a % change despite its name | Medium | Fixed (labels + `metricUnits.ts` traced to the backend) |
| F30 | Global Macro cells from a failed source looked freshly retrieved | High | Fixed (`retained` with original fetch time in cell, tooltip, CSV) |
| F31 | Cancelling the first dashboard load at 8 s left a cold start on "unavailable" | Medium | Fixed (45 s first-load deadline) |
| F32 | Concurrent duplicate Trading hand-offs (double click) created two ideas | High | Fixed (atomic key reservation + synchronous client guard), tested, verified |
| F33 | Ledger chart x-axis ended at the last observation, hiding later publication markers | Low | Fixed |
