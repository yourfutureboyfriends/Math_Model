# Macro upgrade — scope checklist (updated 2026-11-15, round 4)

Every item of the original Macro upgrade request (and the follow-up rounds), with status, verification evidence and
remaining dependency. **V** = implemented and verified · **U** = implemented, not verified end to end ·
**N** = not implemented · **B** = blocked by an explicit dependency.
"Browser" = isolated acceptance (scripts/isolated_env.sh: own SQLite DB, API :8020, Vite :5180 proxying /api AND /ws).

## 1. Audit
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Instructions, architecture, docs, tests, diff read | V | No AGENTS.md in repo; ARCHITECTURE.md + docs read each round | — |
| Panel map, source → API → UI trace | V | MACRO_UPGRADE_AUDIT.md §1 | — |
| Audit doc (findings, severity, fixes, acceptance) | V | F1–F33 | — |

## 2. Freshness, missing values, refresh races
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Connection / request / data freshness separated | V | store tests; browser: backend stopped → "price stream off" + retained; socket now proxied to the isolated API | — |
| Per-series observation period / retrieval / source status | V (partial) | snapshots carry observation period, server first-seen, release-calendar state; Global Macro cells carry source status + retained fetch time | agency publication time not available from FRED/OECD (labelled) |
| current / delayed / stale / unavailable / retained | V | store tests; browser banner + RETAINED cell tooltip under injected GDP fault | — |
| Release-frequency-aware freshness | V | existing `release_calendar.assess` reused | — |
| Valid zeros, finite validation | V | store + metricUnits + Global Macro tests | — |
| Cancellation + generation ids | V | store tests; browser: 3 overlapping refreshes → 2 aborted | — |
| First-load deadline (cold build) | V | 45 s first load / 8 s refresh, store test; found in browser (F31) | — |
| Last successful refresh, retained banner | V | browser (backend stopped) | — |

## 3. Unit contracts
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Unit vocabulary + exact conversions + fixtures | V | macro_units.py, test fixtures | — |
| Global Macro cells: units, measure, SA, real/nominal | V | API + UI + CSV | — |
| Older panels: key metrics, nowcast, signal cards | V | `lib/metricUnits.ts` traced to `dashboard_handler.py`/schema (test reads the schema); KeyMetrics cards relabelled as scores; Nowcast "% q/q saar, real, SA" | — |
| Older panels inventory — remaining | U | Liquidity (labelled % / bp already), Quadrants, DebtCycle, AdvancedIndicators, InternationalMacro, Transmission, RegimeOutlook, cross-asset dashboards: values already carry inline units or are scores; not re-audited field by field this round | — |
| Incompatible comparisons prevented | V | `compatible()`, common-period rules, definition notes | — |

## 4. What changed / Morning Brief
| Item | St | Evidence | Dependency |
|---|---|---|---|
| What changed in At a Glance | V | backend tests; browser | — |
| Daily Brief: new releases, revisions, model moves split data vs model/config, upcoming, source failures, disagreements | V | `briefChanges.lib` tests; browser (ledger fixture lines with evidence + links) | — |
| No reconstruction; history-unavailable message | V | lib test; one-snapshot browser state | history starts at the first snapshot on each server |

## 5. Calendar, releases, revisions
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Event detail, schedule tz/DST, provenance, rescheduled/cancelled/unknown time | V | backend tests; browser | — |
| Official first vintage | B | `/releases/{id}/official` (ALFRED) | `FRED_API_KEY`; shown as unavailable without it |
| Filters, saved views, CSV, links | V | browser | — |
| No fabricated consensus; standardised surprise only with n ≥ 8 | V | backend tests | — |
| Pagination never splits an event | V | backend test | — |

## 6. Global economy comparison
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Selection, persistent filters, small multiples | V | browser reload persistence | — |
| Common period vs latest, four outcomes, bounded history | V | lib tests; browser (GDP aligned on 2026-Q2) | — |
| Coverage gaps, definitions/sources drawer (keyboard/touch) | V | browser | — |
| Exports with units, period, source status, retrieval time, common-period status | V | browser CSV | — |
| Partial source failure | V | `MACRO_FAULT_INJECT=gdp`: gdp stale-cache with original fetch time, others ok; cells marked RETAINED | — |

## 7. Models and uncertainty
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Model cards; score vs probability; disagreement vs interval | V | Models panel; Nowcast label | — |
| Forecast evidence, original timestamps, chosen vintage | V (pending outcomes) | backend tests; no matured quarter | outcomes + `FRED_API_KEY`; dependency stated in API and UI |

## 8. Scenarios
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Saved hypothetical shocks via What-if engine; unsupported shocks listed; isolation | V | backend tests; browser | — |

## 9. Navigation and visualisation
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Overview → Releases → Economies → Models → Cross-asset → Scenarios; ids kept | V | browser | — |
| Date-range controls | V | `RangeControl` on Global Macro + Release Ledger charts; lib tests | — |
| Linked cursors (same indicator/frequency/units only) | V | `linkGroup` tests; Global Macro small multiples share ECharts groups | — |
| Release/revision markers at publication time; date-only precision; accessible list | V | lib tests; browser (4 fixture markers, axis spans to latest publication) | — |
| Mobile layout | V | 375/390/768/desktop, all five areas | — |
| Back/Forward | V (mode level) | Back/Forward restores Macro ↔ PE with workspace tab; panel/workspace-tab clicks are not history entries (existing design) | — |

## 10. Monitoring and hand-offs
| Item | St | Evidence | Dependency |
|---|---|---|---|
| Rules: releases, revisions, thresholds, regime, overdue sources; dedupe; cooldown; categories | V | backend tests | — |
| Scheduled evaluation on APScheduler; enable/pause; next/last run; failure, stale-input, missed, no-snapshot states; restart-safe claim; fund isolation; page reads don't evaluate | V | injected-clock tests (incl. racing runners); browser: scheduler ran it at 20:38:59 UTC (origin "schedule") | API process must be running |
| Research-note hand-off | V | tests; browser | — |
| Trading draft idea: evidence, assumptions, invalidation, versions, explicit instrument, fund context, idempotent key, unresolved fields, existing approval workflow, no order | V | tests (HTTP permissions, concurrent duplicates, stale evidence, malformed symbol, failure retry); browser (triple click → one idea; analyst approval → 403; Under Review ok) | instrument identity verified only against the offline registry (else marked UNVERIFIED) |

## 11–12. Validation and environment
| Item | St | Evidence | Dependency |
|---|---|---|---|
| REST and WebSocket reach the same backend; ws/wss; configured origins; no fallback to :8000 in a browser | V | network tests; browser: socket `ws://localhost:5180/ws/prices`, no :8000 request | — |
| Reusable isolated environment, no scratch paths or secrets | V | `scripts/isolated_env.sh` (launch.json is gitignored/local) | — |
| Generated API types from the integrated schema | V | `npm run generate:types:isolated` after sibling work was committed | — |
| Console errors in normal operation | V | none after a clean reload across all Macro workspaces | — |
