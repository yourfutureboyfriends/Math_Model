# ML research platform — architecture and operations

This is the operating guide for the research → evaluation → shadow → serving path. The factor-research
methodology is in `AUTONOMOUS_FACTOR_LAB.md`; the checklist with evidence is in `ML_IMPLEMENTATION_STATUS.md`.

## Components

| Piece | Module | Store (under `data/processed/factor_research/`) |
|---|---|---|
| Durable jobs and supervisor | `api/ml/jobs.py` | `jobs.sqlite` (jobs + append-only `job_events`), `job_logs/<id>.log`, `supervisor.json` |
| Research evidence | `api/ml/research_ledger.py` | `ledger.sqlite` (append-only events), `snapshots/<sha256>.json` |
| Data and label contracts | `api/ml/data_contracts.py` | `dataset_version` / `data_contract` ledger events, `receipts.sqlite` (receipts + revisions) |
| Discovery run | `api/ml/factor_discovery.py` | ledger events keyed by run id = job id |
| Independent evaluator | `api/ml/factor_evaluation.py` | runs in a subprocess on a hash-verified snapshot |
| Bounded research agent | `api/ml/factor_research_agent.py` | `agent_proposals`, `agent_recipes`, `task_suggestions` events |
| Shadow forecasts | `api/ml/factor_shadow.py` | `candidate`, `forecast`, `outcome`, `label_revision`, `shadow_score` events |
| Artifacts: storage, verify, retention, replay, lineage | `api/ml/artifacts.py` | `integrity_check`, `retention`, `replay` events |
| Factor serving adapter | `api/ml/factor_serving.py` | `serving.sqlite` (CAS pointer, append-only history, inference log) |
| Unified lifecycle | `api/ml/lifecycle.py` | `transition` / `hold` events |
| Forecast pairing contract | `api/ml/forecast_contract.py` | — (pure); policy in `config/ml_promotion_policy.json` |
| Authoritative promotion gate | `api/ml/promotion_gate.py` | `gate_decision`, `promotion_test` events |
| Research campaigns + access policy | `api/ml/campaigns.py` | `evaluation.sqlite` (campaigns, members, operations, disclosures, vault, alpha, ranks) + `campaign_*` audit events |
| Retraining triggers | `api/ml/retraining.py` | `retraining.sqlite` (streaks, pause), `retrain_trigger` / `retrain_control` events |
| Matched model comparison | `api/ml/comparison.py` | `comparison`, `comparison_replay` events + snapshot |
| Candidate decision reports | `api/ml/candidate_report.py` | — (reads the above) |
| HTTP API | `api/routers/ml_platform.py`, `api/routers/macro_extras.py` | — |
| UI | `frontend/src/components/ml/Operations.tsx`, `UnifiedRegistry.tsx`, `FactorDiscovery.tsx` | — |

Everything runs inside the existing FastAPI process plus one subprocess per job. There is no extra broker: SQLite
transactions (`BEGIN IMMEDIATE`) give atomic claims, and process sessions give clean cancellation.

## Job lifecycle

`queued → running → completed | failed | cancelled | interrupted`

* **Submit**: `POST /api/v1/ml/jobs {kind, config}` (role per kind) or the scheduler. A scheduled slot has an
  idempotency key (`factor_discovery:YYYY-MM`, `factor_shadow:YYYY-MM-DD`); a manual request identical to a queued or
  running job returns that job. Kinds and their configs are a fixed whitelist — no handler path comes from a caller.
* **Claim**: the supervisor thread in the API claims the oldest queued job in one transaction, respecting at most
  2 running jobs and one job per exclusive group (`research`, `replay`, `storage`).
* **Run**: `python -m api.ml.jobs run <id> <worker>` in a new session (its own process group) with `RLIMIT_CPU`,
  single-threaded BLAS and output to `job_logs/<id>.log`. The handler reports stages through `progress()`, which
  also raises when cancellation was requested.
* **Lease**: the supervisor renews a 45-second lease while the child lives. Writes are fenced by worker id, so a
  worker that lost its lease cannot settle a job someone else recovered.
* **Cancel**: queued → cancelled at once. Running → flag; the supervisor sends SIGTERM to the whole process group
  (the evaluator subprocess included), SIGKILL after 5 s, and records `cancelled` only after the process exits.
* **Timeout / memory**: the same group kill, recorded as `failed` with the reason. Memory is enforced by polling the
  resident size of the job and its children, because `RLIMIT_AS` is not enforceable on macOS.
* **Storage**: a job does not start when the research folder exceeds `ML_RESEARCH_STORAGE_QUOTA_BYTES` (default 4 GiB).
* **Restart recovery**: on start (and every tick) a running job whose lease expired has its process group killed and is
  requeued until `max_attempts` (2 for discovery and shadow), then marked `interrupted`. A graceful shutdown kills
  running children and releases their leases so the next start recovers them.
* **Idempotent evidence**: discovery uses the job id as its run id; a retried attempt reuses tasks already evaluated in
  that run and returns the recorded report if the run had finished. Code or environment changes between attempts are
  refused rather than mixed into one run.

## Receipts archive: migration and queries

`receipts.sqlite` is now schema 2. On first open the v1 tables are copied into the append-only `observations` table
(provenance `migrated_v1_first_receipt` / `migrated_v1_revision_incomplete`) and a `meta` row records the migration;
the v1 tables are kept unchanged. v1 compared every later value with the *first* receipt and keyed revisions by the
revised value, so migrated revision rows cannot show intermediate states or returns to earlier values; they are
labelled incomplete rather than reconstructed. The live database migrated 37,769 first receipts and 0 v1 revisions
on 2026-11-13. Back up `data/processed/factor_research/receipts.sqlite` before upgrading another installation; the
migration runs automatically and is idempotent. Check it with `data_contracts.migration_status()`.

Queries (`api/ml/data_contracts.py`): `first_observed(series)`, `as_known_at(series, cutoff)` (timezone-aware cutoff,
inclusive, ties resolved by ingestion order), `latest(series)`, `history(series, period)`. Provider release time
(`released_at`, e.g. FRED `last_updated`) is stored separately from local receipt time and is `unknown` when the
provider does not state it; it is never inferred.

## Promotion policy and campaigns

`config/ml_promotion_policy.json` (version `factor-promotion-v2`) holds the pairing window, statistical thresholds,
calibration/coverage limits, evidence freshness and retraining triggers. The gate records the policy digest with
every decision; a campaign freezes the version and digest it opened with. Publish a new version to change a value —
never edit thresholds to make a current candidate pass.

### Campaign states and the restricted-outcome boundary (round 3)

States: `open` → (register candidates) → `sealed` → `evaluating` → `sealed` (more evaluations allowed) or `disclosed`;
`open`/`sealed` → `closed` (no disclosure) or `invalidated` (exposed); `legacy` (round-2 campaign without frozen
definitions: history kept, evaluation refused — open a new campaign). Restrictive states: open, sealed, evaluating,
legacy. A month stays restricted while *any* restrictive campaign covers it.

* Opening freezes the complete policy, pairing rules, target contracts and horizons, evaluation protocol, research
  code digests, implementation digests of `campaigns.py`/`forecast_contract.py`/`promotion_gate.py`, budgets,
  universe, incumbent rule and final-cohort boundaries/stopping rule (`frozen_digest`). Final evaluation uses only the
  frozen copy and is **held** if the implementation digests changed — open a new campaign instead.
* Registration claims a slot in one transaction and binds the artifact's model digest; it is refused once the final
  cohort starts or after sealing. Sealing persists the fixed allocation (family α split evenly over members ×
  evaluations) and the serving incumbent.
* `POST …/evaluate {op_key}` reserves an evaluation (idempotent by key) after checking the stopping rule from
  forecasts and the calendar only, then queues `campaign_evaluation`. The worker claims the operation, marks it
  `read` (budget irrevocably spent) **before** reading the vault, computes outside any write lock and publishes only
  while it still owns the operation. Failure before `read` releases and refunds the reservation; after `read` the
  budget stays spent and `…/operations/{op_key}/resume` re-runs it (at most three tries).
* Shadow scoring collects every matured outcome; restricted ones go to the `vault` table, never the ledger, so every
  general path (aggregates, calibration, coverage, gate cohorts, reports, exports, retraining, maturity/efficiency
  views, native history/inputs APIs, which mask restricted months) cannot see them. Disclosure, closing or
  invalidation releases vaulted outcomes to the ledger with `released_from_vault` and the original observation time.
* Boundary: application controls only. Labels are public economic data; a privileged operator can read the database
  or the source directly.

Endpoints: `GET /api/v1/ml/campaigns[/{id}]`; `POST /api/v1/ml/campaigns`, `…/{id}/candidates {candidate_id}`,
`…/{id}/seal {expected_version}`, `…/{id}/evaluate {op_key}`, `…/{id}/operations/{op_key}/resume`,
`…/{id}/close|invalidate {reason, expected_version}` (pm/risk). Holds and stale actions return 409 with `Held:` /
`Stale:` prefixes. `GET /api/v1/ml/maturity`, `GET /api/v1/ml/efficiency` (any member).

### Statistical allocation

Promotion tests (outside campaigns) use a sequential summable allocation per hypothesis family
(`policy.hypothesis_family` + task, unchanged across policy versions): candidate rank k is persisted at enrollment,
attempt j is claimed in a transaction before the test runs, α_kj = α·(6/π²)²/(k²j²), Σ ≤ α. Previews (registry,
reports) never claim; identical statistical evidence (forecasts, outcomes, artifacts, statistical rules — not
operational checks) reuses its recorded result. State: `alpha` and `ranks` tables in `evaluation.sqlite`.

### Migrations (automatic, idempotent)

* `evaluation.sqlite` is created on first use; round-2 ledger campaigns are imported once as `legacy` (meta
  `legacy_import`). Nothing in the ledger is rewritten.
* `retraining.sqlite` gains `input_window`, `input_digest`, `outcome_window`, `outcome_digest` columns and an
  `observations` table (ALTER on first open).
* `ml_forecasts` gained `target_version`, `artifact`, `info_cutoff` in round 2; positional inserts must name columns.
* Policy `factor-promotion-v2` keeps every v1 threshold and replaces only the alpha accounting.

## Retraining

A daily `retrain_check` job (09:00 UTC, idempotent per day) measures every active shadow candidate's full input set
(task features and the factor value, by name against the frozen preprocessing; the factor's underlying sources for
data quality). Drift and deterioration streaks advance only when the evidence window (latest common input month /
latest matured outcome) advances; repeated polling of the same window does nothing, a changed digest for the same
window is recorded as a revision, an older window as out-of-order. A data-quality incident resets streaks and records
`investigate`. Retrain jobs recheck identity, retirement, pause, input quality, trigger validity and existing
generations at execution; failed/cancelled attempts free a bounded retry (`retrain:<id>:<gen>:try<n>`, n ≤ 3). Pause
and resume with `POST /api/v1/ml/retraining/pause|resume` (pm/risk). A retrain creates a new shadow generation only.

## Backup, restore and the operations drill

```bash
python -m api.ml.backup create                       # → data/backups/ml/<UTC stamp>/ (manifest + checksums)
python -m api.ml.backup verify  data/backups/ml/<stamp>
python -m api.ml.backup restore data/backups/ml/<stamp> /path/to/new/dir --dry-run
python -m api.ml.backup restore data/backups/ml/<stamp> /path/to/new/dir   # then post-restore check is printed
python -m api.ml.backup prune --keep 7 [--dry-run]
python scripts/ml_ops_drill.py --workdir /tmp/ml-drill                    # isolated end-to-end drill
```

A backup holds every research SQLite database (online-backup API, so a running writer cannot tear it), the verified
snapshots, the ML tables of the app database (`ml_forecasts`, `ml_promotions`, `ml_retrains` — never accounts,
sessions, portfolios or `.env`), the promotion policy, and a manifest with SHA-256, row counts, git revision and time.
Restore writes only into a new empty directory and refuses the live research root. To run the restored state, point an
API at it: `ML_RESEARCH_ROOT=<dir>/research DATABASE_URL=sqlite:////abs/path/app.db` (load `app_ml_tables.sqlite` into
that app database's ML tables), create its accounts, start `uvicorn api.main:socket_app`. The drill does exactly this
in a scratch directory with SYNTHETIC evidence and disposable accounts.

Isolation switches: an absolute sqlite `DATABASE_URL` now also selects the accounts database; `ML_RESEARCH_ROOT`
selects the research root; `MACRO_NO_BACKGROUND=1` with `ML_JOB_SUPERVISOR=1` runs only the job supervisor, without
schedule reconciliation (add `ML_SCHEDULES=1` to include it; `ML_SCHEDULES=0` turns it off anywhere).

## Operational status, schedules and incidents (`api/ml/operations.py`, `config/ml_operations.json`)

**Unified status** (`GET /api/v1/ml/ops/status`, ML → Jobs & health → *Operational status*): one row per component —
API, job worker, queue, each schedule, AI provider, dataset freshness, artifact verification, factor serving, storage,
backups, retraining — each `healthy`, `degraded`, `unavailable`, `waiting_for_data` or `paused`, with the detail and a
link to its evidence. Only essential components (API, worker, queue, data, artifacts, storage) can make the overall
state `unavailable`; an optional provider can at most degrade it.

**Schedules** (UTC; slot identity persisted in `operations.sqlite`; reconciled by the job supervisor about once a
minute; the APScheduler triggers in `api/main.py` use the same idempotency keys, so the two paths never double-submit):

| Schedule | Kind | Due (UTC) | Catch-up window | Retries |
|---|---|---|---|---|
| Monthly factor discovery | `factor_discovery` | 3rd, 07:30 | 72 h | 1 |
| Daily shadow update | `factor_shadow` | 08:30 | 12 h | 2 |
| Daily retraining check | `retrain_check` | 09:00 | 12 h | 2 |
| Daily receipt collection | `data_receipts` | 06:45 | 18 h | 2 |
| Daily ML backup | `ml_backup` | 03:45 | 20 h | 2 |
| Weekly artifact verification | `artifact_verify` | Sunday 04:15 | 72 h | 1 |

Only the latest due slot of each schedule is considered. Inside its window and not yet submitted → submitted (labelled
*catch-up* when late). Outside the window → recorded **missed** and never run late (a past research slot is not
re-executed on today's data). A failed slot is retried after `backoff × attempts` minutes, each retry its own key
(`<slot>:retryN`), until the limit (`retry_limit`). Restarting the API re-reads persisted slots and jobs, so a slot is
never submitted twice. History: ML → Jobs & health → *Schedules*, or `GET /api/v1/ml/ops/schedules`.

Receipt collection runs after its inputs are refreshed: while a provider-supervisor source it reads (`ri_ml_fred`,
`ri_ml_market`, `ri_ml_context`, `ri_ml_text`, `ri_ml_extended`) is due or refreshing, the slot is held
(`waiting_for_inputs`, nothing recorded) and submitted on a later tick. A source in failure backoff is not waited for,
a crashed refresh stops counting after its timeout, and the hold never extends into the last hour of the window.

**Incidents** (in-app only; nothing is sent outside the application): derived from recorded evidence — provider
failures, missing/stale/failing data contracts, a job kind failing ≥ 3 times in 24 h, artifact corruption or overdue
verification, serving fallback above the configured rate, storage near quota, overdue backup, missed schedules. One
stable key per condition: repeated detection refreshes `last_seen` and evidence; a cleared condition is resolved
automatically (`auto_resolved`); a recurrence reopens it with an incremented count. pm/risk can acknowledge or resolve
(`POST /api/v1/ml/ops/incidents/{key}/{acknowledge|resolve}`, `{note}`; 409 when already resolved, 404 unknown key).
`incident_events` is append-only (SQLite trigger).

**Reliability** (`GET /api/v1/ml/ops/reliability`): scheduled success rate, queue delay p50/p95, job duration,
recovered jobs, provider availability, inference fallback rate and verified backups, with the observation period and
the targets in `config/ml_operations.json`. Judged only after `minimum_observation_days` (30) and
`minimum_scheduled_runs` (20); shorter windows are reported as insufficient evidence.

**Configuration** (`config/ml_operations.json`, version `ml-operations-v1`): thresholds `data_stale_days` 3,
`worker_failures_24h` 3, `verification_max_age_days` 8, `max_fallback_rate` 0.2, `storage_warning_share` 0.8,
`backup_max_age_hours` 36, `backup_keep` 7, plus the reliability targets. Status and incidents use the same values.

**Task data readiness** (`GET /api/v1/ml/data/readiness`, ML → Data contracts): per task, whether its inputs support
development, shadow forecasting and production, with the blocking input, reason and action at each level (a level
also inherits the blockers of the levels below it). Production requires 24 months of recorded vintages for
revised-and-lagged inputs; history before the archive first received a value is revised data and is never counted.
The daily `data_receipts` job records receipts and revisions independently of research runs (a retried attempt reuses
its contract).

## Native task models: fitted in the background worker (stabilisation pass)

The six native task models (`api/ml/engine.py`) are fitted **only** by the durable `native_fit` job, in its own process
(`python -m api.ml.jobs run …`), at lower CPU priority (`nice 10`), with a 1-hour timeout, a 1-hour CPU budget, a 4 GB
memory limit, at most 2 attempts and its own exclusive queue group (one fit at a time). The API never fits: page reads,
the task list, the desk, the assistant and promotion all read the last published result.

* **One path in.** A page opening a task, the post-restart warm-up (60 s after start), the 07:00 UTC daily trigger and
  an operator refresh (Jobs & health → *Refit task models*, or `POST /api/v1/ml/tasks/refresh`, pm/quant) all call
  `engine.ensure_fit`, which reuses a queued or running fit instead of starting another. Automatic triggers queue at most
  one fit per month and definition version, so a failed fit is retried by the job's own attempt limit, the next daily
  trigger or an operator — never by page reads.
* **Publication.** Each task's result is published atomically (`api/ml/native_results.py`): content-addressed payload,
  then a pointer swap in one transaction. A worker whose job was submitted earlier than the published result's job is
  rejected (`publications` table, append-only), so a failed, cancelled or superseded worker never overwrites a newer
  result. A cancelled or failed fit leaves the previous result serving.
* **States shown in the ML area.** *fresh* (fitted this UTC month), *stale* (an earlier month's compatible result,
  served and labelled while a refit is pending), *queued / running* (with stage), *failed* (with the error), *no result*,
  and *definitions changed* — a result fitted under different task, target, feature or model code is never served.
* **Provenance.** Every result carries the fit month, information cutoff, job id, training time and the issue time of
  the forecasts that fit logged (`forecast_issue`). Forecast rows are first-write-wins; reading a result never logs one.
* **Promotion** reads the published result and requires this month's fit; a promotion or demotion takes effect on
  the served signal immediately, without a refit. The gate and the human approval are unchanged.

## Everyday operation (local machine)

| To… | Do this |
|---|---|
| Start everything | `python3 scripts/dev_local.py` (API on :8000, UI on :5173). Published model results are served as soon as the API is up; any refit runs in the background. |
| Confirm the worker is active | ML → Jobs & health → *Operational status*: “Job worker: healthy” with a recent heartbeat (or `GET /api/v1/ml/ops/status`). |
| See whether training is running | The task list in the ML sidebar says *training… / queued*; the task header says *stale fit · refit running* when an older result is being served; Jobs & health lists the `native_fit` job with its stage (“fitting oil_up_3m”) and log. |
| Inspect stale-data and failed-job incidents | Jobs & health → *Incidents*: `data_stale`, `contract:<series>`, `worker_failing:<kind>` and missed schedules, each with evidence and a suggested action; acknowledge or resolve (pm/risk). |
| Check backups | Jobs & health → *Backups* (daily 03:45 UTC job, verified, newest 7 kept) or `python -m api.ml.backup verify data/backups/ml/<stamp>`. |
| Review upcoming forecast maturity | Candidate decisions → *Forecast maturity calendar*, including prospective reference forecasts, their issue deadline and whether each is eligible evidence. |

**Sleep and shutdown.** A local application runs jobs only while the computer is awake and the API is running.
Nothing runs while the machine sleeps. On the next start the supervisor reconciles each schedule's most recent slot:
inside its catch-up window it is run once (labelled *catch-up*); outside it is recorded as *missed* and not run late
(a past research slot is never re-executed on today's data). Verified on 2026-11-13: four same-day slots were caught
up, two older ones recorded as missed. Native task models are refitted on start only if a result is not fresh.
Prospective reference forecasts are eligible only if issued within 7 days of the start of their target month, so a
machine that is off for the first week of a month loses that month's eligible reference forecast; the late one is still
recorded and listed as ineligible.

## Starting the system locally

```bash
cd macro_research_platform
python3 scripts/dev_local.py            # API (api.main:socket_app) on 127.0.0.1:8000, then Vite on 5173
python3 scripts/dev_local.py --restart  # replaces only this project's own listeners
```

The script refuses to start on an occupied port, waits for `/api/health`, logs to `logs/dev-api.log` and
`logs/dev-ui.log`, and stops both on Ctrl+C. The earlier "backend keeps stopping" symptom was a duplicate launch on an
occupied port (see `AUTONOMOUS_FACTOR_LAB.md`); with durable jobs, a duplicate API process can no longer run the same
research job twice, because claims are atomic in `jobs.sqlite`.

The Claude desktop preview uses `.claude/launch.json` (`backend`, `frontend`); it runs the same `socket_app`.

## Operating it

* **Health**: ML → Jobs & health, or `GET /api/v1/ml/ops/health`: worker heartbeat, queue counts and oldest wait,
  recent failures, storage against quota, provider failures and last success, dataset quality from the latest data
  contract, latest artifact integrity check, serving pointers, inference fallbacks and latency, research task failures.
* **Schedules**: see *Operational status, schedules and incidents* below. Every schedule only *submits* jobs; the
  supervisor executes them on the same path as manual jobs.
* **Integrity**: run *Verify artifacts* after copying or restoring the research folder. Corrupt or missing referenced
  snapshots are reported, never repaired silently.
* **Retention**: run *Retention dry run* first. Applying it (`{"kind":"artifact_retention","config":{"apply":true}}`,
  pm/risk) deletes only snapshots no ledger event or serving record references and older than the threshold.
* **Replay**: Experiments & forecasts → a run → *Replay from snapshots* re-evaluates the recorded batches and reports
  any difference, noting when evaluator code changed since the run. Current data is never substituted.
* **Serving**: a discovered factor serves only through `lifecycle.transition(..., 'promote', expected=...)` →
  `factor_serving.promote`, which re-checks every gate and compare-and-swaps the pointer. Every engine result passes
  through `factor_serving.overlay`; when the bundle cannot serve (stale or missing input, integrity failure) the
  previous serving model answers and the fallback reason is logged. Roll back from the registry; rollback restores the
  previous verified artifact or the native incumbent.
* **Stopping**: Ctrl+C in the `dev_local.py` terminal (or stop the preview). Running jobs are released and resume as a
  retry on the next start.

## Production guidance

* Run one API process per research folder. Multiple processes are safe for claims, but each runs a supervisor; set
  `ML_JOB_SUPERVISOR=0` on all but one if you scale out the web tier.
* Back up `data/processed/factor_research/` as a unit (SQLite WAL files included) while no job is running, or with
  `sqlite3 .backup`. The ledger and receipts are append-only; restoring an older copy loses evidence.
* Keep provider credentials in `.env` only. Job logs contain handler output, never request headers or keys; the AI
  provider receives only series names, recipe names and evaluation instructions.
* Watch `ops/health`: a worker with no heartbeat, queued jobs older than an hour, storage above 80 % of quota, any
  `interrupted` job, or serving fallbacks are the signals to act on.

## API summary

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/api/v1/ml/jobs?limit&state&kind` | any member | job history + health |
| GET | `/api/v1/ml/jobs/{id}` | any member | one job with its event timeline |
| GET | `/api/v1/ml/jobs/{id}/log?lines` | any member | tail of the worker output |
| POST | `/api/v1/ml/jobs` | per kind | submit `{kind, config}`; returns `{created, job, reason}` |
| POST | `/api/v1/ml/jobs/{id}/cancel` | owner or pm/risk | `{decision: applied|requested|rejected}` |
| GET | `/api/v1/ml/ops/health` | any member | operations health |
| GET | `/api/v1/ml/data/catalogue` | any member | data contracts, receipts, revisions |
| GET | `/api/v1/ml/data/targets` | any member | label contracts |
| GET | `/api/v1/ml/experiments` | any member | runs with code revision, environment, outcome |
| GET | `/api/v1/ml/experiments/{run_id}` | any member | lineage, every evaluation, skipped duplicates, replays |
| GET | `/api/v1/ml/artifacts/storage` | any member | storage and retention plan |
| GET | `/api/v1/ml/forecasts` | any member | shadow forecasts, maturity, outcomes, abstentions, revisions |
| GET | `/api/v1/ml/research/hypotheses` | any member | hypotheses, recipes, task suggestions, provider failures |
| GET | `/api/v1/ml/serving` | any member | serving pointers, history, inference log |
| GET | `/api/v1/ml/lifecycle` | any member | unified registry with `expected` state per record |
| POST | `/api/v1/ml/lifecycle/transition` | pm/risk | `{identity, action, note, expected}`; 409 when the reviewed state is stale |
| GET/POST | `/api/v1/ml/factor-discovery` | any / pm,quant | status; POST submits a discovery job |

| GET | `/api/v1/ml/candidates` | any member | screened recipes and shadow candidates with stage |
| GET | `/api/v1/ml/candidates/{id}` | any member | decision report: requirements, evidence, lineage, next action |
| GET | `/api/v1/ml/data/periods?series` | any member | observation months with event counts |
| GET | `/api/v1/ml/data/revisions?series&period&cutoff` | any member | first / as-known-at / latest / full history / usage |
| GET/POST | `/api/v1/ml/campaigns`, `/api/v1/ml/campaigns/{id}/{final-evaluate,close,invalidate}` | any / pm,risk | research campaigns |
| GET/POST | `/api/v1/ml/retraining`, `/api/v1/ml/retraining/{pause,resume}` | any / pm,risk | retraining state and control |
| GET | `/api/v1/ml/comparisons` | any member | matched comparisons, excluded models |
| GET | `/api/v1/ml/promotion-policy` | any member | current policy, digest, exclusion reasons |
| GET | `/api/v1/ml/ops/status` | any member | unified component status with evidence links |
| GET | `/api/v1/ml/ops/schedules` | any member | schedules, slots, last success, next due, missed, history |
| GET | `/api/v1/ml/ops/incidents` | any member | evaluates conditions, returns open and recent incidents |
| POST | `/api/v1/ml/ops/incidents/{key}/{acknowledge,resolve}` | pm/risk | `{note}`; 409 when already resolved |
| GET | `/api/v1/ml/ops/reliability` | any member | measured reliability against targets, observation period |
| GET | `/api/v1/ml/data/readiness` | any member | per-task readiness for development, shadow, production |
| GET | `/api/v1/ml/backups` | any member | backups on disk and the restore command |
| POST | `/api/v1/ml/tasks/refresh` | pm/quant | refit every native task model (durable `native_fit` job; an active fit is returned) |
| POST | `/api/data/refresh` | signed-in member (not on a temporary password) | one data pipeline run at a time; a duplicate gets `refresh_already_running` |
| GET | `/api/data/refresh/status` | signed-in member | whether a refresh is running and how the last one ended (incl. error) |

Lifecycle transitions now accept `expected.evidence` (the gate evidence digest the reviewer saw); a different digest
at transition time is a 409.

Job kinds: `retrain_check` (pm, quant), `factor_retrain {candidate_id}` (pm, quant), `model_comparison {task, factor?}`
(pm, quant, risk), `comparison_replay {comparison_id}` (pm, quant, risk), `factor_discovery` (pm, quant), `factor_shadow` (pm, quant), `experiment_replay {run_id}` (pm, quant,
risk), `artifact_verify` (pm, quant, risk), `artifact_retention {apply, older_than_days}` (pm, risk), `data_receipts` (pm, quant), `native_fit {tasks}` (pm, quant; fits the native task models in a separate process and publishes atomically), `ml_backup {keep}` (pm, risk;
creates, verifies, prunes to `backup_keep` and records a `backup` ledger event).
