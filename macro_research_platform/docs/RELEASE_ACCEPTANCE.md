# Release acceptance — integration round 2026-11-16

Branch `integration/release-2026-11-15` (worktree `.claude/worktrees/release-integration`), cut from `fix/macro-os-repair`
at `a8af2faa`. Not pushed. This document supersedes the baseline sections of `TRADING_CAPABILITY_AUDIT.md` §6–§7 for the
release decision; that audit still holds the Trading capability matrix and the earlier evidence.

## 1. What is in the release candidate

| Commit | Content |
|---|---|
| `f0b2e13f` | Trading: order management system, workstation, acceptance round (earlier round) |
| `86214d53` | Reproducible pre-build schema export, acceptance record (earlier round) |
| `a8af2faa` | Quant research trust: comparison periods, evidence categories, durable jobs, retention (Quant session) |
| `844bed65` | **Merge of `claude/hungry-gauss-cbb97f`** (18 typing commits): no-explicit-any typing, integrated with this branch |
| `67d3dbbc` | Offline fixtures for cache-dependent tests, venv preflight, requirements, regenerated API types |
| `3e6826ef` | Tests sign tokens with a test-only JWT secret (fresh checkout has no `.env`) |
| `e5f0fe74` | Panels no longer keep a transform after rising in (modals were laid out against the panel); refused-bust test asserts an untouched book |
| `158b0ee1` | Pre-build schema export runs in a fresh checkout (no `.env`; project interpreter selected) |
| (next) | This document only |

**Integrated branch:** `claude/hungry-gauss-cbb97f` — merged, not swap-tested. 36 files conflicted; every conflict was
resolved by keeping this branch's behaviour and applying the typing branch's types (detail in the merge commit message):
Trading OMS ticket/approval/cockpit and PriceChart unchanged; Quant durable jobs (idempotency, reattach, cancel and
interrupted handling), comparison periods, retention, pins, run queue and bundles kept over the typing branch's older
versions; Markets research context, PE uncertain-save reconciliation and ML failure handling kept. The only duplicated
fix found (`playbookStance`, fixed on both sides) is kept once. Code added since the typing branch was cut is typed, not
suppressed: ML operations/decisions/campaigns/factor-lab responses (`src/types/mlOps.ts`), generic job waits, PE/ML request
helpers defaulting to `unknown`, and fund analytics/TCA/lifecycle/IBKR/execute payloads extended with the fields the
backend actually returns. Two line-level `no-explicit-any` disables come from the typing branch itself (DataGrid column
typing, a deliberately malformed test fixture); none were added.

**Not in the release candidate:** the Macro session's work (`api/macro_workspace.py`, `macro_units.py`,
`routers/macro_workspace.py`, `sections/macro/workspace/`, freshness/regional/responsive changes) is still uncommitted in
the shared checkout and is excluded; integrating it is a dependency for a later round. The Quant session's newer paper-
operations work (`api/quant/calendars.py`, uncommitted) is likewise excluded.

## 2. Fresh-checkout setup (no reliance on shell PATH or local caches)

```
git clone … && cd macro_research_platform
python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements.txt     # Python 3.11+ (tested 3.12.1)
cd frontend && npm ci && cd ..                                               # Node 20 (tested 20.9.0, npm 10.1.0)
make test-backend      # picks ../.venv or .venv automatically; PYTHON=/path/to/python overrides
make test-torch
cd frontend && npx tsc --noEmit -p . && npm run lint && npx vitest run && npm run build
```

- Every `make` pytest target runs `scripts/check_test_env.py` first: with the wrong interpreter it names the interpreter,
  the missing modules and the fix (verified: `/usr/local/bin/python3` → "missing modules: ib_async, pyflakes", exit 1).
- No `.env` is needed for the offline suites: the test conftest uses a test-only JWT secret, a throw-away database and
  no outside network (`MACRO_TEST_OFFLINE=1`). `data/processed/` is not needed: the suites pass with it absent.
- Suite separation is unchanged: offline (`make test-backend`), torch (`make test-torch`, separate process because of the
  libomp clash), network (`make test-network`, tests marked `network`), live integration (`make test-live`, needs an API on
  :8000).
- `npm run build` regenerates `src/types/api-generated.ts` from the code (`scripts/export_openapi.py`, app imported, never
  started). Two runs produce identical files; the build leaves the tracked file unchanged on the release candidate.

## 3. Reproducibility fixes made in this round

| Problem | Evidence | Fix |
|---|---|---|
| `make test-backend` used whatever `pytest` was first on PATH | system pytest: 16 failures (`ib_async`, `torch`, `pyflakes` missing) | Makefile selects the project venv; preflight script |
| `requirements.txt` lacked `httpx`, `pyflakes`, `lightgbm` | imported by tests / ML engine, present only in the existing venv | added |
| `test_spreads_same_date` passed only with cached FRED data | KeyError `yieldCurves` in a fresh checkout | marked `network` (it reads live `/api/rates`); the identity it checks now runs offline in `test_rates_curve_consistency.py` on a fixture curve whose tenors publish on different days |
| `test_primary_only_drops_cross_listings_and_duplicates` passed only with a cached global universe | it stubbed `_foreign_names`, which the code never calls | stubs `_foreign_index`, the function actually used |
| `test_ctypes_libraries_run_in_the_container…` downloaded real SPY prices | "No price data could be loaded" offline | runs the same algorithm on synthetic prices (container, TA-Lib/xgboost and the ctypes guard still exercised) |
| collection errors without `.env` | `RuntimeError: JWT_SECRET environment variable must be set` (5 modules) | test-only secret in the conftest |

Remaining limitation: ~40 backend modules hard-code `data/processed/…` paths (86 references). Tests no longer *depend*
on those caches, but in a working checkout that has them an offline test can still *read* them. Redirecting the data
root for tests is a refactor left for a later round.

## 4. Final results

All runs on a **fresh detached checkout** (`git worktree add --detach`) with no `data/processed/`, no `.env` and no
untracked files; `frontend/node_modules` linked from the main checkout (same lockfile). Python: project venv 3.12.1
passed as `PYTHON=` (the checkout has no `../.venv` of its own); Node 20.9.0 / npm 10.1.0.

| Check | Exact command | Commit | Exit | Counts |
|---|---|---|---|---|
| Offline backend | `make test-backend PYTHON=…/.venv/bin/python` | `e5f0fe74` | **0** | 2,306 passed, 31 skipped, 0 failed (11 m 26 s) |
| Torch | `make test-torch PYTHON=…/.venv/bin/python` | `e5f0fe74` | **0** | 68 passed |
| Type check | `npx tsc --noEmit -p .` | `158b0ee1` | **0** | 0 errors |
| Lint | `npm run lint` (`eslint . --ext ts,tsx --report-unused-disable-directives --max-warnings 0`) | `158b0ee1` | **0** | 0 errors, 0 warnings |
| Frontend tests | `npx vitest run` | `158b0ee1` | **0** | 133 files, 867 tests passed |
| Normal production build | `npm run build` (prebuild → schema export → types → `tsc && vite build`), `PYTHON` unset | `158b0ee1` | **0** | built; no tracked file modified afterwards; regenerated types identical across runs |

`158b0ee1` differs from `e5f0fe74` only in `frontend/package.json`, `scripts/export_openapi.py` and `scripts/py.sh`,
none of which any backend test imports, so the backend results cover the final code. The 31 skips are the declared
`network` tests (now including the live `/api/rates` consistency check) and environment-gated tests; none was turned
into a skip to make the suite pass.

**Not run:** the live-integration suite (`make test-live`): it targets a running API on :8000, which is the shared
checkout's server, not this release candidate, so it would not test this code. `make test-network` (live Yahoo / FRED /
SEC reads, real LEAN in Docker) was not run.

Earlier in the round, before the fixes in `67d3dbbc`/`3e6826ef`/`158b0ee1`, the same fresh checkout failed: system
`pytest` → 16 failures; venv without caches → 3 failures; no `.env` → 5 collection errors; normal build → exit 1
(`JWT_SECRET` at schema export).

## 5. Browser checks (isolated API :8031 on a scratch sqlite database, UI :5181, generated scratch accounts, release-candidate code)

Accounts `acc.analyst`, `acc.risk`, `acc.pm`, `acc.quant` were generated into the scratch database (passwords in a
scratch file, not in the repository). Alpaca keys were blanked for the run so broker paper could not even be selected.
No broker-paper or live order was placed.

| Flow | Result | Evidence |
|---|---|---|
| Trading ticket → pre-trade → approval | PASS | analyst: SPY BUY 10 limit 700 → pre-trade PASS (7,000 USD) → Proposed; risk: Approved ("by acc.analyst · ok acc.risk") |
| Amendment invalidates approval | PASS after fix | PM moved the limit by click-to-place 700 → 710.49; dialog before/after with the approval warning; row back to Proposed; `POST /orders/1/execute` → 409 "only Approved orders can be executed" |
| Renewed approval → local-simulation submission → cancellation | PASS | risk re-approved; PM submitted via LOCAL SIMULATION (dialog shows mode and account LOCAL-SIM); working "limit 710.49 not marketable (modelled 754.3792)", 0/10; Request cancel → "cancelled in simulator", workflow Closed |
| **Dialog placement (defect found and fixed)** | FIXED | the amend dialog opened off-screen: `.terminal-section` kept the scroll-driven `rise-in` animation's final transform (`fill: both`), which makes the panel the containing block of every `position: fixed` modal inside it (order dialogs and the shared ConfirmDialog in 13 components). Fill is now `backwards`, and a panel holding a fixed element drops the animation; after the change the overlay spans the viewport and the dialog is centred |
| Charts, drawings, saved layout | PASS | 2-chart layout (SPY, QQQ) stored and restored after reload; a level drawn on SPY persisted per symbol (QQQ empty). Undo/redo after a reload has no history (per session, by design); undo/redo itself covered by `chartDrawings.test.ts` / `PriceChart.test.tsx` |
| Quant jobs, failure reporting | PASS | two 81-ticker server jobs queued (idempotency keys), run queue showed running/progress/Cancel; first attempt failed honestly: "No price data for: MMC — nothing is dropped silently" |
| Quant account currency, evidence, comparison | PASS | EUR and USD runs stored (evidence `in_sample`); comparison on the common period (1,473 shared dates) states "Account currencies differ (USD / EUR): returns are in different currencies and include different FX effects", Account row USD / EUR |
| Macro navigation and shared components | PASS (committed Macro only) | Macro research, Global Macro and Yield Curve render; Yield Curve shows "data as of spreads 2026-11-12 · retrieved …" (the asOf/lastUpdated fields typed in the merge); cold start showed "Loading macro data… Markets and PE remain available" and recovered on Retry |
| Mobile shell (375 × 812) | PASS | no horizontal page scroll (document width 375); sidebar collapses to an icon rail |
| Console and server | PASS with notes | no script errors or React warnings in the session; a clean pass after reload recorded no failed requests. Earlier in the session: expected 401s at sign-in/out, the deliberate 409, one 503 (`/api/rates` during the FRED cold start), and 404s whose URLs the browser buffer no longer held — not reproduced in the clean pass. No 5xx in the API log |
| Background jobs in a cache-less environment | FINDING (pre-existing, not fixed here) | entry-model backtest reports "global universe unavailable" (shown honestly in the UI); Strategy Lab fails with `ValueError: need at least one array to concatenate` and retries every ~10–20 s while the panel says "Running the Strategy Lab for the first time" |

## 6. Simulation limitations (passing tests do not remove them)

- **Whole-order simulated fills:** the local simulator fills an order completely or not at all against the last close plus
  modelled costs; no queue position, partial fills or market impact on the print.
- **Stops missed during outages:** a stop crossed and recovered while the reconciler was not running is not detected.
- **Nested bust reversal is latest-first:** busting an earlier fill after a later fill of the same position was busted is
  refused ("an earlier fill of this position was busted after this one was booked…"); the refusal happens before any
  write — `test_bust_with_later_partial_close_and_fees_matches_history_without_it` now asserts the position, realised
  P&L, fees and cash are unchanged after it.
- **Manually edited positions are invisible to bust replay:** replay reconstructs from booked fills, so a hand edit is not
  part of the restored state.
- Charts linked by time widen to a 10-bar minimum span; Rule 612's amended $0.005 tick (first business day of November
  2027) is not implemented.
- Local simulation is not broker execution and is not evidence of broker behaviour.

## 7. External services still unverified

Every Alpaca paper case in `LIVE_EXECUTION_READINESS.md` §A.4 (all NOT RUN); Alpaca per-order fees; IBKR Web API client
order ids and reply confirmations; IBKR TWS execution corrections and commission reports against a real gateway;
broker-hosted brackets; live market-data entitlements.

## 8. Decisions

**A. Repository integration gates: PASSED** on `158b0ee1` (backend at `e5f0fe74`, identical backend code): offline
backend, torch, type check, `npm run lint` (exit 0), vitest and the normal production build all exit 0 from a fresh
checkout. Scope: committed work only — the Macro session's uncommitted workspace is not integrated, and the live-
integration and network suites were not run.

**B. Local simulation: ACCEPTED within the documented limits (§6).** Ticket → pre-trade → four-eyes approval →
amendment invalidating approval → renewed approval → local-simulation submission → cancellation passed in the browser on
the integrated code, after fixing the off-screen modal defect found in that check; OMS, bust/correction and accounting
tests pass. Local simulation is not broker execution.

**C. Broker-paper trial: READY TO REQUEST** authorisation for the plan in `LIVE_EXECUTION_READINESS.md` §A, to be run on
this revision (or its merge into the release branch) — not run here.

**D. Broker-paper verified: NO.** No authorised trial has occurred; nothing in this round sent a broker-paper or live
order, and live execution remains disabled.

Not production-ready. The release candidate lives on `integration/release-2026-11-15` and has not been merged into
`fix/macro-os-repair`, whose checkout still holds other sessions' uncommitted work.

## 9. Merge into `fix/macro-os-repair` (2026-11-16, later the same day)

`fix/macro-os-repair` had moved on (Macro `10eaf268` workspace upgrade, Quant `0c1c6961` paper ledger and decision
capture, Macro `35e91e9b` price stream / Trading draft hand-off), so the integration branch first merged it
(`1161143c`; 10 frontend conflicts, resolved as recorded in that commit) and was then fast-forwarded onto the branch.
The Macro workspace work excluded in §1 is now included through those commits.

Fresh checkout of the merge (no `data/processed/`, no `.env`):

| Check | Commit | Exit | Counts |
|---|---|---|---|
| `make test-backend PYTHON=…/.venv/bin/python` | `1161143c` | 2 | 2,361 passed, 31 skipped, **1 failed**: `test_macro_workspace.py::test_trading_draft_refuses_stale_evidence_unless_acknowledged` read the cached global universe to verify AAPL |
| same test file after the fix (`fb5cecdd`, registry stubbed) | `fb5cecdd` | 0 | 34 passed (the whole file) |
| `make test-torch` | `1161143c` | 0 | 68 passed |
| `npx tsc --noEmit -p .` | `1161143c` | 0 | — |
| `npm run lint` | `1161143c` | 0 | 0 errors, 0 warnings |
| `npx vitest run` | `1161143c` | 0 | 140 files, 903 tests |
| `npm run build` (with prebuild), `PYTHON` unset | `1161143c` | 0 | API types identical to the merged file (788 paths); no tracked file modified |

`fb5cecdd` changes one test file relative to `1161143c`; the full backend suite was not re-run end to end after it
(2,361 + the fixed test = 2,362 passing). The browser checks in §5 were run before this merge and do not cover the new
Macro workspace screens, the Quant decision ledger or the Trading draft hand-off.

