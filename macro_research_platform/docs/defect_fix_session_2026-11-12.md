# Defect-fix session — 2026-11-12 (fix-and-commit brief)

Branch `fix/macro-os-repair`. Worked from `docs/HANDOFF_fix_everything.md` (committed as
`0702c2ac`), `docs/dead_path_sweep_2026-11-12.md` and `docs/dead_path_triage_brief.md`.

Four fixes committed. Every claim below was observed by running code, querying the
database, or reading the cited lines — not inferred from a name. Where a sweep hit turned
out **not** to be a defect after reading it, that is recorded too, because three of them
would have been confidently wrong reports.

---

## 1. Committed

| Commit | Defect shape | What was wrong |
|---|---|---|
| `939ac06e` | 2 + 3 + 5 | `get_cache_status()` imported a `price_cache` singleton and a `get_cache_info()` method that exist nowhere, raised `ImportError` on every call it ever had, logged it at *debug*, and returned a **fabricated** inventory of three caches named `market_data` / `indicators` / `signals`, each `valid: True, age_seconds: 0`. No cache under any of those names exists in the backend. `get_system_health` degraded on `valid`, so the one component allowed to move the verdict off "healthy" could only ever answer valid. |
| `f022d19e` | 2 | `api/diagnostics.py health_cache()` returned the literal `"status": "healthy"` while its own payload carried `is_fresh` and `stale_entries`. `health_overall()` aggregates that status, so the cache leg of `/api/health/overall` was a constant. |
| `d3d1cdb8` | 7 + 9 | `EXPECTED_RELEASES` in `api/data_freshness.py` held two dates annotated "Next release" — CPI 2026-05-12 and the Q1 GDP advance 2026-04-29 — both ~6 months past. Its only reader `get_next_expected_release` has no caller. `validate_all_freshness` also has no caller. All three removed; supersession named in the commit body. |
| `c6c2dfe8` | 11 | `api/routers/fund.py model_scorecard()` (mounted at `api/main.py:1021`) ran two blocking SQLite queries inline in the coroutine while every other blocking call in the same handler used the file's own `_thread` helper. |

Test counts as they actually were: `test_runtime_status.py` 16 passed (10 before, 6 new);
`test_health_cache_status.py` 6 passed (new file, no prior coverage);
`test_model_scorecard.py` 3 passed (new file, no prior coverage);
`test_pyflakes_gate.py` 3 passed; `test_freshness_cache.py` + `test_desk.py` +
`integration/test_production_flows.py` 26 passed; `test_fund_limits_rebalance.py` +
`test_funds.py` 23 passed. Every new test was proven non-vacuous by reverting the source
file to `HEAD`, re-running, and confirming the expected subset failed
(6/6, 4/6 and 1/3 respectively); each file was restored byte-exact and verified with
`diff -q`. **The full suite was not run** — see §5.

---

## 2. Corrections to the prior documents

`docs/dead_path_sweep_2026-11-12.md` §"Verified defect: the report scheduler is inert and
reports itself healthy" is **substantially stale**. Three of its four numbered claims no
longer hold:

1. "`get_scheduler_info` does not exist" — **wrong.** It is defined at
   `api/report_scheduler.py:332` and is committed (`api/report_scheduler.py` is clean in
   `git status`). Verified `hasattr(api.report_scheduler, 'get_scheduler_info') is True`.
2. "The handler returns `"valid": True` alongside `status: unavailable`" — **wrong.** The
   `except` branch at `api/services/runtime_status.py` returns `"valid": False`. Running
   `get_scheduler_status()` today returns `{"valid": true, "scheduler": {"started": false,
   "running": false, "reports": {}}}` — a truthful report of an unstarted scheduler.
3. "`start_scheduler()` is never called" — **true at HEAD, and the fix is already in
   flight.** `git show HEAD:...api/main.py` has no reference to it; the *uncommitted* diff
   of `api/main.py` adds `start_scheduler(...)` at +34/+35 and `stop_scheduler()` at
   +48/+49. That is the other agent's work, and rule 1 forbids touching or committing it.
   Once it lands, this defect is closed and nothing further is needed.

`docs/dead_path_triage_brief.md` lists `api/main.py:1327 _aio_to_thread` and `:1563
_load_data_or_fail`; the sweep lists `:1309` and `:1545`. The line numbers have moved
again with the uncommitted `main.py` edits, so re-locate them by name before use.

---

## 3. Found and verified, deliberately NOT fixed

### 3.1 Two parallel durability records for allocations and expected returns — **DECIDE, highest value**

This is the most consequential finding of the session and it is fully verified.

The **automatic** path writes `forecast_history`:
`api/handlers/dashboard_handler.py:1079` → `forecast_tracker.log_portfolio_allocation`
(`api/services/forecast_tracker.py:372`) → `log_forecast` → `insert_forecast`
(`database/db.py:989`). Confirmed by query — `forecast_history` holds a
`model_name='portfolio_allocation'` row logged **2026-11-12** with
`json_extract(model_params,'$.method') = 'inverse_vol'`, plus five `expected_returns_*`
rows dated the same day. The wiring from commits `8d7697a3` and `6ac89706` **works**.

The **validators** read different tables:
- `api/services/portfolio_validation.py:182` is the only `INSERT INTO
  portfolio_allocation_history` in the repo; `:236`, `:253`, `:293` read and score it.
- `api/services/expected_returns_validation.py:190` is the only `INSERT INTO
  expected_returns_history`; `:244`, `:260`, `:304` read and score it.
- Both writers are reachable only through manual diagnostics POST endpoints
  (`api/diagnostics.py:1549`, `:1581`).

Queried state of `database/macro_platform.db`:

| Table | Rows | Distinct days | Realized column |
|---|---|---|---|
| `portfolio_allocation_history` | 46 | 2 (2026-05-06/07), all `method='risk_parity'` | `realized_return` non-null = **0** |
| `expected_returns_history` | 476 | 2 (2026-05-06/07) | `realized_return` non-null = **0** |
| `forecast_history` | 1902 | 50 (2026-05-06 .. 2026-11-12) | `realized_value` non-null = **4**, `realized_timestamp` = 5 |

**Consequence:** the allocation and expected-return the dashboard computes every day are
durably recorded, but in a table the validators never read. The validators' accuracy
metrics are frozen on the May synthetic burst and can only ever change when someone hits
the manual endpoint. Nothing bridges the two.

**Why I did not rewire it.** Rule 5 and the brief's own instruction ("establish which is
authoritative before touching anything, and report the rest"). Bridging is not a mechanical
fix: `PortfolioMetrics.method` is documented as `risk_parity | max_sharpe | hrp`
(`api/services/portfolio_validation.py:77`) while the automatic path logs `inverse_vol`, so
a caller filtering `get_allocation_history(method="risk_parity")` would still see nothing
after a naive migration. The two records also have different column vocabularies
(`risk_budget`, `concentration_hhi`, `turnover`, `transaction_costs` versus a
`model_params` JSON blob).

**What I checked and cleared:** the duplicate `CREATE TABLE portfolio_allocation_history`
in `database/db.py:289` and `api/services/portfolio_validation.py:54` are
**column-for-column identical** — a duplication, not a schema divergence. And
`compute_method_metrics` (`portfolio_validation.py:346-362`) is **honest** about having no
data: it returns `PortfolioMetrics(n_evaluated=0)` with every metric at its `None` default
rather than zeros. Neither is a defect.

**Question for the owner:** which record is authoritative for allocation accuracy —
`forecast_history` rows keyed by `model_name`, or the dedicated `*_history` tables? If the
former, the validators should read `forecast_history` and the dedicated tables should be
retired (naming the 46 + 476 synthetic rows as the reason). If the latter, the dashboard
path needs a second writer and the `method` vocabularies must be reconciled first. Either
answer also decides the fate of `REGIME_PREMIUMS` in
`api/services/expected_returns_validation.py`, which the sweep already established is never
read and cites a provenance that does not exist.

### 3.2 `api/price_cache.py` is a fully dead 250-line module — **DELETE candidate**

After commit `939ac06e` removed the last reference, **nothing** in the repo imports or
calls it. Verified by grep over `*.py`, `*.ts`, `*.tsx`, `*.md`, `*.sh`, `*.json`: the only
remaining hits are `api/main.py:107-109`'s unrelated `_price_cache` dict and prose in
`ARCHITECTURE.md`. Its `refresh_prices()` has no caller; `api/main.py:685` schedules
`refresh_coordinator.refresh_prices()` instead.

Its docstring is actively false and that is the reason to remove it rather than leave it:
"This is the ONLY place in the entire backend that fetches live market prices" (the
coordinator's `YahooFinanceProvider` does), "Cache refreshes every 60 seconds via
scheduler" (nothing schedules it), and the closing NOTE "the APScheduler fires the first
refresh 60s after startup via lifespan" (it fires the coordinator's).

Superseded by, with file:line — storage `api/repository/market_repository.py:20`,
fetch `api/services/refresh_coordinator.py:94`, read API
`api/services/price_service.py:22`. Left for the owner because deleting 250 lines is not a
side-effect of a health fix.

### 3.3 `api/core/auth.py` — a dead second auth path wearing the shape of a live defect

`get_user_from_db` (`:58`) is `async def` and opens SQLite inline, and
`authenticate_user` (`:83`) runs bcrypt on the loop — the same shape as the scorecard
defect, and on the face of it worse because `get_current_user` (`:93`) is a FastAPI
dependency. **It never runs.** `get_current_user` is referenced only by
`require_permission` (`:129`), and `require_permission` has **zero** call sites repo-wide.
The live auth path is `api/core/access.py::current_user` plus
`api/core/accounts.py::check_login`, and the real login route already wraps its blocking
work correctly (`api/routers/auth.py:70`, `await asyncio.to_thread(accounts.check_login,
...)`). The module's crypto helpers *are* live (`verify_password` from
`api/core/mfa.py:208`, `api/core/accounts.py:89,113,224,233,239`,
`api/routers/auth.py:124,129`), so the module cannot simply be deleted.

Two further observations, moot while the code is dead: `get_user_from_db` leaks its
connection on any exception (`conn.close()` is only on the happy path, no `try/finally`),
and `get_db_path` (`:50`) hand-builds `api/macro_terminal.db` instead of calling
`api/core/app_db.py::app_db_path()`, which its own docstring says exists precisely because
modules once hard-coded a stale path. It currently resolves to the same file, so this is a
duplication risk rather than an active bug.

**DECIDE:** delete the four dead async functions plus `require_permission` and
`oauth2_scheme`/`token_blacklist` if nothing else uses them (requires editing
`api/core/__init__.py:6-22`, which re-exports them), or leave them as the documented
superseded path. I did not delete: the blast radius reaches the package's public
`__init__`, and the crypto helpers in the same module are load-bearing.

### 3.4 `MarketRepository._cache_ttl` is a dead switch

Set from the constructor parameter at `api/repository/market_repository.py:52` and read
from **nowhere**; `is_fresh()` (`:87`) hardcodes `max_age_seconds: int = 120`. A caller
passing `MarketRepository(cache_ttl_seconds=300)` would believe freshness is graded at 300
seconds. It is not.

**Not fixed on purpose.** Wiring the parameter up would halve the effective window from
120s to the configured 60s for the two live consumers of `is_fresh()` —
`api/repository/market_repository.py:147` inside `get_metadata()`, which
`api/diagnostics.py` serves on `/api/health/data` and `/api/health/cache`, and
`api/services/price_service.py:125` — and with the refresh scheduled every 60 seconds a
60-second TTL would start reporting staleness between refreshes on ordinary jitter. That is
a behaviour change dressed as a cleanup. **DECIDE:** should freshness be 60s (the
configured TTL) or 120s (twice the refresh interval, the current effective value)? Then
either delete the parameter or make `is_fresh()` honour it.

### 3.5 `health_overall`'s `"failed"` branch is unreachable

`api/diagnostics.py` aggregates three statuses and branches on `"failed" in statuses`, but
no leg this file produces can ever return `"failed"` — `health_data`, `health_providers`
and (now) `health_cache` all answer only `"healthy"` or `"degraded"`. Unreachable rather
than wrong; giving it a producer would mean inventing a severity nothing else in the file
distinguishes. Left alone and recorded.

### 3.6 `conviction_history` scores one horizon out of four

Queried: 104 rows over 87 distinct days, all in **2024** (2024-01-01 .. 2024-12-28).
`realized_return_1m` is non-null for **104/104**; `realized_return_3m`, `_6m` and `_12m`
are non-null for **0/104** — even though every one of those horizons has long since
elapsed for a 2024 conviction. Either the 3m/6m/12m scorers have never run or they cannot
reach this data. Not investigated further; the sweep's note that `log_conviction` is
"called but manually only" (`api/diagnostics.py:1063`, not `:1055` as the sweep records)
is the likely related cause.

**Next cluster to pick up** if the allocation question in §3.1 is answered, because it is
the same shape: a durability record whose scoring half never runs.

---

## 4. Sweeps that came back clean — negative results

These shapes were hunted mechanically across `api/` (and `database/` where noted) and
found **empty**. Recorded so the next session does not repeat the work:

- **`except` branch returning a success-shaped dict** (`valid`/`success`/`ok`/`healthy`/
  `is_fresh`/`available`/`ready`/`complete` = literal `True`): **0** hits. AST walk over
  every `ExceptHandler` in `api/`, tests excluded. This shape is gone.
- **Argument-count mismatch on a resolvable call** (the shape that produced the
  `get_freshness_summary()` `TypeError`): **0** hits across `api/` + `database/`. The
  detector resolves bare names through `from api... import` and `import api...` aliases,
  skips builtins, skips names locally rebound in the enclosing function, skips `*args` /
  `**kwargs` signatures and starred call sites, and requires a unique signature. A first,
  looser version produced 181 hits that were all false positives from builtins (`all`,
  `filter`) and local bindings (`r`, `c`, `ev`) — that is why the precision guards exist.
  **The detector was validated** against a synthetic two-module bug
  (`from api.callee import needs_two` / `needs_two()`) and flagged it, so the zero is
  meaningful and not a vacuous pass.
- **`TODO` / `FIXME` in non-test `api/` code**: **0**. The only `NotImplementedError`s are
  in `api/quant/qcalgo.py`, which is the Lean SDK reimplementation where raising is the
  documented contract, plus two legitimate `pass  #` comments in `api/pe/lbo.py:457` and
  `api/marketdata/china_transport.py:194`.
- **Positional indexing over `SELECT *`** (the `get_trade_performance` shape): the
  remaining `SELECT *` sites in `api/brokerage/portfolio_sync.py:251,328`,
  `api/quant/store.py`, `api/quant/optresearch/registry.py`, `api/pe/*`,
  `api/blotter_store.py`, `api/marketdata/usertools.py` and `api/models_ml/*` all set
  `conn.row_factory = sqlite3.Row` and convert with `dict(row)` or index by name. No
  positional `r[<digit>]` over a `SELECT *` remains. `portfolio_sync.get_trade_performance`
  was already fixed in `051a02c7`.

### Sweep hits that are NOT defects (read, and cleared)

Reporting these as defects would have been exactly the confidently-wrong finding the owner
asks to be told about:

- `api/tasks/llm_tasks.py:236` `"status": "success"` — sits inside
  `if response.status_code == 200:`, with an `else` returning `"status": "error"` and an
  `except` returning `"status": "error"`. Honest.
- `api/brokerage/router.py:437` `"status": "healthy"` — the `except` re-raises
  `HTTPException(500)`, so it cannot report a false success, and `records_available` sits
  beside it. Also moot: `api/brokerage/router.py` is mounted nowhere.
- `api/main.py:1279` `"status": "ok"` — **not read.** Rule 1 forbids writing `main.py` and
  I did not examine it. Listed only for completeness of the sweep output; treat as
  unverified.

---

## 5. What I could not verify, and why

- **The full test suite was never run.** Only the files named in §1. `api/tests/` is large
  and several modules probe live data sources, so a full run was outside what I could
  attribute cleanly. Do not read §1's counts as a green suite.
- **No frontend verification at all.** Rules 3 and 4 forbid `npm run build` and
  `npx vitest run`. Commits `939ac06e` and `f022d19e` changed response payloads: the
  `caches` key with its three fabricated sub-caches is **gone** from
  `get_cache_status()`, replaced by `refreshed` / `cache_type` / `symbols_cached` /
  `stale_symbols` / `age_seconds` / `last_update`. Grep over `frontend/src` for
  `ttl_seconds`, `age_seconds`, `cache_type` and `"caches"` returned **nothing**, and the
  only frontend mention of the routes is in the generated `src/types/api-generated.ts`, so
  no consumer appears to read the removed keys. That is a grep, not a typecheck —
  `npx tsc --noEmit` in `frontend/` is still owed. `api-generated.ts` must **not** be
  regenerated (rule 3).
- **`api/main.py:1279`** — see above, not read.
- **Whether the uncommitted `start_scheduler()` wiring in `api/main.py` actually starts the
  thread at runtime.** I confirmed the lines exist in the working-tree diff and nowhere in
  HEAD. I did not run the server.

---

## 6. Exact diff the owner needs for `api/main.py` (rule 1 — not applied)

Nothing. Every fix in this session was contained in files I was allowed to write. The only
`main.py` change this work implies is the scheduler start/stop pair, and the other agent
has **already written it** — it is present in the uncommitted diff at +34/+35
(`start_scheduler`) and +48/+49 (`stop_scheduler`). No action needed beyond landing that
diff.

---

## 7. Questions for the owner, ordered by how much they unblock

1. **§3.1** — which allocation/expected-return durability record is authoritative:
   `forecast_history` by `model_name`, or the dedicated `*_history` tables? Blocks the two
   validators from ever scoring live data, and decides whether 522 synthetic rows get
   retired or a second writer gets built.
2. **§3.4** — should market-cache freshness be graded at 60s (the configured
   `cache_ttl_seconds`) or 120s (what `is_fresh()` actually uses)? Blocks removing a dead
   constructor parameter that currently misleads any reader.
3. **§3.2** — delete `api/price_cache.py` (250 lines, no reference, false docstring)?
4. **§3.3** — delete the dead async auth path in `api/core/auth.py` and its re-exports in
   `api/core/__init__.py`, or keep it as the documented superseded path?
5. **§3.6** — is the 3m/6m/12m conviction scoring supposed to run automatically? It has
   produced zero values across 104 rows whose horizons have all elapsed.

## 8. Next cluster to pick up

`api/services/conviction_calibration.py` and the `conviction_history` scoring half
(§3.6) — same shape as the allocation split, already quantified, and the query to resume
from is in §3.6. If question 1 gets answered first, do that instead: it is worth more.

---

# Addendum — same session, after the owner said "choose the most effective options"

Four further commits. Questions 1, 2 and 3 from §7 are now answered and acted on; question
4 (conviction scoring) is **diagnosed** but deliberately not built. Sections 3.2, 3.4 and
part of 3.1 are superseded by this addendum.

| Commit | Question | Decision and action |
|---|---|---|
| `c972014e` | Q2 — freshness 60s or 120s? | **120s**, and `is_fresh()` now honours `_cache_ttl` instead of hardcoding. The constructor default moved to 120 because that is the value actually in force and the right one: the coordinator refreshes every 60 seconds (`api/main.py:684-688`), so a window equal to the interval would read scheduling jitter as stale. Effective behaviour unchanged for both callers; the dead switch is gone. |
| `f108990a` | Q3 — delete `api/price_cache.py`? | **Deleted**, 254 lines. Zero code references after `939ac06e`, no `importlib`/`__import__` path, and its docstring made three false claims about being the sole price source and being scheduler-refreshed. |
| `a0f4347c` | Q1 — which record is authoritative? | **Neither was rewired** — see below. The diagnostics surface now states that its zero is structural. |
| — | Q4 — conviction 3m/6m/12m | **Diagnosed, not built.** Mechanism in §9. |

## 9. Q4 answered: why conviction scoring fills only the 1-month column

`ConvictionCalibrator.update_realized_return` (`api/services/conviction_calibration.py:188`)
takes `horizon: str = "1M"` and maps it to a column at `:206-209`. It has exactly **two**
callers in the repo, both manual diagnostics endpoints — `api/diagnostics.py:1073` and
`:1099` — and there is **no automatic backfill for convictions at all**. Expected returns
got one (`backfill_expected_returns_realized`, wired into the dashboard refresh at
`api/handlers/dashboard_handler.py:1064`); convictions never did. So the 104/104 versus
0/104 split is not a broken scorer — it is that the only scorer is manual, defaults to `1M`,
and whoever ran it took the default.

`compute_conviction_buckets("3M")` returns `[]` with a log line "Insufficient realized data:
0". Honest, but an empty list does not distinguish "no data" from "no buckets matched", and
the route at `api/diagnostics.py:922` passes it straight through. Same shape as the
expected-returns surface fixed in `a0f4347c`, one level milder.

**Not built, and why:** an automatic conviction backfill needs to know which instrument a
conviction is about, in order to fetch a realized return for it. I did not establish that
from the schema, and guessing a proxy would write an invented number into a column whose
whole purpose is scoring accuracy — rule 5. **This is the one item that still needs an
owner answer:** what is the realized return of a conviction measured against? Once that is
named, the backfill is a close copy of `backfill_expected_returns_realized`.

## 10. Still outstanding

1. ~~**`api/core/auth.py` dead async path — verified, recipe written, not executed.**~~
   **Done in `6825567c`.** All four functions plus `oauth2_scheme`, `token_blacklist` and
   the seven newly-unused imports are gone, and the re-exports were dropped from
   `api/core/__init__.py`. The connection leak went with `get_user_from_db`. Verified by
   re-running the whole offline backend group (1922 passed / 29 skipped, identical totals to
   before the deletion) plus the torch group (68 passed) and 47 targeted auth tests — a
   package `__init__` change is not something to clear on targeted files alone. The original
   verification stands: `get_user_from_db` (`:58`), `authenticate_user` (`:83`),
   `get_current_user` (`:93`) and `require_permission` (`:128`) had no consumers outside the
   re-export list, and the supersession is live — `api/core/access.py:159 require_roles` has
   **50** call sites and `:154 current_user` has **10**.
2. ~~**Frontend typecheck still owed.**~~ **Done — `npx tsc --noEmit` exits 0** (TypeScript
   5.9.3, no output, no errors). That closes the only verification gap on the two commits
   that changed response payload shape (`939ac06e` removed the fabricated `caches` key,
   `a0f4347c` changed `/expected-returns/sector-metrics`): the frontend compiles against
   both. `api-generated.ts` was not regenerated.
3. **RETRACTED — `ARCHITECTURE.md` was never stale about `price_cache`.** An earlier
   revision of this note claimed `ARCHITECTURE.md:219,323,326` described the deleted
   `api/price_cache.py` and now referred to nothing. That is wrong, and it was inferred from
   a grep hit rather than read. Those lines document `api/utils/cache.py`'s `TTLCache`, which
   exists (`class TTLCache` at `:11`, `get(fetch_fn)` at `:28`); `price_cache` in the example
   at `:323` is a **local variable name**, and `:219`'s `(price_cache, etc.)` sits under a
   box labelled `api/utils/cache.py`. `api/utils/cache.py` contains no occurrence of
   `price_cache` at all. No edit to ARCHITECTURE.md is warranted, and none was made.

   The accurate finding underneath is different and smaller: `TTLCache` is exported at
   `api/utils/__init__.py:2,28` but has **no consumer anywhere in `api/`** — the only hits
   are the re-export itself — so ARCHITECTURE.md §4 "TTL Caching / Centralized cache
   management" documents a facility nothing uses, and `api/utils/cache.py:70 get_age` was
   already on the sweep's dead list. Left alone deliberately: it is a general-purpose
   utility exported as package API, which is the weakest case for deletion, and retiring it
   is a decision about the documented architecture rather than a defect fix.
4. ~~**The full backend suite was still never run.**~~ **Done — see §12. It is green.**

## 11. Verification added in the addendum

- **No live-database pollution.** `a0f4347c`'s tests genuinely write (they call
  `log_forecast` and `update_realized_return`), so the live `database/macro_platform.db` was
  re-queried before and after: `expected_returns_history` 476, `portfolio_allocation_history`
  46, `forecast_history` 1902, `conviction_history` 104 — unchanged, and `order_history` in
  `api/macro_terminal.db` still 0. The `db` fixture monkeypatching `database.db.DB_PATH` to
  `tmp_path` is what makes that true; copy it from `api/tests/test_forecast_db.py:9`.
- **One of my own tests was wrong and was caught.** It logged 3 unscored and 12 scored rows
  into the same sector; `update_realized_return` keys on date+sector, so it scored all 15 and
  the two verdicts could not be distinguished. It now uses two sectors. Recorded because the
  assertion `n_evaluated == 12` failing with `15` is the only reason this surfaced — a looser
  assertion would have passed and proved nothing.
- **Test counts as they actually were:** 50 passed across
  `test_expected_returns_surface.py` (5, new), `test_health_cache_status.py` (6),
  `test_runtime_status.py` (16), `test_market_repository_freshness.py` (4, new),
  `test_model_scorecard.py` (3), `test_pyflakes_gate.py` (3), `test_forecast_db.py` (13).
  Separately 57 passed / 1 skipped for the `price_cache` deletion check. Non-vacuity was
  proven for each new file by reverting the source to `HEAD` and confirming 2/4, 5/5 and the
  earlier 6/6, 4/6, 1/3 failed, restoring byte-exact with `diff -q` every time.

## 12. The full backend suite, run properly — green

`pytest api/tests` **cannot be run as one command**, and discovering that is worth recording.
`api/tests/conftest.py:93-100` calls `pytest.exit(..., returncode=4)` when `torch` is in
`sys.modules` and `MACRO_TEST_TORCH != "1"`, because torch's `libiomp5.dylib` and LightGBM's
`libomp.dylib` export the same OpenMP symbols and dyld resolves them by flat lookup — fitting
a LightGBM model once torch is loaded segfaults the interpreter at a test that looks
unrelated, and which test dies moves between runs. A naive full-tree run therefore produces
`no tests ran in 12.64s` and exit code 4, which reads like a broken suite rather than a
deliberate guard.

The supported commands are the two Makefile groups. **`make` uses bare `pytest`, which on this
machine resolves to the system `/Library/Frameworks/Python.framework/Versions/3.12/bin/pytest`,
not `~/Math_Model/.venv`** — so the groups were run expanded against the venv interpreter
instead, keeping the Makefile's own `MACRO_TEST_OFFLINE=1` and ignore list:

| Group | Command | Result |
|---|---|---|
| `test-backend` | `MACRO_TEST_OFFLINE=1 ../.venv/bin/python -m pytest api/tests --ignore=api/tests/integration` + the four torch files ignored | **1922 passed, 29 skipped, 0 failed** in 8m18s |
| `test-torch` | `MACRO_TEST_OFFLINE=1 MACRO_TEST_TORCH=1 ../.venv/bin/python -m pytest` on the four torch files | **68 passed, 0 failed** in 12s |

**1990 passed, 29 skipped, zero failures** across everything that runs offline. Not run, by
design: `api/tests/integration` and `tests/` (`make test-live`, need the API on :8000),
`make test-network` (live Yahoo/FRED/SEC and LEAN in Docker), and `make test-frontend`
(forbidden — probes :8000 and can rewrite git-tracked `data/us_economic_data.csv`).

### Pollution check

Both live databases were copied to
`~/.qwen/macro-platform-snapshots/db-20261112-221828/` **before** the run, and all 123 table
row counts across both files were diffed against the baseline afterwards: **identical, no
change**. This matters because the suite includes tests that call persistence functions, and
both files are gitignored so `git status` would never have shown a write. `MACRO_TEST_OFFLINE=1`
is what keeps the data-refresh paths from firing.

`git status` went from 117 entries at session start to 121; the four new paths
(`.qwen_checklist.md`, `.qwen_scratch_diag.py`, `api/ml/institutional/registry.py`,
`api/tests/test_ml_lifecycle.py`) are the other agent's and none of the 117 disappeared.
`data/us_economic_data.csv` was already modified before this session began and was left
untouched.

### One caveat on attribution

A **second, concurrent full-suite run** was executing in this checkout while the backend group
ran (PID 19053/19054, logging to `/tmp/backend_suite.log`, launched with
`MACRO_TEST_OFFLINE=1 /Users/daltonyuen/Math_Model/.venv/bin/python -m pytest api/tests ...`).
It is not this session's. Two runs sharing the same live SQLite files could in principle
contend, and any DB write during the window is not attributable to one run or the other —
though the baseline diff came back clean, so neither wrote. Worth knowing before treating a
future flake in this repo as real: check for a sibling pytest process first. **§13 revises
this: the second run's diff was not clean, and the rows turned out to be the application's,
not the suite's.**

## 13. Three rows appeared in the live application database, and they are not test pollution

After the second backend run (the one that cleared the auth deletion), diffing all 123 table
counts against the pre-session baseline showed three changes in `api/macro_terminal.db`:
`decision_log` 247→248, `gov_model_pnl` 6→7, `nav_history` 20→21. Reading the rows settled
it, and none of them came from pytest:

- `decision_log` id 545 — `action='login'`, `user='admin'`, `rationale='admin signed in'`,
  `ts='2026-11-12T22:47:29+00:00'`. Written by the login route's `audit_store.add_decision`
  call at `api/routers/auth.py:86`.
- `nav_history` — the row dated `2026-11-12`, `recorded_at='2026-11-12T22:47:03+00:00'`,
  nav 25000.0 GBP, regime `recovery`, 0 positions. The previous row is `2026-11-11T23:01`,
  so this is that day's snapshot, taken 26 seconds before the login.
- `gov_model_pnl` — `model_id=1, date='2026-11-12', pnl=0.0`, the matching daily roll,
  written by the `ON CONFLICT DO UPDATE` at `api/governance.py:865`.

A suite running under `MACRO_TEST_OFFLINE=1` neither posts to `/api/auth/login` nor takes a
NAV snapshot; these are a real session against a running backend, which is consistent with
the concurrent agent activity already noted. **They were deliberately left in place.** A
pre-run copy of both databases exists at
`~/.qwen/macro-platform-snapshots/db-20261112-221828/`, and restoring it would have deleted a
genuine audit record and a day's NAV snapshot to make a diff look tidy. Both files are
gitignored, so nothing in version control would have shown the loss.

**Two methodological notes, recorded because both nearly produced a wrong claim.**

1. A background-task "completed" notification arrived while the suite was still at 70%.
   The status file still said `running` and `pgrep` still showed the interpreter. The first
   DB diff was taken against that mid-run state, which is why it could not be attributed.
   Confirm completion from the run's own output — this log ends with a summary line, `EXIT=`
   and a `DONE` marker — not from a task notification.
2. The claim in §10 item 3 about `ARCHITECTURE.md` was inferred from a grep hit and was
   wrong; reading the lines showed they document a different module. It is retracted there
   rather than quietly deleted, since the retraction is the useful part.

**Final state.** Fourteen commits including the two that carry this note, `api/main.py` never
touched, zero collisions with the other agent's files (compared with the
`macro_research_platform/` prefix normalised on both sides).
Offline verification complete: 1922 passed / 29 skipped backend, 68 passed torch,
`npx tsc --noEmit` exit 0. Still not run, and still requiring a live server or network:
`make test-live` (`api/tests/integration`, `tests/`), `make test-network`, and
`make test-frontend`.

## 14. The `normalization` cluster, worked — one broken body, two honest no-ops

`docs/dead_path_triage_brief.md` lists three dead pure utilities in `api/normalization/` and
asks, for these specifically, whether something computes the same thing inline today — because
if so the verdict is WIRE with a named call site, since that removes a duplicated formula.
Grepping for the arithmetic rather than the name answers all three.

**`fx.convert_currency` — dead AND broken; fixed in `f09f336f`.** Both lookups were inverted
against the convention the same file states twice (`FX_RANGES` annotates `"EURUSD"` as "USD per
EUR"; `normalize_fx_rate` sets `base=pair[:3]`, `quote=pair[3:6]`). Measured on the live
function: 100 EUR at `EURUSD=1.08` → **92.59259** instead of 108.0; 100 USD at `USDJPY=150` →
**0.6667** instead of 15000; 15000 JPY back → **2250000** instead of 100. The two errors are
reciprocals, so a round trip returned 1/1.1664 of the original. This is the clearest instance
yet of the brief's rule that deadness says nothing about whether a body works — and the obvious
future caller is converting a fill into the account currency, where an inverted rate corrupts a
durable trading record silently instead of raising.

**No call site was manufactured for it.** The live currency path never uses a pair-keyed rate
table: `api/routers/stock.py:149 _usd_per_unit` returns one "USD per unit of quote currency"
scalar, supplied via `api/handlers/portfolio_analytics.py` to `api/routers/book.py:89-94` and
`api/routers/fund.py:479-485`, and `api/quant` scales pandas columns by it. Wiring
`convert_currency` in would mean either reshaping that path or handing it a rate dict nothing
produces. So it is correct and tested and still uncalled, which is a better state than wired
with a fabricated rate table. **13 tests** in `api/tests/test_fx_conversion.py`; the
load-bearing one is parametrized over all seven `FX_RANGES` pairs at each band midpoint and
requires a base→quote→base round trip to return its input, so it pins the convention
structurally. 10 of 13 fail against `HEAD`.

**`macro_series.calculate_yoy_growth` and `macro_series.annualize_monthly_rate` — leave dead.**
No inline duplicate exists. Grepping `** 12` / `**12` across `api/` outside this module returns
one hit, a markdown bold marker in `api/tests/test_ai_assistant.py:33`. The `yoy` hits
(`api/routers/research.py:465-481`, `api/regime_data.py:205-314`) are all **column names** on
the macro panel — `growth_yoy`, `cpi_yoy`, `us_m2_yoy` — computed upstream in the panel build,
not inline arithmetic these functions could replace. So there is no duplicated formula to
consolidate and wiring either one would mean inventing a consumer, which the brief explicitly
rules out ("wiring them would mean manufacturing a call site"). Both are correct as written and
are left standing.

**Cluster verdict: 1 fixed, 2 leave-dead, 0 deleted.** The remaining untriaged clusters from the
44 are unchanged and are the next work: brokerage (5) and performance (4) are gated on mounting
two routers, which needs `api/main.py` and so is blocked by rule 1; repository (4) are accessors
with no consumer that plausibly should exist; models_ml (4) and ml/institutional (2) are
methodology decisions; quant (4) are most likely KEEP-DEAD library surface.

## 15. Q4 resolved and fixed — and §3.6 / §9 were wrong

**Retraction.** §3.6 and §9 describe `conviction_history` as scoring "104/104 at one month and
none at three, six or twelve", and reason from that to "the only scorer is manual and defaults
to `1M`". The counts were read correctly and the conclusion was not. Querying the table settles
it: **1 distinct `recorded_at` day** (2026-05-06), **2 distinct `recorded_at` seconds**, dates
spread over **87 days of 2024**, `metadata` NULL for all 104. Every row including its
`realized_return_1m` value was written by one synthetic burst. There is **no working scorer for
any horizon**; the burst simply filled one column and left three NULL. The manual
`update_realized_return` default of `"1M"` is real but is not the explanation.

**What the defect actually was.** `get_conviction_history`
(`api/services/conviction_calibration.py:231`) is the single read path for all four metric
functions in the module, and it filtered on nothing but `conviction_score IS NOT NULL` — so all
104 back-filled rows qualified. `compute_conviction_buckets("1M")` then published a LOW bucket
with `n_forecasts 34`, `avg_realized_return -0.0246`, `sharpe_ratio -0.9569`, `hit_rate 0.1765`,
with MEDIUM and HIGH beside it. Observed by running it, not inferred. A calibration surface is
the worst place for invented numbers, because it is the one meant to be trusted later when the
model is adjusted against it.

**Fixed in `d35fa94f`** by applying the rule this repo already established for the identical
shape at `api/routers/fund.py:847` — a row counts only where
`substr(recorded_at,1,10) = substr(date,1,10)`. It defaults to on, so all four metric call sites
are covered without editing them; the raw history endpoint at `api/diagnostics.py:1130` opts out
explicitly, since a history browser that silently dropped 104 rows would misrepresent the table
in the other direction. Verified against the live database: 104 rows unfiltered, **0 genuine**,
`compute_conviction_buckets("1M")` now `[]`. 5 new tests, 3 of which fail against `HEAD`.

**Why no scorer was built — now established, not assumed.** `conviction_history` records **no
instrument**: its columns are `date`, `recorded_at`, `conviction_score`, five component scores,
`risk_budget`, `forecast_horizon`, four `realized_return_*` columns and `metadata`, and
`metadata` is NULL for all 104 rows. A conviction is a scalar confidence in the macro view, not
a claim about an asset, so no realized return is defined. Filling those columns means choosing a
benchmark and writing its return into a column named for the return of something never named.
**That is the one remaining owner decision**, and it is now smaller: nothing claims an answer
while the question is open.

**Q1 is unchanged and still needs its decision** (§3.1). The same genuineness filter is *not*
applicable there, because `forecast_history` rows are logged on the day they describe and the
expected-return scorer already exists; what is missing is a decision about which of the two
records is authoritative, and the sector/asset-class vocabulary mismatch that blocks a
mechanical merge.
