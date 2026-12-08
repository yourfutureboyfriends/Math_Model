# Autonomous factor lab

Knowledge scanner includes a factor lab with a Run discovery control (PM/quant roles). A monthly backend job runs on the third day at 07:30 in the scheduler's timezone, and a daily shadow update runs at 08:30. Restart the backend to load route and job changes.

## Starting the platform locally

Use `scripts/dev_local.py` from a normal Mac Terminal:

```bash
cd macro_research_platform
python3 scripts/dev_local.py            # refuses to start on an occupied port
python3 scripts/dev_local.py --restart  # replaces only this project's own listeners
```

It starts the API on 127.0.0.1:8000, waits for `/api/health`, then starts Vite on 5173, opens the UI, and stops both on Ctrl+C. Logs go to `logs/dev-api.log` and `logs/dev-ui.log`.

The script deliberately does not touch proxy settings. If `HTTPS_PROXY` points at a local proxy that is not listening, it stops and says so rather than silently bypassing a required proxy.

**Why the backend has kept stopping.** `logs/dev-api.log` records the failure mode directly:

```
ERROR: [Errno 48] error while attempting to bind on address ('127.0.0.1', 8000): address already in use
```

A second instance was started while one was already bound to 8000. uvicorn runs the whole FastAPI lifespan *before* binding the socket, so the doomed process first started APScheduler, the warm loops and the background collectors, then failed to bind and shut down — and its daemon threads kept issuing provider requests for some seconds afterwards. The symptom looks like "the backend stopped by itself"; the cause is a duplicate launch. `.backend.pid` is not cleaned up by that path, so it can name a process that no longer exists.

`dev_local.py` prevents this: it refuses to start when 8000 or 5173 is occupied, and `--restart` only replaces listeners whose working directory is this project, leaving anything else on those ports running.

## What the lab does

The lab creates 3-month changes, 6-month means, surprises standardized using the preceding 24 months, and adjacent-source standardized-surprise interactions. It uses available publication-lagged core, context, news and extended feature caches; it does not subscribe to additional vendors or treat raw quotes as historical inputs. Missing calendar months are not filled.

Up to 24 recipes per monthly deterministic batch are evaluated across the existing outcome definitions. Each annual expanding-window logistic model scales only its training sample and purges labels by the task's known-after interval. Candidate and baseline share the same observations. At least 96 evaluation months are required. Earlier and final 48-month Brier improvements are reported separately.

### Control for repeated searching

Screening 24 ideas and reporting the best one is upward biased, so a raw positive mean gain is not evidence. Each candidate's paired gain series gets a one-sided moving-block bootstrap p-value (12-month blocks, 1000 draws, fixed seed), and that p-value is Bonferroni-corrected for **every** trial searched for that task — including earlier monthly batches of the same idea space, counted from the ledger. A candidate is enrolled only when its earlier and recent gains are both positive *and* the corrected p-value is at most 0.05. The correction therefore tightens as the same idea space is re-scanned, which is the intended behaviour.

The evaluation protocol is versioned (`PROTOCOL`, currently `expanding-logistic-purged-v2`) and recorded with every trial, so a report states which rule produced it.

Results remain exploratory: overlapping targets and revised history prevent treating a surviving score as a confirmed improvement. The lab does not claim significance in the sense of a pre-registered test, does not modify production, and does not invent success metrics.

## Evidence lifecycle

Research writes append-only SQLite events with update/delete rejection triggers and content-addressed data/target snapshots under `data/processed/factor_research`. Every attempted trial is recorded before evaluation; failures are retained. Each `run_started` event digests all eight modules that can change the result — not just the three obvious ones — and records the protocol version, Python version, platform and the numpy/pandas/scikit-learn versions, so a run states what would have to be reproduced to repeat it. The latest JSON report is a convenience view, not the authoritative experiment record. Local administrators can still alter files: these controls are not external tamper-proof certification.

The duplicate check in `append` runs inside `BEGIN IMMEDIATE`, so two concurrent workers cannot both pass it and have one die on the UNIQUE constraint. A run that was started and never settled is reported by `GET /api/v1/ml/factor-discovery` as an interrupted run rather than being left looking in flight; nothing resumes it, and the last completed report remains authoritative.

## Prospective shadow forecasts

The fixed evaluator lives in `factor_evaluation.py`, separately from recipe generation, and runs in a subprocess against a hash-verified snapshot.

A surviving screening result enrolls a **separately identified** frozen variant. Its identity includes the input-to-target horizon, because the training and input timing differ from the screened historical model.

**The horizon is not one month, and cannot be.** Publication-lagged series trail the calendar: as of 2026-11 every task's newest complete feature month was 2026-09 or 2026-10. A model reading month *M* to predict month *M+1* would therefore always target a month that has already begun — issuing that forecast would be backdating. Enrollment measures the task's own feature lag and freezes `horizon = lag + 1`, so training rows and served forecasts use the identical offset and the origin is strictly in the future. If the archive later falls further behind than it was at enrollment, the frozen horizon no longer clears the calendar and the candidate **abstains** with that reason instead of backdating.

Logistic coefficients and preprocessing are frozen and hash checked before every inference; a mismatch raises rather than serving. Each forecast freezes its exact inputs, the month they came from, the horizon and the issue time, and is never replaced. Missing inputs or absolute standardized inputs above eight withhold a forecast; that threshold is a quality guard, not calibrated uncertainty.

Daily shadow updates issue each candidate's first available forecast for its next eligible origin and score only matured observed labels. Models are active for up to 12 months, with at most 24 active candidates per cycle. Changed target/recipe code stops incompatible inference. A retired candidate stops issuing new forecasts but its outstanding ones keep being scored as they mature; an expired candidate's immature origins short-circuit before paying for a label lookup.

Revised labels are detected rather than silently absorbed. The first eligible observed outcome is retained forever — every score derived from it keeps meaning what it said — and if the archive later disagrees, a separate `label_revision` event records both values. The revised value is part of that event's identity and nothing in its payload varies with the clock, so noticing the same revision on every subsequent cycle is a no-op rather than an immutability conflict, and a revision back to the scored value records nothing.

## Uncertainty

Calibration is split off from all fitted weights and scalers, with an outcome gap, and the conformal quantile is bound to the digest of the exact models it calibrates. Label sets are possible-outcome sets, **not** confidence intervals around a probability, and marginal coverage requires exchangeability that macro time series do not provide.

Calibration state is derived at read time, not stored, because the ledger is append-only and a stored status would freeze the judgement at enrollment: `insufficient` (no held-out quantile), `stale` (calibrated through a month more than 60 months old), `current`, or `unknown`.

Realized coverage is monitored on matured prospective origins and reported against the nominal rate. With fewer than 12 matured origins the module reports "too few matured origins to judge" rather than a verdict.

## Unified lifecycle

`GET /api/v1/ml/lifecycle` projects native, institutional and factor artifacts under one identity contract, with each record's effective stage, evidence references, realized coverage, calibration state, promotion blockers and the actions its owner permits.

`POST /api/v1/ml/lifecycle/transition` (pm or risk role) routes one transition to the adapter that actually owns serving:
- **native** — `api.ml.engine.promote` / `demote`, so the engine's own eligibility gate and its `approved_by` record are preserved rather than re-implemented.
- **institutional** — retirement of a non-serving challenger through `ModelRegistry.retire`. Promotion and rollback are a compare-and-swap on the champion pointer gated on paired prospective evidence the institutional pipeline produces; a request from here is **held** and names that owner, because driving the swap externally would bypass the gate. A serving champion cannot be retired.
- **factor** — retirement is recorded in the ledger (a serving factor must be rolled back first). Promotion goes through the serving adapter `api/ml/factor_serving.py`, which re-verifies the frozen bundle, re-checks every gate and compare-and-swaps the task's serving pointer; rollback restores the previous verified artifact or the native incumbent. See `ML_OPERATIONS.md`.

Every transition carries the state the operator reviewed (`expected`: incumbent identity, pointer version). If the serving model, pointer or native artifact changed meanwhile the request is rejected with HTTP 409 rather than acting on an unreviewed state. Native identities now name the trained artifact (training month plus a digest of the gated record, engine code and deep configuration) instead of a generic `v1`.

Before any of these, a factor promotion requires an attested paired cohort: at least 24 matured origins forecast by **both** the candidate and the model actually serving that task, with the candidate strictly better on Brier loss and coverage not below nominal. `incumbent_cohort()` resolves the real serving owner (native promotion pointer, else the institutional gate promotion, else the default champion) and returns `available: false` naming the missing piece instead of approximating it. An incumbent row counts only if it was logged no later than the month it forecasts — a month label alone is not proof the forecast was issued on time. Only the live model fingerprint is matched when the incumbent is a versioned deep/average model, so a row logged by an obsolete artifact cannot win the cohort by being newest. Every hold and every applied transition is append-only evidence recording who asked and what the gate decided.

The registry only offers an action the owner will actually honour. A task served by its default champion has no promotion behind it, so it offers neither retire nor rollback and says why; only a model with a live promotion row offers them.

Both UI surfaces read these endpoints: **ML → Registry** shows a "Unified lifecycle" panel beside the native registry, and **ML → Knowledge scanner** carries the same view collapsed inside the factor lab. Both are the same component, so they cannot drift.

## Forecast pairing, the promotion gate and campaigns (2026-11-13, round 2)

**One pairing contract** (`forecast_contract.py`) is used by the gate, the registry, campaigns and the UI. Two
forecasts are compared only for the same task, target-definition version, target month and prediction horizon, when
both were issued (timezone-aware) no later than 7 days after the target month starts, read no inputs labelled after
it, carry an artifact identity, and the outcome has matured. The earliest eligible forecast per month is kept. Every
other forecast is counted under a named reason. Native forecasts logged before 2026-11-13 lack target version and
artifact identity and are excluded as legacy; the native engine records both from its next monthly fit.

**One gate** (`promotion_gate.py`) fails closed: candidate active; frozen bundle verifies; screening bound to the
candidate; a current, passing, definition-compatible contract for *every* required input, bound to the screening
run's contract; a recent integrity check and a verifying input snapshot; current calibration; coverage judged on
enough matured origins; a paired incumbent cohort; and the versioned statistical policy — at least 24 paired months
with both outcomes represented, relative Brier gain ≥ 2 %, and a moving-block bootstrap lower bound above zero with
block length at least the outcome horizon and alpha spent across this candidate's attempts and the candidates tested
for the task (`alpha = 0.05 / candidates / (attempt·(attempt+1))`). Insufficient samples are reported as
insufficient and consume no allocation; an identical repeated request reuses its recorded test. The block sampler is
the institutional gate's (`institutional.registry._block_indices`); trading-return criteria from that gate do not
apply to these probability tasks and are not used.

**Campaigns** (`campaigns.py`, round 3): every month that existed before a campaign opened is development evidence. The
final cohort is target months from the month after opening. While a campaign is open, sealed or evaluating, its
cohort's outcomes are collected into a vault instead of the public ledger, so no research path — screening,
enrollment, scoring aggregates, calibration, coverage, the promotion gate, reports, rankings, exports, retraining or the
research agent (which only ever receives series and recipe names) — can see the labels or anything derived from them.
Only the final-evaluation job reads the vault, under the frozen definitions, after reserving budget, and every
disclosure is recorded. A cohort that has been disclosed or exposed is labelled so and is never called untouched.

**Error budget** (round 3): the earlier division of alpha by "candidates seen so far" did not bound the family error,
because early allocations were never revised downwards. The gate now uses a summable sequential allocation
α·(6/π²)²/(k²j²) over persisted candidate rank k and attempt j within a hypothesis family that does not reset when the
policy version changes, and campaigns use a fixed allocation split over sealed members and evaluations. Both are
bounds on allocated alpha; the block bootstrap itself remains approximate under dependence, and correct accounting
does not make an otherwise invalid test valid.

## Data source discovery

Each monthly batch searches one deterministic topic against FRED and admits at most three series. Admission requires monthly frequency, declared units, at least 20 years of usable history, interior gaps below 5% of the covered span, a non-constant series, and a newest value within four months of the research month.

Release timing is evidenced rather than assumed: the gap between a series' newest observation and the date FRED last published it is read from the search response, and the applied lag is the larger of that delay and a two-month floor. A delay beyond six months is rejected outright. Each admitted source records its units, seasonal adjustment, observation window, applied lag, observed publication delay, the FRED terms of use and its usage constraint. Rejections are recorded with a reason and detail.

Admitted series are **revised history shifted by a publication lag**, and are labelled as such. They are not point-in-time evidence: actual release and receipt vintages are not reconstructed.

## Bounded research agent

The configured AI provider can suggest up to six falsifiable hypotheses per monthly catalogue (up to 100 available recipes) and up to six factor recipes from a fixed grammar (`change`, `mean`, `surprise`, `spread`, `interaction` over one or two sources, windows of 3/6/12/24). Only source and recipe names plus evaluation instructions are sent — never numerical holdings or credentials.

Provider output is validated against a JSON schema and then against the catalogue: an unknown factor, a duplicate, a missing rationale, or an operation outside the grammar is rejected. Recipes are compiled by that grammar, never by `eval` or by executing model-authored code. The agent cannot change the evaluation policy, invent observed outcomes, promote a model, or read credentials. Validated proposals and recipes are persisted with the prompt digest and provider model. An unavailable provider falls back to deterministic selection, and a failed batch is not retried within the same monthly catalogue.

Research and shadow work run as durable jobs (`api/ml/jobs.py`): persisted, atomically claimed, leased, cancellable with their child processes, budgeted, and recovered after a restart. A retried discovery attempt resumes its own run id instead of duplicating evidence, and a trial identical to an earlier one (same recipe, inputs and labels) is skipped and recorded rather than re-counted. Multi-process file locking still prevents simultaneous research and shadow workers.

The evaluator (protocol `expanding-logistic-purged-v3`) chooses the L2 strength on a purged inner block of each training window, reports a base-rate reference, Brier, log loss, AUC, reliability bins with ECE, a 90% moving-block bootstrap interval for the mean gain, gains by decade and by outcome, and — for up to three candidates with positive earlier and recent gains — a matched comparison of base rate, logistic and shallow gradient boosting with and without the factor. Earlier batches evaluated under v2 still count toward the multiplicity correction.

## Reference forecasts and rejection diagnosis (operations round, 2026-11-13)

**Reference forecasts are independent of candidate qualification.** Each monthly native fit logs, besides its serving
models, a `base_rate` forecast (the training-sample positive share), with target version, artifact identity
(`reference:<task>:base_rate:<month>:n<rows>`) and information cutoff, first value per month frozen. These accumulate a
prospective benchmark record even while no discovered factor qualifies. They are rules, not candidates: `base_rate` is
outside the engine's promotable roster and cannot be promoted. The maturity calendar lists them with their estimated
maturity; native rows logged before 2026-11-13 lack pairing metadata and are counted as legacy, never used as evidence.

**Every held candidate gets a diagnosis** (candidate report → *Why it is held*): for each unmet requirement the
category (insufficient observations, poor predictive evidence, multiple-testing rejection, data-quality failure,
calibration failure, missing incumbent forecasts, incompatible forecast timing, restricted campaign evidence,
operational incompatibility), the evidence, the governing policy, the next action and whether time alone can resolve
it. A rejected hypothesis is never answered with "search more": a multiple-testing rejection points to a
pre-registered campaign on future data.

## Current state, honestly

See `ML_IMPLEMENTATION_STATUS.md` for the latest run. As of the 2026-11-12 run against the archived inputs available on this machine: 68 input series, 273 generated recipes, 24 tested per task, 144 evaluations across six tasks. **No candidate survived the multiplicity-corrected screen.** The strongest result had a raw bootstrap p-value of 0.012 and an adjusted p-value of 0.288 across 24 searched trials — exactly the kind of lucky winner the correction exists to catch. Consequently no shadow model was enrolled and no prospective forecast has been issued from real data.

That is the genuine result, not a failure to implement the path. The shadow, scoring, coverage and transition machinery is exercised by isolated tests using clearly identified synthetic fixtures, kept in `tmp_path` ledgers so they never mix with production evidence. Real prospective evidence requires a candidate that survives screening and then forecast horizons that elapse; neither can be accelerated.

Nothing here is a claim that the platform predicts better. A completed refit, a positive screening gain, or a larger network is not evidence of improved prediction — only later unseen outcomes can establish that.
