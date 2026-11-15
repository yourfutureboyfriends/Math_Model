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

`claude/hungry-gauss-cbb97f` (no-explicit-any typing; `no-explicit-any` → error; generic `apiCall`) is **not merged** into
this branch. Checked: the trading files compile against that branch's `http.ts` (0 type errors in trading files) and pass
with `no-explicit-any: error` (0 errors). This is a compatibility check, **not a merge**. Expected textual conflicts when
it merges: `components/ui/PriceChart.tsx` (both typed the same lines; take this branch's file, which already uses the same
types plus the new features), `sections/equity/BrokerLink.tsx`, `sections/risk/FundCockpitSection.tsx`,
`sections/equity/TradeLifecycleSection.tsx` (keep the typing branch's types and re-apply this round's small behavioural
edits: contract identity column + mapping panel; execute response handling; Workflow header and partial-fill marker).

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

## 6. Final baseline (2026-11-15, working tree of `fix/macro-os-repair` at HEAD 12a7755b plus uncommitted changes, including
sibling sessions' Macro / Quant work in progress)

| Check | Command | Result |
|---|---|---|
| Backend, full offline (as `make test-backend`) | `MACRO_TEST_OFFLINE=1 pytest api/tests --ignore=api/tests/integration` minus the 4 torch files | exit 1 — **2317 passed, 30 skipped, 2 failed**, 0 errors. Both failures in `test_account_currency.py` (`TypeError: … unexpected keyword argument 'engine_version'`) come from a sibling session's uncommitted `api/quant/store.py` / `trader.py`; no Trading code involved. All OMS, IBKR, accounting and desk tests passed. |
| Frontend type check | `npx tsc --noEmit -p .` | exit 0, 0 errors |
| Repository lint | `npm run lint` (`eslint . --ext ts,tsx --report-unused-disable-directives --max-warnings 0`) | exit 1 — **5 errors, 2357 warnings**. All 5 errors are in sibling sessions' uncommitted files (`sections/macro/workspace/*`, `sections/model/quant/Runs.tsx`, `quant/compare.lib.test.ts`); this round's one error (import order in `chartIndicators.test.ts`) was fixed and lint re-run. Warnings are repository-wide `no-explicit-any` etc.; in Trading files only the pre-existing `react-hooks/exhaustive-deps` on an unchanged `PriceChart.tsx` line. **Lint is not clean.** |
| Frontend tests | `npx vitest run` | exit 0 — **131 files, 859 tests passed** |
| Production build | `npm run build --ignore-scripts` (= `tsc && vite build`; the `prebuild` type generation from the live :8000 API was skipped because it rewrites a tracked file) | exit 0 (chunk-size warning only) |
| Torch suite (`make test-torch`) | not run | no change in this round touches the torch modules |
| Live integration (`api/tests/integration`, network) | not run | needs the shared :8000 API; Trading has no live-integration tests |

Code state: no code changed after these runs except documentation; the frontend lint fix preceded the final lint, vitest
and build runs.
