# Quant workspace upgrade — audit (2026-11-15)

Scope: Quant Lab (Code & test, Runs & compare, Strategy library, My strategies, Options research, Options
engine, Arb & market making, Research), the "What actually works" scorecard (`api/quant/proof.py`), the
statistics module (`api/quant/robust.py` and the Code Lab engine's own `metrics`), background jobs
(`api/quant/jobs.py`), the result store and trial registry (`api/quant/store.py`), and the research → paper
hand-off (`api/quant/trader.py`, `quant_deployments`, `paper_daily`).

Every finding below was checked against the checkout on branch `fix/macro-os-repair` (commit `12a7755b` plus the
uncommitted Trading OMS / PriceChart work of another session, which this round does not touch). Line numbers are
from before this round's changes.

Severity: **High** = can mislead an investment judgement or lose research evidence; **Medium** = wrong or
unreliable behaviour with a visible symptom; **Low** = clarity or hygiene.

The section "Close-out" at the end records what was changed and how it was verified.

---

## Q1 — Run comparison mixes periods and invents zero returns (High)

Evidence: `frontend/src/components/sections/model/quant/Runs.tsx:85-101`

* the window starts at the latest start date but the dates are the *union* of every run's dates after it
  (no common end: a run that ended in 2020 keeps compounding flat until the other run's 2025 end);
* `g[k] *= 1 + (m.get(d) ?? 0)` turns every date a run does not have (other calendars, missing sessions, the
  period after a run ended) into a 0% return;
* the statistics table (`metricRows`, lines 107-115) shows each run's original full-period metrics, so the chart
  and the numbers beside it describe different periods;
* no warning for different account currencies, return frequencies, benchmarks, engines or cost assumptions
  beyond an amber colour on four rows; no handling of zero overlap; no export.

Fix: a pure comparison module (`quant/compare.lib.ts`) with two explicit modes — *native period* (each run over its
own dates, its own stored metrics) and *common period* (the intersection of observed dates between the latest
start and the earliest end). Statistics, chart and benchmark are recomputed from the same compared observations.
A date one run has and another does not is classified as *calendar difference* (outside that run's calendar,
e.g. a market holiday or a 7-day crypto calendar) or *missing observation* (inside its own calendar span and
expected, but absent); neither becomes a zero return. Compatibility warnings for currency, frequency, price basis,
benchmark, engine and cost model; explicit "no overlap" and "too few observations" states; CSV/JSON export of the
compared observations plus the methodology.

Acceptance: fixture tests with different start/end dates, a missing session and mismatched calendars whose
expected values are computed independently in the test; chart, table and export read the same arrays.

## Q2 — "Forward tracking" is a retrospective re-run, labelled as live (High)

Evidence: `api/quant/proof.py:269-292` (`forward_record`) reads `data/processed/quant/library/<id>.json` — the
library's **latest re-run** of the strategy — and keeps the dates after the watch date. The re-run uses the
current code, current engine and current (possibly revised) data, so the post-freeze segment is recomputed every
time. It is a *retrospective post-freeze evaluation*, not a prospective record.
`frontend/src/components/markets/AlphaLabView.tsx:173,191-209` calls the verdict "Proven alpha", the panel
"out-of-sample from the day each was frozen" and the text "this live record"; `QuantGlanceSection.lib.ts:33`
labels the tile "Live since frozen".

Fix: explicit evidence categories (`api/quant/evidence.py`):
`in_sample`, `historical_oos` (walk-forward / holdout), `retrospective_post_freeze`, `prospective_paper`,
`broker_execution` (only where broker fills exist — none in this module today). Each scorecard row and forward
row carries its category, limitations and observation/freshness facts. The watchlist rows are labelled
`retrospective_post_freeze`; they are not converted into prospective records. "Proven alpha" becomes "Meets
historical alpha criteria".

Acceptance: a test re-writes the library file after a "freeze" and shows the prospective record is unchanged
while the retrospective row moves.

## Q3 — The paper record is append-only but not bound to what produced it (High)

Evidence: `api/quant/trader.py:380-402` (`_frozen_live`) and `api/quant/store.py:286-295` (`append_live`).
`paper_daily` stores `(deployment_id, date, ret, ret_usd, recorded_at)` only:

* no code / spec hash, engine version, data reference or decision timestamp is stored with a recorded day;
* days are written lazily — whenever someone opens a Quant Trader book — so a day recorded 40 days after the
  session was computed retrospectively from a re-run; nothing distinguishes it from a day recorded the next
  morning;
* a recomputed value that differs from the frozen one is counted (`revised_days`) but never recorded.

Fix: deployment versioning (`spec_hash`, `engine_version`, `version` and `supersedes` on `quant_deployments`;
the spec of a deployment is never updated — a change of logic or material parameter means a new deployment);
per-day binding columns on `paper_daily` (`spec_hash`, `engine_version`, `data_last`, `decided_at` (the prior
session's close), `info_asof`, `recording_lag_days`, `execution`), and an append-only `paper_corrections` table
that records every detected revision with both values. A day counts as *prospectively recorded* only when it was
recorded within `PROSPECTIVE_MAX_LAG_DAYS` (4 calendar days) of the session; later-recorded days are labelled
*recorded late (retrospective)* and excluded from the prospective count. Existing rows (recorded before this
round) are kept untouched and classified as `legacy_unbound` — their recording lag is computed from
`recorded_at` where it exists.

Acceptance: tests show a later backtest re-run does not change recorded days; a recomputed difference is written
to `paper_corrections` and the original value is still the one reported; a late-recorded day is not counted as
prospective.

## Q4 — Any PM/quant can stop anyone's deployment (Medium, access control)

Evidence: `api/routers/quant.py:667-680` (`quant_undeploy`) checks the role but not ownership.

Fix: owner or admin only (403 otherwise). Test added.

## Q5 — Statistics are computed by two inconsistent implementations (High)

Evidence:

| Issue | Where |
|---|---|
| missing returns become 0% (`np.nan_to_num`) | `robust.py:49` (`metrics`), `robust.py:166` (`block_bootstrap`), `proof.py:113` (`_crisis` `fillna(0)`) |
| annualisation fixed at 252 regardless of calendar | `robust.py:24` vs the engine's `periods_per_year` (`codelab.py:1279`) |
| Sortino = mean excess ÷ std of the *negative* excess returns only | `robust.py:66`, `codelab.py:1268` — not the downside deviation (√ mean of min(excess, 0)² over **all** observations) |
| in-sample / out-of-sample Sharpe on raw returns while the headline Sharpe uses excess returns | `robust.py:178` (`is_oos` calls `sharpe()` without dates) |
| t-statistic, skew and bootstrap on raw returns, ddof inconsistent | `robust.py:69,75,165-185` |
| hit rate excludes zero days in one implementation and includes them in the other | `robust.py:72` vs `codelab.py:1274` |
| a second deflated-Sharpe implementation (ddof 0, own trial variance) | `proof.py:41-55` vs `robust.py:149-165` |
| constant / short series: `vol = 0.0` and `max_drawdown = 0.0` returned as if measured | `robust.py:52-63` |

Fix: one documented convention (`docs/QUANT_STATISTICS.md`), implemented in `robust.py` and mirrored in the
engine (`codelab.py` must stay self-contained so the same file runs in the browser). Missing / non-finite returns
are dropped and counted (`observations`, `missing`) — never zero-filled; periods a year come from the calendar
(252 unless the observed calendar differs by > 5%); Sharpe, Sortino, t-stat and in/out-of-sample use returns in
excess of the account currency's cash rate aligned by date; Sortino uses the downside deviation; series shorter
than the minimum or with zero variance return `None` with a reason. Outputs are rounded only at the API edge;
intermediate values are full precision. `proof.deflated_sharpe` delegates to `robust`.

Acceptance: hand-computed fixtures for each statistic, edge cases (empty, one value, constant, all-negative,
NaN/inf, a −100% day, 365-day calendars) and a parity test between `robust.metrics` and the engine's `metrics`.

## Q6 — Multiple-testing disclosure is narrower than it reads (Medium)

Evidence: `codeserver.py:694` registers trials under the free-text run *label* (`family = label`); renaming a
strategy starts a new family with one trial. The scorecard counts the current catalogue (`proof.py:144`), and
already says so (`trial_count_basis`). `store.register_code_run` hashes costs + params as the configuration but not
the universe, start date or account currency (`store.py:306-309`).

Fix: the registry now also reports the account-wide count of distinct specifications and the number of families,
and the deep report shows the conservative (account-wide) deflated Sharpe beside the family one, with the family
definition stated. The configuration hash includes universe, data window and account currency. The disclosure
says plainly that the registry starts when registration began and is not a complete search history. Gates and
thresholds are unchanged.

## Q7 — Background jobs lose state and can be interrupted by another process (High)

Evidence: `api/quant/jobs.py`

* `_save` swallows every exception (lines 51-62): a job can be reported as accepted while nothing was stored;
* `_init` marks **every** queued/running job `interrupted` (lines 42-45) the first time any process touches the
  table — a second API worker, a CLI, or a test process interrupts a healthy worker's jobs;
* cancellation and the per-user limit live in process memory (`_jobs`, lines 132-136, 148-155): a cancel that
  reaches another process returns `False`, and the limit is per process;
* a job finished in one process and polled in another works only through `_load`; a cancel requested from
  elsewhere is never seen by the worker;
* the 404 text promises "a server restart clears them", contradicting the persisted table.

Fix: a single-worker-per-database model with durable ownership: each process has a worker id, jobs are inserted
(with an optional client idempotency key) **before** success is reported (a storage failure is a 503), the worker
holds a lease renewed by a heartbeat thread, cancellation is persisted (`cancel_requested_at`) and the worker
polls it, every state transition is a fenced `UPDATE … WHERE worker = ? AND state = ?` so a cancelled job can
never be written back as done, and only jobs whose lease has **expired** are marked interrupted. Interrupted jobs
are never re-run automatically (some job kinds read external data); they keep their request so the user can
resubmit. Concurrency limits are counted in the database. See `docs/QUANT_JOBS.md`.

Acceptance: tests for storage failure at submit, restart recovery with an expired vs a live lease, a cancel from
another "process", cancel-vs-finish races, the per-user limit across processes and duplicate submissions.

## Q8 — Results are pruned without regard to what depends on them (High)

Evidence: `store.py:236-237` deletes everything beyond the newest 50 results per user, including results a
deployment or a governance approval was based on. `CodeLab.tsx:435-437` stores every run with `.catch(() => {})`,
so a failed save is silent.

Fix: `pinned`, `protected_reason`, `content_hash` and `bundle` metadata on `code_results`; pruning skips pinned and
protected rows (protected = referenced by a deployment `result_id` or pinned by an approval); the retention policy
is returned by the API and shown in the UI, with what deleting a result removes (the body) and keeps (the trial
registry row). Research bundles (`GET …/runs/{id}/bundle`) contain code, configuration, hashes, engine version,
metrics, assumptions, data references and a reproduction statement. A reproduction check
(`POST …/runs/{id}/reproduce-check`) compares the stored input hashes with a fresh data load and reports
*identical inputs*, *data revised or re-downloaded* or *cannot verify (no snapshot)* — it never claims a
reproduction when the snapshot is unavailable. The UI reports save failures.

## Q9 — Input hashes miss inputs that change results (Medium)

Evidence: `codelab.py:1718-1724` hashes rounded close prices, tickers and the first/last date only. Open prices
(the default fill), volume (spread, impact, capacity), the cash rate, FX, point-in-time membership, corporate-action
frames and the calendar are not covered; `store.register_code_run` hashes costs and params only.

Fix: the server data loader (`codeserver.load_data`) records `provenance.data_inputs` (scheme `inputs-2`):
component hashes of close / open / high / low, volume, the observed mask (calendar and gaps), the cash rate, FX,
market-rule and corporate-action frames, fundamentals, options, custom data and (for `SP500_PIT`) membership,
computed at float64 before any transport, with missing values hashed differently from zero. It also records the
`data_request`, so a reproduction check can re-load the same request and say *which* input changed. The engine's
legacy close-only `data_hash` is kept unchanged for older results; ENGINE_VERSION is unchanged (the simulation is
unchanged). Costs and params are covered by the registry's configuration hash.

## Q10 — Drafts are shared between accounts on one browser and tabs reset (Medium)

Evidence: `QuantLabSection.tsx:29-35,51` stores the editor in `localStorage['quantlab.code']` for whoever is
signed in; the active tab, selected run and comparison are lost on refresh.

Fix: drafts keyed by account (and fund where the app scopes by fund), migrated once from the legacy key to the
first account that opens the lab (the legacy copy is kept as a backup, never deleted), an unsaved-changes indicator
against the last saved version, persisted tab / selected run / comparison selection.

## Q11 — Job waits are unbounded and fragile (Medium)

Evidence: `CodeLab.tsx:418-431, 444-456` poll every 2 s until done; one failed poll aborts the run; a refresh loses
the job; there is no overall bound and no way back to a running job.

Fix: a shared `pollJob` helper with retry on transient errors, a bounded wait appropriate to the job kind, abort
signals, and a run queue (`GET /api/v1/quant/code/jobs`) showing state, progress, elapsed time, cancel and
"resubmit" for interrupted jobs; the active job id is persisted per account so a refresh reattaches.

## Q12 — Capability claims are hard-coded and partly stale (Medium)

Evidence: `QuantLabSection.tsx` "Research" notes say results use "today's large caps (survivorship)" although
point-in-time S&P 500 membership (`membership.py`), delisting events and corporate-action frames now exist for
supported universes; nothing on a run says which engine actually ran it (browser engine, server sandbox, the
platform's LEAN-compatible layer or real LEAN) or whether option prices were modelled.

Fix: `api/quant/capabilities.py` derives a per-run capability card from the result's provenance (engine, data
basis, universe selection, options modelled vs quoted, corporate actions, calendar, fees, liquidity, shorting,
price units, timezone) and a workspace-level capability matrix served at `GET /api/v1/quant/capabilities`; the
Research tab's hard-coded "Biases that remain" note is replaced by that matrix.

## Q13 — Research → Trading hand-off (Medium, dependency)

Evidence: Quant Lab "Deploy" creates a `quant_deployments` paper simulation (Quant Trader); it never reaches the
order-management system. The OMS (`api/oms/`, `api/routers/oms.py`) is uncommitted work of another session and
creates orders from blotter trade ideas after four-eyes approval (`api/routers/fund.py`).

Fix this round: the deployment becomes a frozen, versioned hand-off record carrying spec hash, engine, instrument
identity (symbols with currency/country from the run), account currency, mode (`paper_simulation`), evidence
summary (category, observations, verdict) and the governance approval (`model_id`) when present. Live execution
stays disabled; no broker-paper or live order is sent. The OMS is now committed (`f0b2e13f`); the hand-off stays unavailable until the contract in
`docs/QUANT_OMS_HANDOFF_CONTRACT.md` is met.

---

## Q14 — Prospective status rested on recording delay (High, found in acceptance)

Evidence: the first fix counted a paper day as prospective when it was recorded within 4 days with a spec hash.
The Quant Trader computes every day's return by re-running the frozen specification whenever a book is opened (there
is no scheduled decision run), so a quickly recorded day could still be a reconstruction whose decision was never
made in advance; restart catch-up wrote such days with a small recording lag.

Fix: `paper_decisions` records each decision (target weights, inputs as of, spec hash, engine, time) when it is
computed — first record wins. A paper day is classified once, when written (`evidence.classify_day`), as
`prospective_paper` only if a decision for it was recorded before 00:00 UTC of the session date, on inputs that
pre-date the session, by the deployed spec hash, after the deployment was frozen; otherwise
`retrospective_reconstruction` with the reason. `decision_timely` and `recording_lag_days` are separate fields; a
timely decision whose return was written late is prospective with a "late result" flag. Rows recorded before this
round are `legacy_unbound`. Corrections never change a stored classification.

Acceptance: `api/tests/test_quant_stats_evidence.py` — recording within 4 days is not enough; timely decision recorded
late; late decision recorded immediately; another spec / decision before freeze; restart catch-up; revised input data.

Remaining limitation: the paper RETURN of a prospective day is still computed by the frozen simulation, not by applying
the logged weights; the logged weights hash is stored for comparison but the two are not reconciled automatically.

## Q15 — Missing returns inside a record still compounded as if 0% (High, found in acceptance)

Evidence: the first fix dropped missing returns before compounding in `robust.metrics` / `codelab.metrics` (the same as
assuming 0%), and the comparison benchmark did not require joint observations.

Fix: see `docs/QUANT_STATISTICS.md` (compounded figures unknown with internal gaps, leading / trailing gaps outside the
record, `irregular_intervals`, drawdown unknown after a gap, benchmark joint observations).

## Q16 — Shared draft assigned to the first account (Medium, found in acceptance)

Evidence: the first fix moved the pre-upgrade shared draft into whichever account opened the lab first.

Fix: no automatic assignment. Every account is offered an explicit import (name and size only) or "Not mine"; the
legacy copy and any backup from the earlier migration are kept. The lab remounts per account and fund scope.

## Q17 — Paper returns came from strategy re-runs, not from recorded decisions (High, third pass)

Evidence (a8af2faa): `trader._one` recomputed every paper day by re-running the frozen strategy; logged decisions were
only used to label days, and a decision was logged as a side effect of opening the book (`trader._log_decision`).

Fix: `api/quant/paper_ledger.py` executes recorded decisions under a declared model and values holdings with observed
prices (decision / simulated execution / holdings / valuation / return / corrections kept apart; pending, never zero,
when an input is missing). Decisions are recorded only by the opt-in scheduler (`api/quant/paper_schedule.py`), never by
a page read. Tests: `test_quant_paper_ledger.py` (hand-computed accounting: rebalancing, unchanged positions, costs,
FX, missing prices / FX, corrections, eligibility), `test_quant_paper_schedule.py` (injected clock),
`test_quant_api.py::test_reading_the_paper_account_never_records_a_decision`.

## Q18 — "Before 00:00 UTC of the session date" is not a market boundary (High, third pass)

Fix: eligibility uses the instrument group's exchange calendar and the declared convention (`api/quant/calendars.py`):
recorded after the inputs session closed and ≥ 5 minutes before the execution instant; DST via zoneinfo; mixed
calendars and unsupported instruments rejected. Applied to both the ledger and the simulation-record classifier.

## Q19 — Sandbox containers outlived a dead API (High, third pass)

Evidence: the wall-clock limit was enforced only by the API's polling loop; the in-container limit was CPU time, so a
sleeping or blocked strategy kept running after the API died (observed in the second pass).

Fix: in-container `timeout -s KILL`, ownership labels, reconciliation of owned containers only, SIGALRM in the process
sandbox. See `docs/QUANT_PAPER_OPERATIONS.md` §4.

## Not changed (verified, no duplication)

Walk-forward selection, holdout handling, block bootstrap, deflated / probabilistic Sharpe, PBO / CPCV, the trial
registry, point-in-time membership, corporate actions, the validation gates and their thresholds, the Options
research pipeline and the LEAN runner were verified and reused, not rebuilt.
