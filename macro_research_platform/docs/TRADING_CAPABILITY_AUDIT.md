# Trading capability audit

Updated 2026-11-15 · branch `fix/macro-os-repair` · scope: research + local-simulation workstation with a path to a
separately authorised broker-paper trial. **Live execution is disabled. No real or broker-paper order has been sent.**
IBKR and TradingView are behavioural benchmarks, not parity claims.

## 0. Evidence levels used in this document

| Level | Meaning |
|---|---|
| **Implemented** | Code exists; unit-tested logic where stated. |
| **Local sim** | Exercised end to end with the explicit local simulator (tests and/or browser). |
| **Fixture** | Exercised end to end with the TEST FIXTURE BROKER (`api/oms/fixture.py`) or deterministic fake brokers in tests. |
| **Broker paper** | Verified against Alpaca's paper service. **Nothing is at this level.** |
| **Unsupported / unverified** | Not built, refused with a reason, or depends on behaviour not checked against the counterparty. |

## 1. Sources and the rules actually implemented

| Topic | Source (checked 2026-11-15) | What the code does |
|---|---|---|
| Order statuses, client order id, lookup | Alpaca "Placing Orders" (docs.alpaca.markets/docs/orders-at-alpaca) | `states.ALPACA` map; `client_order_id` on submit; lookup via `/v2/orders:by_client_order_id`; unknown statuses treated as working |
| Stock price increments (Alpaca) | Same page: limit/stop prices ≥ $1.00 max 2 decimals, < $1.00 max 4; finer orders rejected | `instruments.check_rules` with `tick_rule = rule_612` refuses finer prices before sending |
| Regulatory basis | SEC Reg NMS Rule 612 (17 CFR 242.612): orders/quotes in NMS stocks ≥ $1.00 in $0.01, < $1.00 in $0.0001. Amended $0.005 tick for NMS stocks with TWAQS ≤ $0.015 adopted 2024-09-18; compliance deferred to the **first business day of November 2027** by SEC Release 34-105656 (2026-06-11) | `rule_612_tick` documents applicability: order/quote prices only (not execution prints), NMS stocks only — not OTC (Alpaca assets on `OTC` are refused), options, futures, crypto, non-US venues. Must be revisited before Nov 2027 |
| Quantity increments | Alpaca asset record (`tradable`, `fractionable`, `min_order_size`); fractional orders are notional and DAY-only per the Alpaca page | Broker paper: whole shares only (fractional not implemented), minimum from the asset record; missing metadata → refusal |
| Local simulation | — (declared convention) | Whole shares (crypto 1e-8); Rule 612 split for US listings and, labelled as a simulation convention, for others |
| IBKR TWS executions | interactivebrokers.github.io/tws-api (executions/commissions; order submission) | Read-only link only; facts recorded in the readiness checklist |
| IBKR Web API | IBKR Campus cpapi-v1 — **HTTP 403 to automated fetch** | Nothing depends on it; unverified |
| Charts | TradingView Advanced Charts (integrator supplies the datafeed; licence by request); Lightweight Charts (Apache-2.0, attribution) | ECharts retained |

## 2. Defects found and fixed (both rounds)

| Defect (before) | Fix | Evidence |
|---|---|---|
| Execute read `Approved` without an atomic claim | One `BEGIN IMMEDIATE` claim per attempt, stable client id `MM-<fund>-<idea>-<attempt>` | `test_two_simultaneous_claims_submit_once`, `test_simultaneous_execute_requests_submit_once` |
| No client id; pending surfaced as 409; partial fills invisible; booking and `Executed` separate; post-send errors unhandled | OMS state machine, `submission_unknown`, incremental executions, single-transaction booking | `test_oms.py` (lifecycle tests) |
| A broker fill outside the price band was refused and not booked | Booked; incident opened | `test_broker_fill_outside_the_price_band_is_booked_with_an_incident` |
| Silent fallback to simulation without credentials | 503, no simulation | `test_missing_credentials_never_fall_back_to_simulation` |
| Legacy Alpaca package (unmounted router, mock fills, unimplemented strategies) imported with every IBKR call | Quarantined in `api/brokerage/_legacy_alpaca` (import raises) | full suite |
| IBKR import non-atomic, mark price used as missing cost, ratio-only unit guess | Staged validation, unknown cost kept unknown, unit from metadata, one transaction | `test_ibkr.py` |
| Ticker-only IBKR reconciliation | Account-scoped conid matching; ticker-only rows reported `unmapped` with candidates; explicit validated mapping endpoint and UI (`IbkrMapping.tsx`); identity columns preserved through fills | `test_reconcile_never_matches_ticker_only_rows_and_scopes_by_account`, `test_mapping_*` |
| Totals mixed currencies without FX evidence | Unconverted rows excluded and counted | `test_blotter_totals_never_mix_currencies_without_rates` |
| **Bust reversal re-traded at the fill price** (spurious realised P&L) and later **cost-conserving reversal mis-split realised/unrealised when later partial closes existed** | Replay from the state before the busted fill through every later effective fill; explicit reversal row carries the realised difference; out-of-order nested busts refused | `test_bust_with_later_partial_close_and_fees_matches_history_without_it`, `test_bust_of_a_closing_fill_reverses_its_realised_pnl` |
| **Exit executions were clamped at booking** | Exits are sized to the protected position **before evaluation** (`size_exit`); every reported execution is booked in full; overfill / exit reversing a position → incident, and a halt in a governed fund | `test_exit_is_sized_to_the_position_before_evaluation`, `test_reported_executions_are_never_clamped_and_raise_incidents` |
| Obsolete simulator evaluations could book after an OCO cancel | Simulator results carry an expectation; an obsolete one is discarded whole (broker reports are never discarded) | `test_obsolete_exit_evaluation_is_discarded_not_clamped` |
| Stale "response lost" reason after reconciliation | Reason reflects the current state; history keeps the rest | `test_reason_describes_the_current_state_only` |
| Broker paper accepted non-US listings | Refused (Alpaca routes US listings) | `test_alpaca_asset_rules_from_the_asset_record` |
| Linked charts linked by window **position** | Linked by **timestamp** (range and crosshair mapped to each chart's bars) | `chartDrawings.test.ts` "time linking"; browser §5 |
| `window.confirm` / `window.prompt` (suppressed in some embedded browsers) | In-app `useConfirm` dialogs | browser + lint |
| Order dialog focused the submit button, no focus trap | Cancel focused, Tab trapped, Esc, focus restored | `Dialog.test.tsx` |
| Duplicate `regional-macro` React key | Analyst desk registry listed it twice (`api/calculations/desk.py`); workspaces deduplicated on save/load | `test_each_role_desk_lists_a_panel_once`, browser console clean |

## 3. Capability matrix

| Capability | Implemented | Local sim | Fixture | Broker paper |
|---|---|---|---|---|
| Atomic claim, stable client id, no resubmission while unknown | yes | yes | yes (browser: lost response → UNCERTAIN, only Reconcile offered) | NOT RUN |
| Restart recovery by client id | yes | — | yes (browser: unknown survived shutdown, startup reconcile `changed 1`, one fixture order) | NOT RUN |
| Partial fills, cumulative quantities, never shown as filled while quantity remains | yes | whole-order only | yes (browser 4/10 → 6/10 "remainder cancelled") | NOT RUN |
| Duplicate / out-of-order events; monotone state | yes | — | yes (tests) | NOT RUN |
| Cancel request vs confirmation; fill racing a cancel | yes | yes | yes (browser) | NOT RUN |
| Busts / corrections with later trades, fees, partial closes | yes | — | yes (tests) | NOT RUN |
| Reservations: shrink with fills, kept while unknown / cancel-pending, released on confirmed terminal | yes | — | yes (tests) | NOT RUN |
| Approval invalidated by material amendment; obsolete approval refused; renewed approval → submission | yes | — | yes (browser #3, #4; tests) | NOT RUN |
| Unexpected exposure → incident (+ halt when governed); fills recorded in full | yes | — | yes (tests) | NOT RUN |
| Application-managed brackets (sized before evaluation, OCO, partial parent fills, outage recovery) | yes | yes | yes (tests) | unsupported for Alpaca (disabled with reason) |
| Market / limit / stop / stop-limit; DAY / GTC; regular session | yes | yes | yes | NOT RUN |
| Provider increments; refusal without metadata | yes | declared sim rule | sim rule | Alpaca asset record path unit-tested only |
| Quote status (live/delayed/snapshot/stale/unavailable), no invented bid/ask | yes | snapshot | live quote record | — |
| IBKR read-only: Flex/Gateway snapshot, staged import, conid reconciliation, mapping | yes | — | — | IBKR live data **not exercised** (no credentials here) |
| Replay (separate account/clock, no look-ahead, deterministic) | yes | yes | — | — |
| Charts: indicators, drawings (undo/redo, per symbol, persistent), 1/2/4 layouts, time-linked range/crosshair, saved layout | yes | browser | — | — |
| Order-level editing | **click-to-place** (pick up a level, click the new price, confirm before/after) — not pointer drag | browser | browser | — |
| Live execution | **disabled** | — | — | — |

Known limits: whole-order local simulation (no queue position, liquidity or partial fills — not advertised as
realistic); a stop crossed and recovered while the worker is down is not detected (application-managed exits evaluate
the current close only); a linked window narrower than 10 bars on a coarser chart is widened by the chart's minimum
zoom span; busting an earlier fill after a later fill was busted is refused (reverse later fills first); position rows
edited by hand are invisible to the bust replay; fees per Alpaca order are not reported.

## 4. Integration status with the typing branch

`claude/hungry-gauss-cbb97f` (no-explicit-any typing; `no-explicit-any` → error; generic `apiCall`) is **not merged and
is excluded from this release** (decision 2026-11-15). Evidence: a trial merge onto HEAD in a scratch worktree produced
**32 conflicted files** across Markets, ML, PE, rates, risk and Trading (incl. `PriceChart.tsx`, `BrokerLink.tsx`,
`FundCockpitSection.tsx`, `TradeLifecycleSection.tsx`, `types/dashboard.ts`), and **7 of the branch's files carry
uncommitted edits by the Quant and Macro sessions running in the shared checkout** (`AlphaLabView.tsx`,
`QuantTrader.tsx`, `QuantLabSection.tsx`, `quant/CodeLab.tsx`, `quant/Runs.tsx`, `quant/shared.lib.ts`,
`store/macroStore.ts`). Merging now would require stashing or overwriting that work, which this round may not do. The
branch also predates 65 commits of `fix/macro-os-repair` whose new code adds `any`, which the branch's rule flip would
turn into errors. Earlier (round 3) the Trading files were checked to compile against the branch's `http.ts`
(compatibility check, **not a merge**). Resolution notes for when it merges: take the branch's `PriceChart.tsx` types and
re-apply this round's link/drawings/confirm behaviour; keep its types in `BrokerLink.tsx`, `FundCockpitSection.tsx`,
`TradeLifecycleSection.tsx` and re-apply the contract-identity column + mapping panel, execute-response handling,
Workflow header and partial-fill marker.

## 5. Browser acceptance (isolated API :8030 on a scratch database, UI :5180, generated test accounts; TEST FIXTURE BROKER)

| Flow | Result | Evidence |
|---|---|---|
| Analyst ticket → risk approval → PM submission | PASS | 3 orders recorded (pre-trade PASS); risk approved; PM submitted |
| Material amendment → approval invalidated → renewed approval → submission | PASS | #3 limit 700 → 723.81 via click-to-place dialog (before/after + approval warning) → Proposed → re-approved → submitted, working |
| Submission with an obsolete approval refused | PASS | #4 amended 5 → 6; `POST /execute` → 409 "only Approved orders can be executed"; no Submit offered |
| Pending and submission-unknown states | PASS | fixture lost response → "UNCERTAIN — reconciling", status-strip warning, only Reconcile |
| Restart recovery | PASS | reconciler off: unknown persisted across shutdown; restart with reconciler: log `checked 2, changed 1`; one fixture order per client id |
| Partial fill and cancel race | PASS | 4/10 → cancel requested (not confirmed) → fill 2 during cancel → confirmed → "partially filled 6/10 — remainder cancelled"; workflow column shows the idea state separately |
| 1/2/4 charts; linked symbol; linked time range and crosshair across intervals and calendars | PASS | AAPL daily 2026-03-02..08-28 ↔ VOD.L weekly 03-02..08-24; crosshair 17 Jun ↔ week of 15 Jun |
| Resizing and saved-layout restore | PASS | splitter drag 360 → 452 px; new tab restored 4 charts, linking, 452 px |
| Drawings: persistence, per-symbol isolation, undo/redo | PASS | level + trend placed by click; undo/redo by buttons and Ctrl+Z / Ctrl+Shift+Z; SPY shows none; reload kept AAPL's two |
| Keyboard and focus | PASS | 10 tabbable ticket controls, focus visible on each; modal focus covered by `Dialog.test.tsx` |
| Narrow layout (390 × 844) | PASS after fix | status-strip controls overflowed → now wrap; no horizontal page scroll; ticket and Submit usable |
| Account / mode labels, fixture warnings | PASS | "TEST FIXTURE BROKER · Account FIXTURE-1 · Live execution disabled"; red fixture control panel; startup log warning |
| Console and network | PASS | one expected 409 (obsolete-approval check); no React key warnings; no server errors |
| Broker paper | NOT RUN | requires §A authorisation in LIVE_EXECUTION_READINESS.md |

## 6. Round-3 baseline (superseded by §7)

Round 3 ran on the shared working tree (HEAD 12a7755b plus sibling work in progress): backend 2317 passed / 30 skipped /
2 failed (`test_account_currency.py`), tsc 0, lint exit 1 (5 errors, 2357 warnings), vitest 859, build only with
`--ignore-scripts`. §7 re-traces each of these.

## 7. Integration and release-acceptance round (2026-11-15)

### 7.1 Code states checked
- **Snapshot (the release candidate):** a clean worktree at `f0b2e13f` plus exactly this round's committed changes
  (`scripts/export_openapi.py`, `frontend/package.json`, `.gitignore`, regenerated `src/types/api-generated.ts`, docs).
  Nothing else changes in it, so its results describe the commit.
- **Shared working tree:** the same commit plus uncommitted Quant and Macro work by two sessions **still editing during
  this round** (files changed at 10:27–10:28 UTC while checks ran). Its results are informational, not a release gate.

### 7.2 Account-currency failures (reproduced and traced)
Both `test_account_currency.py` failures reproduce only with the Quant session's uncommitted `api/quant/store.py` /
`trader.py`, and both are **stale test doubles, not a currency defect**: `store.deploy` gained `engine_version`, and
`_frozen_live` gained the run binding (`meta`, `decided`, `record_correction`), which the stubs did not accept; the
fixture deployment also lacked `spec`, which every real deployment has. The currency contract is intact: a deployment's
returns stay in its account currency, USD returns are derived at as-of FX and kept separately, and missing FX raises
(`codeserver.usd_per`; covered by `test_missing_account_fx_is_an_error_not_a_silent_usd_account`) rather than assuming
USD. The test was updated to the new interface, with new assertions that account and USD returns stay apart, each
recorded day carries spec hash, engine version and decision date, a revision is logged once and never re-appended, and
the engine version is bound at deployment. Result: 15/15; Quant + accounting files 169 passed, 1 skipped. **This edit is
left uncommitted with the Quant work it depends on** (at HEAD the new interface does not exist).

### 7.3 Lint
`npm run lint` = `eslint . --ext ts,tsx --report-unused-disable-directives --max-warnings 0`. `no-explicit-any` is
configured as `warn`, but `--max-warnings 0` makes every warning fail the gate. The ~2,350 warnings are almost all
`no-explicit-any` (2,359 of 2,364 in the shared tree; also 4 `react-refresh/only-export-components`, 1
`react-hooks/exhaustive-deps`), concentrated in `components/sections/*` (~770), `components/markets/*` (~800), pages, ML,
lib. They coexist with the zero limit because the cleanup that removes them is the unmerged typing branch (§4). The
current errors (4: import member order in `quant/CodeLab.tsx`, `quant/Runs.tsx`, `quant/compare.lib.test.ts`, and an
unused disable directive in `CodeLab.tsx`) are all in uncommitted Quant files; fixed with `eslint --fix` (import order
only) plus a hand check that the one still-needed directive stays. No rule disabled, no allowance raised, no
suppressions added. **The gate still fails on warnings.**

### 7.4 Production build
`prebuild` used to run `openapi-typescript http://localhost:8000/openapi.json`, so a build depended on whatever server
was on :8000 and rewrote a tracked file from it. Now `prebuild` → `generate:types:isolated`: `scripts/export_openapi.py`
imports the app without starting it (no lifespan, background loops or broker connections), against a throw-away sqlite
database and ML root, writes `openapi.json` (ignored), then generates `src/types/api-generated.ts` from it. Two exports of
the same code are byte-identical, and the system and venv interpreters give the same schema. Review of the regenerated
file: 0 paths removed, 183 added (584 → 767; routes committed since 11 Nov); of the 9 schemas the frontend imports, 7 are
unchanged, `RegimeData` (`duration` now optional; `inflationDirection`, `growthScore`, `carryZ`, `durationTilt`) and
`RecessionData` (ensemble fields) follow already-committed backend commits (c0e190f1, b1fd9949). tsc passes against it.

### 7.5 Final results
| Check | Command | Snapshot (release candidate) | Shared working tree (informational) |
|---|---|---|---|
| Backend | `make test-backend` (needs the project venv `../.venv`) | **exit 0 — 2,263 passed, 30 skipped, 0 failed** (venv pytest; `data/processed` caches linked in) | not re-run in full; `test_account_currency.py` 15/15 |
| Type check | `npx tsc --noEmit -p .` | exit 0 | exit 0 |
| Lint | `npm run lint` | **exit 1 — 0 errors, 2,351 warnings** | **exit 1 — 0 errors, 2,365 warnings** |
| Frontend tests | `npx vitest run` | exit 0 — 129 files, 836 tests | exit 0 — 133 files, 869 tests |
| Normal production build | `npm run build` (prebuild + `tsc && vite build`) | **exit 0**; the build leaves the committed generated file unchanged | not run (it would write the siblings' uncommitted routes into the tracked file) |
| Torch | `make test-torch` | not run: the integrated diff touches no torch module | — |
| Live integration | `pytest api/tests/integration tests/` | not run: needs the shared live API; nothing in this diff calls a network source | — |

Environment findings: `make test-backend` with the system `pytest` (no venv) gives 16 failures (`ib_async`, `torch`,
`pyflakes` missing); the Makefile does not select the venv. In a fresh worktree, 3 tests
(`regression/test_consistency_scan.py::test_spreads_same_date`, `test_marketdata.py::test_primary_only_…`,
`test_sandbox_docker.py::test_ctypes_…`) fail without the ignored `data/processed/` caches and pass with them, so they
are not hermetic.

### 7.6 Browser
No runtime frontend code changed in this round (the generated file is types only, erased at build), so the §5 Trading
evidence still describes the shipped behaviour and was not re-run. The Quant account-currency and paper-record screens and
the Macro workspace are **uncommitted sibling work, not part of this commit, and were not browser-checked here**.

### 7.7 Decisions
- **Local simulation: not accepted.** The repository lint gate fails (2,351 warnings against `--max-warnings 0`). The
  Trading-scope evidence (§5, OMS/IBKR/accounting tests) passes.
- **Simulation limits (unchanged by passing tests):** whole-order fills only; a stop crossed and recovered during an outage
  is not detected; linked charts widen to a 10-bar minimum span; nested busts must be reversed latest-first; positions
  edited by hand are invisible to bust replay.
- **Broker-paper trial plan:** ready to request authorisation (LIVE_EXECUTION_READINESS.md §A), **not run**.
- **Unverified broker capabilities:** every Alpaca paper behaviour in §A.4; Alpaca per-order fees; IBKR Web API `cOID` /
  reply confirmations; IBKR TWS execution corrections and commission reports against a real gateway; broker-hosted
  brackets.
- **Typing branch:** not integrated (§4).
- **Normal production build:** passes on the release candidate.
