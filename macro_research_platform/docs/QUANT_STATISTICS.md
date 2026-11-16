# Quant statistics convention (`quant-stats-2026-11`)

One convention for every Quant performance statistic. Server: `api/quant/robust.py` (`metrics`, `sharpe`,
`is_oos`, `block_bootstrap`, `vs_benchmark`, `monthly_table`). Engine (same file runs in the browser):
`api/quant/codelab.py::metrics`. Comparison view: `frontend/src/components/sections/model/quant/compare.lib.ts`.
A parity test (`api/tests/test_quant_stats_evidence.py::test_engine_and_server_metrics_agree_with_missing_values`)
keeps the server and engine implementations together.

| Item | Convention |
|---|---|
| Record span | From the first to the last finite return; leading / trailing gaps are outside the record, not missing. |
| Missing / non-finite returns inside the record | Counted (`missing`) and excluded from dispersion statistics. Never replaced by 0%. |
| Compounded figures with missing returns | **Unknown** (total return, CAGR, max drawdown, Calmar are `None` with a `reason`) in the server, the engine and the comparison view — dropping a return in compounding is the same as assuming 0%. `chained_observed_return` (observed returns only) is reported separately and labelled. |
| Multi-period returns | `irregular_intervals` counts returns spanning more than 2.5× the median gap and more than 4 calendar days; they are reported, not corrected, and the comparison view warns about them. |
| Periods a year | 252, unless the observed calendar differs by more than 5% (then `(n − 1) / years`), e.g. ~365 for crypto. |
| Years | Calendar days between the first and last observation ÷ 365.25. |
| CAGR | `(Π(1+r))^(1/years) − 1`; −100% if wealth reaches zero. |
| Volatility | Sample standard deviation (ddof = 1) of returns × √(periods a year). |
| Risk-free rate | The account currency's cash rate (`api/quant/rates.py`), as of each date (never a later value), per observed session. |
| Sharpe | mean(excess) ÷ sd(excess, ddof 1) × √(periods a year). |
| Sortino | mean(excess) × √ppy ÷ **downside deviation**, `√ mean(min(excess, 0)²)` over **all** observations (target = cash rate). Previously the std of negative observations only. |
| t-statistic | mean(excess) ÷ (sd(excess)/√n). |
| Skew / kurtosis | Population moments (the form used by PSR / DSR). |
| Max drawdown | Including the starting capital (a first-day loss is a drawdown). |
| Hit rate | Share of observations with a positive return (zero days count as not positive). |
| In / out-of-sample split | Chronological 70/30 split of the observed returns, both halves on excess returns; labelled as a split of one backtest (out-of-sample only if nothing was tuned on it). |
| Benchmark statistics | On days both series are observed (comparison view: the benchmark compounds over the run's own dates and is unknown if either series has a missing day); alpha is the annualised intercept of a return-space regression (labelled; not a CAPM excess-return alpha). |
| Bootstrap | Stationary block bootstrap over observed returns; Sharpe on excess returns when dates are given (`sharpe_basis`). |
| Short / constant series | Fewer than 2 observations: nothing; fewer than 20: compounded figures only; zero variance: dispersion statistics `None`, with `reason`. |
| Rounding | Output only (4 dp returns, 3 dp ratios); derived values are computed from unrounded inputs. |

## Multiple testing

The deflated Sharpe ratio (Bailey & López de Prado 2014) is shown twice for Code Lab runs: against the run's
**family** (runs stored under the same name) and against **all distinct specifications on the account**
(code hash × configuration hash, where configuration now includes universe, start, account currency and holdout).
The account-wide figure is the conservative one, because renaming a strategy starts a new family. Both count only
runs registered since the registry began on this account; work elsewhere is not included, so neither is a complete
search-history adjustment. The scorecard's trial count is the current catalogue, as it states. Validation gates and
thresholds were not changed.

## Comparison view (`compare.lib.ts`)

* Common period: from the close of the latest first date to the last date every run observes; an optional
  sub-period (from / to) narrows it. The growth chart, drawdown chart, rolling chart, statistics table, CSV and JSON
  export all read the same `Comparison` object.
* Calendar differences (a date absent from a run's own calendar) are counted separately from missing observations.
  Cross-run alignment compounds each run's own returns between dates all runs observe; such interval returns can
  span several days and are labelled as interval-based.
* Drawdown is shown only until the first unknown interval; after it the running peak is unknown.
* Rolling volatility uses a selectable window of 21 / 63 / 126 / 252 aligned intervals; a point is shown only when
  every interval in its window is known.
* Cost sensitivity (results view, `costs.lib.ts`) is an approximation: the realised daily cost drag (before-cost
  minus net return) is scaled by a multiple. It does not re-run fills, turnover, no-trade bands, participation limits
  or sizing; CAGR is unknown when the window contains a missing return.

## Paper ledger returns

Ledger returns (`api/quant/paper_ledger.py`) are NAV-to-NAV in the account currency, session by session, from recorded
decisions; a session with a missing input is `pending` and ends the computed record (no gap-skipping). The scorecard's
"Ledger return" compounds stored final sessions only.
