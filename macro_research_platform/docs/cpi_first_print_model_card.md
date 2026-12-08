# US CPI first-print pilot · cpi-ridge-ar3-v1

**Release decision, 2 December 2026.** Enable the forecast for shadow research on the Macro Event Dataset page. The continuous-target policy requires prospective first-print outcomes before eligibility for human review. The pilot does not publish an order or use a consensus-surprise label.

**Target and availability.** US headline CPI, seasonally adjusted month-on-month percent change computed from CPIAUCSL levels in the first release vintage. It can differ from a rounded headline press figure. The existing event builder supplies US vintage history. The pilot uses the preceding three original monthly prints, requires consecutive input periods, and trains ridge with a fixed unit penalty and an unpenalised intercept. At least 36 eligible training pairs are required. Historical replay uses release dates. The ledger records actual local issuance time only for prospective runs.

**Replay.** Cached event dataset c4b88fa10485f183 has 142 CPI prints. There were 100 eligible expanding-window forecasts. The latest 24 eligible origins cover July 2024 through October 2026. These are historical comparisons with gaps. The benchmark uses the same three inputs and target for every method. The existing MacroTFT implementation was fitted as a one-domain, one-node, one-horizon regression model, with eight hidden units and twelve full-batch Adam steps. These experiments do not measure the incremental value of a multi-source graph, specialist routing or continual updates. No matched timestamped house or survey consensus series was established.

| Model | Mean absolute error (pp) | Signed bias (pp) |
| --- | ---: | ---: |
| Last first print | 0.22379 | -0.02276 |
| Ridge AR(3) | 0.16461 | -0.02755 |
| Gradient boosting | 0.18587 | -0.02231 |
| MacroTFT seed 7 | 0.18030 | +0.06112 |
| MacroTFT seed 23 | 0.16471 | -0.02286 |

The historical interval takes the 90th percentile absolute error of the prior 24 eligible forecasts. It covered 20 of 24 latest outcomes with mean full width 0.58614 percentage points. For the October 2026 reference month, the latest input release was 14 October. The ridge replay estimated 0.40049%; the first-vintage calculation on 10 November was 0.3503%. This was reconstructed retrospectively.

**Operations.** With the application scheduler running, job us_cpi_first_print checks daily at 06:40 in its scheduler timezone. The issue window is one to three calendar days after the previous release in New York, inside the target reference month. Missed windows stay missing. Each issue stores model-code and input-snapshot hashes, baseline, estimate and historical error radius. The first eligible subsequent first-vintage observation settles it once. Research can inspect the latest issuance and score through the events summary API. Authorised desk members may record one immutable house view and action per fund, analyst and issuance before the reference month ends. The model approval decision remains with the desk.

**Promotion policy cpi-mae-v1.** One fixed review uses the first 36 scored reference months, requiring consecutive periods. The fifth percentile of 5,000 paired circular block-bootstrap mean MAE improvements over last print (three-month blocks) must exceed 0.02 percentage points. These are pilot policy choices. Incomplete coverage requires review. Eligibility only opens human review. No past replay contributes to the count.

**Reproduction.** From macro_research_platform run `../.venv/bin/python -m scripts.benchmark_inflation_pilot`. Inspect the printed dataset hash before comparing a new run. Use `MACRO_TEST_OFFLINE=1 ../.venv/bin/python -m pytest api/tests/test_inflation_pilot.py api/tests/test_terminal_learning.py` for focused checks. The paired benchmark took 13.1 seconds locally. A second run on dataset 7f0e78f1cecee0da produced the same five scores. Median CPU refit plus prediction took 27 ms for boosting and 240–301 ms for MacroTFT in that run. The repository ledger inspected at implementation had 888 evaluation records and no CPI pilot issues. Target hardware, concurrent service latency, infrastructure costs, multi-desk P&L attribution and live operational recovery remain unverified.

## Four-source challenger follow-up

Run `../.venv/bin/python -m scripts.benchmark_cpi_domains` from the platform root. The cohort contains 24 matched releases. Each of three monthly tokens contains the latest available headline CPI, core CPI, unemployment and payroll first prints through the corresponding CPI release date. Inputs older than 62 days cause abstention. The forecast is issued after the cutoff date. Historical vendor dates reconstruct availability; local receipt times are unavailable for these retrospective rows.

Scaling and graph construction use training examples only. All neural configurations use 12 initial optimisation steps. The graph connects series using training-window absolute correlations. Self edges remove cross-series propagation, while the dense-routing run activates all four experts. The continual variant freezes its first scaler and topology and updates on new matured labels with a bounded replay window. Its warm-start and update budget differ from a full refit, so its comparison measures that combined training policy.

| Configuration | Seed 7 MAE, pp | Seed 23 MAE, pp |
| --- | ---: | ---: |
| Standardised headline only | 0.16567 | 0.18033 |
| Four release series, self edges | 0.20397 | 0.19037 |
| Cross-series graph, top-two routing | 0.21463 | 0.16653 |
| Cross-series graph, all four experts | 0.21563 | 0.16465 |
| Continual updates | 0.18484 | 0.17869 |

Ridge scored 0.16461 pp on the same origins. Every neural run had higher observed error. Keep the four-source candidates in research. This is a repeated evaluation on the original benchmark cohort. A fresh cohort is needed for confirmatory claims. The remaining neural scope includes auxiliary task heads, economic event graphs and cross-desk inputs.

Historical metrics are cached by the CPI observations and released dates. The forecast and decision ledger are read on each request. On this workstation 100 warm calls to the report function using an isolated ledger had p50/p95 of 2.42/2.86 ms. These figures exclude HTTP, authentication and production concurrency.

## Signed-in API recovery drill

Run `../.venv/bin/python -m scripts.drill_cpi_workflow` from the platform root. The drill uses disposable accounts, an isolated database, synthetic releases and a controlled release clock. It exercises the real login and fund middleware, the scheduler callback, duplicate issuance, decision retries, analyst privacy, and snapshot reproduction. It restores a research backup into a fresh directory and reads the evidence and decision from a second Python process. Damaging the restored snapshot produces HTTP 503 on the evidence endpoint.

On 2 December 2026 the final run passed 64 signed-in summary requests in eight concurrent streams, grouped in eight batches. In-process ASGI latency was 26.8 ms at p50 and 30.7 ms at p95. This workload excludes browser rendering, network transit, an external provider and production contention. The deployed browser check on localhost:5173 encountered a refused connection. The prospective ledger still had zero issued CPI forecasts.

## Core CPI auxiliary target and release-date graph

The paired walk-forward experiment used the same 24 eligible origins, two seeds, three input months and twelve Adam steps per fit. The auxiliary head learns core CPI for the target reference month from labels published by each training cutoff. Missing auxiliary labels are masked. The release-date graph joins series sharing at least three previous release dates. Both graph policies include self edges.

| Four-source model | Seed 7 headline MAE (pp) | Seed 23 headline MAE (pp) |
| --- | ---: | ---: |
| Correlation graph | 0.21463 | 0.16653 |
| Correlation graph with core CPI target | 0.16816 | 0.17659 |
| Release-date graph | 0.20942 | 0.16324 |
| Release-date graph with core CPI target | 0.17145 | 0.17575 |

The repeated cohort is exploratory. Keep the shadow ridge forecast and require fresh paired observations for promotion. Reproduce candidate eligibility with `../.venv/bin/python -m scripts.audit_cpi_input_coverage`. On 2 December, 81 archived economic event graph snapshots started on 5 November 2026, after the last historical benchmark origin. The stock screen and SPY IV each had two months of availability; valuation breadth and airborne activity each had one. All four matched zero origins. The contract lookup returned unrecorded usage for each of these feature keys. Upstream permissions require separate verification.

## Paired prospective forecasts

From 3 December 2026, each new eligible ridge issue attempts a four-release MacroTFT challenger using the release-date graph. The challenger averages seeds 7 and 23 with equal weights fixed before prospective evaluation. Both models use the same latest headline release date as their information cutoff. The ledger freezes the neural input snapshot, individual estimates and ensemble estimate. A separate worker has 45 seconds to return. Missing data, worker failure and timeout produce an abstention alongside the ridge issue. An existing issuance is never backfilled. The first-print scorer records the neural signed error when an estimate was issued. Historical ridge-only records retain their original meaning. Neural promotion requires separate evaluation.

### Scheduler verification

The app registers the CPI job for 06:40 UTC daily using its scheduler timezone. The desk displays the completion timestamp and outcome of the latest CPI job, including abstentions. A provider exception records the exception type and propagates to scheduler monitoring. The isolated workflow drill registers the production job on AsyncIOScheduler, checks the configured cron time, advances its first dispatch for the test, and waits for a scheduler completion event. It verifies both estimates and the settled neural error through signed-in API routes before and after a fresh-process restore. Its release clock and release data are synthetic.

### Paper fill attribution

An analyst may name an existing fund trade idea when recording the CPI decision, before that idea has orders or booked fills. On the scored review the desk reads local simulation or paper-broker executions for that idea and its bracket exits. For a single book, account, symbol and listing currency, a flat round trip reports signed fill cash flows less reported fees and taxes. While exposure remains open, the desk shows signed quantity and costs. Missing costs, mixed instruments, reversed fills and timing conflicts withhold net P&L. Results describe the linked idea; they do not identify incremental P&L caused by the neural forecast. Multiple analysts can reference the same idea, so these figures should not be summed across analysts.

The desk reports prospective ridge and neural MAE in percentage points on identical settled releases. The coverage denominator includes settled ridge issues where this challenger version attempted a forecast, including abstentions. Pending releases are counted separately. Earlier ridge-only issues are excluded. The ridge-versus-last-print review remains a separate comparison.

Policy cpi-neural-vs-ridge-mae-v1 evaluates the first 36 settled opportunities for the current ensemble once. Require consecutive months and paired coverage on all 36. Use the existing three-month circular block bootstrap and require the one-sided 95% lower bound on MAE improvement over ridge to exceed 0.02 percentage points for human review. There is no automatic promotion.

### Adaptive blend v1

Every eligible issue also freezes a shadow blend of ridge and the last print. Each model starts with equal odds. Prior rolling-origin absolute-error differences in percentage points update the log odds with a 183-day half-life and unit learning rate. Log odds are bounded to ±3. The half-life and bound are engineering choices. The evidence comes from a replay of the first prints available through the issue cutoff. A missing month contributes no error. The latest 24 eligible historical origins yielded MAE of 0.1800 pp for the blend, 0.1646 pp for ridge and 0.2238 pp for the last print. This cohort was previously examined. Prospective scoring uses the frozen blend and never reconstructs a missing issuance. The desk can inspect forecasts, first prints and ridge weights for the replay cohort.
