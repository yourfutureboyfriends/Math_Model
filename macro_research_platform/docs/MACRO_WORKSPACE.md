# Macro workspace — user guide and close-out (2026-11-15)

Audit with findings F1–F20: `docs/MACRO_UPGRADE_AUDIT.md`.

## Using it

Sidebar order (ids unchanged, so old deep links, desk focus lists and saved layouts still work):
**Overview → Releases → Economies → Models → Cross-asset → Scenarios.**

* **Data-health line** (top of the Macro area): request health, server build time, client receipt time and price-stream
  connection, shown separately. A stale server build or a failed/timed-out refresh shows a banner and a Retry; retained
  fields keep their original timestamps. A connected price socket never makes macro data "current".
* **At a Glance → What changed**: compares the current server snapshot with the previous one, 24 h or 7 days ago.
  It lists new releases (time first seen by this server — not the agency's publication time), revisions, material
  model-output moves, why they moved (new data / model or configuration change / both / untracked market inputs),
  disagreements, data gaps and upcoming releases. Each item links to its panel. "Attach to research note" saves the
  snapshot, comparison and model versions as a research record.
* **Release Ledger**: the account/fund's forecasts, actuals, revisions and schedule changes. Filter by economy, text and
  status; save named views (stored in this browser). "Detail" shows the schedule in the event's own timezone (DST-aware),
  schedule provenance (verified / estimated / user supplied), rescheduled/cancelled state, unknown release times,
  consensus availability, first recorded actual, revisions and standardised surprise (only with ≥ 8 earlier aligned
  surprises from the same source; method and n shown). The entry form reads the time in the **event** timezone.
* **Macro Monitoring**: in-app rules for releases, revisions, thresholds, regime changes and overdue sources. Alerts go to
  the existing workflow inbox, deduplicated, with a cooldown; data-quality alerts are labelled apart from economic signals.
  Rules are evaluated when the overview loads and on "Check now" — not by a background scheduler.
* **Models & Uncertainty**: a card per headline output (score vs calibrated probability, target, horizon, inputs,
  missing-input behaviour, limitations, validation, code/config digest) and the prospective nowcast record against BEA
  real GDP (first or latest vintage via ALFRED).
* **Global Macro**: tab, region, comparison mode and selected economies persist in this browser. Tick economies and use
  "only selected" to compare them. **Latest available** shows each economy's newest value with its period;
  **Common period** shows only values for the latest period all compared economies share (from monthly CPI history where
  available), never mixes monthly with quarterly series, and leaves other values blank with the reason. Definition
  differences (HICP vs national CPI) are called out. Small multiples show monthly CPI y/y and month-end policy rates for
  the selected (or first 12) economies. "Definitions, coverage and sources" lists units/definitions, missing indicators,
  unsupported countries and each source's status and fetch time. CSV export carries value, units, transformation,
  seasonal adjustment, measure, reference period, comparison mode, source, release state and a note per value.
  A refresh cancels the one in flight; a failed refresh keeps the last good data with a banner.
* **Macro Scenarios**: saved HYPOTHETICAL shocks with units, horizon, baseline date and required transmission assumptions.
  Supported shocks are priced by the existing What-if factor engine; policy-rate, curve-twist, inflation/growth and
  single-currency shocks are listed as not priced (a policy-rate shock can carry an explicit user pass-through
  assumption, labelled as such). Read-only: no settings, positions or orders change.

## API (all signed-in, under `/api/v1/workflows/macro`)

`workspace/overview?compare=previous|snapshot:<id>|<ISO>`, `workspace/snapshots[/<id>]`, `workspace/models`,
`workspace/evidence/nowcast?target_vintage=first|latest`, `workspace/rules` (GET/POST, DELETE `/<id>`, POST `/evaluate`),
`workspace/scenarios` (GET/POST, POST `/<id>/run`), `workspace/handoff`, `releases?limit=` (whole-event truncation),
`releases/events/<event_id>`. Code: `api/macro_workspace.py`, `api/macro_units.py`, `api/routers/macro_workspace.py`,
`api/workflows/macro_releases.py`; snapshots are captured in `dashboard_handler._store` after each successful live build.

## Close-out

### Confirmed defects fixed
F1/F2 server-stale payloads and WebSocket connects no longer read as "live"; F3 valid zeros kept (live payload had regime
duration 0 → was "duration n/a"); F4 retained fields disclosed with original timestamps; F5 requests are cancelled on
timeout/supersession and only the newest generation writes; F6 "updated" is the server build time; F7 ledger truncates
whole events; schedule entries were rejected as actuals (found by the new tests); the entry form stored 08:30 New York as
03:30 ET when the browser was in another timezone (found in the browser pass).

### Connected end to end
Snapshot capture → what-changed API → At a Glance; ledger → event detail → panel; rules → inbox events; scenarios →
What-if engine → panel; hand-off → research record; Global Macro cells now carry unit descriptors, measure (national CPI
vs HICP), real-rate basis, definitions and a coverage list (API side).

### Round 2 — Global Macro panel (same day)
Tests: `RegionalMacroSection.lib.test.ts` (6: zero kept, common period from history, quarterly excluded, blank-not-moved,
definition notes, export columns) and backend history helpers; frontend **134 files / 880 tests passed**, `tsc` clean.
Browser (isolated :8020/:5180, live OECD/BIS data): common-period mode with DE/FR/AU selected (CPI and unemployment
aligned on 2026-09, GDP correctly "none shared" — AU latest 2026-Q2), HICP vs national CPI disclosure, CSV contents,
small multiples, keyboard-opened definitions drawer, filters/selection/mode persisted across reload.

### Checks run (round 1)
* Backend: `api/tests/test_macro_workspace.py` (20) + dashboard, desk, freshness, macro, calendar, release, what-if suites:
  **144 passed** (`MACRO_TEST_OFFLINE=1`).
* Frontend: `vitest run` **132 files / 867 tests passed** (incl. new store-health and release-time tests); ESLint
  `--max-warnings 0` clean on all new files; `tsc --noEmit` clean apart from an in-progress Quant session file
  (`QuantLabSection.tsx`) not touched here.
* Browser (isolated API :8020 + Vite :5180, scratch DB, test analyst): sign-in; server-stale warming build with prices
  streaming (banner stale, not live); live build after warm-up (banner ok); At a Glance + What changed with two snapshots;
  Release Ledger empty state, record entry, event detail, persisted workspace tab across reload; Monitoring rule list;
  Models cards; Scenario run with an unsupported shock; 375 px width with no horizontal scroll.

### Not exercised / deferred (and why)
* (Resolved in round 3: bounded history now covers GDP, unemployment and yields; the shell layout was fixed.)
* Exports of the new panels, keyboard-only walkthrough, Back/Forward, partial-source failure injection, linked chart
  cursors and release annotations on charts: not exercised or not built.
* Nowcast evidence will stay "pending" until a quarter's BEA advance estimate is published after snapshots began
  (history starts with the first snapshot on each server); ALFRED needs `FRED_API_KEY`.
* Monitoring runs on page load / "Check now", not on a schedule; no external delivery (by design).
* Hand-off to a Trading idea stores a reference only; it does not create or modify ideas or orders.

Software correctness (tests above) is separate from data coverage (free official sources; see Global Macro coverage list)
and from predictive evidence (none claimed beyond what the model cards state).


## Round 3 — integration and acceptance (2026-11-15)

Item-by-item scope state: `docs/MACRO_SCOPE_CHECKLIST.md`.

### Global Macro panel acceptance
* Common period now searches bounded history for every indicator (OECD monthly from the prior year, quarterly from two
  years back; FRED for US unemployment), taken from the same source query as the latest value, in the latest value's
  frequency. Outcomes are distinct: **found** (with "latest observations differ" when they do), **none in the
  available history**, **undetermined — history insufficient** (lists the economies), **no data**. Matching periods are
  stated not to imply matching definitions; definition differences are listed. The CSV carries `common_period_status`
  and `definitions_note`.
* Browser (live OECD data): DE/FR/AU GDP aligned on 2026-Q2 with "latest observations differ: DE 2026-Q3, FR 2026-Q3,
  AU 2026-Q2"; CPI on 2026-09 with HICP vs national CPI disclosed; export verified; selection/mode persisted on reload.
* Accepted for its bounded scope.

### Shared mobile-layout acceptance
* Reproduced: resizing an open desktop page to 375 px kept the 224 px sidebar docked (content 151 px), because narrow
  detection relied only on the media-query `change` event, which device emulation fired before the width was visible.
  Fix: `hooks/useNarrowViewport.ts` (media query + resize, re-checked next frame) used by `TerminalShell`.
* Drawer: `role="dialog"`/`aria-modal` while open, focus moves in, Escape closes it, focus returns to the toggle;
  navigation and backdrop close it; desktop collapse preference (`terminal.sidebarCollapsed`) is untouched by phone use.
* Tablet: the workspace-tab indicator widened the Trading page to 833 px at 768 px; its container now clips and the
  active tab scrolls into view.
* Verified page width = viewport (no whole-page overflow) for Macro, Trading, Quant, Markets and PE at 375, 390, 768 px
  and desktop; wide tables keep their own horizontal scroll.
* Accepted.

### Overall Macro workspace completion
Not complete. Implemented and verified items are listed in the checklist; not built: linked chart cursors, date-range
controls, chart release/revision annotations, Morning Brief changes, scheduled monitoring, Trading-idea creation from a
hand-off, unit re-annotation of legacy dashboard panels. Forecast evidence has no matured quarter yet.

### Repository integration status
* Quant `QuantLabSection.tsx` `migrated` type error: no longer reproducible — the Quant session replaced that draft
  contract; `tsc --noEmit` exits 0 on the current tree. Quant files were not touched or committed here.
* Test-setup finding: the dev WebSocket URL (`lib/network.ts`) ignores `VITE_API_PORT`, so an isolated Vite instance
  streams prices from the live backend (read-only). Not changed.
* `npm run lint` (repo-wide, `--max-warnings 0`) exits 1 on 2,366 pre-existing warnings, 0 errors; files added or changed
  here lint clean (RegionalMacroSection.tsx keeps its 4 pre-existing warnings).
* `npm run build` regenerates `src/types/api-generated.ts`; that file is left uncommitted because it also reflects other
  sessions' uncommitted routes.


## Round 4 — remaining scope and environment isolation (2026-11-15)

Status per requirement: `docs/MACRO_SCOPE_CHECKLIST.md`.

* **Isolation**: REST and the price WebSocket now always reach the same backend. In the browser app the socket uses the
  page origin (ws/wss to match http/https) and the Vite dev server proxies `/ws` to the same API as `/api`; an absolute
  `VITE_API_URL` drives both; `VITE_WS_URL` still overrides. Isolated runs: `scripts/isolated_env.sh backend|frontend|seed`.
* **Units**: `frontend/src/lib/metricUnits.ts` — every headline number's unit traced to the backend (a test reads the schema).
* **Daily Brief**: an evidence block from snapshots + the release ledger, data-driven vs model/config-driven changes
  separated, every line linked; "comparison history unavailable" when there is no earlier snapshot.
* **Charts**: `workspace/MacroSeriesChart.tsx` — date range, linked cursors (same indicator/frequency/units), release and
  revision markers at publication time (date-only precision kept), marker list for keyboard/screen readers.
* **Scheduled monitoring**: `macro_workspace.tick()` on APScheduler every 5 min (`MACRO_MONITOR=0` disables);
  enable/pause and interval in the Monitoring panel; run log; states scheduled / paused / overdue / failing /
  stale_input / no_snapshot. Reading the overview no longer evaluates rules.
* **Trading hand-off**: `POST /workspace/handoff/trading-draft` creates a Proposed idea in the existing trade-idea
  workflow with evidence, invalidation and an idempotent key; size, conviction, levels (and unverified identity) stay
  unresolved; approval remains risk-only with four-eyes; no order.
* **Fault injection** (tests/isolated runs only): `MACRO_FAULT_INJECT=gdp` fails that Global Macro source without
  contacting providers.

Decisions: see the round-4 close-out in the commit message and the final report.
