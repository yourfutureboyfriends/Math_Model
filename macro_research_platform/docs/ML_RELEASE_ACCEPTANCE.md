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

## Historical acceptance records

Earlier same-day reports (Round 3: 2036 passed / 1 regression; markets 7 failures and 3 lint errors) are superseded by
the results above.
