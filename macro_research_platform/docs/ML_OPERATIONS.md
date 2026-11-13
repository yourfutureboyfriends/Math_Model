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
* **Schedules** (UTC, APScheduler in `api/main.py`): discovery on the 3rd at 07:30, shadow update daily at 08:30. Both
  only *submit* jobs; the supervisor executes them on the same path as manual jobs.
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

Job kinds: `factor_discovery` (pm, quant), `factor_shadow` (pm, quant), `experiment_replay {run_id}` (pm, quant,
risk), `artifact_verify` (pm, quant, risk), `artifact_retention {apply, older_than_days}` (pm, risk).
