# ML autopilot: the self-learning loop (2026-12-08)

`api/ml/autopilot.py` · policy `config/ml_autopilot.json` · ML page → Forecast desk → **Autopilot** ·
`GET /api/v1/ml/autopilot`, `POST …/run`, `POST …/mode` (pm/risk) · MCP tool `ml_autopilot` · scheduler job
`ml_autopilot` (07:50 UTC daily).

## What already learned by itself

| Stage | Component | Automatic? |
|---|---|---|
| Data supervision, contracts, incidents | `online.py`, `operations.py`, `data_contracts.py` | yes |
| Monthly refit of all 11 models on newly matured outcomes | `engine.run_all` → durable native fit | yes |
| Recalibration (walk-forward Platt), best-five re-chosen yearly | `engine` | yes |
| Factor discovery: AI agent proposes, multiplicity-corrected screen grades | `factor_discovery.py`, `factor_research_agent.py` | yes |
| Shadow retraining on new labels, drift or decay | `retraining.py` | yes |
| Autonomous TFT/GAT with its own prospective gates | `institutional/` | yes |
| **Promote a challenger that passed every gate** | `engine.promote` | **was manual** |
| **Demote a served challenger whose live record decays** | — | **missing** |

## Research

* **Online learning over experts.** This is the textbook way to let a forecaster learn which model to trust as
  outcomes arrive. The reference method is an exponentially weighted forecaster with *fixed share*, which keeps some
  weight on every model so it can track a change in which model is best (Herbster & Warmuth 1998; Cesa-Bianchi &
  Lugosi 2006; Bayesian counterpart: dynamic model averaging, Raftery et al. 2010; Koop & Korobilis 2012).
  * *Tested* on the engine's walk-forward record across 9 tasks, with delayed feedback (each outcome used only after
    `known_after` months), over 12 learning-rate and share settings.
  * *Result:* mean Brier skill was 0.130–0.141, against 0.137 for the equal average and 0.145 for best five. The
    textbook default (η = 2, α = 0.02) scored 0.136.
  * *Conclusion:* online reweighting does not beat the existing combinations — the forecast-combination puzzle
    again — so it was **not added**. The gain from more automation is in acting on evidence, not in another
    combiner.
* **Change detection.** A one-sided CUSUM (Page 1954) on the served model's live loss minus the champion's, scaled
  by the standard deviation of that difference on the walk-forward record.
  * With k = 0.5 the average run to a false alarm is about 168 months at h = 4, and about 465 at h = 5.
  * A false roll-back is costly and outcomes arrive monthly, so the policy uses **h = 5**.
  * A one-standard-deviation decay is still caught in about 10 months. A Monte-Carlo test checks the false-alarm and
    detection rates.

## The controller

Each pass, per task, from recorded evidence only (gate status, live-scored forecasts, data checks, fit freshness):

| Situation | Decision |
|---|---|
| Challenger served and inputs fail their checks | **rollback** to the champion |
| Challenger served and its CUSUM alarms | **rollback** to the champion |
| Fit from an earlier month | **refit** (asks the engine to queue its normal native fit) |
| Inputs fail their checks | **hold** (never promote on bad data) |
| A model is eligible under the engine's gate (significant after Bonferroni, not worse since 2013, ahead of the champion over ≥ 24 live months) | **promote** the strongest, within 2 a month and a 30-day cooldown per task |
| Otherwise | **hold**, naming the evidence still missing |

**Modes.**
* **advise** (default): every decision is recorded and shown, and nothing served changes.
* **auto**: promotions and roll-backs go through the engine's own `promote` / `demote`, which re-check the gate.
  The approver is recorded as "autopilot". A gate refusal is recorded, not raised.

Switching modes needs a PM or risk role and a reason, and is written to the ledger (`autopilot_mode`). Every
decision is appended to the research ledger (`autopilot_decision`, one per task per day; `autopilot_run`).

The controller never trades, never writes labels, never changes model code and never relaxes a gate.

## Status on 2026-12-08

A dry run on the live engine produced **hold on all 9 tasks**. No challenger has passed the gate: live scoring has 0
of the 24 required months, and most walk-forward gains are not significant after the Bonferroni allowance. The first
promotions are therefore possible from about late 2028, in either mode. Until then the autopilot's practical role is
the decay watch and the data-health roll-back.

Tests: `api/tests/test_autopilot.py` (6), `frontend/src/components/ml/autopilotLib.test.ts` (2).
