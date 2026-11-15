# Quant background jobs — worker model

Module: `api/quant/jobs.py`. Table: `quant_jobs` in the app database (additive migration; old rows keep NULL).
Used by Code Lab server runs, real-LEAN backtests / optimisations and options-research stages.

## Supported model

* **Execution stays in the process that accepted the job.** A job is an in-process callable on a 2-thread pool;
  it is never handed to another process. Several API processes may share the database: each runs only its own jobs.
* **Durable acceptance.** The row is inserted, with the per-user limit checked in the same `BEGIN IMMEDIATE`
  transaction, before the API answers. If the insert fails the API returns **503** and nothing runs.
* **Leases.** Each process has a worker id (`host:pid:random`). A heartbeat thread (every 5 s) renews the 45 s lease
  of each job it owns. Only jobs whose lease has expired are marked `interrupted`; a starting process no longer
  interrupts another process's healthy jobs.
* **Cancellation.** `DELETE …/jobs/{id}` stores `cancel_requested`. A queued job is cancelled at once; a running one
  is stopped by its worker at the next heartbeat (immediately in the same process), which records `cancel_ack`. The
  response says `accepted` / `acknowledged`. The final write is fenced (`WHERE worker = ? AND state = 'running'`) and
  a recorded cancel request always wins, so a cancelled job never ends as `done`.
* **No automatic re-runs.** Interrupted jobs keep their request (up to 600 kB) and are shown as resubmittable;
  `POST …/jobs/{id}/resubmit` runs them again only on explicit request and records `resubmitted_from`.
* **Duplicates.** A client `idempotency_key` per submission returns the existing job on a retried POST.
* **Limits.** Two queued + running jobs per user, counted in the database across processes (429 beyond).
* **Retention.** Finished rows are kept 7 days.

## Endpoints

`POST /api/v1/quant/code/jobs`, `POST /api/v1/quant/lean/jobs`, `POST /api/v1/quant/lean/optimize` (accept
`idempotency_key`), `GET /api/v1/quant/code/jobs` (run queue), `GET|DELETE /api/v1/quant/code/jobs/{id}`,
`POST /api/v1/quant/code/jobs/{id}/resubmit`.

## Limits of the model

A job whose process dies is not resumed; its partial work is lost and it must be resubmitted. The heartbeat cannot
renew leases while the database is locked for longer than the lease; such a job may then be marked interrupted by
another process, and its later result is discarded (the fenced write fails and is logged).

## Acceptance (isolated browser, 2026-11-15)

Real Code Lab sandbox jobs (Docker) on an isolated database: submission and progress; refresh and reattach; cancel →
acknowledged → `cancelled`, no result; cancel sent as the run finished → `cancelled`, no result; cancel after
`done` → refused, result kept; two concurrent submissions with one idempotency key → one job; failure → explicit
resubmit linked to the original; API process killed mid-run → after the 45 s lease, `interrupted` with "resubmit",
not re-run; a second account cannot read, cancel or resubmit another account's job (404 / not accepted).

Observed limitation: when the API process dies, a running Docker sandbox container keeps running until the strategy
finishes (it is removed on exit, memory / CPU capped, no network) and its result is discarded. The container name is
not stored with the job, so recovery cannot kill it; a wall-clock limit on the container would bound it.
