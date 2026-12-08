# ML platform v1 release acceptance — 2026-11-13

Code state tested: branch `fix/macro-os-repair`, base `5027dfad` plus the Round 2–3 and acceptance changes committed
together with this report (see `git log`). Every result below was produced on that code state unless marked.

## Verdict

**Accepted for local research use, with named limitations** (see the end). Software operation and operational recovery
are verified. Predictive improvement is **not** demonstrated: no discovered factor has passed screening, so no
candidate exists, nothing was promoted and production serving is unchanged.

## A. Software correctness and integration

| Check | Command | Result |
|---|---|---|
| Backend offline suite | `MACRO_TEST_OFFLINE=1 pytest api/tests --ignore=api/tests/integration --ignore=<4 torch files> -rfs` | **2041 passed, 29 skipped, 0 failed** (13 m 30 s). Skips: 28 network-marked (covered below), 1 data-dependent (`regime classification unavailable`) |
| Torch group (separate process, per Makefile) | `MACRO_TEST_OFFLINE=1 MACRO_TEST_TORCH=1 pytest <4 torch files>` | **68 passed** |
| Network suite (live data + LEAN Docker smoke) | `pytest api/tests … -m network -rs` | **15 passed**, 2055 deselected (14 m 23 s). Ran before the last backend fixes (auth DB override, job fixture, retraining/campaign fixes); those do not touch the network-marked paths |
| Live integration (read-only against the running API) | `MACRO_LIVE_BACKEND=1 pytest api/tests/integration tests/ -rfs` | **231 passed, 1 skipped**. Skip: signed-in data refresh needs `MACRO_TEST_USER`/`MACRO_TEST_PASSWORD` and starts a real refresh — **externally blocked** (no test credentials for the live server, by policy) |
| Frontend unit tests | `npx vitest run` | **730 passed / 730**, 106 files |
| TypeScript | `npx tsc --noEmit` | exit 0 |
| ESLint | `npx eslint src --quiet` | exit 0 (warnings only, `no-explicit-any`) |
| Production build | `npx vite build` | succeeded |
| Isolated operations drill | `python scripts/ml_ops_drill.py --workdir <scratch>` | **34 / 34 checks passed** (`drill_report.json`) |

### Defects fixed during acceptance

* Market shortcuts: `PORT` still aliased `STRESS`, which is another page's code (ambiguous navigation).
* `LiveMap`: a null 2D canvas context crashed the whole page; drawing is now skipped instead.
* Campaigns: a cancelled/crashed evaluation job kept holding the budget until a listing reconciled it; resume could
  start a second worker while the first was still live. Retraining: retry accounting mixed generation 1 with 10–19.
* Auth: the accounts database ignored an explicit `DATABASE_URL`, so an isolated instance would have shared live
  accounts. An absolute sqlite `DATABASE_URL` now selects the same file the rest of the app uses (default unchanged).
* `main.py`: `ML_JOB_SUPERVISOR=1` can run the job supervisor while `MACRO_NO_BACKGROUND=1` keeps other work off.
* Test fixture: the synthetic sleeper job counted ticks instead of wall time and overran its duration.
* Obsolete tests updated where behaviour had changed intentionally (ResearchDesk toggle, trackers needing a signed-in
  user, module-level request cache between tests, dashboard contract field names renamed in `a54b22f3`).

## B. Operational readiness (isolated drill, synthetic evidence)

The drill builds a scratch app database with disposable accounts (generated passwords) and a scratch research root
seeded with labelled SYNTHETIC evidence, then drives real API processes (`api.main:socket_app`) on spare ports:
readiness; anonymous 401, member read, role 403 on submit and on cancelling another owner's job, invalid input 400;
queued job executed by the supervisor; cancellation stops the worker and its grandchild process; stale lifecycle
transition → 409 with nothing recorded; **API SIGKILL with a running job** → orphan survives, restart, lease-expiry
recovery kills it, job retried and completed (≈98 s crash-to-completion including the 52 s job); graceful SIGTERM
shutdown (uvicorn re-raises the handled signal: status −15 with "Application shutdown complete"); port released;
consistent backup, verification, credential exclusion, restore into a fresh directory, refusal of a non-empty target;
a second API on the **restored** state served the campaign (state, restriction, consumed evaluation budget, frozen
definitions, allocation), serving pointer and rollback history, job history and ownership, ledger evidence counts; the
restored application verified its artifacts, detected a tampered snapshot, and a tampered backup failed verification.

Not drilled: serving fallback under a live pointer (covered by `test_ml_platform_upgrades.py`), memory-budget kill
(covered by `test_ml_jobs.py::test_memory_budget_stops_the_job_and_records_why`). The drill API starts APScheduler
even with `MACRO_NO_BACKGROUND=1`; jobs only fire at their scheduled times and fund jobs act on the scratch registry
(the live fund databases' timestamps were unchanged).

## Live browser verification (signed-in, admin, in-app browser, after an API restart onto the tested code)

ML tabs Overview, Jobs & health, Candidate decisions (+ maturity calendar), Campaigns, Data contracts (+ revision
explorer), Experiments & forecasts (efficiency, comparisons, retraining, runs), Registry, Knowledge scanner all
loaded with every ML request 200 and no client errors (the only 500 was `/api/v1/health/sources` during the restart).
Exercised: candidate task filter (400 → 120 rows), CSV export (header and filename checked), keyboard Enter opens a
report; retraining pause → paused, resume → active (both audited); registry stale transition → 409, nothing recorded;
invalid job config → 400; campaign registration of a non-shadow id → 400. Market pages: flight tracker (map canvas),
ship tracker, `STRESS` → Scenario stress lab, `PORT` → Portfolio risk. Only the admin role was used in the browser;
other roles are verified through real HTTP in the drill and route tests. Pages were populated by real operational
data; no synthetic fixture was written to the live ledger.

## C. Predictive performance evidence

Real data: 744 recorded factor evaluations across six tasks; none passed the multiplicity-corrected screen (best
adjusted p 0.288 at 24 trials). Matched development comparisons: regularized logistic is the strongest on recession
(Brier 0.139 vs bagged network 0.151 at ≈170× the CPU). No shadow candidate, no prospective forecast from a discovered
factor, no campaign evaluation, **no promotion; production serving unchanged**. This is a valid research result.

## Known limitations and external blockers

* Live signed-in data-refresh test: needs dedicated test credentials (not created on the live server by policy).
* Prospective evidence needs future outcomes; nothing can accelerate it.
* Native forecasts logged before 2026-11-13 lack pairing metadata.
* Application controls cannot stop a privileged operator reading public outcome data or the SQLite files.
* Evaluations of campaigns opened before a change to `campaigns.py`/`forecast_contract.py`/`promotion_gate.py` are held.
* The UI polls `/api/v1/desk/account` and `/api/v1/health/sources` every few seconds (observed; not yet optimised).

## Whole-application release acceptance — 2026-11-13 (ML regression)

ML regression on the final code: six native task results fresh and served after two API restarts without a refit
(compatibility now follows model definitions, `fa3ca436`); ops status, incidents, readiness and reference-forecast
eligibility unchanged; drill 34/34; Torch 68 passed; backend suite 2084 passed. Details and the non-ML acceptance:
`APP_IMPROVEMENT_REPORT.md` §6. No gate, policy, campaign or promotion was changed.

## Stabilisation pass — 2026-11-13 (after `6aa068f8`)

### 1. API slowdown: root cause and fix

**Root cause.** Native task results lived only in an in-memory dict (`engine._mem`). After every API restart the
APScheduler warm-up (`run_all`, 60 s after start) and the first page read (`engine.request` → a daemon thread) refitted
all six tasks *inside the API process*: pandas/numpy work holding the GIL and spawning numpy threads beside every
request (up to 804 % CPU in the API process). **Fix:** fits run only in the durable `native_fit` job (separate process,
nice 10, budgets, one at a time) and publish atomically to `native_results`; the API only reads. A second cost found
while measuring: each read opened SQLite connections that re-ran schema statements, queried the job queue several times
per task and re-hashed source files; schema setup now runs once per process, the compatibility key once per process,
pointer reads are cached until the results database changes, and the ops-health storage scan is reused for 5 minutes.

### 2. Responsiveness under a real fit (isolated instance)

Hardware: Intel i9-9980HK, 16 logical CPUs, 32 GB, macOS 15.8. `scripts/ml_load_probe.py`: isolated API on port 8030
(scratch app DB, disposable accounts, empty research root, offline providers, shared read-only input caches), 4
concurrent readers cycling five endpoints, 30 s idle baseline, then a real six-task fit triggered by a page read and
the start-up warm-up; CPU/RSS of the API and its children sampled each second. Target set before the after-run: p95 ≤
250 ms and max ≤ 1 s for health, task list, cached result and job status; ops health p95 ≤ 1.5 s; no errors; API CPU
max < 200 %.

| During the fit (ms) | Before p50 / p95 / max | After p50 / p95 / max | Target met |
|---|---|---|---|
| `/api/health` | 22 / 100 / 1092 | 14 / 53 / 234 | yes |
| `/api/v1/ml/tasks` (task list) | 26 / 108 / 1702 | 75 / 191 / 999 | yes |
| `/api/v1/ml/tasks/recession_12m` (cached result) | 37 / 128 / 883 | 74 / 171 / 995 | yes |
| `/api/v1/ml/jobs?limit=5` (job status) | 96 / 351 / 1671 | 78 / 254 / 852 | p95 missed by 4 ms |
| `/api/v1/ml/ops/health` | 287 / 1119 / 5841 | 185 / 544 / 3173 | yes |
| Requests / errors | 23 954 / 0 | 8 164 / 0 | yes |
| Fit duration (6 tasks) | 770 s (in the API) | 211 s (worker) | — |
| API CPU p50 / max | 149 % / 804 % | 164 % / 541 % (worker child up to 657 %) | max missed |

Reading: worst-case latencies fell 2–5× and fitting no longer runs in the API process; median task-list and result
latency rose (a database read replaced an in-memory dict) but stays well inside the target. The API-CPU target was
missed: the four readers polling continuously keep the API busy on their own (idle-phase API CPU p50 114–118 % in both
runs). A first after-run (before the read-path optimisation) missed the targets (task list max 7.1 s) and is kept in
the scratch reports. Live, after the change: with the fit running in the worker, the ML pages navigated normally; on a
warm restart the task list answered in 30–65 ms, the cached result in 43–65 ms and `ops/health` in 72–124 ms (it took
19.6 s on the earlier live restart, before the storage-scan reuse).

Isolated scenarios (`scripts/ml_fit_scenarios.py`): warm start serves published results at once with no fit queued;
6 concurrent operator refreshes → one job, analyst refresh 403; cancelling a running fit stops its worker and the last
valid result keeps serving; API SIGKILL during a six-task fit → on restart the orphaned worker is stopped, the job is
retried (attempt 2), completes once and its result is served. Failed fit: the first after-run hit a real handler bug
(job views carry ISO times) — the job failed visibly, the reason reached the task view, reads did not resubmit it;
fixed and covered by a test. Cold start (live): one `native_fit` job queued by the first read, six results published by
the worker, no forecast row added or rewritten (96 rows before and after; original issue times kept).

### 3. Sentiment gap (`sent_d6`): diagnosis

Traced provider → raw → monthly alignment → 6-month change → 1-month publication lag → cache → quality → readiness.
FRED `UMCSENT` has 887 monthly slots from 1952-11, of which **210 are `.` (missing at source)**: the Michigan survey was
quarterly (with early irregular gaps) before January 1978; FRED's pre-1978 companion `UMCSENT1` holds the same 92
quarterly values. After the 6-month change and lag, `sent_d6` has 665 values 1953-09 → 2026-09, **212 missing months, all
in 1953-10 → 1978-07** (62 in the 1950s, 81 in the 1960s, 69 in the 1970s; 5 of them are the 6-month warm-up at the 1978
switch) and **none since 1978-08** (578 contiguous months). Fetching, pagination, cache, date parsing, transform order and
lag were all correct. **No defect to fix; the gaps are genuine.** Nothing was filled, no threshold changed, no feature
removed. The quality record now carries a gap profile, and the readiness view explains the cause and the options (keep
blocked; a separately versioned specification using `sent_d6` from 1978-08 as a new candidate; a different sentiment
input). `spx_drawdown_6m` and `unemployment_up_6m` **remain blocked** for development, shadow and production. No dataset
or transformation version changed, so no cache needed invalidating.

### 4. Reference forecast integrity

The pairing contract makes a forecast for target month M eligible only if issued within 7 days of the start of M. All
6 reference (base-rate) rows recorded so far were issued on 2026-11-13 for origin 2026-11 (deadline 2026-11-08) and are
**ineligible (`issued_after_deadline`)**. They are preserved unchanged and now listed with the deadline and reason (the
maturity calendar previously labelled them "metadata complete"). Issue times are the first logging time and are never
rewritten (first write wins; a refit later in the month cannot change them); reading a cached result logs nothing;
the worker logs at its real run time, so a delayed or retried fit cannot backdate. Scoring uses only labels older than
the task's answer delay. The 90 earlier native rows lack metadata and stay excluded. The first eligible reference cohort
can only be 2026-12, and only if a fit runs between 1 and 8 December. Published results now also record horizon, target
interval and maturity.

### 5. Signed-in refresh (isolated)

`api/tests/test_data_refresh_isolated.py` drives `POST /api/data/refresh` through the real authentication middleware
with disposable accounts (generated passwords), a controlled provider fixture and a scratch copy of the CSV: anonymous
401, temporary-password account 403, signed-in refresh runs once with its outcome in `GET /api/data/refresh/status`,
a concurrent duplicate is answered `refresh_already_running` (previously every request started another pipeline run),
a provider failure is visible with its error and releases the guard. The live CSV, live accounts and live research data
were checked unchanged. **This is isolated authenticated coverage, not verification against live external providers**;
the live signed-in test remains skipped without dedicated test credentials.

### 6. Results

| Check | Result |
|---|---|
| Backend offline suite | **2082 passed, 29 skipped, 0 failed** (20 m 03 s) |
| Torch group | **68 passed** |
| Frontend | vitest **736 / 736**, tsc 0, eslint 0, production build ok |
| New tests | `test_ml_native_fit.py` (15), `test_ml_data_gaps.py` (3), `test_data_refresh_isolated.py` (5), `SignalBoard.test.tsx` (+2); updated `test_ml_engine.py`, `test_ml_sections.py` |
| Isolated operations drill | **34 / 34** |
| Live integration (read-only, restarted API on this code) | **231 passed, 1 skipped** (live signed-in refresh: needs test credentials) |

Not changed: task definitions, evaluation rules, statistical gates, reliability observation requirements, production
approval controls. No predictive improvement is claimed; nothing was promoted.

**Remaining limitations.** Any edit to the model or feature code marks every published result incompatible until the
next fit (by design: nothing incompatible is served; a refit takes about 3–4 minutes). Reliability evidence is still
under the 30-day/20-run requirement. The live signed-in provider refresh still needs dedicated test credentials. API
CPU stays high under continuous polling, from request handling rather than fitting.

## Operations round re-acceptance — 2026-11-13 (after `567d55cc`)

Code state: the operations-round commits that follow `567d55cc` (operations module, data/prospective, UI/docs).

| Check | Result |
|---|---|
| Backend offline suite | **2059 passed, 29 skipped, 0 failed** (23 m 43 s; +18 new tests) |
| Live integration (read-only, restarted API on this code) | **231 passed, 1 skipped** (same external blocker: signed-in refresh needs test credentials) |
| Frontend | vitest **734 / 734** (107 files), tsc 0, eslint 0, production build ok |
| Isolated operations drill | **34 / 34** (schedules stay off under `MACRO_NO_BACKGROUND=1`) |
| Torch / network groups | not rerun: no torch or network-marked code changed since `567d55cc` (68 and 15 passed there) |

Live, signed in as admin after restarting the API: Operational status, schedules, incidents (one acknowledged in the
browser: `schedule_missed:artifact_verify`), reliability, backups, data readiness, candidate diagnosis and reference
forecasts all rendered from real operational records; all new endpoints 200. The first reconciliation caught up four
of today's slots (shadow update, retraining check, receipt collection, backup — all completed; the backup verified),
and recorded the 2026-11 discovery slot and the 2026-W45 verification slot as **missed** without running them late.

Real-data findings: four tasks support development and shadow use; `spx_drawdown_6m` and `unemployment_up_6m` are
blocked by `sent_d6` (24 % interior gaps); no task supports production yet, because revised-and-lagged inputs have
0 months of recorded vintages (receipt collection now runs daily). The first prospective reference forecast with full
pairing metadata was recorded (`recession_12m`, base rate, 2026-11, estimated maturity 2028-11).

Operational reliability: observation period **0.29 days, 4 scheduled runs — insufficient** (targets need 30 days and
20 runs). Predictive performance: unchanged — **no candidate qualified, nothing promoted, serving unchanged**.

Observed, not fixed: while the native engine refits in the API process after a restart, other requests slow sharply
(`/ml/ops/health` up to 26 s) from in-process CPU contention; the dev proxy answered one `/ml/tasks` call with 500
during that window (the API itself logged no error).

## Historical acceptance records

Earlier same-day reports (Round 3: 2036 passed / 1 regression; markets 7 failures and 3 lint errors) are superseded by
the results above.
