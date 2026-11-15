# Macro upgrade — scope checklist (2026-11-15)

Every item of the original Macro upgrade request, mapped to its state on this checkout.
**V** = implemented and verified (automated test and/or isolated browser pass) · **U** = implemented, not verified
end to end · **N** = not implemented · **B** = blocked by an explicit dependency.

| # | Item | State | Evidence / note |
|---|---|---|---|
| 1 | Read instructions, architecture, docs, tests, diff | V | No AGENTS.md in repo; ARCHITECTURE.md, docs, diff read |
| 1 | Map Macro panels and trace source → API → UI | V | `MACRO_UPGRADE_AUDIT.md` §1 |
| 1 | Audit doc with findings, severity, fixes, acceptance | V | `MACRO_UPGRADE_AUDIT.md` F1–F20 |
| 1 | Verify audit leads against checkout | V | Store leads confirmed; duplicate-registration lead disproved |
| 2 | Separate connection / request / data freshness | V | `macroFreshness.ts`, store `health`; store tests; browser (socket connected + request failed → retained, not live) |
| 2 | Per-series observation period, publication, retrieval, source status | U | Snapshots carry observation period, server first-seen time and release-calendar state; agency publication time is not available from FRED and is labelled as such |
| 2 | Current / delayed / stale / unavailable / retained states | V | Store tests; banner in browser |
| 2 | Release-frequency-aware freshness | V | Reuses `release_calendar.assess` (existing) |
| 2 | Valid zeros, finite-number validation | V | Store tests; live payload regime duration 0 now "under 1 mo" |
| 2 | Cancellation + generation ids | V | Store tests; browser: 3 overlapping refreshes → 2 aborted, newest applied |
| 2 | Accurate last-successful-refresh, retained-data banner | V | Browser failed-refresh pass (backend stopped) |
| 3 | Unit contract (pct/pp/bp, m/m, y/y, q/q, saar, real/nominal, SA, local/common ccy) | V | `macro_units.py` + hand-computed fixtures |
| 3 | Carried through API, tables, tooltips, exports | V (Global Macro, ledger) / N (other legacy panels) | Global Macro cells carry descriptors; other dashboard panels not re-annotated |
| 3 | Prevent incompatible comparisons | V | `compatible()`, common-period rules, definition notes |
| 3 | Observation vs publication vs retrieval dates separate | V | Snapshot items, ledger event detail |
| 4 | "What changed" in existing At a Glance | V | Browser + backend tests |
| 4 | New releases, revisions, model changes, data vs config attribution | V | Backend tests |
| 4 | Upcoming events, data gaps, disagreements | V | Browser |
| 4 | Every summary links to panel/evidence | V | Items carry `link` and snapshot ids |
| 4 | Prospective snapshots, history start disclosed, no reconstruction | V | Backend tests |
| 4 | Morning Brief improvements | N | At a Glance carries the change view; Morning Brief unchanged |
| 5 | Event detail (identity, period, schedule + tz, provenance, forecast basis, first actual, revisions, availability) | V | Backend tests; browser |
| 5 | Official first vintage | U | Existing `/releases/{id}/official` (ALFRED) linked from detail text; needs `FRED_API_KEY` |
| 5 | Filters, saved views, links to panels | V | Browser (filters, saved views local to browser) |
| 5 | DST, rescheduled, cancelled, unknown time | V | Backend tests; browser fix of form timezone defect |
| 5 | No fabricated consensus; standardised surprise only with aligned sample | V | Backend tests (n ≥ 8, method + n disclosed) |
| 5 | Pagination never splits an event | V | Backend test |
| 6 | Economy selection, persistent filters | V | Browser reload persistence |
| 6 | Small multiples | V | CPI + policy rate history |
| 6 | Common-period vs latest, with four distinct outcomes | V | lib tests incl. different latest quarters with earlier shared quarter; browser (GDP aligned on 2026-Q2) |
| 6 | Coverage gaps, unsupported countries, source drawer (touch/keyboard) | V | Browser (native `<details>`, keyboard) |
| 6 | Exports with units, periods, sources, freshness, status | V | Browser CSV contents |
| 6 | Loading / cancellation / partial-source failure | V (cancellation, retained data) / U (partial-source failure injection) | Degraded sources listed from server status; no forced partial failure was injected |
| 7 | Model cards (version, target, horizon, inputs, missing-input, limitations, validation) | V | Models & Uncertainty panel |
| 7 | Score vs probability, disagreement vs interval, fit vs prospective | V | Model cards + drawer; nowcast "model range" label preserved |
| 7 | Driver decompositions only where defensible | V | No new decomposition added |
| 7 | Forecast evidence with original timestamps and target vintage | U | Prospective table works; no matured quarter yet (history starts 2026-11-14) |
| 8 | Scenario workbench reusing What-if engine | V | Backend tests; browser run |
| 8 | Units, horizon, baseline, assumptions, method, window, unsupported exposures | V | Backend tests |
| 8 | Isolation from production settings / trading | V | Read-only engine call; no writes |
| 9 | Overview → Releases → Economies → Models → Cross-asset → Scenarios | V | Sidebar + workspace tabs in browser |
| 9 | Deep links retained | V | Ids unchanged; registration script check |
| 9 | Persistent filters, non-colour state glyphs, keyboard, explicit loading/empty/failure | V | Browser |
| 9 | Linked chart cursors, date-range controls, release/revision chart annotations | N | Not built this round |
| 9 | Shared mobile layout | V | See "Shared mobile layout" in `MACRO_WORKSPACE.md` |
| 10 | Monitoring: releases, overdue sources, revisions, thresholds, model state | V | Backend tests (dedupe, cooldown, categories, fund isolation) |
| 10 | Scheduled (background) evaluation | N | Runs on overview load and "Check now" only |
| 10 | Hand-off to research note with dates, assumptions, versions | V | Backend test; browser |
| 10 | Hand-off to Trading idea | U | Reference id stored only; no idea created |
| 11 | Tests listed in the request | V | See close-out counts |
| 11 | Browser: refresh/failure/stale/filters/persistence/exports/mobile/keyboard | V (listed in close-out) | Back/Forward not exercised |
| 12 | Docs and close-out | V | `MACRO_WORKSPACE.md`, this file |

Dependencies: `FRED_API_KEY` (ALFRED official vintages, realised GDP); prospective history accrues only as the server runs.
