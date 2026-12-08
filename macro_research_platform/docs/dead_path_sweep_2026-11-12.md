# Dead-path sweep — `macro_research_platform`

Date: 2026-11-12 · Branch: `fix/macro-os-repair` @ `6842ee0a` · Read-only analysis, no source modified.

## Scope and method

Two passes over the whole repo, both mechanised, then hand-verified.

**Pass A — defined but never called.** Every function/method defined under `api/`, `src/`, `scripts/`, `tests/` (841 files parsed, zero syntax errors). References were collected from the AST — `Name`, `Attribute`, `ImportFrom`/`Import` aliases, keyword-arg names, and *every string constant* — plus bare-identifier and quoted-string tokens across all 518 files in `frontend/src`. String constants are included because this repo dispatches on them (`@sio.on(SUBSCRIBE_EVENT)`, `getattr(obj, "name")`, f-string route decorators), and a scan that ignores strings reports live handlers as dead.

**Pass B — returned but never read.** String keys in `return {...}` literals under `api/` (3619 distinct keys), cross-checked against every frontend token/quoted string and every backend string constant outside the producing file.

**Verification.** Every candidate was then re-counted against a true repo-wide token index of 1529 text files, including `pipeline.py`, `examples/`, `dashboards/`, `config/`, `docs/`, `.ipynb`, `.sh`, `.sql` and `.cs` — trees the AST pass never parsed. Candidates whose name appears in any second file were discarded as `LIVE`. This caught 18 false positives in Pass A and 83 in Pass B.

Scripts: `/tmp/deadpath_sweep.py`, `/tmp/deadpath_verify.py` (stdlib only; run under `~/Math_Model/.venv/bin/python`, ~100s total).

## Validation against known truth

The previous session cited five dead paths as evidence for this sweep. **None of the five is in either category this sweep detects**, and the sweep correctly declined to flag them:

| Item | Actual state |
|---|---|
| `store_transition_forecast` | **Called** at `api/tasks/signal_tasks.py:242`. It is *called but only logs* — a different defect class. |
| `log_conviction` | **Called** from `api/diagnostics.py:1055`. *Called but manually only*, so calibration history never fills. |
| `known_shortfall_usd` | **Read** in `frontend/src/components/sections/equity/PortfolioAnalyticsSection.tsx:178`. |
| `notional_local` | **Read** at `api/calculations/stock_timing.py:285` and in tests; 12 hits. |
| `reference_price` | **Read** at `api/routers/fund.py:793`, persisted in `api/blotter_store.py`; 17 hits. |

The three fields appear to have been wired up by the four commits on this branch. The two functions are "wired to nothing useful", not "wired to nothing" — a detector for *defined-but-never-called* cannot find them, and neither can *returned-but-never-read*. Finding that class needs a third pass: **called but with no observable effect** (body only logs / writes nothing / returns a constant).

## Two false-positive classes this sweep had to learn

Both were caught by validation, not by the tool.

1. **Registry-by-decorator.** `@check(area, name)` in `scripts/audit_accuracy.py:102` appends the function to `CHECKS`, iterated at line 569. ~40 functions looked dead. Rule adopted: any decorator that is *called*, or any bare decorator not on a short pure-wrapper list, is presumed to register.
2. **Pydantic validators.** `@field_validator(...)` methods in `api/schemas/models.py` are discovered by pydantic at class-construction time and have no call site. 13 looked dead. Pydantic validators must be treated as registering, not as pure wrappers.

## Excluded: not dead

**9 framework hooks** — dispatched by a stdlib/test framework via override, invisible to any call scan:
`handle_starttag`, `handle_endtag`, `handle_data` (`api/ml/institutional/ingestion.py`, `HTMLParser` overrides) · `model_post_init` (`api/schemas/models.py:247`, pydantic) · `pytest_configure`, `pytest_collection_modifyitems` (`api/tests/conftest.py`) · `redirect_request` (`api/quant/leanrun.py:596`, urllib) · `seekable`, `readinto` (`api/marketdata/bbgfree.py:435,458`, file protocol).

**11 Lean SDK surface** — `api/quant/qcalgo.py` reimplements QuantConnect Lean's algorithm API. `IsWarmingUp`, `QuantityFilled`, `AverageFillPrice`, `RemoveAt`, `ToList`, `ContainsValue`, `is_long`, `is_short`, `absolute_holdings_value`, `margin_remaining`, `get_order_tickets` have no in-repo caller because the callers are *user-authored algorithm scripts*. Deleting them breaks the external contract. (`ToArray` in the same file is referenced from `api/quant/lean_plugin/FreeFundamentalDataProvider.cs:34`.)

## Genuinely dead: 62 functions on the `api/` surface

Two of the 62 — `_aio_to_thread` (`api/main.py:1309`) and `_load_data_or_fail` (`api/main.py:1545`) — sit in a file another agent is concurrently editing. Its changes there are 4 inserted lines in the router-registration region (~line 1050), far from both functions, so there is no textual conflict; re-check before touching them. The other 60 are in unmodified files.

Note for anyone re-running this: the git repo root is `~/Math_Model`, one level **above** this platform directory, so `git status --porcelain` reports paths prefixed with `macro_research_platform/`. Comparing those against platform-relative paths silently matches nothing.

**Scheduler / coordination** — highest consequence, see the defect below
```
api/report_scheduler.py:323            start_scheduler
api/report_scheduler.py:330            stop_scheduler
api/report_scheduler.py:282            get_latest_report
api/services/refresh_coordinator.py:221 refresh_all
api/services/refresh_coordinator.py:261 is_healthy
api/tasks/pipeline_tasks.py:26          get_db_pool
api/tasks/alternative_data_tasks.py:197 calculate_economic_phase_indication
```

**Validation that never runs**
```
api/data_freshness.py:94               validate_all_freshness
api/data_freshness.py:162              get_next_expected_release
```

**Services with dead public methods** (`price_service` 5, `regime_service` 3)
```
api/services/price_service.py:41,60,79,105,128   get_change_pct, calculate_percentile,
                                                 calculate_volatility, get_market_summary,
                                                 is_market_open_hours
api/services/regime_service.py:195,210,255       get_regime_as_dict,
                                                 get_sector_recommendations, get_factor_bias
api/services/regime_validation.py:117,449        classify_with_threshold,
                                                 compare_methods_historical
api/services/forecast_tracker.py:270,363         log_expected_returns,
                                                 log_portfolio_allocation
api/services/event_logger.py:18                  _is_async_context
```

**Tracking / logging that never accumulates** — same shape as `log_conviction`
```
api/performance/signal_tracker.py:547            record_all_modules
api/performance/bootstrap.py:21,210,331          bootstrap_signal_performance_from_backtest,
                                                 backfill_signal_predictions,
                                                 get_backtest_metrics_for_module
api/models_ml/recession_challenger.py:90,267,275 add_approved, log_retrain, retrain_log
api/models_ml/regime_hmm.py:312                  retrain_hmm
```

**Brokerage**
```
api/brokerage/order_manager.py:146,201,267       place_limit_order, execute_strategy_signal,
                                                 get_order_history
api/brokerage/portfolio_sync.py:230,262          get_position_history, get_trade_performance
```

**Repository / cache / normalisation**
```
api/repository/macro_repository.py:27,66         get_metric, get_metrics_by_category
api/repository/market_repository.py:71,75        get_price_with_metadata, get_all_with_metadata
api/price_cache.py:166,244                       get_last_update, is_cache_fresh
api/utils/cache.py:70                            get_age
api/normalization/fx.py:96                       convert_currency
api/normalization/macro_series.py:105,132        calculate_yoy_growth, annualize_monthly_rate
api/providers/fred_provider.py:280               fetch_multiple
api/providers/news_provider.py:234               add_feed
```

**Calculations / misc**
```
api/calculations/regime.py:313                   get_all_regimes
api/calculations/signals.py:170,179              generate_conviction, generate_signal_state
api/regime_context.py:27,32                      is_inflationary, is_above_trend_growth
api/logging_config.py:113                        get_logger
api/main.py:1309,1545                            _aio_to_thread, _load_data_or_fail
api/handlers/business_handler.py:59              _rec_price
api/source_monitor.py:53                         _sec_latest
api/stock_ideas.py:204                           _bulk_prices
api/quant/codelab.py:1753                        _capped_simplex
api/quant/market_rules.py:41                     _ph_lot
api/quant/optresearch/simulate.py:41             tier_of
api/quant/proof.py:233                           watch_add
```

`src/` has a further **192 confirmed-dead functions** (research library, consumed by the root `pipeline.py` and `examples/quickstart.py`). Not listed here — they are a separate decision from the product surface.

## Verified defect: the report scheduler is inert and reports itself healthy

This is the clearest instance of the dead-but-successful pattern, and it is confirmed by running the code, not by reading it.

1. `ReportScheduler` is **never instantiated anywhere outside its own module**. The only external reference in the entire repo is `api/services/runtime_status.py:112`.
2. That line reads `from api.report_scheduler import get_scheduler_info` — **`get_scheduler_info` does not exist**. The module's public names are `ReportScheduler`, `SCHEDULE`, `ScheduledReport`, `get_scheduler`, `start_scheduler`, `stop_scheduler`. Verified: `hasattr(api.report_scheduler, 'get_scheduler_info') is False`. The method the author meant is almost certainly `get_scheduler().get_status()` (`api/report_scheduler.py:293`).
3. The `ImportError` is swallowed and the handler returns **`"valid": True`** alongside `"status": "unavailable"`. A status consumer checking `valid` sees success.
4. `start_scheduler()` is never called, so even with the import fixed the scheduler would report on a thread that has never run. The `_scheduler.start()` at `api/main.py:464` is **APScheduler**, a different object — the comment there says so explicitly.

Net effect: scheduled HTML report generation does not happen, and the status surface that would reveal this reports `valid: True`.

## Pass B: 386 confirmed unread response fields

Keys produced in `api/` `return {...}` literals that appear nowhere in `frontend/src` and in no other backend file. Concentrated in `api/quant/leanrun.py` (25), `api/diagnostics.py` (16), `api/marketdata/dcf.py` (13), `api/brokerage/router.py` (10), `api/workflows/evidence.py` (9), `api/handlers/signal_handler.py` (9).

**Lower confidence than Pass A.** A response field can be consumed by a generic renderer (`Object.entries`, a column config built from data) and never appear literally, so this list needs per-key judgement before anything is removed. Full detail in `/tmp/deadpath_verified.json`.

## Recommended gate

`pyflakes` 4.0.1 is installed in `~/Math_Model/.venv` and is wired into **nothing** — no reference in any `.toml`, `.cfg`, `.ini`, `.yml`, `Makefile`, `.sh` or `.py` in the repo. It clears 841 backend files in seconds. That is why the `pd` NameError shipped. Adding it to the test suite or a pre-commit hook is the cheapest available prevention.

The two scripts in `/tmp` are the reusable version of this sweep. They encode the registry-decorator, pydantic-validator, framework-hook and Lean-SDK exclusions described above, and are worth keeping under version control rather than in `/tmp`.

## Addendum (post-sweep): `log_expected_returns` is wired

The sweep listed `api/services/forecast_tracker.py:270 log_expected_returns` under *Services with dead public methods*. It now has a caller: `api/handlers/dashboard_handler.py` logs every CMA forecast after `build_cma`, so one row per asset class per day accumulates in `forecast_history` (`insert_forecast` upserts on model/date/horizon/day).

Its signature changed, because the reason it had no caller was a genuine methodology gap rather than a forgotten call. `api/calculations/cma.py` decomposes equities as earnings yield + 10Y breakeven inflation and bonds as the 10Y yield alone, over **5 asset classes** — while the `regime_premium` the method demanded has no producer. The only candidate, `REGIME_PREMIUMS` in `api/services/expected_returns_validation.py`, is never read, is keyed to **11 sector ETFs** that share no member with the CMA's asset universe, and cites a provenance ("from main.py") that does not exist: `main.py` holds only `REGIME_BASE_SCORES`, four classification scalars from −0.60 to +0.60, in different units and a different shape. The method now takes the CMA's own `components` dict, so nothing is recorded that a producer did not compute, and no confidence bounds are stored because the CMA models no forecast uncertainty.

`log_portfolio_allocation`, listed on the same line, is **still dead**.

The rows it writes are also scored now, which closes the other half of the pattern this sweep keeps finding. `update_realized` was reachable only through `POST /api/diagnostics/forecasts/{forecast_id}/realized`, with the candidates listed by `GET /api/diagnostics/forecasts/unrealized`, so expected-return history would have accumulated forever without a single realized value against it — the same shape as `log_conviction`, called but manually only, so its calibration history never fills. `backfill_expected_returns_realized` runs off the dashboard refresh and scores a forecast once the year following it has closed, using the two years of dated daily closes the dashboard already loads for the CMA proxies, so it fetches nothing. The realized figure is that year's return annualized to the same basis as the forecast, which means a CMA logged today is first scored a year from today: a long-run expectation compared against a partial window would file noise as a measurement.

Worth noting while establishing this: the 476 rows in `expected_returns_history` are synthetic, not research history. All were written in an 11-hour burst on 2026-05-06/07, every hour's row count divisible by 11 (the sector count), the `regime_premium` values form a ladder of multiples of 1.2 (XLE 21.6 where `REGIME_PREMIUMS` says 2.0), and `realized_return` is NULL for all 476 — so the validator's accuracy metrics have never had an observation to score. That table's only writer is `POST /api/diagnostics/expected-returns/log-forecast`, which nothing calls automatically. It is a separate path from `forecast_history` and was left untouched.
