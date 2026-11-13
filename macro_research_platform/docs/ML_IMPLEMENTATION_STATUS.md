# ML implementation status and verification — 2026-11-13

Legend: **implemented** (code exists and is wired into the app) · **tested** (automated test exercises it) ·
**live-verified** (exercised today against the running API/UI with real data, signed in) · **blocked** (cannot be
completed by code alone). Nothing here claims improved predictive accuracy: no candidate has passed screening, and
prospective accuracy needs future outcomes.

Operating guide: `ML_OPERATIONS.md`. Methodology: `AUTONOMOUS_FACTOR_LAB.md`.

## Checklist with evidence

| # | Item | State | Evidence |
|---|---|---|---|
| 2 | Durable jobs: persisted id/config/owner, six states, atomic claim | implemented, tested, live-verified | `api/ml/jobs.py`; `test_ml_jobs.py::test_concurrent_claims_never_run_a_job_twice`; live jobs in `jobs.sqlite` |
| 2 | Leases, restart recovery with bounded retries | tested, live-verified | `test_restart_recovery_requeues_then_interrupts`, `test_a_job_process_cannot_keep_itself_alive_without_its_supervisor`; live: API hard-killed mid-run → orphan killed, job requeued, attempt 2 resumed and completed (job `e538a05f`) |
| 2 | Cancellation kills the job and its child processes | tested, live-verified | `test_cancel_kills_the_worker_and_its_child_processes`; live: replay `4d34ed94` cancelled from the signed-in UI session, worker pid 56124 and evaluator 56125 (same process group) gone |
| 2 | Timeout, CPU, memory, concurrency, storage budgets | implemented, tested (timeout, storage) | `test_timeout_stops_worker_and_grandchild`, `test_storage_budget_blocks_a_job_before_it_starts`; memory is polled RSS (RLIMIT_AS unenforceable on macOS) — not exercised by a test |
| 2 | Duplicate requests and scheduled slots idempotent | tested, live-verified | `test_duplicate_requests_return_the_same_job`; live: second *Run discovery* click → "Not queued again" |
| 2 | Scheduled and manual jobs on one path | implemented | `factor_discovery.request` submits to the queue with slot keys; scheduler jobs in `api/main.py` call it. Not observed firing today (next slots: 08:30 UTC daily, 3rd 07:30 UTC) |
| 2 | Status/cancel APIs and UI, role-enforced | implemented, tested, live-verified | `api/routers/ml_platform.py`; ML → Jobs & health; `Operations.test.tsx` |
| 2 | Dependable dev command | implemented | `scripts/dev_local.py` now starts `api.main:socket_app` (it started `app`, dropping the Socket.IO stream) |
| 3 | Data contracts: provider, units, frequency, SA, lag, class, licence, version, quality | implemented, tested, live-verified | `api/ml/data_contracts.py`; 68 series contracted per run (9 market-unrevised, 1 point-in-time vintage, 58 revised-lagged); two real quality failures surfaced (`sent_d6` 24% interior gaps, `x_rrp` 37%) |
| 3 | First-receipt log and separately recorded revisions | implemented, tested | `receipts.sqlite`; `test_contracts_record_receipts_revisions_and_quality`. Real receipts start 2026-11-13; earlier history stays revised data |
| 3 | Point-in-time join validation; label contracts | implemented, tested | `check_point_in_time`, `target_contract`; ML → Data contracts |
| 3 | Release-timing limitation flagged | live-verified | CPI/unemployment/oil/sentiment series flagged: 1-month lag does not exceed typical release delay |
| 4 | Hypotheses, recipes, task suggestions via schemas; deterministic fallback | implemented, tested, live-verified | groq `openai/gpt-oss-120b` produced 3 research-only task suggestions this run; `test_task_suggestions_are_validated_and_research_only` (provider failure → fallback) |
| 4 | Grammar-only formulas; untrusted model output | tested | `test_generated_formulas_cannot_escape_the_grammar`, existing `validate` tests |
| 4 | Duplicate-trial avoidance from past records | tested, live-verified | live runs skipped 168 and 240 identical trials (`trial_skipped` events) |
| 5 | Code digests, git revision, environment, budgets, seeds per run | implemented, live-verified | `run_started` payload; shown in Experiments & forecasts |
| 5 | Integrity verification, retention keeping referenced evidence | tested, live-verified (verify) | `test_retention_keeps_referenced_snapshots_and_verify_flags_corruption`; live verify: 17 snapshots, 0 corrupt/missing. Retention not applied to real data |
| 5 | Replay from snapshots | tested, live-verified | live replay of run `c1da8ab0`: 6 tasks, 144 results reproduced exactly |
| 5 | Lineage between runs, datasets, batches, candidates | implemented | `artifacts.lineage`, `GET /api/v1/ml/experiments/{id}` |
| 6 | Purged walk-forward, train-only scaling, nested regularization choice | implemented, tested | protocol `expanding-logistic-purged-v3`; `test_evaluation_purges_unmatured_outcomes` |
| 6 | Multiplicity across batches; block-bootstrap uncertainty | implemented, live-verified | trials now charged per task across all runs; 90% block-bootstrap interval stored per result |
| 6 | Base rate, Brier, log loss, AUC, calibration, subgroups | implemented, live-verified | candidate evidence panel |
| 6 | Matched model-class comparison and factor ablation | implemented, live-verified | logistic vs shallow boosting, with/without factor, same origins. Native neural/forest/boosting compared in Model lab on their own matched record; not merged into one table |
| 6 | Untouched final period | **not achieved** | the last 48 months are reported separately but are re-viewed every batch, so they are not a pristine holdout |
| 7 | Prospective forecasts before origin, immutable, matured-only scoring, revisions separate | implemented, tested (existing) | `factor_shadow.py`; no real forecast exists (no candidate qualified) |
| 7 | Retraining triggers (schedule, new labels, drift, operator) | **partial** | schedule and operator triggers exist; label-count and drift triggers for factor candidates are not implemented |
| 8 | Calibration bound to model digest; insufficient/stale states; abstention | implemented, tested (existing) | `lifecycle.calibration_state`, shadow abstentions |
| 9 | Native artifact identities | implemented, live-verified | e.g. `native:recession_12m:champion:2026-11-74958988442b` (training month + digest of record, engine code, deep config) |
| 9 | Discovered-factor serving adapter with verified bundle, fallback, inference log | implemented, tested | `api/ml/factor_serving.py`; engine results pass through `overlay`; `test_serving_adapter_predicts_through_the_frozen_bundle_and_falls_back`, `test_overlay_…`, `test_corrupt_bundle_…` |
| 9 | CAS promotion, rollback to verified previous artifact, stale-view rejection | tested, live-verified (stale rejection) | `test_promotion_requires_the_view_the_caller_reviewed`, `test_rollback_restores_…`; live: two stale transitions → HTTP 409, nothing recorded |
| 9 | Incumbent forecasts must be logged on time | tested | `test_incumbent_log_ignores_backfilled_rows` |
| 9 | Live promotion | **not done (by design)** | no candidate qualifies; serving demonstrated only with synthetic fixtures in `tmp_path` |
| 10 | ML workspace: Jobs & health, Data contracts, Experiments & forecasts; identity-bound registry actions | implemented, tested, live-verified | signed-in browser session: navigation, live polling, job submit/dedupe/cancel, replay, scatter/reliability/decade charts, registry confirm + 409 |
| 10 | Interactive charts for training curves, drift, feature importance in the new views | **partial** | existing tabs (Model lab, Monitoring, Explainability, Visualizer) carry those; new views add candidate scatter (zoom, legend filter, tooltip, export via toolbox), reliability, decade subgroups, forecast timeline |
| 11 | Structured health: worker, queue, provider, freshness, integrity, inference | implemented, live-verified | `GET /api/v1/ml/ops/health` |

## Real-data workflow run today

All through the durable job path from the signed-in UI session (no fabricated values):

| Job / run | Result |
|---|---|
| `c1da8ab0` discovery | 68 series, 273 recipes, 24 factors × 6 tasks = 144 evaluations in 5 min 23 s. 125 not supported, 17 not supported after multiplicity control, 2 insufficient evidence. **None passed.** |
| `a611712…` replay of `c1da8ab0` | all 144 results reproduced from snapshots |
| `9016d3d6`, `2ffdcb88` discovery | **failed** on an immutable-evidence conflict in the data-contract record (bug: time-varying quality stored inside the immutable version; then a retry re-recorded the run's contract). Fixed, regression-tested |
| `acb3fe16`, `e538a05f` discovery | 144 evaluations each, 168 / 240 duplicate trials skipped, none passed; `e538a05f` survived a hard API kill via lease recovery |
| `4d34ed94` replay | cancelled mid-evaluation from the UI; processes confirmed stopped |

Across the ledger: 600 recorded evaluations, no candidate enrolled, no shadow forecast, **no model promoted**. The
strongest raw result (`spx_vol3 × ts` surprise interaction for unemployment, raw p 0.012) is not significant once the
search is charged (adjusted p 0.288 at 24 trials, 0.576 at 48). Its matched comparison also shows a plain shallow
boosting model without the factor at a lower Brier score than logistic with it — more evidence it is not a useful
addition. Repeating searches raises every later correction; that is intended.

## Tests run today

* Backend offline suite (torch groups excluded per Makefile): **1985 passed, 29 skipped** (12 min). Run before the last
  two fixes; the affected modules' suites were re-run afterwards: `test_ml_jobs.py` 13 passed,
  `test_ml_platform_upgrades.py` 16 passed, lifecycle/ledger/discovery suites passed.
* Torch test group (`make test-torch`): not run today.
* Frontend: `tsc` clean; vitest **713 passed, 7 failed** — all 7 in `components/markets` (trackers, research desk,
  function registry) from other in-progress work, none in ML files; ML tests 79 passed. ESLint: 3 `sort-imports`
  errors, all in `components/markets`. Vite production build succeeded.

## Remaining limitations and external blockers

* Prospective accuracy cannot be established until a candidate survives screening and its horizons elapse.
* Historical inputs are mostly revised data with assumed lags; true point-in-time receipts start today.
* Memory budget relies on polling; a fast allocation spike between polls can exceed it briefly.
* Retraining on new-label counts or drift for factor candidates, a pristine final holdout, and a single table merging
  native neural models with factor ablations are not implemented.
* The frontend typing branch `claude/hungry-gauss-cbb97f` will need types for the new ML endpoints when merged.
* Nothing is committed; `api/regime_data.py` (someone else's edit) and `data/us_economic_data.csv` were not touched.
