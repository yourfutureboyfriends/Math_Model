# Quant workspace upgrade — close-out (2026-11-15)

Findings and acceptance criteria: `docs/QUANT_UPGRADE_AUDIT.md`. Conventions: `docs/QUANT_STATISTICS.md`.
Worker model: `docs/QUANT_JOBS.md`. Committed in the acceptance round (below); sibling sessions' work was not included.

## 1. Implementation completeness

| # | Defect (confirmed) | Fix | Where |
|---|---|---|---|
| Q1 | Comparison unioned dates, filled gaps with 0%, showed full-period metrics | Native / common modes; window to the last jointly observed date; calendar differences vs missing observations; aligned interval returns; recomputed stats, chart and benchmark; compatibility warnings; no-overlap / insufficient states; CSV + JSON export with methodology | `quant/compare.lib.ts`, `Runs.tsx` |
| Q2 | Forward record presented a re-run as live; "Proven alpha" | Evidence categories; watchlist rows labelled retrospective post-freeze; prospective panel from paper deployments; labels changed | `api/quant/evidence.py`, `proof.py`, `AlphaLabView.tsx`, `QuantGlanceSection.lib.ts` |
| Q3 | Paper days not bound to version; revisions not logged | Deployment `version` / `spec_hash` / `supersedes` / `engine_version`; per-day spec hash, engine, data, decision / information times, recording lag, execution; append-only `paper_corrections`; late-recorded and legacy days excluded from the prospective count | `store.py`, `trader.py`, `QuantTrader.tsx` |
| Q4 | Any PM/quant could stop another user's deployment | Owner or admin only | `routers/quant.py` |
| Q5 | Two inconsistent statistics implementations; NaN → 0 | One convention, parity-tested | `robust.py`, `codelab.metrics`, `proof.py`, `leanrun.py` |
| Q6 | Trial family = free-text name; config hash narrow | Account-wide conservative DSR beside the family DSR; config hash includes universe, start, currency, holdout; completeness stated | `store.py`, `codeserver.py`, `CodeLab.tsx` |
| Q7 | Job persistence errors swallowed; restarts interrupted healthy jobs; in-memory cancel | Durable acceptance (503), leases, persisted cancel with acknowledgement, fenced transitions, DB-counted limits, idempotency, explicit resubmit, run queue | `jobs.py`, routers, `jobs.lib.ts`, `Runs.tsx` |
| Q8 | Pruning ignored dependencies; silent save failures | Pin, protection (deployments, governance G2 refs), visible policy, delete refused for pinned / protected, bundles, reproduction check; save failures shown | `store.py`, `bundle.py`, `Runs.tsx`, `CodeLab.tsx` |
| Q9 | Input hash covered closes only | Component hashes at the data source (`inputs-2`) + data request | `codeserver.py`, `sandbox.py` |
| Q10 | One shared browser draft; state lost on refresh | Account- and fund-scoped drafts, safe one-time migration with backup, unsaved indicator, persisted tab / selection / open run | `drafts.lib.ts`, `QuantLabSection.tsx` |
| Q11 | Unbounded, fragile job polling | Bounded, retrying, abortable waits; reattach after refresh; explicit request errors and timeouts | `jobs.lib.ts`, `shared.lib.ts`, `CodeLab.tsx` |
| Q12 | Hard-coded capability claims | Per-run capability card from provenance; capability matrix tied to modules and LEAN's live status | `capabilities.py`, `Capabilities.tsx` |
| Q13 | Research → Trading | Frozen hand-off record on each deployment (version, instruments, account / mode, evidence, approval); paper simulation only | `routers/quant.py` |

Workflow: a Research → Run → Diagnose → Compare → Validate → Paper track stepper over the existing tabs.

### Not done in this round

* Diagnostics: no new linked equity / drawdown / rolling / cost-sensitivity panel was added to Code & test; the
  existing deep report (growth and underwater, rolling risk) is unchanged. Cost sensitivity remains available for
  visual-builder backtests only.
* Compare-mode choice (common / native) is not persisted across reloads (the selection, tab and open run are).
* OMS hand-off — **remaining dependency**: deployment targets are not routed into the OMS. That needs the OMS
  interface (`api/oms/`, `api/routers/oms.py`, currently uncommitted work of another session) committed, an agreed
  instrument-identity mapping from Quant symbols to OMS instruments, and the four-eyes trade-idea path in
  `api/routers/fund.py` as the entry point. Live and broker-paper execution stay disabled.

## 2. Operational reliability — verification actually run

* Backend (offline): `pytest api/tests/test_quant_jobs.py` 13 passed; `test_quant_stats_evidence.py` 19 passed;
  `test_quant.py test_quant_api.py test_codelab_ledger.py test_research_grade.py` passed (incl. 4 new API tests).
  Full offline suite (torch groups excluded as in `make test-backend`): 2319 passed, 30 skipped, 0 failed.
* Frontend: `vitest run` — 132 files, 867 tests passed (new: `compare.lib.test.ts` 13, `drafts.lib.test.ts` 8);
  `tsc` clean; `vite build` succeeded; ESLint 0 errors (only the files' existing `no-explicit-any` warnings).
* Browser (isolated: throwaway database, test account, ports 8030 / 5190, synthetic runs): Runs tab with evidence
  column and retention policy; common-period comparison of a 5-day USD run with 2 missing sessions and a 7-day EUR
  run (warnings, unknown compounded figures, 469 calendar gaps counted); CSV export (`NA` for missing); no-overlap
  message; reload restoring tab, selection and comparison; simulated network failure → explicit error; pin →
  delete disabled; capability card; reproduction check "cannot verify"; mobile 375 px with no page overflow;
  glance tile relabelled "Post-freeze (retrospective)".
* Not exercised in a browser: a real job run / cancel / resubmit (no LEAN or sandbox in the isolated setup — covered
  by unit tests), the Quant Trader evidence line and the scorecard's prospective panel (no paper deployment in the
  isolated database).

## 3. Investment-performance evidence

None was created. No prospective paper day exists in the isolated environment, and on the live system existing
paper days recorded before this round are labelled `legacy_unbound`. Every scorecard row remains historical
(simulated) evidence. These upgrades make results more traceable; they do not show that any strategy has alpha,
and the workspace should not be described as institutionally ready because the tests pass. Prospective evidence
needs elapsed time: days recorded within 4 days of each session by versioned deployments.


---

# Acceptance round (2026-11-15, second pass)

## Implemented and verified

* **Prospective evidence (Q14)** — decision log (`paper_decisions`), classification at record time
  (`evidence.classify_day`), separate `decision_timely` / `recording_lag_days`, legacy and catch-up days retrospective,
  corrections never change classification. Tests: recording-within-4-days-not-enough, timely decision recorded late,
  late decision recorded immediately, other spec / pre-freeze decision, restart catch-up, revised input data.
  Browser: labelled fixtures render 2 prospective / 2 retrospective / 1 late result / 1 legacy / 1 correction, the
  prospective-only return (+0.20% = 1.004 × 0.998 − 1) and the limitations. The scorecard no longer caches the paper
  record (it was frozen by the library-file memo).
* **Missing-data statistics (Q15)** — compounded figures unknown with internal gaps (server, engine, comparison,
  cost sensitivity), record span trimmed, `irregular_intervals`, drawdown unknown after a gap, benchmark joint
  observations; independent fixtures in `test_quant_stats_evidence.py` and `compare.lib.test.ts`.
* **Jobs (browser, real Docker sandbox jobs)** — see `docs/QUANT_JOBS.md` → Acceptance. A cancelled run now shows as a
  note, not an error.
* **Drafts (Q16)** — explicit import / "Not mine" flow; per-account and per-fund remount. Browser: legacy draft offered,
  not assigned; first account dismissed it; second account (after sign-out / sign-in) saw the starter code, not the
  first account's draft, and imported the legacy draft explicitly; the legacy copy and the first account's draft were
  preserved.
* **Comparison UI** — persisted common / native choice (verified across reload); sub-period from / to shared by the
  growth chart, drawdown chart, rolling chart, table and CSV (verified: 2022-01-01 → 2022-12-30 in header, table and
  export); rolling volatility with 21 / 63 / 126 / 252-interval windows and point counts; cost sensitivity as a
  labelled approximation (CAGR "unknown" for a run with missing returns). Narrow layout (375 px): no page overflow.
* **OMS contract** — `docs/QUANT_OMS_HANDOFF_CONTRACT.md`; the hand-off record says `oms.available = false`.

## Implemented but not verified in a browser

* Fund switching (the isolated database has one fund; unit-tested in `drafts.lib.test.ts`).
* Quant Trader deployment-card evidence line (the fixture deployment has no runnable strategy; the same evidence
  object is verified through the scorecard panel and unit tests).
* Keyboard: controls are native buttons, inputs and tab buttons; no screen-reader audit was run.

## Deferred or dependency-blocked

* OMS routing — blocked on the contract (account mapping, instrument identity, sizing, intent ids).
* Scheduled daily decision capture — without it, prospective days exist only when someone opens the Quant Trader book
  before each session. Required for any real prospective record.
* Reconciling a prospective day's return with its logged weights (today the frozen simulation computes it).
* Wall-clock limit / recovery-kill for orphaned sandbox containers.
* Linked equity / drawdown for a single result is the existing deep report; the new linked views are in the comparison.

## Local-research acceptance decision

Accepted for **local research use**: runs, comparisons, statistics, jobs and evidence labels behave as documented and
fail visibly. Not accepted as a track-record system: no prospective record exists yet, decisions are not captured on a
schedule, and no data snapshots are stored (reproduction is checkable, not guaranteed). Nothing here shows predictive
alpha, and the workspace is not institutionally ready.


---

# Third pass — decision-based paper accounting, scheduled capture, bounded sandbox (2026-11-15)

Operations reference: `docs/QUANT_PAPER_OPERATIONS.md`. Findings: Q17–Q19 in `docs/QUANT_UPGRADE_AUDIT.md`.

## Verified against the code first

* Paper returns were produced by re-running the frozen strategy (`trader._one` → `_frozen_live`); decisions were logged
  as a side effect of opening the book. Confirmed and fixed (Q17).
* Prospective eligibility used a UTC date boundary. Confirmed and replaced with exchange calendars (Q18).
* A Docker sandbox outlived a dead API (CPU-only limit in the container). Confirmed and fixed (Q19).

## Browser acceptance (isolated database, test accounts, labelled fixtures — not real history)

* Deployment card: simulation-record labels, capture state ("capture on, 1 missed · 6 ledger sessions stored").
* Decision ledger trace (fixture decisions dated in the past, real observed prices): #1 executed at the 11-05 open
  (SPY 78.38 @ 765.47, TLT 490.50 @ 81.55, cost $13.50); 11-06 no decision, holdings carried; #2 executed at the
  11-09 open (TLT sold, SPY bought); #3 recorded 15:00 UTC on 11-11, after the 14:30 UTC open → "NOT executed" with the
  reason; 11-13 provisional.
* Capture status: window (inputs 2026-11-13, cutoff 2026-11-16 14:25 UTC), last success, 1 missed window (from a
  clock-driven fixture tick), the failing fixture deployment's last failure text. One real scheduled tick ran in the
  isolated database and recorded a decision for the 11-13 inputs; it is an isolated test record, not history.
* Pause → "Capture paused"; resume → "Capture on" (persisted, verified via the API). Buttons are native, focusable,
  with accessible names (e.g. "Refresh the paper account of …"); the capture controls form a labelled group.
* Fund switching with two funds: the second fund showed its own starter draft (`quantlab.draft.quant@isoqa`) and the
  main fund's draft stayed separate. (The fund was switched by the same storage update + reload `switchFund` performs;
  the command palette could not be driven while the browser pane was hidden.)
* Observed outside Quant: the Trading mode page produced hundreds of thousands of console messages in the isolated
  run (other panels); the login screen labels both funds "Macro Fund". Not changed here.

## Separately reported

* **Local research acceptance**: unchanged from the second pass — accepted for local research use.
* **Scheduled local paper operation**: implemented and tested with an injected clock and in one real tick; it records a
  decision only between the inputs close + 45 min and the cutoff, and only for opted-in single-calendar deployments.
  No genuine elapsed-time history exists yet.
* **Performance from recorded decisions**: yes for the decision ledger (the paper account shown in the ledger and the
  scorecard); the older simulation re-run record remains, labelled.
* **Sandbox timeout guarantee**: wall-clock deadline enforced inside the container / by SIGALRM, independent of the
  API; tested for timeout, cancellation, parent SIGKILL without restart, and restart reconciliation.
* **Release gate**: `npm run lint` still fails (`--max-warnings 0`: 0 errors, 2,357 pre-existing warnings; this round
  added none and removed the previous round's 8). The gate does not pass until that command succeeds.
* **OMS**: unavailable; dependencies unchanged (`docs/QUANT_OMS_HANDOFF_CONTRACT.md`).
