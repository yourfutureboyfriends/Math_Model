# ML implementation status and verification — 2026-11-13

**Commit status:** Round 1 is `5027dfad`; Rounds 2–3 and the v1 acceptance fixes are `567d55cc`; the operations round is `99f4e646`–`6aa068f8`; the stabilisation pass follows (see `git log`) (verdict: accepted for local research use with named limitations; no predictive improvement demonstrated).
Current release acceptance: `ML_RELEASE_ACCEPTANCE.md`. Sections below the current status are historical records;
where they describe a limitation that Round 3 resolved, the current status takes precedence.

## Current status — stabilisation pass (after `6aa068f8`)

| Item | Status | Evidence |
|---|---|---|
| Native fitting moved out of the API into the durable `native_fit` job (separate process, nice 10, 1 h timeout/CPU, 4 GB, 2 attempts, own group) | implemented, tested, live-verified | `engine.job_native_fit`, `ensure_fit`; `test_ml_native_fit.py` (15); live cold start: one job, six results published in the worker |
| Reads never fit; one entry path for page, start-up, daily trigger and operator refresh; concurrent refreshes → one job | tested, live-verified | `test_read_paths_never_fit…`, `test_concurrent_refresh_requests_start_one_fit`; isolated: 6 concurrent refreshes → 1 job, analyst 403 |
| Atomic publication; stale/superseded workers rejected; failed and cancelled fits keep the last valid result | tested, isolated-verified | `test_publication_is_atomic…`, `test_failed_and_cancelled_fits_keep…`; isolated cancel kept the served result |
| Fresh / stale / queued / running / failed / no result / incompatible states in the existing ML UI | implemented, tested, live-verified | `SignalBoard.test.tsx`; live overview during a fit |
| Restart during a fit: orphan stopped, job retried once, result published | isolated-verified | `scripts/ml_fit_scenarios.py` (API SIGKILL mid-fit → attempt 2 completed) |
| Responsiveness under a real fit (before/after) | measured | see `ML_RELEASE_ACCEPTANCE.md` (stabilisation section) |
| `sent_d6` gaps diagnosed: genuine source gaps (quarterly survey before 1978); tasks stay blocked; gap profile and options shown | implemented, tested, live-verified | `test_ml_data_gaps.py` (3); Data contracts → readiness |
| Reference forecasts checked against the pairing contract; ineligible rows preserved and labelled | implemented, tested, live-verified | `test_reference_forecast_eligibility…`; live: 6 of 6 ineligible (issued after deadline) |
| Signed-in data refresh in an isolated instance with disposable accounts and provider fixtures; one run at a time; failures visible | implemented, tested | `test_data_refresh_isolated.py` (5); `GET /api/data/refresh/status` |
| Published results included in backups | implemented, tested | `test_backup_and_restore_carry_published_results` |
| Predictive improvement | **not claimed** | engineering changes only; no gate or threshold changed; nothing promoted |

## Historical: operations round (after v1 acceptance `567d55cc`)

Software functionality, operational reliability and demonstrated predictive performance are reported separately.

| Area | Requirement | Status | Evidence |
|---|---|---|---|
| B1 | Unified status: healthy / degraded / unavailable / waiting for data / paused, evidence links, optional providers never take it down | implemented, tested, live-verified | `operations.status`; `test_status_uses_explicit_categories…`; Jobs & health → Operational status |
| B2 | Schedules: persisted UTC slots, bounded catch-up, missed slots recorded and never run late, restart dedupe, retries with backoff and a limit, history | implemented, tested, live-verified | `test_due_slot_is_submitted_once_even_across_restarts`, `…caught_up…`, `…missed_and_never_run_late`, `…retries_with_backoff…`; live: 4 catch-ups completed, 2 missed recorded |
| B2 | Only the application supervisor reconciles schedules (tests, drill, one-off supervisors never submit scheduled work) | implemented, tested | `test_only_the_application_supervisor_reconciles_schedules`; `ML_SCHEDULES` |
| B3 | In-app incidents: stable key, severity, first/last seen, evidence, affected, action, acknowledge/resolve (pm/risk), dedupe, auto-resolve, reopen, append-only history; nothing sent externally | implemented, tested, live-verified | `test_incidents_dedupe_auto_resolve_reopen…`, route test (401/403/409/404); browser acknowledge |
| B4 | Backup job: consistent SQLite snapshots, manifest + checksums, verification, retention, ledger record, no secrets; restore to a new directory only | implemented, tested, live-run | `test_backup_job_verifies_prunes_and_records_evidence`; live `ml_backup:2026-11-13` completed and verified; drill |
| B5 | Reliability measurements vs configurable targets with observation period; insufficient evidence reported as such | implemented, tested, live-verified | `test_reliability_reports…`; live: 0.29 days observed, **insufficient** |
| C1 | Task-level data readiness (development / shadow / production) with blocking inputs and actions | implemented, tested, live-verified | `test_task_readiness…`; Data contracts → Data readiness by task |
| C2 | Continuous receipt/vintage collection independent of research runs; retry reuses its contract | implemented, tested, live-run | `test_receipt_job_records_vintages…`; live `data_receipts:2026-11-13` completed |
| C3 | Rejection diagnosis: category, evidence, policy, next action, time-resolvable | implemented, tested, live-verified | `test_diagnosis_names_category…`; candidate report → Why it is held |
| C4 | Baseline discipline: base-rate, baseline and with-factor Brier shown together in every report and comparison | implemented (existing), live-verified | candidate report "Brier: base rate … baseline … with factor …" |
| D1 | Prospective reference forecasts independent of candidate qualification, with pairing metadata; never promotable | implemented, tested, live-run | `test_reference_base_rate_forecast…`; first live row `recession_12m` 2026-11 (est. maturity 2028-11) |
| D2 | Informative waiting states (maturity calendar, readiness, reliability, backups) | implemented, live-verified | |
| E1 | Measured performance fixes | implemented | discovery status 2.4 MB → 57 kB; ledger summary metadata only; storage walk cached 5 min; backup verification cached per manifest |
| — | Demonstrated predictive improvement | **not demonstrated** | 744 evaluations, none passed screening; no candidate; serving unchanged |

Defects found and fixed in this round: schedule retry parsed the jobs table's epoch `finished_at` as ISO text (would
have crashed the first retry); supervisors built by tests/the drill would have submitted scheduled jobs into their
roots; `/ml/maturity` returned 500 on an engine table that predates the pairing columns; status thresholds were
hard-coded instead of read from `config/ml_operations.json`; readiness test expectation corrected (levels inherit
lower-level blockers by design).

## Historical: Round 3 release status

Legend: implemented · tested (automated) · live-verified (signed-in browser / live API) · awaiting future data · blocked.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | One access policy for restricted campaign outcomes: labels, scored outcomes, aggregates, calibration/coverage, reports, rankings, gate, retraining, maturity/efficiency views, native history APIs | implemented, tested | `campaigns.py` (vault, `guard`, `mask_months`, `release`); `test_ml_round3.py::test_restricted_outcomes_are_vaulted_and_absent_from_every_general_path` |
| 1 | Collection continues; restricted outcomes stored in the vault, released only on disclosure/close/invalidation; overlapping campaigns respected; exposure labelled | tested | `test_overlapping_campaigns_keep_a_month_restricted_until_both_release` |
| 1 | AI research agent receives no labels | implemented (by construction) | agent prompts contain series/recipe names only (`factor_research_agent.py`); no dedicated test |
| 2 | Frozen campaign snapshot (policy, pairing, targets/horizons, protocol, implementation, budgets, universe, incumbent rule, cohort, stopping rule) used by final evaluation; implementation change → hold | implemented, tested, live-verified (creation) | `test_frozen_policy_is_used_and_implementation_changes_hold`; live campaign `a42f8d90b2601043` |
| 2 | Membership sealing; artifact digest bound at registration; legacy campaigns preserved and refused | tested | `test_membership_is_sealed_and_artifacts_are_bound`, `test_legacy_campaigns_are_preserved_and_refused` |
| 3 | Transactional slots, sealing, reservations, disclosure, failure/refund rules, fenced publication, idempotent keys, no lock held during computation | implemented, tested | `test_concurrent_registration…`, `test_concurrent_reservations…`, `test_failure_before_read_refunds…`, `test_full_evaluation_reads_the_vault…` |
| 4 | Summable sequential alpha allocation; persisted rank/attempt; concurrent claims; version-stable family; identical evidence reuse; previews never claim; statistical identity separate from operational checks | implemented, tested | `test_sequential_allocation_never_exceeds_the_family_budget`, `test_identical_evidence_reuses…`, `test_policy_version_change_does_not_reset_the_family`, `test_statistical_identity_ignores_operational_checks` |
| 5 | Evidence-window monitoring (no streak from repeated polling; revisions recorded; out-of-order ignored); full input set incl. factor and sources by name; incidents suspend; execution-time rechecks; bounded retries | implemented, tested, live-run | `test_repeated_unchanged_checks_do_not_advance_streaks`, `test_factor_source_failures_are_incidents…`, `test_retrain_job_rechecks_trigger_and_pause_at_execution`; live `retrain_check`: 0 candidates |
| 6 | Campaign control centre | implemented, tested, live-verified | `Campaigns.tsx::CampaignCentre`; live: empty state, creation, frozen definitions, budgets, seal hold (409), stale close (409), close |
| 7 | Forecast maturity calendar | implemented, tested, live-verified (empty state) | `/api/v1/ml/maturity`, `MaturityCalendar`; no forecast exists to show |
| 8 | Research efficiency reporting | implemented, tested, live-verified | `/api/v1/ml/efficiency`, `EfficiencyReport` |
| 9 | Release verification | see `ML_RELEASE_ACCEPTANCE.md` | |
| — | Prospective outcomes, campaign final evaluation, promotion | **awaiting future data** | no recipe has passed screening; no shadow candidate exists |



## Historical: Round 2 — correctness and evidence fixes (verified 2026-11-13, before Round 3)

| # | Item | State | Evidence |
|---|---|---|---|
| 1 | Revision history compares with the latest known state; reversions and repeated values kept (100→105→100→105 = 4 events) | implemented, tested | `data_contracts.receive`; `test_revision_history.py::test_reversions_and_repeated_values_are_all_recorded` |
| 1 | Immutable first receipt; append-only events with unique identity; duplicate ingestion idempotent | tested | `test_duplicate_ingestion_is_idempotent`, `test_events_are_append_only` |
| 1 | Out-of-order receipts and timestamp ties handled explicitly; cutoff boundaries inclusive, timezone-aware | tested | `test_out_of_order_and_tied_receipts`, `test_cutoff_boundaries_and_unknown_history` |
| 1 | Separate first-observed / known-at-cutoff / full-history queries; provider release time separate from receipt time | tested | `first_observed`, `as_known_at`, `history`; `test_release_time_is_kept_separate_from_receipt_time` |
| 1 | Concurrent writers; safe v1→v2 migration that labels incomplete history | tested, live-migrated | `test_concurrent_writers…`, `test_v1_database_migrates…`; live DB: 37,769 first receipts migrated, 0 v1 revisions existed |
| 2 | One pairing contract (issue time, info cutoff, target version, origin, horizon, artifact, maturity) for gate, registry, campaigns and UI | implemented, tested | `forecast_contract.py`; `test_forecast_contract.py` (intramonth, backfill, horizon, target change, missing metadata, time zones, duplicates, maturity) |
| 2 | Legacy rows without timing metadata excluded with reasons, never assumed | tested | `test_legacy_incumbent_rows_without_timing_metadata_are_excluded_not_assumed`; live native rows from before today are legacy |
| 2 | Native engine logs target version, artifact identity and information cutoff | implemented, **awaiting future data** | `engine.log_forecast`; the current month's rows were already logged, so new metadata appears from the December fit |
| 3 | Fail-closed gate: every input contracted (bound to the screening run), integrity, calibration, coverage, cohort; one result for API, registry, report and transition | implemented, tested | `promotion_gate.py`; `test_missing_input_contract_fails_closed`, `test_stale_integrity_and_calibration_are_holds`, `test_registry_report_and_transition_share_one_decision` |
| 3 | Evidence and serving identity rechecked at transition; CAS preserved; evidence digest in `expected` | tested, live-verified (stale 409, round 1) | `test_promotion_requires_the_view_the_caller_reviewed` |
| 4 | Versioned policy: minimum effect, paired-sample minimum, horizon-length block bootstrap, alpha spent over attempts and candidates, insufficient ≠ failed, idempotent test records | implemented, tested | `config/ml_promotion_policy.json`; `test_complete_evidence_passes…_recorded_once`, `test_insufficient_pairs…`, `test_small_improvement_fails…` |
| 5 | Campaigns: frozen protocol/policy/universe, budgets, development vs final cohort, restricted development reads, logged access, closure and invalidation | implemented, tested | `campaigns.py`, `research_inputs.targets(purpose=…)`; `test_campaign_hides_its_final_cohort…`, `test_campaign_budgets…`. No campaign opened on live data (only a test one in an isolated route-test ledger) |
| 5 | Candidate stages exploratory / historically validated / awaiting prospective / finally evaluated / eligible / held | implemented, tested | `campaigns.candidate_stage`; candidate list API |
| 6 | Retraining triggers (labels, sustained drift with hysteresis, sustained deterioration), incidents instead of retraining on bad data, cooldown, daily cap, pause/resume, restart-safe, new generation only | implemented, tested, live-run | `retraining.py`; 5 tests; live `retrain_check` job: 0 active candidates to check |
| 7 | Matched comparison: base rate, logistic, boosting, engine bagged network, ± factor, same rows/origins/info/scaling/purge, CPU cost, exclusions, snapshot replay | implemented, tested, live-run | `comparison.py`; `test_matched_comparison_is_deterministic…`; live jobs below |
| 8 | Candidate decision report with requirements, explanation, next action, lineage, export, compare | implemented, tested, live-verified | `candidate_report.py`, `Decisions.tsx` |
| 9 | Data revision explorer | implemented, tested, live-verified | `Decisions.tsx::RevisionExplorer`, `/api/v1/ml/data/revisions`; no real revision exists yet to display |
| 10 | Memory budget enforcement | tested | `test_memory_budget_stops_the_job_and_records_why` (400 MB fixture vs 150 MB budget) |

### Real-data results, round 2 (all through the durable job queue)

* Discovery `af222d8e`: 144 new trials (456 identical trials skipped), 122 not supported, 17 not supported after
  multiplicity control, 5 insufficient. **None passed.** Ledger total: 744 evaluations, 0 shadow candidates, 0 forecasts.
  The run recorded no new receipts and no revisions: every series value was unchanged since 10:27 UTC.
* Matched comparison, recession_12m (333 months, development data): logistic Brier 0.1387 (0.5 CPU s), shallow
  boosting 0.1578, engine bagged network 0.1508 (84.9 CPU s), base rate 0.1657. The larger model is not better here.
* Matched comparison, unemployment_up_6m ± `ff:surprise24` (321 months): logistic 0.1548 → 0.1425 with the factor;
  boosting 0.1386 → 0.1436; bagged network 0.1431 → 0.1383. Development evidence only — this factor failed the
  multiplicity-corrected screen and is not a candidate.
* Retraining check: nothing to monitor. Artifact verify: 37 snapshots, 0 corrupt, 0 missing.
* **Production serving did not change.** No pointer exists; no promotion was attempted on real data.

### Verification run for round 2

* Backend offline suite (torch groups excluded): **2020 passed, 1 failed, 29 skipped**. The failure was a regression from
  this round: `test_ml_scaling.py` inserted into `ml_forecasts` positionally and broke on the three new columns. The
  test now names its columns (production code already did); `test_ml_scaling.py` + `test_ml_engine.py` re-run: 15 passed.
* Torch group (`MACRO_TEST_TORCH=1`, separate process as the Makefile requires): **68 passed**.
* Frontend: `tsc` clean; vitest **703 passed, 7 failed, 15 skipped** — the 7 failures are still all in
  `components/markets` (rechecked today, unchanged); ESLint: the same 3 `sort-imports` errors in
  `components/markets`; production build succeeded. ML frontend tests: Operations 5, Decisions 5, FactorDiscovery and
  the existing ML suites pass.
* Live browser (signed in, in-app browser, 2026-11-13 13:15–13:20 UTC) — **live-verified**:
  * Candidate decisions: 744 exploratory candidates listed with the frozen policy; filter and search; the
    `spx_vol3 × ts` unemployment report shows the failed screening requirement (adjusted p 0.576 after 48 trials),
    the six unreached requirements, lineage to run `c1da8ab0` and its job, historical vs (absent) prospective
    evidence and the next action; side-by-side comparison of two candidates.
  * Revision explorer: `cpi_yoy` 2026-09 shows its migrated first receipt (3.3530, received 10:27 UTC, release time
    unknown), "not yet received" for a cutoff before the archive saw it, the migration note and the 5 runs that used
    the version. The month list shows the real gap at 2025-11.
  * Matched comparison panel shows the recorded recession and unemployment comparisons with CPU cost; *Replay
    selected* queued `comparison_replay`, which reproduced every metric from the snapshot.
  * Retraining panel: pause and resume applied through the API and recorded as control events (left resumed).
  * Stale transitions from the signed-in session: wrong reviewed incumbent → 409; outdated native artifact → 409.
  * Promotion holds: no shadow candidate exists, so holds were checked through the candidate reports.

## Historical: Round 1 checklist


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
| 6 | Untouched final period | superseded by round 2 campaigns | historical months remain development evidence; campaigns restrict future months |
| 7 | Prospective forecasts before origin, immutable, matured-only scoring, revisions separate | implemented, tested (existing) | `factor_shadow.py`; no real forecast exists (no candidate qualified) |
| 7 | Retraining triggers | superseded by round 2 | see item 6 above |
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
* Round 1 is committed as `5027dfad`; `data/us_economic_data.csv` stays uncommitted by instruction.
