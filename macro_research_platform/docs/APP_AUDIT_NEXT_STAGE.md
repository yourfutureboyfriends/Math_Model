# Application audit — next stage (2026-11-14)

Scope: the whole Macro Terminal as it runs on branch `fix/macro-os-repair` (base `68bfd3e0`): the three dashboard
areas (Macro, Trading, Quant), Markets, PE and ML. This round audits first, fixes a bounded set, and records what is
still open. Earlier reports (`APP_IMPROVEMENT_REPORT.md` §1–§7) were treated as claims to re-check, not as facts.

**Evidence types used below**
* **Live**: the running app on this machine (backend :8000, Vite :5173), signed in as the existing admin session,
  real provider data. Read-only: nothing was saved, refreshed into the working CSV, or traded.
* **Simulated**: a response interceptor installed in that one browser tab, labelled "ISOLATED TEST", removed by reload.
* **Automated**: unit / component / API tests in the repository (fixtures, no network).
* **Code**: reading the implementation.

## 1. Inventory (from routes and navigation, not from earlier docs)

| Workspace | Structure (source) | Principal action | Main APIs | How audited this round |
|---|---|---|---|---|
| Macro (`?mode=macro`) | 48 panels in 4 groups + My Desk (`lib/navigation.ts` `AREAS`) | read regime, signals, forecasts, cycle | `/api/dashboard`, `/api/morning-brief`, per-panel `/api/v1/*` | live sweep, every panel scrolled into view and read (§3) |
| Trading (`?mode=trading`) | 28 panels in 4 groups | ideas, pre-trade, positions, risk, governance | `/api/v1/desk/*`, `/api/risk/full`, `/api/v1/stock/*` | live sweep; non-admin pass on 6 panels in §7 of the improvement report still applies |
| Quant (`?mode=quant`) | 11 panels in 3 groups | strategy lab, backtests, validation, data | `/api/v1/strategies`, `/api/v1/factor-validation`, … | live sweep + sidebar navigation test |
| Markets (`?mode=markets#mkt/<CODE>[/<SYM>]`) | 125 functions (`components/markets/functions.ts`) | instrument research, cross-asset, events, tracking, my tools | `/api/v1/mkt/*` via `useJSON` | live sweep of all 125 (crash / error / slow), watchlist end to end |
| PE (`?mode=pe`) | 8 tabs | deal evaluation, LBO, fund analytics | `/api/v1/pe/*` | not re-swept this round (last verified in §3/§6 of the improvement report) |
| ML (`?mode=ml`) | tabs + task pages (`components/ml/*`) | task readiness, research, jobs & health | `/api/v1/ml/*` | live read of tasks, readiness, reliability and incidents (status only) |

## 2. Previously reported limitations — re-checked

| Reported limitation | Status now | Evidence |
|---|---|---|
| Watchlist Export differs from table / hidden row cap | **Resolved** (68bfd3e0) and still true | `exportMainTable.test.ts`; export notes state "all exported in list order" |
| Watchlist quotes lack source metadata | **Was still true** on screen: the price date was export-only, the footer said only "daily bars", and a live crypto overlay was not marked | Code (`MyTools.tsx`), live page. **Fixed this round** (A3) |
| Authenticated refresh coverage incomplete | Resolved on an isolated instance (§7 of the improvement report); **not** re-run under the real account (needs the owner's credentials) | — |
| Browser verification mostly admin | Non-admin pass done on 6 panels (§7); this round's sweep ran as admin only | — |
| Some dashboard panels not exercised individually | **Addressed**: every Macro/Trading/Quant panel and every Markets function was opened and read this round (§3) | live sweep |
| Top-bar status fix verified only by unit test | **Now verified on screen**: a simulated 503 on `/api/dashboard` + Refresh → top bar shows "● ERROR"; reload restored LIVE | live + simulated |
| Risk analytics shows VaR with a "+" sign | **Was true**. Fixed this round (A2) | live |
| ML reliability history insufficient | **Still true** — observation window 0.87 days (target 30 days / 20 runs); scheduled success 7/7 so far | `/api/v1/ml/ops/reliability` (live) |
| Two sentiment-dependent tasks blocked by source gaps | **Still true**; unchanged, not touched | ML docs; not re-derived |
| Reference forecasts need eligible issue time + frozen evidence | **Still true**; first possible cohort 2026-12; receipts show `months_of_recorded_vintages: 0` | `/api/v1/ml/data/readiness` (live) |

## 3. Issue list (evidence-backed)

Severity: P0 wrong/misleading or broken · P1 incomplete, poor navigation, missing provenance, material performance ·
P2 useful enhancement · P3 speculative.

### A1 — Sidebar navigation lands on the wrong panel (P1, navigation) — FIXED
* **Workflow**: any dashboard area → click a sidebar item whose panel is not mounted / not yet laid out.
* **Reproduction (live)**: Quant → sidebar "Signal Performance" from the top of the page. The view stopped on Model
  Agreement; `#signal-scorecard` was 1,937 px above the viewport. A second click worked.
* **Cause (code)**: panels mount lazily (`WhenNear`) and off-screen panels use `content-visibility:auto`, so their
  heights change during a single smooth `scrollIntoView`; `App.tsx` also issued a second, competing smooth scroll.
* **Impact**: the reader is shown a different panel than the one they asked for, without noticing.
* **Fix**: `lib/scrollToPanel.ts` scrolls without animation and re-aligns for 1.5 s while the page settles, stopping as
  soon as the reader scrolls or types; used by the sidebar, letter and number shortcuts; the App-level duplicate scroll
  removed. (The command palette already re-aimed this way.)
* **Acceptance**: first click on Signal Performance, Factor OOS Tests, Data Providers (not mounted), System Health and
  Entry Model Backtest puts each panel's top within 8–20 px of the header (live: 108–126 px from viewport top).
  `scrollToPanel.test.ts` (3).
* **Scope**: small; frontend only.

### A2 — Risk analytics VaR / CVaR shown with a "+" sign (P1, misleading sign) — FIXED
* **Evidence (code)**: `performance_stats` returns VaR/CVaR as positive loss magnitudes; the panel formatted them
  with `fmtChange`, so a 1.03 % one-day loss read "+1.03%".
* **Fix**: shown as "−1.03%" with the label "VaR 95% · 1-day loss" (and the same for CVaR); no backend change.
* **Acceptance**: live panel reads "VaR 95% · 1-day loss −1.03%", "CVaR 95% · 1-day loss −1.45%".

### A3 — Watchlist quotes without on-screen source or date; live crypto print unmarked (P1, provenance) — FIXED
* **Evidence**: the price date was a hidden column (export only); the footer said "daily bars"; BTC was replaced by a
  live exchange print (`crypto_overlay`) with nothing on screen saying so. A delisted or halted symbol's last bar
  from weeks ago looked current.
* **Fix (vertical)**: API rows carry `source` ("Yahoo Finance daily close", or the live exchange's name with
  `live: true`); the response carries `retrieved_at` (UTC) and a `source` line. The table shows an "As of" column
  (tablet and wider), marks bars older than 4 calendar days (2 for crypto) as "old" in amber with a tooltip, marks live
  rows "live", and the footer names the source and retrieval time. Export gains a per-row Source column and a note.
* **Acceptance**: `test_quotes_outage.py` (+2: per-row source, live marking; route `retrieved_at` + source);
  `MyTools.lib.test.ts` (4: age and staleness rules incl. weekends, crypto, missing date). Live: SPY…GC=F "11-13",
  BTC-USD "11-14 live" titled "Coinbase (real-time)", footer "Source: Yahoo Finance daily close; … · retrieved 07:23:44".

### A4 — Sector Allocation "Playbook" column always "—" (P1, missing data shown as unknown) — FIXED
* **Evidence**: the API sends `playbookStance` per sector (live: Technology "Neutral", …); the component never copied
  it onto its row object, so the column always rendered "—" (also noted by the typing session, not fixed there).
* **Fix**: carried through and typed (`types/dashboard.ts` `Sector.playbookStance`).
* **Acceptance**: live table rows read "Technology | Neutral | 22% / — | Neutral", etc.

### A5 — Markets pages show an anonymous "Loading…" for ~15 s while a source is failing (P1, failure state) — FIXED
* **Reproduction (live)**: `#mkt/exth` — `/api/v1/mkt/exth` answered **502** "The data provider returned something
  unexpected (BenzingaError)" in 0.6 s, but the page still read "Loading movers…" 20 s later.
* **Cause (code)**: `useJSON` retries transient failures 3 times (1.5 s, 4 s, 9 s) before reporting, and resets the
  state to loading at each attempt. The same pattern was fixed in the dashboard's `useApiData` in 68bfd3e0.
* **Fix**: the first failure still retries quietly (blips); from the second, the reason is shown with
  "— retrying automatically (attempt n of 4)" and is not reset between attempts; a successful retry clears it.
  Applies to all 125 Markets functions (one shared hook).
* **Acceptance**: `shared.test.tsx` new case (502, 502, 200 → quiet, reason with attempt 3 of 4, then data and no
  error).

### A6 — Development double requests (P3, not a defect)
* Every Markets page fetched its endpoint twice (e.g. `/api/v1/mkt/fsrc` 125 ms and 532 ms). Cause: `React.StrictMode`
  in `main.tsx` runs effects twice in development only. Production builds are unaffected. No change.

### A7 — Slow first loads reported by the sweep (P2, performance) — measured, no change
* The sweep marked FSRC, TRA, WPE and EXTH as still loading after 15 s on their first visit. Re-measured immediately
  afterwards (warm provider caches): `/api/v1/mkt/fsrc` 0.53 s, `tra` 0.64 s, `wpe` 0.06 s. EXTH's delay was A5
  (provider failing). The cold-start cost is the free providers' first download; no evidence of a request-handler
  defect. Deferred: measure cold timings over several days before optimising.

### A8 — TRACE: "1 source unavailable · displayed values may be older" (informational)
* The page itself says one feed is unavailable and that values may be older — the correct state. Provider-side.

### A9 — MAP: "No data" for some countries (informational)
* The world map labels countries without a value as "No data" rather than colouring them as zero — the correct state.

## 4. Selection for this round

Fixed now (all P1, each a complete vertical slice with tests): A1 navigation, A2 VaR sign, A3 watchlist provenance,
A4 playbook column, A5 failure state during retries; plus the on-screen verification of the top-bar status.
No P0 was found in this sweep: no panel or function crashed (0 of 87 dashboard panels, 0 of 125 Markets functions).

## 5. Deferred backlog (with reasons)

| Item | Why deferred |
|---|---|
| Cold-start timing of FSRC / TRA / WPE (A7) | Needs repeated cold measurements; warm loads are < 1 s |
| Live provider refresh under the real account | Requires the owner's own sign-in; the isolated run passed |
| Non-admin browser pass beyond the 6 panels of §7 | Permissions are enforced by the API (tests + 403 checks); UI pass is lower value than this round's fixes |
| PE workspace re-sweep | Last verified in the release acceptance; no change since |
| Per-panel state checks (loading / empty / stale / failure) for every panel | The sweep checks render and error text; deliberate failure-state checks were done for the 6 highest-risk panels |
| ML reliability, reference forecasts, sentiment gaps | Time- and source-bound; must not be forced (no threshold changes) |

## 6. Close-out status

| Item | Status |
|---|---|
| A1 sidebar navigation | **Implemented and verified** (unit + live, 5 panels in Quant) |
| A2 VaR / CVaR sign | **Implemented and verified** (live) |
| A3 watchlist provenance | **Implemented and verified** (API tests, unit tests, live desktop + 375 px phone: no page overflow; "old" marker shown beside the price on phone where the As-of column is hidden) |
| A4 sector playbook column | **Implemented and verified** (live) |
| A5 reason shown while retrying | **Implemented and verified** (component test; live on EXTH while Benzinga answered 502: "Source unavailable (HTTP 502) — … — retrying automatically (attempt 3 of 4)") |
| Top-bar ERROR after a failed refresh | **Verified on screen** (simulated 503, labelled; removed by reload) |
| Implemented but verification blocked | none |
| Deferred | §5 |
| Untested / unresolved | live refresh under the real account; PE re-sweep; deliberate state checks for panels other than the six of the improvement report §7; EXTH's provider error itself (Benzinga, external — the page now says so) |

## 7. Implementation report

**User-visible improvements**
* Dashboard (all areas): a sidebar or shortcut jump lands on the requested panel on the first click.
* Trading › Risk analytics: VaR / CVaR read as losses ("−1.03 %", "1-day loss").
* Macro › Sector allocation: the Playbook column shows the regime playbook's stance.
* Markets › Watchlists: per-row "As of" date, "old" marker for stale bars, "live" marker for live crypto prints,
  source and retrieval time in the footer and in the export.
* Markets (all 125 functions): a failing source is named while the page retries, instead of ~15 s of "Loading…".

**Changed contracts** (additive, backward compatible): `GET /api/v1/mkt/quotes` rows gain `source` (and `live` for
overlaid crypto, which already existed); the response gains `retrieved_at` (UTC ISO) and `source`. No storage,
migration, model, ML gate, threshold or evaluation change.

**Tests and builds (final code, this revision)**
| Check | Result |
|---|---|
| Backend offline suite (same command as improvement report §7, with `-x`) | exit 0 — **0 failures** of 2,121 collected (pass/skip split not captured in the saved tail) |
| `api/tests/test_quotes_outage.py` | 5 passed (2 new) |
| Frontend vitest | **762 / 762** (114 files; new: `scrollToPanel.test.ts` 3, `MyTools.lib.test.ts` 4, `shared.test.tsx` +1) |
| TypeScript / ESLint / production build | 0 / 0 / ok |

**Browser coverage (live, admin, read-only)**: all 49 Macro, 28 Trading and 11 Quant panels scrolled into view and
read (0 crashes; panels reported "empty" by the script were lazy-load or collapsed-by-preference artefacts and were
re-checked by hand: Valuation, Trade Ideas, Allocation Recommendations); all 125 Markets functions opened (0 crashes;
notes A7–A9). Quant sidebar navigation (A1). Watchlist (A3) at desktop and 375 px. Top-bar ERROR (simulated).
The user's tab URL and saved preferences were restored afterwards; the backend was restarted once (no ML job running).

**Performance**: no optimisation made. Measured warm timings for the functions the sweep flagged slow:
`/api/v1/mkt/fsrc` 0.53 s, `/tra` 0.64 s, `/wpe` 0.06 s (development server, provider caches warm).
Development double requests are StrictMode-only (A6).

**Operational history and predictive evidence (unchanged, not forced)**
* Software behaviour: verified as above.
* Operational reliability: 0.87 days of observation (needs 30 days / 20 runs); scheduled success 7 / 7 so far.
* Predictive performance: unproven; no candidate promoted; receipts show 0 months of recorded vintages; first
  possible reference-forecast cohort 2026-12. Sentiment-dependent tasks remain blocked by source gaps.

**Known limitations / release blockers**: no release blocker found in this round. Limitations: §5 and the
"Untested / unresolved" row above; the Benzinga extended-hours feed was failing during the audit (external).

**Daily-use checklist**: unchanged from `APP_IMPROVEMENT_REPORT.md` §7, plus: on Watchlists, an amber "old" next to
a price means the provider returned nothing newer — check the symbol before acting on it.

## 8. Follow-up round (2026-11-14)

The acceptance and reliability round that followed this audit is recorded in
[ACCEPTANCE_RELIABILITY_ROUND.md](ACCEPTANCE_RELIABILITY_ROUND.md). It re-opened A1 (navigation settled for only 1.5 s;
fixed as R10), replaced A2's forced minus sign with data-signed VaR/CVaR (R1), extended A3 (R2–R4) and found that the
EXTH delay was the app retrying a permanent provider refusal (R9). The 5e1cef81 backend pass/skip split could not be
recovered; see §1 there.
