# Implementation prompt — Moriah Capital Partners macro forecasting

Act as the lead ML engineer working inside macro_research_platform. Deliver a reproducible analyst-facing pilot, a defensible model comparison and an evidence-based release decision. An analyst should be able to open the terminal before a release, see what the incumbent and challenger expect, inspect what was known at issuance, record a decision and revisit it after the first print. A functioning pilot with an inconclusive challenger is a valid outcome. Keep the incumbent serving through its existing controls.

## 1. Establish the starting point

Read docs/ML_RELEASE_ACCEPTANCE.md, docs/ML_OPERATIONS.md and api/ml/institutional/README.md, then trace the current scheduler, API, storage, inference and frontend call paths. Inspect the real ledger read-only. Record revision, enabled jobs, last successful run, active artifact, available vintages, eligible labels and unique forecast origins by task and horizon. Distinguish implemented, exercised with fixtures, replayed on historical vintages and prospectively observed. Reconcile the current state against the dated acceptance report. For each gap give evidence, owner role, dependency and acceptance check. Reuse working components. Implement the highest-priority vertical slice before moving to additional desks.

## 2. Pick a forecast somebody will use

Start with one next-release inflation second opinion. Prefer UK CPI for the UK macro desk if timestamped first prints and pre-release inputs are available. Otherwise choose the supported inflation series with the best verified coverage and explain the choice. Define geography, unit, seasonal adjustment, release convention, cutoff, target vintage and fallback. Forecast the first print when timestamped survey consensus is unavailable. Only call a quantity a consensus surprise when the consensus snapshot and calculation are verifiable. Inspect api/ml/release_opinion.py, which currently describes its target as a standardised surprise proxy. Keep its historical metrics distinguishable from metrics for a new target.

## 3. Close the data and evaluation loop

Trace every pilot feature to its raw source and allowed use. Record observation period, publication time, local receipt, revision ID, units, staleness and missingness. Use the existing bitemporal store. Replay a revised release, an outage and a late arrival through both training and serving. Check that a later revision cannot change an earlier issued forecast. Identify historical vendor vintages separately from prospectively captured receipts. If a source lacks the required timestamps, exclude it from that experiment and report lost coverage. Freeze preprocessing, input snapshot, labels, calendar, code, environment, seeds and artifact digest.

Pre-register the outcome, lead time, error measure, minimum useful gain and comparison rule before opening the final holdout. For a level forecast report MAE in the target's units, signed bias and error versus the last print, a simple autoregression, available timestamped consensus and the incumbent. For interval forecasts report empirical coverage AND width. For binary tasks use Brier score and calibration. Compare on identical forecast origins, list abstentions and report coverage across all eligible releases. Use expanding walk-forward with label availability and target-window purge; fit transforms and tune inside training windows. Keep a final untouched period. Show paired uncertainty using time blocks appropriate to dependence, cohort sizes and performance around regime changes. Mark small slices inconclusive. Inspect api/ml/institutional/validation.py for the distinction between symmetric research splits and deployment replay.

## 4. Make the neural network earn its complexity

Benchmark a regularised linear model and gradient-boosted trees against the incumbent and the existing TFT-style specialist/graph network. Use matched inputs and forecast origins, bounded tuning budgets and multiple neural seeds. Run ablations for the graph, specialist routing, auxiliary heads and continual updates. Report marginal change in error, calibration, coverage, training cost, memory and serving latency. Check that graph topology is frozen at origin and future decoder inputs were genuinely known. Track label counts separately by horizon and task. Test whether sharing tasks hurts the pilot. Never fill missing outcomes with model opinions. Record the cheapest model meeting the predeclared standard and give a retain, simplify or retire decision for each expensive component.

## 5. Integrate serving, learning and desk accountability

Issue immutable forecasts on schedule. Repeated jobs must resolve to the same issuance identity. Render issue time, horizon, units, model version, uncertainty, baseline, source age, evidence links and abstention reason on the existing desk page. Let the analyst record the pre-release view and eventual decision. After release, reconcile to the first print, score both forecasts and preserve later revisions separately. Enable read-only second opinions in other workflows only after documenting their own target, outcome availability and evaluation cohort. Inventory stock screens, valuations, options and transport inputs for rights, timing, coverage and incremental value before using them in training.

Keep retraining on a challenger copy. Use matured labels, bounded budgets, frozen evidence and recorded approval for promotion. Inspect api/ml/promotion_gate.py and config/ml_promotion_policy.json. Their factor gate uses paired binary losses; define a separate versioned policy for continuous release forecasts. Do not silently reuse binary thresholds or relax existing policies. Publish required evidence, actual evidence, next eligible date and reason for a hold. When a forecast informs a paper position, link it to the recorded decision and execution convention; score forecast accuracy separately from net P&L after trading costs. Retain the desk's existing execution authority.

## 6. Prove the product can be operated

Measure scheduled issuance success by cutoff, stale-input abstentions, served latency at p50/p95, batch duration, peak memory and cost per successful forecast under representative load. Declare pilot service objectives based on the desk deadline and measured baseline. Exercise loss of a provider, duplicate scheduling, worker restart, corrupt artifact, rollback and restore in isolation. Confirm role and data entitlements at the API and export boundaries. Name the operating owner, alert condition, fallback and recovery procedure. Use the existing operations drill where applicable. Propose new infrastructure only for a measured constraint.

## Deliverables and acceptance

Produce working changes through the normal API and UI, reproducible experiment commands, a versioned model card and a compact release report. Demonstrate one real historical release end to end with timestamps and IDs, plus prospective issuance if a scheduled opportunity actually occurs. Include a comparison table with model, target, evaluation period, origin count, coverage, metric, uncertainty, latency and cost. Run relevant backend, Torch, frontend and recovery checks and report skips. State separately whether the workflow is ready for desk shadow use, whether a challenger qualifies for serving and whether trading value has been demonstrated. Identify the exact missing observations and how they will accrue. Never turn historical replays into prospective evidence.

## Research references

- St. Louis Fed, real-time periods and vintages: https://fred.stlouisfed.org/docs/api/fred/realtime_period.html
- Google, Rules of Machine Learning, especially serving features and training-serving skew: https://developers.google.com/machine-learning/guides/rules-of-ml
- Grinsztajn et al., tree and deep-learning comparisons on medium-sized tabular datasets: https://arxiv.org/abs/2207.08815
- MLflow, model version lineage and deployment aliases as a registry benchmark: https://mlflow.org/docs/latest/ml/model-registry/
- QuantConnect, execution reality models for translating decisions into paper performance: https://www.quantconnect.com/docs/v2/writing-algorithms/reality-modeling/key-concepts
