# Dead-API triage brief — 44 functions on the `api/` surface

**Status:** research not started. This file is a complete, self-contained brief. It assumes you
have seen none of the conversation that produced it.

**Goal:** for each of 44 functions that a dead-code sweep found with no caller anywhere in the
repo, decide whether it should be wired up, deleted, or escalated as a product decision — with
evidence. **Research only. Do not fix, wire, delete, or refactor anything.** The output is one
document, so the owner can make 44 informed decisions at once instead of discovering them one at
a time.

A previous session attempted this and timed out part-way with no output. Budget accordingly:
this is wide and mechanical, not deep. Aim for a correct verdict with cited evidence on all 44
rather than exhaustive analysis of the first 10.

---

## Hard rules

1. **Do not edit, delete, create, stage, or commit any source file.** The only file you may
   write is the deliverable named at the end of this brief.
2. **Never write to `api/main.py`.** Another agent has been editing it concurrently. Read it
   freely. Two of the 44 functions live in it — those are read-only triage.
3. **Never run** `git add`, `git commit`, `git checkout`, `git stash`, `git reset`, or
   `npm run build`. `git status`, `git log`, `git show`, `git grep`, `git ls-tree` are fine.
4. **Never run the frontend test suite** (`cd frontend && npx vitest run`). It probes a live
   backend on `127.0.0.1:8000` and can trigger ML retrains that rewrite git-tracked files under
   `data/`, including `data/us_economic_data.csv`.
5. **Never ask the user a question.** There is no user in a sub-session. A previous sub-session
   idled permanently and produced nothing because it reached a design question and had nobody to
   ask. If a verdict needs an owner decision, record it as `DECIDE` and write the question down.
6. **Do not guess.** If you cannot establish what a function needs or who would call it, say so
   and mark confidence low. A confidently wrong `DELETE` is the worst possible output here,
   because acting on it destroys code the owner may want.

---

## Environment

| Thing | Value |
|---|---|
| Platform dir | `/Users/daltonyuen/Math_Model/macro_research_platform` (call it `PLAT`) |
| **Git root** | `/Users/daltonyuen/Math_Model` — **one level ABOVE `PLAT`** |
| Python | `/Users/daltonyuen/Math_Model/.venv/bin/python` (from `PLAT`: `../.venv/bin/python`) |
| Test cmd | `cd PLAT && ../.venv/bin/python -m pytest api/tests/<file>.py -q` |
| Branch | `fix/macro-os-repair` — ~50 commits unpushed. **Never push.** |

**The git-root trap.** `git status --porcelain` and `git diff` report paths prefixed with
`macro_research_platform/`, while `git add` and `git ls-tree` resolve pathspecs relative to your
cwd. Comparing platform-relative analysis paths against prefixed porcelain paths silently matches
nothing — a prior session reported "zero collisions with the other agent's edits" that way and had
to retract it. Normalise before comparing, or use
`git status --porcelain -- <cwd-relative-path>`, which resolves correctly. Never read an empty
intersection between two path sets as evidence until the path *forms* are confirmed identical.

**`pytest-asyncio` is not installed** in the venv (though `api/requirements.txt` lists it), so an
`async def` test would run in CI and silently no-op locally. The repo convention is plain
`def test_*` driving coroutines with `asyncio.run(...)`. Do not add the dependency.

---

## Two databases — this will bite you

Verified. There are two live SQLite files and they hold different domains:

| File | Size | Resolver | Holds |
|---|---|---|---|
| `PLAT/database/macro_platform.db` | ~940 KB | `database/db.py:18` `DB_PATH` | `forecast_history`, `expected_returns_history`, `portfolio_allocation_history`, regime/conviction/nowcast history |
| `PLAT/api/macro_terminal.db` | **~42 MB** | `api/core/app_db.py:app_db_path()` | brokerage, order history, signal performance, accounts, fund registry |

`app_db_path()` exists precisely because modules "once hard-coded a stale copy at the project
root" (its own docstring). **Any triage of the brokerage or performance group must query
`api/macro_terminal.db`, not `database/macro_platform.db`** — a prior session reported tables
missing because it looked in the wrong file.

Both are gitignored (`*.db`, `.gitignore:130`), so **`git status` stays clean no matter what a test
writes to them.** Read them for evidence; do not write to them. If you run any test that touches
persistence, confirm it monkeypatches `database.db.DB_PATH` to `tmp_path` first — this repo has
already been bitten by a test writing to the live research DB.

---

## What is already established — do not redo

**The sweep tooling is fixed and its output is now trustworthy.** `PLAT/scripts/deadpath_sweep.py`
and `deadpath_verify.py` had two bugs, both fixed: the verifier counted a mention in *any* second
file as proof of life, including `docs/`, so the sweep report resurrected every candidate it named
(a name written about but never called is now a distinct `PROSE-ONLY` verdict); and the sweep did
not encode the framework-hook and Lean-SDK exclusions its own report claimed it did. All 44 below
are verified `PROSE-ONLY` — mentioned only in the report, called from nowhere.

**Six functions in the same sweep were already triaged.** Do not re-research them:

- `api/data_freshness.py:94 validate_all_freshness` — DELETE candidate. Batch wrapper over a
  superseded days-since-update heuristic. The module's own comment says freshness is now graded
  against the release calendar via `get_live_freshness`, and `api/main.py:1381` already loops the
  per-series `check_fred_data_freshness` directly.
- `api/data_freshness.py:162 get_next_expected_release` — DELETE candidate. Reads a hardcoded
  `EXPECTED_RELEASES` table whose dates have already passed (it says the next GDP release was
  2026-04-29). `_official_next_release` in the same file fetches the real calendar from FRED.
- `api/services/refresh_coordinator.py:221 refresh_all` — DELETE candidate. Just calls
  `refresh_prices()` and `refresh_macro()`, which `api/main.py:683,693` already schedule separately.
- `api/calculations/regime.py:313 get_all_regimes` — DECIDE. Returns `REGIME_CHARACTERISTICS`, but
  `/api/v1/regime-playbook` (`api/routers/research.py:576`) uses a *different* regime vocabulary,
  the `Regime` enum in `api/services/regime_service.py`. Two regime vocabularies coexist. Its
  sibling `get_regime_characteristics` IS live via `api/regime_data.py:406`.
- `api/regime_context.py:27 is_inflationary` and `:32 is_above_trend_growth` — KEEP-DEAD or
  DELETE. `@property` conveniences on a frozen dataclass. Their thresholds (inflation z > 0.3,
  growth z > 0) are not duplicated anywhere, so there is nothing to consolidate and no consumer to
  invent. Wiring them would mean manufacturing a call site.

**Three functions were wired this session** and are no longer dead — useful as worked examples of
what "wiring one properly" turned out to require: `log_expected_returns` and
`log_portfolio_allocation` (`api/services/forecast_tracker.py`) and `refresh_coordinator.is_healthy`.
Read `git show 6ac89706` and `git show 8d7697a3` before starting; they establish the house pattern.

**One of the 44 is already partly triaged.** `api/brokerage/portfolio_sync.py:262
get_trade_performance` is **provably broken**, independent of being dead. It does `SELECT *` from
`order_history` then indexes positionally: `r[3]` for the symbol (correct) and `r[5]` for
`avg_trade_size`. In `api/macro_terminal.db` the column order is `0 id, 1 timestamp, 2 order_id,
3 symbol, 4 side, 5 type, 6 qty, 7 filled_qty, 8 status, ...` — so index 5 is **`type`, a TEXT
column**. `sum(r[5] for r in rows)` raises `TypeError`, which the function's blanket `except`
swallows, so it can never return statistics. It is latent only because there are currently **0
filled orders**; with none it short-circuits to `{"message": "No trades in period"}`. The intended
column is `qty` (6) or `filled_qty` (7). Verify this yourself, then fold it into that function's
verdict — a broken function is not a straightforward WIRE.

---

## The 44 functions

```
api/brokerage/order_manager.py:146                 place_limit_order
api/brokerage/order_manager.py:201                 execute_strategy_signal
api/brokerage/order_manager.py:267                 get_order_history
api/brokerage/portfolio_sync.py:230                get_position_history
api/brokerage/portfolio_sync.py:262                get_trade_performance   (broken - see above)
api/calculations/signals.py:170                    generate_conviction
api/calculations/signals.py:179                    generate_signal_state
api/handlers/business_handler.py:59                _rec_price
api/logging_config.py:113                          get_logger
api/main.py:1327                                   _aio_to_thread          (READ ONLY)
api/main.py:1563                                   _load_data_or_fail      (READ ONLY)
api/ml/institutional/provenance.py:35              track_provenance
api/ml/institutional/training.py:54                fit_from_scratch
api/models_ml/recession_challenger.py:90           add_approved
api/models_ml/recession_challenger.py:267          log_retrain
api/models_ml/recession_challenger.py:275          retrain_log
api/models_ml/regime_hmm.py:312                    retrain_hmm
api/normalization/fx.py:96                         convert_currency
api/normalization/macro_series.py:105              calculate_yoy_growth
api/normalization/macro_series.py:132              annualize_monthly_rate
api/performance/bootstrap.py:21                    bootstrap_signal_performance_from_backtest
api/performance/bootstrap.py:210                   backfill_signal_predictions
api/performance/bootstrap.py:331                   get_backtest_metrics_for_module
api/performance/signal_tracker.py:547              record_all_modules
api/price_cache.py:166                             get_last_update
api/price_cache.py:244                             is_cache_fresh
api/providers/fred_provider.py:280                 fetch_multiple
api/providers/news_provider.py:234                 add_feed
api/quant/codelab.py:1753                          _capped_simplex
api/quant/market_rules.py:41                       _ph_lot
api/quant/optresearch/simulate.py:41               tier_of
api/quant/proof.py:233                             watch_add
api/report_scheduler.py:276                        get_latest_report
api/repository/macro_repository.py:27              get_metric
api/repository/macro_repository.py:66              get_metrics_by_category
api/repository/market_repository.py:71             get_price_with_metadata
api/repository/market_repository.py:75             get_all_with_metadata
api/services/regime_validation.py:117              classify_with_threshold
api/services/regime_validation.py:449              compare_methods_historical
api/source_monitor.py:53                           _sec_latest
api/stock_ideas.py:204                             _bulk_prices
api/tasks/alternative_data_tasks.py:197            calculate_economic_phase_indication
api/tasks/pipeline_tasks.py:26                     get_db_pool
api/utils/cache.py:70                              get_age
```

Work them in module clusters, not alphabetically — functions in one file usually share a verdict
and a single read of the module answers several at once.

---

## Method: ask the questions in this order

The recurring pattern in this repo is that **dead code is rarely dead because someone forgot a
call.** It is dead because the data it needs was never produced, or the endpoint it targets was
never built. All three functions wired this session turned out to be that shape, and two of them
needed their *signature* changed before an honest call site existed, because the field they
demanded had no producer.

So for each function:

1. **Read the body.** What does it return, and what does it need to compute it?
2. **Does the data it needs exist?** Find the producer, or establish that there is none. If there
   is none, it is not a WIRE — it is a DECIDE (build the producer?) or a DELETE.
3. **Is there a twin?** Several dead tracker methods have a *live* parallel implementation writing
   a different table. `api/services/portfolio_validation.py:145 log_allocation` is live via
   `api/diagnostics.py:1819`, and `api/services/expected_returns_validation.py` likewise. Check
   for a twin before recommending DELETE, and if there is one, say which of the two should survive.
4. **Would wiring it mislabel data?** This is the trap that mattered most this session. Two
   functions demanded a field no producer computed, and the only ways to fill it were to write one
   measured quantity into a field naming a different one, or to activate a constant table whose
   stated provenance did not exist. Both would have corrupted a durable accuracy record. If wiring
   a function requires inventing or mislabelling a value, the verdict is DECIDE, and you must name
   exactly which field has no honest producer.
5. **Is the function itself correct?** `get_trade_performance` is not. Others may not be —
   positional `SELECT *` indexing, blanket `except` that swallows real failures, and hardcoded
   constants that have gone stale are all present in this codebase. A function that is both dead
   and broken is a different verdict from one that is dead and sound.

---

## Context per cluster

**brokerage (5) and performance (4)** — `api/brokerage/router.py` (16 routes, prefix `/brokerage`)
and `api/performance/router.py` (7 routes, `/performance/signals`) appear in **no** `include_router`
anywhere. That is why this whole group looks dead. Whether those 23 routes should be mounted is a
product decision, not a bug, and it gates every verdict here. These use `api/macro_terminal.db`.
`api/performance/signal_tracker.py:547 record_all_modules` was previously investigated and is
blocked on a data-source decision, not on effort.

**price_cache (2)** — there appear to be three price caches: `api/price_cache.py` (module-level
`_PRICE_CACHE`), `_price_cache` in `api/main.py`, and `api/repository/market_repository.py`
(`MarketRepository`, whose `is_fresh()` IS used by `api/diagnostics.py:70,145` and
`api/services/price_service.py:125`). Establish which is authoritative before judging this pair;
if `price_cache.py` is superseded the verdict is probably DELETE for the module, not just these two
functions.

**models_ml (4) and ml/institutional (2)** — retraining and provenance. These are the most likely
to be genuine methodology decisions rather than wiring gaps. `api/models_ml/regime_hmm.py:312
retrain_hmm` and the `recession_challenger` approval/retrain-log trio look like a
human-in-the-loop workflow that was never given a UI or endpoint; establish whether the tables
they write exist and hold anything.

**quant (4)** — `api/quant/` is largely a research library consumed by the root `pipeline.py` and
`examples/`, and `api/quant/qcalgo.py` reimplements QuantConnect's Lean API whose callers are
user-authored algorithm scripts outside this repo (already excluded from the sweep). Check whether
these four are library internals with the same external-caller property, in which case the verdict
is KEEP-DEAD. Note `_capped_simplex` and `_ph_lot` are underscore-private, which changes the
analysis: a private helper with no caller is dead weight, not an API surface.

**repository (4)** — `get_metric`, `get_metrics_by_category`, `get_price_with_metadata`,
`get_all_with_metadata` are accessor methods on live repositories. Accessors are the weakest case
for deletion (they are the natural API of the class) and the weakest for wiring (nothing needs
them). Judge whether a *consumer* plausibly should exist, e.g. a diagnostics route that reports
metadata it currently cannot reach.

**normalization (3)** — `convert_currency`, `calculate_yoy_growth`, `annualize_monthly_rate` are
pure utilities. For these the question is whether something computes the same thing inline today;
if so the verdict is WIRE with a named call site, because that removes a duplicated formula. Grep
for the arithmetic, not just the name.

**scattered singles** — `logging_config.get_logger` (probably superseded by `logging.getLogger`;
check whether the module is imported at all), `utils/cache.get_age`, `report_scheduler.get_latest_report`
(the report scheduler's start/stop wiring exists only as an uncommitted change in `api/main.py`, so
note that dependency), `source_monitor._sec_latest`, `stock_ideas._bulk_prices`,
`business_handler._rec_price`, `tasks/pipeline_tasks.get_db_pool`,
`tasks/alternative_data_tasks.calculate_economic_phase_indication`, `calculations/signals.py`
`generate_conviction` / `generate_signal_state` (check whether `api/calculations/conviction.py` or
the signal stack already produces these — a twin is likely), and `services/regime_validation.py`
`classify_with_threshold` / `compare_methods_historical` (validation that never runs; establish
whether the comparison it offers is available elsewhere).

**A useful prior on tables.** Two durability tables turned out to hold nothing but synthetic data
from a single 11-hour burst on 2026-05-06/07: `expected_returns_history` (476 rows, every hour's
count divisible by 11, `realized_return` NULL for all of them) and `portfolio_allocation_history`
(46 rows, 2 distinct dates, all `method='risk_parity'`, zero scored). If a function writes to a
durability table, **query that table** — row count, distinct dates, and whether the
realized/scored column is entirely NULL. "It has never accumulated anything" is a material fact
for the verdict and takes one query.

---

## Verdict categories

- **WIRE** — a real, nameable consumer should call it. You must name the consumer file:line, state
  what data it needs, and confirm that data exists. If the signature would have to change for the
  call site to be honest, say what changes.
- **DELETE** — superseded, duplicated, or unreachable by design. You must name what supersedes it
  with file:line. If it is one of several functions that make a whole module dead, say so — the
  owner will want to delete the module, not nine functions.
- **DECIDE** — a genuine product or methodology choice. Write the exact question, and the
  consequence of each answer.
- **KEEP-DEAD** — an external contract, framework hook, or library surface that must exist even
  with no in-repo caller. Name the external consumer.
- **BROKEN** — not a verdict on its own; annotate whichever verdict applies with the defect, its
  file:line, and the mechanism. A function that is dead *and* broken must not be recommended for
  wiring without saying so.

---

## Deliverable

Write **`PLAT/docs/dead_path_triage_2026-11-12.md`** containing:

1. A summary table: `function | verdict | confidence | one-line reason`.
2. Counts per verdict.
3. A section per cluster with the evidence for each function — the file:line you actually read,
   and any query you ran with its result.
4. A section listing every `DECIDE` with the exact question for the owner, ordered by how much work
   the answer unblocks.
5. A section listing every function you could **not** verify, and why.
6. A short list of defects found along the way that are not about deadness at all (like
   `get_trade_performance`), since those may be worth fixing regardless of the triage outcome.

Do not hard-wrap at a fixed column width. Cite `file:line` for every claim. Where you inferred
rather than read, say so explicitly — the owner has repeatedly asked to be told which findings are
wrong, and treats an unverified lead presented as a fact as worse than no finding at all.

Then reply with: verdict counts, the 5 highest-confidence DELETEs, the 5 most promising WIREs,
every defect you found that is not about deadness, and anything that surprised you. Keep the reply
under 400 words — the detail belongs in the document.
