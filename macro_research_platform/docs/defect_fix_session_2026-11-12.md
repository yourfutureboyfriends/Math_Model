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
