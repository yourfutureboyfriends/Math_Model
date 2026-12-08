# Prompt: find and fix every defect you can, committing as you go

You are working in a large single-author Python/TypeScript research platform. Your job is **not**
to produce a report. Your job is to **find defects and fix them**, committing each fix as you
go so nothing is lost if you run out of context.

The codebase is `~/Math_Model/macro_research_platform` (call it `PLAT`). It is a personal,
local, single-user macro research tool — correctness of the numbers and honesty of the status
surfaces matter more than features, scale, or multi-tenant security.

Prior sessions have already fixed a set of these and written up what they found. **Read these
three files first; they will save you hours and stop you redoing finished work:**

- `PLAT/docs/dead_path_sweep_2026-11-12.md` — the sweep, its exclusion classes, and a
  post-sweep addendum.
- `PLAT/docs/dead_path_triage_brief.md` — the 44 still-untriaged dead functions, what is already
  established about each cluster, and the traps that cost earlier sessions their time.
- `git log --oneline -14` and `git show` on the interesting ones — the house commit style and
  the pattern the fixes follow.

---

## Hard rules — violating these destroys the owner's work

1. **Never write to `api/main.py`.** Another agent edits it concurrently and it carries
   uncommitted work from both sides. Read it freely. If a fix requires changing it, write the
   exact diff into your handoff note instead of applying it.
2. **Never run** `git add -A`, `git add .`, `git commit -a`, `git push`, `git checkout --`,
   `git stash`, or `git reset`. Stage explicit paths only. The remote is public and the branch
   is deliberately unpushed. The working tree holds ~100 uncommitted files belonging to another
   agent; a broad add would commit their half-finished work.
3. `npm run build` in `frontend/` is safe to run since 2026-11-15: its `prebuild` now exports the
   schema from the checked-out code (`scripts/export_openapi.py`: app imported, never started, scratch
   database) instead of reading a live server on :8000. It still rewrites the git-tracked
   `src/types/api-generated.ts` to match the routes in the working tree — including other agents'
   uncommitted routes — so review that file's diff and do not stage it with someone else's routes in it.
   (`npm run generate:types` still reads :8000 and is for manual use only.)
4. **Never run the frontend test suite** (`cd frontend && npx vitest run`). It probes :8000 and
   can trigger ML retrains that rewrite git-tracked files under `data/`.
5. **Never fabricate a value to make something work.** This is the single most important rule.
   If a function needs data nothing produces, the fix is to change what it records, or to stop
   and write the decision down — never to invent a number, pass a related quantity under a
   misleading name, or activate a constant table nobody reads. Several defects in this repo are
   exactly that shape, and guessing would corrupt durable records whose whole purpose is scoring
   accuracy later.
6. **Do not delete anything without naming what supersedes it**, with `file:line`. If you cannot
   name the replacement, the verdict is "leave it and say why".
7. **Do not ask the owner a question mid-task.** Record the question in your handoff note and
   keep going on something else.

---

## Environment

| | |
|---|---|
| Platform dir | `/Users/daltonyuen/Math_Model/macro_research_platform` |
| **Git root** | `/Users/daltonyuen/Math_Model` — **one level ABOVE the platform dir** |
| Python | `../.venv/bin/python` (from `PLAT`) |
| Unit tests | `cd PLAT && ../.venv/bin/python -m pytest api/tests/<file>.py -q` |
| Lint gate | `../.venv/bin/python -m pytest api/tests/test_pyflakes_gate.py -q` |
| Branch | `fix/macro-os-repair`, ~50 commits unpushed |

**The git-root trap.** `git status --porcelain` and `git diff` report paths prefixed with
`macro_research_platform/`; `git add`, `git ls-tree` and `git show HEAD:<path>` resolve relative
to your cwd. Comparing the two forms silently matches nothing — a prior session reported "zero
collisions with the other agent's edits" that way and had to retract it. Normalise first.

**Two live databases.** They hold different domains and querying the wrong one produces false
"table does not exist" findings:

- `PLAT/database/macro_platform.db` (~940 KB) via `database/db.py:18` `DB_PATH` — forecast,
  expected-returns, portfolio-allocation, regime, conviction, nowcast history.
- `PLAT/api/macro_terminal.db` (~42 MB) via `api/core/app_db.py:app_db_path()` — brokerage,
  `order_history`, signal performance, accounts, fund registry.

Both are gitignored (`*.db`), so **`git status` never reports writes to either.** Always check
which resolver a module imports before querying.

**`pytest-asyncio` is not installed** in the venv (though `api/requirements.txt` lists it), so an
`async def` test runs in CI and silently no-ops locally. Repo convention: plain `def test_*`
driving coroutines with `asyncio.run(...)`. Do not add the dependency.

**Any test you write that touches persistence must monkeypatch `database.db.DB_PATH` (or the
module's own `DB_PATH`) to `tmp_path`.** A test that called a persistence function with no
isolation once wrote into the live research database the moment that function started working.

---

## What to hunt

Prior sessions found that the defects here are rarely "someone forgot a call". They cluster into
recognisable shapes. Hunt by shape — each of these has already been confirmed present at least
once, so each is worth a systematic pass rather than a lucky find.

1. **Called but with no observable effect.** A function that builds a record and then drops it:
   a `TODO` where the write belongs, a body that only logs, a `return` of a constant. The
   event logger was exactly this — five functions documented as persisting "to the database",
   three carrying `TODO`, no event table anywhere. Grep for `TODO`, and for functions whose
   docstring promises more than their body does.
2. **Status surfaces that cannot report failure.** Hardcoded `"valid": True`, `True` literals in
   a dict of health flags, `except` branches that return the same success shape as the happy
   path, and top-level roll-ups that collect component state and then never let it change the
   verdict. `get_logging_status` returned five constant `True`s; `get_system_health` could only
   ever say "healthy" because only one of five components was allowed to degrade it.
3. **A call that raises every single time, swallowed by a blanket `except`.**
   `get_data_freshness_status()` called `get_freshness_summary()` with no arguments — that
   function requires one — so it raised `TypeError` on every call it ever had, logged at *debug*,
   and returned `valid: True`. Look for argument-count mismatches and for `except Exception`
   wrapping something that returns a success-shaped dict.
4. **Positional indexing over `SELECT *`.** `get_trade_performance` read column 5 of a
   13-column table as a trade size; column 5 is `type`, a text column, so the sum raised. Grep
   for `SELECT *` and for `r[<digit>]` / `row[<digit>]` nearby. Check the real schema with
   `PRAGMA table_info`.
5. **A required field with no producer.** The most damaging shape. `log_expected_returns`
   demanded a `regime_premium` nothing computed; the only candidate table was never read, covered
   a disjoint asset universe, and cited a provenance ("from main.py") that did not exist. The fix
   was to change what the function records, not to supply a value. For each such field ask: what
   computes this, and does the number it produces mean what the field name says?
6. **Superseded duplicates left standing.** Three price caches (`api/price_cache.py`,
   `_price_cache` in `api/main.py`, `MarketRepository`); two regime vocabularies
   (`REGIME_CHARACTERISTICS` in `api/calculations/regime.py` vs the `Regime` enum in
   `api/services/regime_service.py`); parallel durability tables written by two different
   services. Establish which is authoritative before touching anything, and report the rest.
7. **Hardcoded constants that have gone stale.** `EXPECTED_RELEASES` claims the next GDP release
   was 2026-04-29. Grep for date literals, threshold tables and hardcoded URLs, and check them
   against today's date or the live source.
8. **Tests that pass without asserting anything.** A test that only checks a key exists, or that
   passes for a second reason than the one it names. One test here asserted a forecast was not
   scored before maturity, but its price fixture was also too short to close the window — so it
   passed whether or not the maturity rule existed. Fix the test, not just the code.
9. **Dead code.** The 44 in `docs/dead_path_triage_brief.md`, already verified as having no
   caller. Triage and fix per that brief's verdict categories.
10. **Basis mismatches.** Local time vs UTC in a dedup key; annualized vs cumulative returns;
    percent vs decimal. `insert_forecast` dedups on the UTC day, so a caller passing a local date
    can write two rows for one logical day.
11. **Blocking I/O inside `async def`.** `database.db.get_db` re-raises and opens a new SQLite
    connection per call. The convention in `api/handlers/dashboard_handler.py` is
    `await _dash_asyncio.to_thread(...)` for blocking work; a bare synchronous DB write in an
    async handler blocks the loop.
12. **Tables presented as research history that hold only synthetic data.** Two durability tables
    here hold nothing but rows from a single 11-hour burst on 2026-05-06/07 with every realized
    column NULL. Before treating any table as history, query it: row count, distinct dates,
    whether the scored column is entirely NULL.

---

## How to work

**Verify before you claim.** Read the lines you are about to cite. Run the code. Query the
database. Every finding you report must be something you observed, not something you inferred
from a name or a diff fragment. The owner has repeatedly asked to be told which findings were
wrong, and treats a confident false defect as worse than no finding.

**Prove every new test is non-vacuous.** After writing a test, re-inject the bug it guards
against and confirm the test fails. Back the file up outside the repo first
(`~/.qwen/macro-platform-snapshots/`), restore it byte-exact afterwards, and verify the restore
with `diff -q`. This has caught four separate mistakes in a single session, including tests that
passed for the wrong reason.

**Commit each fix separately**, staging explicit paths, and confirm `api/main.py` is not among
them before committing. Match the house commit style: one imperative sentence as the subject
(no conventional-commit prefix), then prose explaining the evidence, the mechanism, what you
deliberately did not do, and the test counts. Read `git log -3 --format=%B` for the register.

**Run before you commit:** the tests for what you touched, plus
`api/tests/test_pyflakes_gate.py`, plus `../.venv/bin/python -m pyflakes <files>`.

**Audit your own diff before declaring done.** Read it presuming it wrong. A clean pass is
evidence about that pass, not about the code — a fix resets the count.

**Prioritise by consequence, not by count.** A status surface that cannot report failure is worth
more than ten unused accessors. A function that raises on every call is worth more than one that
is merely never called.

**Work in clusters.** Functions in one module usually share a defect and a single read answers
several. Do not go alphabetically.

---

## When you run low on context

Do not try to finish. Instead, write a handoff section into
`PLAT/docs/dead_path_triage_brief.md` (or a new dated file beside it) containing: what you fixed
and in which commits, what you found but did not fix, what you could not verify and why, every
question that needs the owner, and the exact next cluster to pick up. Commit that file. A
handoff note is worth more than a half-finished edit.

Then reply with: the commits you made, the defects fixed grouped by the shape above, anything you
found but deliberately left, and the questions you need answered. Report test counts as they
actually were — never imply a suite passed if you did not run it.
