# Global ML forecast tasks beyond the US — research (2026-12-08)

All nine ML engine tasks are US questions. This note tests whether the engine's equity question extends to the other
major markets with free data, and which global question is worth building.

Reproduce from `macro_research_platform`:

```sh
../.venv/bin/python -m scripts.ml_global_drawdown_experiment                       # drawdown target
../.venv/bin/python -m scripts.ml_global_drawdown_experiment --target volatility   # volatility target
```

Results: `data/processed/ml_experiments/global_drawdown_2026-12-08.json`, `global_volatility_2026-12-08.json`.
Each run takes about 40 seconds.

## Setup

**Markets (13).** The 13 main indices, as local-currency price indices from Yahoo:

| Market | Index | Market | Index |
|---|---|---|---|
| US | S&P 500 | Korea | KOSPI |
| Japan | Nikkei 225 | Taiwan | TAIEX |
| UK | FTSE 100 | India | Sensex |
| Germany | DAX | Australia | S&P/ASX 200 |
| France | CAC 40 | Canada | S&P/TSX |
| Hong Kong | Hang Seng | Brazil | Ibovespa |
| China | Shanghai Composite | | |

The Euro Stoxx 50 and Nifty start only in 2007, so Germany, France and the Sensex cover those markets with longer
history.

**Targets.**

| Target | Question | Answer known after |
|---|---|---|
| Drawdown | Does the index close 10%+ below the month's first close within 6 months? This is the engine's `spx_drawdown_6m` rule. | 7 months |
| Volatility | Is realised volatility over the next 63 trading days above 1.25× the trailing 3-year median of 63-day volatility? | 4 months |

**Inputs**, all known at the end of the previous month:
- Own market: 1-month and 12-month return, 3-month realised volatility, and distance below the 12-month high.
- Global: VIX, US Baa–10Y credit spread, US 10Y–3M spread and S&P 500 12-month return. These are the only global
  inputs that are free and long for every market.

**Models.** Refitted each January on months whose answer was known (`engine.cutoff`):
- `champion`: a per-market logistic regression (the engine's `Logit`).
- `pooled_logit`: one logistic over all markets, with each market's training-window base rate as an extra input.
- `pooled_boost`: shallow gradient boosting on the same pooled rows.
- `pooled_small`: a pooled logistic on four inputs (volatility, distance below the high, VIX, credit) plus the base
  rate.
- `average`: the mean of `champion`, `pooled_logit` and `pooled_boost`.

**Calibration.** Every model is scored raw and after the engine's per-market Platt recalibration (`_cal`).

**Evaluation.** Each market is scored from the first January with at least 96 known months and 10 events. Models are
compared on identical months, using `forecast_diagnostics.analyse`: skill against the expanding base rate, MCS,
Diebold–Mariano against the per-market logistic, decision value and episodes.

## Results

**Mean Brier skill over 13 markets** (positive = better than the base rate):

| Model | Drawdown | Drawdown since 2013 | Volatility | Volatility since 2013 |
|---|---|---|---|---|
| Per-market logistic, recalibrated (engine-style) | −0.156 | −0.227 | −0.007 | −0.063 |
| Per-market logistic, raw | −0.056 | −0.044 | +0.025 | −0.014 |
| Pooled logistic | +0.018 | +0.005 | +0.052 | +0.031 |
| Pooled boosting | −0.103 (recal. +0.014) | −0.233 | **+0.087** | **+0.098** |
| Pooled logistic, 4 inputs | **+0.042** | +0.004 | +0.083 | +0.082 |
| Average of three | +0.009 | −0.055 | +0.100 | +0.074 |

Markets with positive skill: drawdown, 4-input logistic 12/13; volatility, pooled boosting 12/13.

**Volatility, pooled boosting by market:**

| Market | Months | Yes share | Skill | Since 2013 | AUC | Peak value | DM p vs local | Episodes caught, quiet months flagged |
|---|---|---|---|---|---|---|---|---|
| US | 1999–2026 | 29% | +0.072 | +0.052 | 0.65 | 22% | 0.26 | 15/17, 30% |
| Japan | 1999–2026 | 26% | +0.025 | +0.164 | 0.64 | 21% | 0.05 | 14/19, 44% |
| UK | 1999–2026 | 30% | +0.059 | +0.099 | 0.64 | 22% | 0.40 | 14/20, 21% |
| Germany | 1999–2026 | 29% | +0.006 | +0.106 | 0.62 | 19% | 0.41 | 16/19, 41% |
| France | 2000–2026 | 30% | +0.028 | +0.111 | 0.64 | 12% | 0.87 | 12/19, 24% |
| Hong Kong | 1999–2026 | 23% | −0.045 | −0.029 | 0.61 | 13% | 0.22 | 13/17, 49% |
| China | 2008–2026 | 28% | +0.179 | +0.064 | 0.60 | 11% | 0.93 | 10/14, 40% |
| Korea | 2009–2026 | 25% | +0.116 | +0.149 | 0.65 | 30% | 0.03 | 6/12, 6% |
| Taiwan | 2008–2026 | 32% | +0.138 | +0.103 | 0.62 | 20% | 0.03 | 7/15, 12% |
| India | 2008–2026 | 28% | +0.151 | +0.067 | 0.59 | 9% | 0.02 | 7/15, 27% |
| Australia | 2003–2026 | 32% | +0.152 | +0.201 | 0.68 | 19% | 0.21 | 8/16, 15% |
| Canada | 1999–2026 | 31% | +0.188 | +0.093 | 0.72 | 29% | 0.03 | 13/16, 25% |
| Brazil | 2003–2026 | 17% | +0.060 | +0.098 | 0.55 | 11% | 0.07 | 7/12, 7% |

**Drawdown, 4-input pooled logistic:**
- AUC is 0.46–0.57 in every market, so the model has no ability to rank risky months above safe ones.
- Peak decision value is 0–12%.
- Skill since 2013 is negative in 6 of 13 markets.
- In Korea, India, Australia and Brazil the best threshold flags 88–99% of quiet months: an always-on signal.

## Findings

1. **Drawdowns are not forecastable with free global inputs.**
   - The best model's small positive skill comes from tracking each market's base rate, not from timing: AUC is about
     0.5.
   - What little skill there is faded after 2013.
   - This matches the engine's own US record, where the S&P drawdown task's best model scores 0.052 and no model is
     separable in the confidence set.
2. **Elevated volatility is forecastable everywhere, modestly.**
   - Pooled models beat the base rate in 12 of 13 markets, and the skill holds after 2013 (+0.098).
   - AUC is about 0.6–0.7 and peak decision value 10–30%.
   - It is significantly better than the per-market model in Korea, Taiwan, India and Canada.
   - Volatility clustering is the most robust stylised fact in finance, so this is expected.
3. **Pool across markets; don't fit each market alone.**
   - Per-market models over-fit the handful of episodes in each market. Pooling with a market base-rate input fixes
     this.
   - The engine fits each task separately, so adding markets as ordinary engine tasks would reproduce the per-market
     failure.
4. **Per-market Platt recalibration hurt here.**
   - It took the 4-input drawdown model from +0.042 to −0.140, because each market has few events and shifting base
     rates.
   - The engine recalibrates each US task the same way, with more history.
   - The `_cal` columns are a reason to re-check recalibration for the engine's rarer events (S&P drawdown), not a
     result for them.

## Recommendation

- **Drawdown:** don't add global drawdown tasks to the engine.
- **Volatility:** build a pooled, multi-market volatility-regime forecast as a separate global panel pipeline, not
  as 13 engine tasks. A first version needs:
  - better volatility inputs: HAR-style 1-week, 1-month and 3-month realised volatility, plus local implied volatility
    where free (VSTOXX, Nikkei VI, VHSI histories);
  - the pooled boosting and average models;
  - immutable monthly issuance and prospective scoring under its own promotion policy.

  Shown as shadow research on the Markets/ML pages first. This is a decision for the user. Nothing here changes
  `TASKS`, served models or promotion gates.

## Limitations

- These are price indices in local currency. Brazil's early history includes the 1994 currency changeover; scoring
  starts in 2003.
- All global inputs are US-centred. Long, free local equivalents (local credit, local implied volatility) are not
  available for most markets.
- This is exploratory: two targets and ten model variants were tried, with the volatility threshold (1.25× the
  3-year median) chosen once, not tuned. Fresh prospective months are needed for confirmatory claims.
- The latest readings (December 2026) in the JSON files are research outputs, not issued forecasts.
- Yahoo data quirks apply (see the data-source notes); no vendor vintages exist, but daily prices are rarely revised.

## Built: global volatility shadow pipeline (2026-12-08)

The pipeline lives in `api/ml/global_vol.py` (version `global-vol-pooled-v1`). It is served at
`GET /api/v1/ml/global-vol` and shown on the ML page's **Global volatility** tab in the Forecast desk.

**Inputs.** The research inputs plus HAR-style realised volatility:
- 1-week, 1-month and 3-month realised volatility, and 3-month volatility relative to its 3-year median;
- VIX relative to its 1-year median;
- each market's training base rate.

The calendar month in progress is never used.

**Models.**
- Pooled gradient boosting issues the forecast.
- A pooled logistic is recorded as a challenger.
- A one-input **persistence benchmark** is recorded beside both: a pooled logistic on current volatility relative to
  its norm.
- No model is recalibrated per market.

**Walk-forward record**, yearly refits since 1998 on known outcomes, scored with `forecast_diagnostics`:

| | Mean skill, 13 markets | Since 2013 | Positive markets | AUC |
|---|---|---|---|---|
| Pooled boosting (issued) | +0.270 | +0.175 | 13/13 | 0.66–0.85 |
| Persistence benchmark | +0.262 | — | 13/13 | 0.67–0.84 |

The model is significantly better than the base rate in 12 markets (DM 5%), all except Brazil. It is significantly
better than persistence in **none**: the Model Confidence Set keeps both in every market. Nearly all the skill is
volatility clustering itself. The HAR inputs, not the model class, took skill from +0.09 (research version) to +0.27.

The full model stays the issued forecast because:
- it has the higher point estimate in 9 of 13 markets;
- its VIX inputs can respond to shocks arriving from outside a market.

The live record reports the paired gain against persistence (`review.gain_vs_persistence`), so this can be revisited
on prospective evidence.

**Operations.**
- **Scheduler:** job `global_vol_shadow` runs daily at 06:50 UTC.
- **Settling:** each run first settles issued months whose 63-day windows have elapsed. Each market is scored once in
  the append-only research ledger (`global_vol_score`).
- **Issuing:** on days 1–7 of a month the run issues that month once (`global_vol_issue`). The issue records every
  market's probability, the challenger, the benchmark, the base rate and the input snapshot hash. A missed window
  stays missing.
- **Refresh:** the walk-forward record and an unissued preview are refreshed once per data month and cached on disk.
  The preview is labelled as such and is never scored.
- **Run time:** a cold computation takes about 30 seconds and runs in the background on first view.

**Policy `global-vol-brier-v1`** (pre-registered): human review opens after 24 consecutive settled months with at
least 8 markets each, if the 5th percentile of a 3-month circular block bootstrap of the monthly mean Brier gain
over the frozen base rate exceeds 0. Nothing is promoted automatically, and no served model, task, alert or trading
decision uses this forecast.

**Status.** The first issue window opens on 1 January 2027, and the first scores arrive about April 2027. Review
eligibility needs data through about the end of 2028.

**Tests.** `api/tests/test_global_vol.py` (6: target timing, no look-ahead, clustering skill on synthetic regimes,
issue-once window and settlement, policy states, cycle cache); `frontend/src/components/ml/globalVolLib.test.ts` (2).
