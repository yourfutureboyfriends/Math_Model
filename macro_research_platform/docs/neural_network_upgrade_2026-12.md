# Neural network — audit, research and upgrade plan (2026-12-07)

Scope: the ML workspace's neural models and their visualizers.

* **Deep sequence network** (`api/ml/deep.py`, `api/ml/modular.py`, profile `expanded`, fingerprint `63660395c106`):
  specialist input encoders → learned routing → 2-layer GRU (64 units) → 4-head temporal attention → one head per
  task. It reads 24 months of 93 inputs per month and answers nine questions at once (multi-task). It is trained
  walk-forward, refit every two Januaries from 1985, with a 5-seed ensemble. Visualized by `LiveModularFlow.tsx`
  (the ML page's "Live model" view).
* **Native bagged network** (`engine.BaggedNet`): per task, 10 bagged MLPs with 8 tanh hidden units and strong L2
  (`alpha=1.0`) on the task's core inputs. Visualized by `NeuralFlow.tsx`.

## 1. Evidence: how good is each network?

The engine's own walk-forward records (`engine.cached(task)["models"][…]["record"]`), as of the latest published
fit. Skill = Brier skill against the training-window base rate (higher is better; 0 = no better than the base rate).

| Task | Deep sequence | Bagged net (8 units) | Best model (skill) | Deep rank |
|---|---|---|---|---|
| Recession, 12 m | 0.077 (AUC 0.59) | 0.117 | average 0.276 (AUC 0.84) | 7/10 |
| S&P 500 drawdown, 6 m | −0.032 | 0.029 | champion 0.052 | 8/10 |
| 10Y yield up, 3 m | −0.028 | −0.052 | — (all ≤ 0) | 1/10 |
| CPI inflation up, 3 m | 0.031 | 0.207 | factor network 0.215 | 8/10 |
| Oil up, 3 m | −0.009 | −0.014 | — (all ≤ 0) | 2/10 |
| Unemployment up, 6 m | 0.234 | 0.318 | forest 0.354 | 7/10 |
| Fed cut, 6 m | 0.170 | 0.214 | forest 0.307 | 7/10 |
| Industrial production down, 6 m | −0.068 | 0.145 | champion 0.172 | 10/10 |
| Housing starts down, 6 m | — (no record) | 0.122 | factor network 0.124 | — |

By era the deep model is close to the leaders in 1985–1999 (recession AUC 0.96) and falls away afterwards
(recession AUC 0.57 in 2000–2012, 0.33 since 2013), when recessions and other positive events are rare.

**Diagnosis.** The deep network over-fits a small, non-stationary sample. There are about 480 monthly windows,
heavily overlapping (24-month sequences, labels with 3–12-month horizons), so the effective sample is far smaller
than the row count. Meanwhile a model with tens of thousands of parameters (modular encoders, two GRU layers,
attention) is selected on a chronological 15 % validation block that often contains few or no positive events. The
small, heavily regularised and bagged network beats it on 7 of 8 tasks — exactly what the literature on small tabular
and macro samples predicts.

## 2. Research: what tends to work for small, noisy, non-stationary panels

* **Less capacity, more regularisation.** Well-regularised small nets match or beat larger ones on tabular data
  (Kadra et al., 2021, "Well-tuned simple nets excel on tabular datasets"); tree ensembles still lead on medium-sized
  tabular data (Grinsztajn et al., NeurIPS 2022) — as the forest and boosting rows here show.
* **A linear "wide" path beside the deep one** (Wide & Deep, Cheng et al., 2016): the network can always fall back on
  the linear signal that logistic-style models capture, and learns only the residual non-linearity. Here the linear
  factor model and the simple average are among the best performers, so the deep model should never do worse than a
  linear read of the same inputs.
* **Training with input noise** is equivalent to Tikhonov regularisation (Bishop, 1995) and is a cheap guard against
  memorising a few episodes.
* **Ensembles and forecast combination** remain hard to beat in forecasting competitions (M4/M5, Makridakis et al.);
  the seed ensemble stays.
* **Multi-task balancing** (uncertainty weighting, Kendall et al., 2018; PCGrad, Yu et al., 2020) can reduce negative
  transfer between tasks. It is a second-stage idea, tested only after capacity is right.
* Recession-forecasting studies with machine learning (e.g. Vrontos, Galakis & Vrontos, IJF 2021) find gains over
  probits are modest and depend on regularisation and on the term spread and credit inputs — so the gains to expect
  are modest too.

## 3. Plan

| Stage | Change | How it is judged |
|---|---|---|
| A | New opt-in profile **`compact`**: hidden 16, one GRU layer, no attention, dropout 0.3, weight decay 0.01, Gaussian input noise 0.1, and a **wide linear path** from the latest month's inputs to every task logit. The existing profiles and their fingerprints are unchanged, so the live record and fold caches of `expanded` stay valid. | Walk-forward on the same frame, origins and seeds as `expanded`: Brier skill against the expanding base rate and AUC per task, plus the share of tasks improved. |
| B | Visualizer: an **evidence strip** on the live view — per task, the deep model's walk-forward skill and AUC beside the best alternative and its rank — so a viewer sees how much to trust the animated flow. | Browser check; unit tests. |
| C | Visualizer: **per-module occlusion effects** in the measured trace — how much each specialist module moves each task's probability this month (inputs of that module set to their training mean). This is more informative than routing weights, which are descriptive and not causal. | Unit test on a toy network; browser check after the next measured checkpoint. |
| D | Done: forecast combination (D1, best-five candidate), validation block and significance test (D2, negative). Still open: multi-task loss balancing, stochastic weight averaging. | Same harness, with its significance test. Expect little: the evidence so far says the network's size and training details matter less than combining models. |

Switching the served profile from `expanded` to `compact` resets the deep live-record cohort (the fingerprint changes)
and still goes through the existing promotion gates — that is a decision for the user, made on the Stage A evidence.

## 4. Progress log

(updated as stages land)

* **Stage G — what moved each forecast (2026-12-08).** `api/ml/forecast_moves.py` rebuilds the served champion
  logistic of every task from the engine's own dataset. Its probability is checked against the published one and
  matched on all 9 tasks (`reproduces_served`).

  *Change breakdown.* The logistic and the engine's Platt map are both linear in the log-odds, so a change between
  two months splits exactly into one piece per input: Platt slope × coefficient × change in the input / its
  standard deviation. The pieces are shown in probability points, scaled to sum to the change. The model is held
  fixed, so only the inputs move. When the earlier month's published forecast is in the audit log, the gap between
  it and today's model on the same inputs is shown as the refit effect. Comparisons cover 1, 3, 6 and 12 months, and
  fall back to the nearest complete month where inputs have holes (the missing October 2025 CPI left October 2025 to
  January 2026 without complete rows).

  *Band.* A 90% estimation band for the served probability, by the delta method with a Newey–West sandwich
  covariance (lag = horizon − 1, because outcomes overlap). It covers estimation uncertainty only. The ends are
  sorted, because a negative Platt slope (yields, where no model has skill) reverses the map.

  *Where it appears.*
  * Overview: "What moved this month" ranks all tasks by the size of the move, with the main driver.
  * Explainability: "What moved this forecast" is a waterfall from the earlier probability to the latest, plus a
    driver table and a one-sentence summary.
  * API: `GET /api/v1/ml/moves`, `/api/v1/ml/moves/{task}`.
  * MCP: tool `ml_forecast_moves`.

  Results are kept on disk per published backtest (cold 15 s for all tasks, reload 0.12 s) and warmed by the daily
  diagnostics job.

  *On 2026-12-08 (inputs September → October 2026):*
  * Inflation up: +5.0 pp, from 3-month annualised CPI (+4.6 pp).
  * Oil up: +2.6 pp.
  * Fed cut: +2.4 pp.
  * S&P drawdown: +2.3 pp.
  * Unemployment up: +1.5 pp.
  * Recession: +0.6 pp; band 5.5–11.4% around 7.9%.

  The excess bond premium was the main driver on five tasks. Over 12 months, recession risk fell 4.1 pp, mostly from
  the 10Y–3M spread (−3.3 pp).

  Tests: `api/tests/test_forecast_moves.py` (4), `frontend/src/components/ml/movesLib.test.ts` (3).

* **Stage F — whole-system visualizer (2026-12-08).** The Network visualizer now opens on **Whole system**, with
  the deep network ("Deep network") and the research map kept as the other two views. For the selected task and any
  month since 1985, or the current reading, it draws the whole forecasting system in one diagram:
  * the inputs: core inputs, the data panel, text & news, and the panel factors and activity composite built from the
    panel;
  * every model, coloured by its probability, with a dashed border when the Model Confidence Set finds it worse than
    the best;
  * the two combinations: the average of all models, and the best five with that year's members linked;
  * the served forecast and, for past months, the realised answer.

  Below the diagram a timeline shows the served forecast, both combinations and the spread of all models, with
  yes-months shaded; click it to jump to a month. You can play the sequence from 1985, step with the arrow keys, or
  follow one model to light up its input paths and see its skill, test result and best-five membership. Reduced
  motion is respected.

  The data comes from `GET /api/v1/ml/system/{task}` (`api/ml/system_view.py`), which reads published results only.
  `engine.history` now also returns `top5_members` by year; the forecasting code and its digest are unchanged.

  What it shows that the old view could not: in November 2007 the served logistic said 18% for a recession within 12
  months while the factor neural net said 79%, with the models spread from 15% to 79%; the answer was yes.

  Tests: `api/tests/test_system_view.py` (2), `frontend/src/components/ml/systemFlowLib.test.ts` (5).

* **Stage E — forecast diagnostics (done, 2026-12-08).** `api/ml/forecast_diagnostics.py` runs four tests on the
  engine's recalibrated walk-forward record (`engine.history`; nothing is refitted): the **Model Confidence Set**
  (Hansen, Lunde & Nason 2011; T_max, circular block bootstrap with blocks of max(12, horizon) months, 2,000 draws,
  90% level, whole record and since 2013), **Diebold–Mariano** against the champion (Newey–West HAC with lag
  horizon − 1, Harvey–Leybourne–Newbold correction, one-sided), the **Murphy decomposition** of the Brier score
  (reliability / resolution / uncertainty) and the **Giacomini–Rossi fluctuation test** (rolling 60-month DM
  statistic with their 5% critical values). Routes `GET /api/v1/ml/diagnostics` and `/api/v1/ml/diagnostics/{task}`;
  shown as "Which models are really better?" in the Model lab and "Model significance across tasks" under
  Experiments. Memoised per published backtest. Diagnostics only — serving and the promotion gate are unchanged.
  Tests: `api/tests/test_forecast_diagnostics.py` (8), `frontend/src/components/ml/diagnosticsLib.test.ts` (3).

  Findings on the current published record (90% MCS, 11 candidates incl. average and best five):

  | Task | Lowest Brier | Models tied for best (all / since 2013) | Significantly beat champion (DM, 5%) |
  |---|---|---|---|
  | Recession, 12 m | best five | 11 / 11 | none |
  | S&P drawdown, 6 m | champion | 10 / 11 | none |
  | 10Y yield up, 3 m | deep sequence | 11 / 11 | none |
  | Inflation up, 3 m | best five | 7 / 8 | none |
  | Oil up, 3 m | average | 11 / 11 | none |
  | Unemployment up, 6 m | forest | 10 / 7 | bagged net, average, best five |
  | Fed cut, 6 m | forest | 11 / 9 | none |
  | Industrial production down, 6 m | champion | 9 / 11 | none |
  | Housing starts down, 6 m | factor network | 10 / 11 | bagged net |

  Reading: on most tasks the record **cannot separate the models** — about 450–500 overlapping monthly outcomes
  hold only a handful of independent episodes, so the leaderboard's skill gaps are largely within noise. This
  supports the D1 conclusion that combination, not architecture, is where gains come from, and is a reason not to
  switch the served deep profile on skill differences alone. The deep network falls outside the set only on
  inflation (MCS p < 0.001, with sections and regime switching; forest p = 0.07) and industrial production
  (p = 0.014, forest p = 0.075). On unemployment the forest's edge over the champion is significant only in the
  rolling windows ending March–May 2025 (fluctuation test).

* **Stage E2 — decision value, confidence-set combination, operations (2026-12-08).**
  * *Decision value.* Each model now has a relative-economic-value curve (Richardson 2000) over cost/loss ratios
    2–98%. 100% means the full saving a perfect forecast brings over acting on the base rate. Shown as
    "Decision value — who is this forecast worth acting on for?" in the Model lab, with peak value and the useful
    cost/loss range in the tables. Peak value, best model vs champion: unemployment forest 56% vs 33%, Fed cut forest
    50% vs 34%, housing factor network 20% vs 15%, recession best five 61% vs 61%, inflation best five 37% vs 39%;
    yields and oil about 0–2% for every model. Where the MCS cannot separate models, the decision value can still
    differ by user. Above roughly 80% cost/loss the champion becomes harmful on unemployment.
  * *Confidence-set combination (negative).* `scripts/ml_combination_experiment.py` gains rule `mcs`: each year,
    equal weights over the 90% MCS members on the trailing 120 known months. Mean skill over 9 tasks is 0.139, the
    same as the plain average (0.138) and below best five (0.146). It is significantly better than the average only on
    inflation and S&P drawdown. The trailing MCS usually keeps nearly every model, so this rule collapses to the
    average. Not added as a candidate. Results: `data/processed/ml_experiments/combination_2026-12-08.json`.
  * *Operations.* Diagnostics are stored on disk per published backtest and `DIAG_VERSION` (cold run about 15 s for
    all nine tasks, reload 0.03 s). They are warmed 5 minutes after start-up and daily at 07:40 (`ml_diagnostics` job).
    The research MCP server exposes them as `ml_model_significance`.

* **Stage E3 — state, calibration noise and episodes (2026-12-08).** Three more questions per model, all in the
  Model lab table, with the cross-task summary under Experiments:
  * *When does the edge show?* Giacomini & White (2006) conditional predictive ability against the champion. The
    state is the champion's own probability at the forecast origin (how risky the outlook looked), with the mean Brier
    gain by risk tercile. The reading is "better when risk is …", "better/worse in every state" or "no predictable
    difference". The cross-task list counts only models that help in some state, since the test also rejects for a
    uniformly worse model. Result: S&P drawdown — the small neural net beats the champion when risk is high; Fed cut —
    the regime-switching model in some states; unemployment — the small neural net. The deep network is worse in every
    state on recession, inflation and industrial production.
  * *Is a calibration miss real?* 5–95% binomial consistency bands per probability bin (Bröcker & Smith 2007).
    Overlapping outcomes make the bands too narrow, so the counts are indicative.
  * *Does it warn in time?* Runs of yes-months caught at the model's best decision threshold (peak economic value),
    the median delay to the first warning, false-alarm runs and the false-positive rate. Recession: best five and the
    champion both catch 4 of 4, flagging 28% vs 39% of quiet months; the deep network catches 2 of 4 a median 7 months
    into the run (3% false positives). Models flagging ≥ 90% of quiet months are marked "always on". The deep network
    on S&P drawdown and housing flags 98%, so its catches there carry no information.

  Tests: `test_forecast_diagnostics.py` 13, `diagnosticsLib.test.ts` 5. `DIAG_VERSION` 5.

* **Stage D2 — validation block and significance (done; negative result).** The deep network early-stops on the last
  15 % of each training window, which often holds no positives for rare events. New opt-in `min_val_positives`
  (`deep.validation_cut`: extend the block back, at most to 35 %, until each task with training positives has that
  many to validate on; off by default, outside existing fingerprints). With 5, the compact network got **worse** on 7 of
  9 tasks (recession, calibrated: 0.104 → 0.029) — moving the most recent windows out of training costs more than the
  better checkpoint choice gains. Left off. The A/B harness now reports a year-block bootstrap p-value against the
  first profile: compact vs expanded, calibrated, p ≥ 0.17 on every task — **no significant difference either way**,
  so "compact is as good at ~1/20 the size" is the defensible reading, not "compact is better". Tests:
  `api/tests/test_deep_validation.py` (5).

* **Stage D1 — forecast combination (done; new gated candidate).** `scripts/ml_combination_experiment.py` re-scores
  the engine's stored walk-forward predictions (no refits; campaign-restricted months excluded via
  `campaigns.mask_months`), recalibrated with the engine's walk-forward Platt map, under eight combination rules, each
  using only outcomes known before its yearly cutoff. Brier skill against the base rate:

  | Rule | Recession | Inflation | Unemployment | Fed cut | Ind. prod. | Mean of 9 tasks |
  |---|---|---|---|---|---|---|
  | **average** (current) | 0.276 | 0.194 | 0.320 | 0.251 | 0.117 | 0.138 |
  | average, recalibrated | 0.107 | 0.208 | 0.298 | 0.229 | 0.069 | — |
  | logit pool, recalibrated | 0.179 | 0.203 | 0.287 | 0.235 | 0.071 | — |
  | inverse-Brier weights | 0.156 | 0.213 | 0.299 | 0.232 | 0.070 | — |
  | stacking (L2 logistic) | −0.017 | 0.217 | 0.311 | 0.310 | 0.065 | — |
  | top-3 | 0.253 | 0.236 | 0.307 | 0.248 | 0.087 | — |
  | **top-5** | **0.301** | **0.231** | **0.334** | **0.258** | **0.138** | **0.146** |
  | screened (positive trailing skill) | 0.254 | 0.211 | 0.324 | 0.269 | 0.132 | — |

  The equal-weight average is hard to beat — estimated weights (inverse-Brier, stacking) and recalibrating the pool all
  lose, the "forecast combination puzzle" (Stock & Watson, 2004; Smith & Wallis, 2009). The exception is **top-5**: an
  equal-weight average of the five models with the lowest Brier over the trailing 120 known months, re-chosen each year.
  It beats the average on 5 of 9 tasks (inflation p < 0.0005 by year-block bootstrap, which survives a Bonferroni
  correction for the ~72 comparisons; the others individually do not), is level on yields and housing, and slightly
  worse on equity drawdown and oil, where no model has skill.

  Because it was chosen after trying eight rules, it is **added as a candidate, not served**: `engine` now computes a
  `top5` walk-forward series (`trailing_best`, `top_k_series`; members from known outcomes only) and a live forecast
  from the current members, logs it, and puts it through the existing gate — Bonferroni-adjusted significance against
  the champion, not worse since 2013, 24 live-scored months, human approval. It is versioned with the deep model like
  `average` (`DEEP_DEPENDENT`). Shown on the ML page as "Best five". Takes effect at the next native fit (the model
  code digest changed). Tests: `api/tests/test_ml_top5.py` (3), `test_ml_engine.py` updated.

* **Stage A — compact profile (done; modest result).** `scripts/deep_profile_experiment.py` runs walk-forward for
  several profiles on the same frame, origins, refit schedule, seeds and label purge, and scores the months they all
  forecast (442–452 per task), raw and after the engine's own walk-forward Platt recalibration. Brier skill against the
  base rate known at each refit, calibrated:

  | Task | expanded (73k params*) | compact + wide path | **compact** (no wide path) |
  |---|---|---|---|
  | Recession, 12 m | 0.097 | −0.014 | **0.104** |
  | S&P drawdown, 6 m | **−0.060** | −0.098 | −0.086 |
  | 10Y yield up, 3 m | 0.011 | 0.015 | **0.016** |
  | Inflation up, 3 m | 0.004 | −0.024 | **0.016** |
  | Oil up, 3 m | **0.008** | −0.234 | −0.003 |
  | Unemployment up, 6 m | 0.184 | 0.095 | **0.188** |
  | Fed cut, 6 m | 0.067 | 0.042 | **0.105** (AUC 0.675 vs 0.625) |
  | Industrial production down, 6 m | **−0.102** | −0.170 | −0.128 |
  | Housing starts down, 6 m | −0.029 | −0.032 | **−0.006** |

  (*on a toy input; ~20× the compact network.) Findings: (1) the wide linear path **hurt** on every task — a linear
  read of all 93 inputs over-fits this sample — so it is left off (the `wide` option stays for research); (2) the
  compact network matches or beats `expanded` on 6 of 9 tasks at a fraction of the size and training time (~12 min for
  the full walk-forward); (3) the margins are small and not significance-tested, and **every neural variant still
  trails the best non-neural models** (simple average, forest, factor models) on most tasks. This experiment scores
  raw walk-forward folds; the engine's own record (§1) uses a different refit cadence and pairing, so its numbers are
  not directly comparable. Results: `data/processed/ml_experiments/deep_profiles_2026-12-07.json`.

  **Recommendation.** Keep serving `expanded` for now. `compact` (`ML_DEEP_PROFILE=compact`, fingerprint
  `bedc161b2f16`) is the better research default — same or better accuracy, far cheaper, less over-fit — but switching
  resets the deep live-record cohort and still goes through the promotion gates, so it is the user's decision.

* **Stage B — evidence strip (done).** `api/ml/deep_evidence.py` summarizes the published walk-forward records (deep
  skill and AUC, best other model, rank, memoised 10 minutes) into `live.status()["evidence"]`; the live view shows it
  as "How much to trust this network" with a verdict per task (best of all models / within 0.03 of the best / trails /
  no model beats the base rate). Checked in the isolated app: it reads "Trails the best model" on six tasks and "No
  model beats the base rate" on yields and oil.
* **Stage C — module effects (done).** `ModularSequence.trace` now returns `module_effects[month][module][task]`:
  the task probability minus the probability with that module's inputs at their training mean, using the same causal
  prefix computation as the displayed probabilities (verified against a manual occlusion to 1e-4). The live view adds
  "What each specialist adds" — a diverging bar chart for a chosen task at the displayed month. Older checkpoints
  without the field simply don't show the chart. Readable names added for the newer modules (stock screen, valuation
  & breadth, transport activity, options market, release surprises).
