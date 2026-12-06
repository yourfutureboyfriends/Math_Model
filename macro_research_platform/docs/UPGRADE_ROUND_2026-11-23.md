# Upgrade programme round — 2026-11-23

Branch `fix/macro-os-repair`, from `fcb15e52`. Commits are listed in §2; none are pushed. Ground rules held
throughout:
- $0 spend; free sources only.
- Paper trading only: live execution stays disabled, and the Quant hand-off stages ideas, it never executes.
- No credentials were used or created. No branch was merged.
- `data/us_economic_data.csv` and `.qwen_checklist.md` were not committed.

## 1. Phase 0 — baseline and loose ends

| Gate | Baseline (fcb15e52) | After this round |
|---|---|---|
| Backend offline (`make test-backend`) | 2,395 passed / 31 skipped / 0 failed | 2,435 passed / 31 skipped / 0 failed |
| Torch (`make test-torch`) | 68 passed | 68 passed |
| `tsc --noEmit -p tsconfig.eslint.json` | 24 errors (all in test files) | 0 |
| ESLint (`--ext ts,tsx --max-warnings 0`) | 0 errors, 0 warnings | 0 errors, 0 warnings |
| Vitest | 926 passed / 2 skipped | 934 passed / 2 skipped |
| Production build | ok; entry chunk 453 kB gzip | ok; entry 151 kB gzip, largest chunk 291 kB (ECharts, lazy) |

Loose ends:
- **The "~2,366 `any` warnings" figure was stale.** `no-explicit-any` has been an error since the typing branch
  merge (844bed65), and lint was already clean.
- **Typing branch.** 103 of its 104 commits were merged in 844bed65. The remaining one, 50350cfb (test typing only),
  was not merged. The same fixes were written here instead (eb3b2541), so that commit is now redundant.
- **Trading round "not accepted".** The reason (TRADING_CAPABILITY_AUDIT §7.7) was the lint gate's warnings. That
  gate now passes, so the reason no longer applies.
- **`regime_data` None handling.** Already committed in 7068003d.
- **Quant → OMS "unavailable".** Implemented (9e89e4e5; contract doc updated).
- **Failed Quant session.** It left nothing half-written: the tree was clean apart from the two excluded files.

## 2. What changed (by phase)

| Phase | Commit | Change |
|---|---|---|
| 0/5 | 9e89e4e5 | Quant → OMS hand-off: plan and stage a deployment's recorded decision as 'Proposed' trade ideas. Sizing is against the OMS book, a research-only instrument refuses the whole intent, and `QNT-…` intent ids make staging idempotent. |
| 1 | a626d317 | Data layer: series contracts with ordered free fallbacks (CPI FRED → BLS → BIS), provenance per value, degraded or unavailable status with reasons, per-source telemetry, `/api/v1/data/health`, and the Data health panel. |
| 9 | f4953447 | `/api/ready`; request ids on every log line; `LOG_FORMAT=json`. |
| 3 | 5a1366f8 | Risk-limit status history with acknowledgement. A limit that cannot be computed reads N/A, not OK. |
| 4 | 4500155e | Every Quant Lab run is seeded and records its seed. The run comparison shows it. |
| 2 | 135a25b8 | Recession ensemble: the rolling-origin record at 6, 12 and 18 months, and per-input attribution. |
| 2 | 2067ed9f | Regime: hit rate per confirmed call and the score drivers over the last month. |
| 2 | 574f765e | GDP nowcast: statistical error band (±1 RMSE of GDPNow's final estimates) and release-calendar position. |
| 3 | b155630d | NYSE-holiday and placeholder bars excluded from US-session price histories, with the reason recorded. |
| 7 | 5421e01c | The daily brief is marked `[DATA DEGRADED]` with reasons, and receipts carry a degraded status. |
| 8 | d8216104 | ECharts is loaded lazily. Entry chunk 453 → 146 kB gzip; every chunk is under 300 kB. |
| 9 | 74e14024 | Per-client rate limits on anonymous traffic and the login route. |
| 8 | eb3b2541 | Test-only typing fixes; type check clean. |

## 3. Already in place (verified, not rebuilt)

- **VaR and CVaR.** Historical, parametric, Monte Carlo, Cornish–Fisher, EWMA and filtered historical simulation,
  plus a VaR backtest, stress tests, reverse stress, Brinson and factor attribution. The sample window is stated in
  `/api/v1/risk/var`.
- **Regime transitions.** Empirical transition matrix with counts (`build_regime_transitions`,
  `/api/v1/regime-transition`).
- **Recession record.** Honest pseudo-out-of-sample evaluation: refit every January, AUROC, Brier, log loss and a
  calibration table.
- **Prospective nowcast tracking.** `macro_workspace.nowcast_evidence` compares server-recorded nowcasts with ALFRED
  first releases.
- **Job queue.** Durable, with retries, timeouts, cancellation and a jobs page (`api/ml/jobs.py`,
  `api/quant/jobs.py`).
- **Backups.** Daily, kept 14 days, integrity-checked (`api/backup.py`).
- **Account security.** Lockout and two-factor sign-in.
- **Receipts.** Wait for their inputs to refresh (`receipt_inputs_pending`).
- **Model disagreement.** Noted in the regime alert (`_model_disagreement`).

## 4. Verification

- **Unit and route tests added:**
  - backend: `test_quant_oms_handoff` (7), `test_data_layer` (12), `test_limit_monitor` (3), `test_rate_limit` (2),
    `test_regime_call_record` (3), `test_nowcast_band` (2), `test_bar_quality` (5), `test_brief_data_quality` (3),
    and recession-ensemble window and attribution (2);
  - frontend: `OmsHandoff`, `DataHealthPanel`, `LimitHistory`, `RegimeEvidence`.
- **Live CPI chain.** All three sources answered and agreed: FRED 3.72% (seasonally adjusted), BLS 3.74%, BIS 3.74%
  (both not adjusted). The month is 2026-09: October 2025 CPI was never published, so October 2026 has no
  year-on-year value from the index, and the chain reports September rather than inventing one.
- **Isolated backend (current code, port 8020).** `/api/ready` returned 200 with all checks passing.
  `POST /api/v1/data/health/resolve` refused an anonymous caller (401). Request ids appear in the log lines.
- **`scripts/audit_accuracy.py` against the isolated backend:**
  - 68 PASS, 3 WARN, 1 FAIL, 8 ERROR.
  - Six errors are 503s: Yahoo was rate-limiting this machine ("pausing requests for 77s"). One is a Yahoo
    `YFRateLimitError`.
  - One error was a fault in the audit script itself: it assumed every month has a year-ago CPI value. It is fixed
    here, and that check now passes for both CPI and unemployment.
  - The FAIL is today's SPY close, which was not stored yet (intraday).
  - The WARNs are the dashboard-vs-macro-model regime disagreement (flagged in the regime alert) and two DCF
    terminal-value sanity notes.
- **Final suite counts** (offline backend run at the last code commit, 74e14024; the later commits change tests,
  the audit script and docs only):
  - backend: 2,435 passed / 31 skipped / 0 failed (13m43s);
  - torch: 68 passed;
  - frontend: tsc 0 errors; ESLint 0 errors and 0 warnings; Vitest 934 passed / 2 skipped; build ok.

### Browser walk-through (2026-11-23, after the user signed in in the pane)

Run against the Vite dev server on :5173. It proxies to the backend on :8000, which was started on 2026-11-22 and
runs code from before this round (no auto-reload). The front end is current; the backend is not.

- **Coverage:**
  - all six modes (Macro, Trading, Quant, Markets, PE, ML), each with "All panels" scrolled to the bottom so every
    lazy panel mounted (Macro 64 panel headings, Quant 42, Trading 30);
  - every PE tab (8), every ML tab and task (23) and every Markets screen (93), each checked for an error boundary,
    "Something went wrong", "Failed to", `undefined` or `NaN` text, and `role=alert` banners.
- **Screenshots:** each mode's landing page in dark (desktop), light (desktop) and light at 375 px, plus Trading in
  dark at 375 px.
- **Phone width:** the page never scrolls sideways at 375 px (`scrollWidth` = 375 in all six modes). Only the ticker
  tape runs past the edge, inside its own marquee.
- **Console:** no script errors. The only error lines are failed resource loads:
  - `/api/v1/data/health` and `/api/v1/risk/limits/history` returned 404. These routes are new this round and the
    old backend does not have them. Both panels show their error state with a retry button: "Data health
    unavailable: Not Found" and "History unavailable: Not Found".
  - `/api/v1/mkt/bond` returned 404 because no free FINRA key is configured. The screen says so and names the two
    `.env` variables to add.
  - `/api/v1/mkt/actions` and `/api/v1/mkt/exth` returned 424 because the upstream source failed. Those screens show
    their unavailable state.
  - Many `ERR_ABORTED` entries are React StrictMode double-mounts cancelling the first fetch; each is followed by a
    successful retry.
- **Transient states seen and cleared:**
  - "Trade recommendations unavailable" and "Equity research data unavailable" showed while the first fetch was
    aborted. Both panels rendered data on the next pass.
  - During the rapid 93-screen sweep, the dashboard refresh timed out once. The page showed "Refresh timed out …
    showing retained data" and the backend recovered (`/api/health` responded in about 1 s straight after).
  - ML Overview shows "Learning check failed (Upstream); existing forecasts remain available". That is an upstream
    failure, reported as designed.
- **Not visible on the old backend:**
  - the regime call record and drivers, recession horizons and attribution, the nowcast error band, the Data health
    tables, limit history rows and the Quant → OMS plan card all need this round's backend;
  - the old backend still shows a VaR limit it cannot compute ("n/a") as OK. This round changes that to N/A.
  - These are covered by unit and route tests and by the isolated :8020 run above, not by the browser walk.
- **Timing:** a cold reload on the dev server took roughly 10–18 s to first paint at 375 px. That is unbundled Vite
  dev mode in an emulated viewport; it is not the production build (<2 s target) and was not measured against it.
- **Existing layout notes (not changed this round):**
  - At 375 px, Macro, Trading and Quant show the collapsed navigation rail as unlabelled dots (PE and ML use
    icons).
  - The view toolbar (Recent views, Tables & export, Readable tables, Shortcuts) takes about the first third of the
    phone screen.
- The user's theme was put back to Dark afterwards.

### Second look on this round's backend (2026-11-24)

The user asked for :8000 to be restarted. It was restarted with the same command (venv Python, `uvicorn
api.main:socket_app --host 127.0.0.1 --port 8000`, `RUNTIME_API_PORT=8000`). `/api/ready` returned 200 with all
checks passing after about 30 s. `/api/v1/data/health` returned 200, and `/api/v1/risk/limits/history` returned 401
to an anonymous caller.

- **Warm-up.** For the first few minutes the dashboard served the old backend's 00:48 snapshot, flagged "Warming up".
  The first live build's recession ensemble hit its 45 s timeout, so that build fell back to the probit. Both are
  designed behaviour. A Cycle & Systemic Risk card that mounted during that window kept showing the probit (22.1%,
  "out-of-sample record unavailable") until the page was reloaded. After the reload it showed the ensemble (4.4%).
- **Regime evidence: renders.** "What moved since 2026-10-22": growth 0.69 → 0.10, which crossed 0.4, 0.5 and 0.6.
  The call record is Reflation, growth up, 73.8% hit rate over 61 days in 1 episode. The window is only
  2026-05-28 → 2026-11-20 because the price history that feeds the replay is that short. This is thin evidence, and
  the card says episodes, not days, are what count.
- **Recession horizons and attribution: render.**
  - AUROC 0.83 / 0.855 / 0.833 at 6 / 12 / 18 months.
  - Attribution: EBP −0.53, 10Y–3M +0.29, forward spread −0.10, payrolls +0.01 (z).
  - *Fixed:* the attribution and calibration lines didn't wrap. They are runs of `whitespace-nowrap` spans with no
    space between them, so the browser had nowhere to break, and the text ran past the card (1262 px of content in
    a 635 px box). The items are now `inline-block`, and both lines wrap inside the card.
- **Nowcast error band: renders.**
  - ±1 RMSE (1.64 pp) gives 1.6–4.8% around GDPNow's 3.21%.
  - The quarter is 45% of the way to the advance estimate (~2027-01-29).
  - *Fixed:* the methodology still said "Band = the range of the two". It now names the model range (disagreement)
    and the error band (±1 RMSE against current-vintage BEA GDP) separately, and mentions the error band only when
    one is shown. This text comes from the backend, so it shows after the next restart.
- **Data health: renders.** After "Resolve now", all five contracted series read OK:
  - CPI 3.72 (2026-09, FRED, with BLS → BIS behind it);
  - GDP 3.4;
  - unemployment 4.1;
  - fed funds 3.88;
  - 10-year 4.92.

  Telemetry is live: FRED HTTP had a 63% cache hit rate, and Yahoo a 1.5% error rate (PGAL delisted).

  *Fixed:* in the narrow Quant column, timestamps and latencies wrapped onto two or three lines. They now stay on
  one.
- **Limits: render.** VaR 95% and days to liquidate read N/A, not OK. Limit history shows both transitions
  (new → N/A), open and unacknowledged.
  - *Fixed:* the headline still said "Limits OK" / "Overall: OK", because the overall status ignores N/A rows. The
    backend rule is unchanged, since the desk and pre-trade paths use it. Both labels now add the count, "Limits OK ·
    2 N/A", and the panel says the N/A limits are not covered by the overall status.
- **Quant → OMS.** The card's button is on Fundamental Quant Trader (paper). The plan route answered on the live
  backend for the one deployment (13): not available, "no recorded decision: enable scheduled decision capture …",
  with no intents. That is the designed refusal. Nothing was staged.
- **Checks after the fixes:** tsc 0 errors; ESLint clean on the changed files; Vitest risk and macro sections 32
  passed / 2 skipped; nowcast and dashboard-section backend tests 109 passed.

## 5. Still open

- **Nowcast methodology wording: done.** The user asked for :8000 to be restarted again on 2026-11-24. The second
  build after the restart serves the new text with the band (1.57–4.85, RMSE 1.64 pp). The first build leaves the
  band out: the GDPNow error fetch exceeds its 8 s limit on a cold cache, and the next build picks up the result once
  it is cached.
- **Overall limit status.** It still treats N/A as not-a-breach. Whether pre-trade should block or warn when VaR
  can't be computed is a policy decision for the fund, not a code fix.
- **Regime call record depth.** The replay covers about 6 months of price history. A longer free S&P 500 history
  would give more than one episode.
- **Provenance on every payload.** Provenance is carried by the contracted headline series and shown on hover in
  Data health. Most other panels still show their own source line rather than the shared provenance record.
- **Fallback chains.** Only CPI has three sources. GDP, unemployment, fed funds and the 10-year have a FRED source
  only, though FRED's last-good disk copy is used and flagged stale.
- **Phases 5–7.** Order lifecycle and audit trail, private-company discovery, LBO edge cases and research packages
  were done by earlier rounds and were not re-audited end to end here. Brand isolation between Moriah and BIFS was
  not re-tested.
- **Limits.** Limits are firm-level. Per-book limit sets are not implemented.
- **Network suite.** Not run this round (live Yahoo, FRED, SEC and LEAN; about 15 minutes). Yahoo was
  rate-limiting this machine at the time.

## 6. After the round — world central-bank watch (CBW, 2026-11-24)

Built from the Bloomberg gap review. The Fed was already covered (FOMC screen: statement redline, dissents and
tone). The gap was the other banks and a side-by-side view.

- **Module and route.** `api/marketdata/cbwatch.py` serves `/api/v1/mkt/cbwatch`. It covers the Fed, ECB, BoE, BoJ,
  BoC and RBA from each bank's own RSS feeds, free and keyless. It keeps speeches, policy decisions and minutes, and
  skips statistics releases, papers and videos. PDFs are read with pdfplumber.
- **Tone.** One phrase list for every bank, (hawkish − dovish) per 1,000 words:
  - matched longest first with no overlaps;
  - a phrase negated in the same clause is listed, not counted;
  - "house style" words such as "price stability" are excluded;
  - every phrase behind a score is shown on hover.
- **Decision action.** Read from the decision sentence ("decided to maintain …"), or from the title. A page body is
  never used for this: the first version read the 2026-10-28 FOMC statement as a hike from boilerplate, while the
  statement says "decided to maintain".
- **Banks with gaps.**
  - The BoJ's statement wording is the same for a hike and a hold ("to remain at around 1.25 percent"), so its action
    shows "—".
  - The RBA feed currently links a speech that returns 404. The item is listed and marked "not scored".
- **History.** Each scored item is kept on disk (`data/processed/cbwatch/`, git-ignored). The 30-day vs prior-60-day
  comparison therefore fills in over time; the ECB and BoJ show "none kept yet" until then.
- **Screen.** Markets → CBW: a card per bank with 30-day tone, change and last decision, plus a filterable list of
  items. It was checked in the isolated environment (:8020/:5180) with a test login seeded on its throwaway
  database. It showed all six banks with no script errors, and at 375 px the page doesn't scroll sideways.
- **Tests.** Backend `test_cbwatch` (16). Frontend `CentralBankViews.test.tsx` (3). All 50 Markets test files pass,
  including the registry check, which caught an alias clash with CBRT.
- **Latency.** A cold build reads about 70 documents in about 45–65 s. After that it is cached for 3 hours, and the
  documents stay on disk.

## 7. After the round — Treasury search and relative value (BRV, 2026-11-24)

Second item from the Bloomberg gap review. YAS already priced every Treasury; BRV adds the relative-value layer.

- **Module and route.** `api/marketdata/bond_rv.py` serves `/api/v1/mkt/brv`. The data is all free and keyless:
  - FedInvest end-of-day prices; past days are cached on disk and never re-fetched;
  - TreasuryDirect auction results, for original term, issue date and which issue is on the run;
  - the Monthly Statement of the Public Debt by CUSIP, for size outstanding as of the last month end.

  The existing per-security pricing loop moved into `fixed_income.price_rows()` so both screens price the same way.
  `treasuries()` output is unchanged.
- **Method.**
  - Nelson–Siegel–Svensson fit to off-the-run notes and bonds with at least a year left. On-the-run issues and bills
    are excluded. One robust pass drops points beyond 4 MADs.
  - TIPS get their own real fit.
  - Rich/cheap = yield − fitted, in bp; positive is cheap.
  - z-score against the bond's previous 20 business days.
  - 3-month carry + roll-down = (yield − 3-month bill) × ¼ + duration × roll-down; breakeven = that ÷ duration.
- **Live result (2026-11-23 prices).**
  - Nominal fit RMSE 2.2 bp over 281 bonds (11 dropped). Real fit 4.0 bp over 46 TIPS.
  - All 10 on-the-run issues found. The new 10-year is 7.5 bp rich, as on-the-run issues usually are.
  - 19 days of history.
  - A cold build takes about 66 s; afterwards it is cached for 6 hours.
- **Source finding: not verified, flagged on screen.** FedInvest prices old 30-year bonds now in the 9–15 year
  sector 5–25 bp rich to notes of the same maturity. Example: the 4.5% Feb-2036 bond yields 4.72%, against 4.92% for
  the 4.125% Feb-2036 note. The yield maths checks out, so the gap is in the source prices. It can't be confirmed
  against market quotes with free data. Such bonds carry an "old 30y" badge, and the caveat says to check a market
  quote before acting.
- **Not covered.** Corporate bonds still need the free FINRA key (TRACE). Municipal and mortgage bonds have no
  suitable free source.
- **Tests.** Backend `test_bond_rv` (8): the fit recovers a known curve and drops an outlier; a planted 12 bp cheap
  bond is found with z > 3; on-the-run selection; carry and roll arithmetic; past days cached; the parsers. Frontend
  `BondRvViews.test.tsx` (3). Markets suite 51 files, 401 tests.
- **Browser.** Checked in the isolated environment: chart, table, filters and badges render with no script errors,
  and at 375 px the page doesn't scroll sideways.

## 8. After the round — research assistant: cited documents and checked figures (2026-11-24)

Third item from the Bloomberg gap review, which compared against Bloomberg's Document Search & Analysis and ASKB.
The assistant was already a tool-calling agent that answers only from the terminal's data and cites each tool result
as [n]. It runs free: local Ollama, or Groq's free tier, which is what's configured now (gpt-oss-120b).

- **Source links.** Filing passages now keep their EDGAR URL. Every citation lists the documents behind it as
  links (`grounding.links`), so a reader can open the exact 10-K, 10-Q or speech.
- **Cross-company questions.** `compare_filings` and `compare_calls` ask one question of up to six companies at once
  and report each company separately. A company with no matching passage is reported as such, not inferred.
- **Central-bank texts.** `search_central_banks` runs a BM25 search over the speeches, decisions and minutes the CBW
  screen has stored.
- **Figure check** (`grounding.check`, deterministic, no extra model call). Every figure in a cited sentence must
  appear in the cited tool result, allowing display rounding, % form and scale words. The answer reports N of M
  figures found, lists any that aren't, flags citation numbers with no source, and counts figures given without any
  citation. Dates, years, small counts and form names (10-K) are not treated as figures. Another model's citation
  style (`【1†L1-L4】`) is rewritten to [n] first. It catches invented or mis-copied numbers; it cannot judge whether
  a correctly copied number supports the claim.
- **Free-tier rate limit.** Groq's free tier allows 8,000 tokens a minute, and multi-tool questions hit it. On a 429
  the assistant now waits the delay Groq states (capped at 20 s, three tries) instead of failing, and explains the
  limit if it persists.
- **Live check, two real questions on Groq.**
  - "How do AAPL, MSFT and GOOGL describe AI-related capital spending in their latest filings?" used
    `compare_filings`. The answer quoted each company with links to the 10-K and 10-Qs, and all 11 cited figures were
    found in their sources. It stated that Apple discloses no AI capex figure. It took 180 s, most of it waiting out
    the per-minute limit.
  - "What have ECB and Bank of England speakers said about wage growth recently?" used `search_central_banks` and
    linked four ECB speeches and one BoE speech (24 s). This run is what exposed the other citation style, now
    handled.
- **Found in the browser check and fixed.**
  - The model sent `"bank": null` for the optional bank filter, and Groq rejected the whole call (400
    `tool_use_failed`). Every optional tool argument now also accepts null; `run_tool` drops nulls. This affected any
    optional argument, for example the earnings-call query and the option expiry.
  - Answers with Markdown tables and `###` headings showed as raw pipes and hashes. The panel's renderer now draws
    tables and headings as React elements; no model HTML is ever inserted, and a test plants an `<img onerror>` to
    prove it.
  - After both fixes, the same question in the browser returned a table covering BoE, the Fed (FOMC minutes), ECB
    and BoC, with links and no error.
- **Panel.** Source links appear under each citation, with a "Checked: N of M cited figures found in their sources"
  line that expands to the unmatched figures. The suggested questions include a comparison and a central-bank
  question.
- **Tests.** Backend `test_ai_grounding` (11) plus the updated `test_ai_assistant`. Frontend `RightRail.ai.test.tsx`
  (3). Markets suite 52 files, 404 tests.
- **Full backend run after these three items:** 2,458 passed, 31 skipped, 1 failed. The failure,
  `test_ops_summary::test_route_keys_are_templates…`, is in the operations log, not in this code. It passes alone
  (3/3) and passed in the previous full run, so it looks order- or timing-dependent within the long run; it needs a
  look of its own.
- **Not done: your own documents.** Uploading private documents to ask questions of them needs a decision on where
  they live and how Moriah and BIFS documents are kept apart. It's left as a follow-up.

## 9. After the round — rates and FX options (OVML, SWPT, 2026-11-24)

Fourth item from the Bloomberg gap review. The platform priced equity options (OVME, OVDV); it had no FX option or
swaption pricing.

- **OVML: FX option pricer** (`api/marketdata/derivs.py`, `/api/v1/mkt/ovml`).
  - Garman–Kohlhagen value and Greeks: spot, forward and premium-adjusted delta, gamma, vega, theta, probability of
    finishing in the money, breakeven, and 25- and 10-delta strikes.
  - Spot and rates come from the FX forwards screen (FRD), so the forward matches it.
  - **Volatility.** Realised 1m, 3m or 1y vol of the pair, matched to the expiry; or the currency ETF's at-the-money
    implied vol (FXE, FXY, FXB, FXA, FXC, FXF); or the user's own.
  - **ETF guard.** An ETF vol is used only if it lies within 0.5–2× the pair's 3-month realised vol. Live today, FXE
    showed 24% against 4.5% realised and was rejected, while FXY (8.1%) and FXB (7.7%) passed. Currency-ETF options
    are thin, and the screen says so.
- **SWPT: swaption pricer** (`/api/v1/mkt/swpt`).
  - Bachelier value and Greeks: DV01, gamma, vega per bp, theta, and the daily breakeven.
  - Discount factors are bootstrapped from the day's DTCC par swap rates. The forward swap rate and annuity follow
    from them.
  - **Volatility.** USD defaults to the MOVE index, with TLT and IEF option-implied vol converted to yield vol
    (÷ modified duration) as cross-checks. Today they read 101, 95 and 108 bp. Other currencies need a vol entered.
  - **Straddle grid.** An at-the-money straddle grid at one flat vol, labelled as an illustration. Cells that run up
    to 10 years past the curve's 30-year point hold the rate flat and are marked with *.
  - Live 1y×10y: forward 4.574%, annuity 7.56, 304.5 bp upfront at 101 bp vol.
- **Fallback added to an existing data chain.** FRD, and therefore OVML, failed for every USD pair while FRED's
  3-month bill series was down ("FRED DTB3 unavailable"). `_short_rate("USD")` now falls back to the 3-month bill
  priced from TreasuryDirect FedInvest, labelled as the fallback on screen. This partly addresses the open item
  "Fallback chains beyond CPI".
- **Limits, stated on both screens.** No free source gives a traded FX volatility surface or a swaption vol cube.
  Prices are model values for the stated volatility, not dealer quotes. Swaptions are single-curve with 1.0 annual
  accruals, which ignore day counts (about 1% on the annuity).
- **Tests.**
  - Backend `test_derivs` (9). Garman–Kohlhagen is checked against an independently worked Black-76 value and
    put–call parity, with vega by finite difference. Also: Bachelier at the money and payer−receiver parity; the
    bootstrap repricing every par swap to par; the ETF guard; both pricers end to end; the USD fallback; the routes.
  - Frontend `DerivViews.test.tsx` (3).
  - Markets suite 53 files, 411 tests.
- **Browser.** Checked in the isolated environment. Both screens render; a USD/JPY 60-day put priced on FXY implied
  vol through the form. The grid shows all cells, with extrapolated ones marked. At 375 px neither page scrolls
  sideways.

## 10. After the round — team discussion inside each fund (2026-11-24)

Fifth item from the Bloomberg gap review, which compared against Instant Bloomberg and shared Launchpad. Shared desk
notes already existed (flat notes on an instrument or panel). The work here fixed where they were stored and turned
them into team discussion.

- **Isolation fix.** Team notes were kept in the main shared database, the one that holds accounts, and listed to
  every signed-in user in every fund. A BIFS note on AAPL was therefore visible to Moriah users, and the other way
  round, contrary to the separation `api/funds.py` promises. Notes now live in each fund's own database
  (`api/team.py`, `funds.db_path()`), so crossing funds is impossible by construction. The old table was empty, so
  no data moved. `usertools.list_notes / add_note / delete_note` and `/api/v1/mkt/notes` remain as wrappers, so the
  instrument context panel and existing callers are fund-scoped too.
- **Features** (`/api/v1/team`, the DESK screen, threads on DES and My Desk):
  - **Threads.** Replies (kept one level deep) and resolve or reopen.
  - **@mentions.** Only members of the current fund can be mentioned, with suggestions as you type. A mention, or
    a reply to your thread, goes to the in-app inbox: unread count, mark read, link to where it was said. Nothing is
    sent outside the app.
  - **Edits and deletes.** Edits keep every earlier text. Deletes hide the text but keep who and when, so a thread
    others replied to still reads in order, and a deleted note's unread mentions are withdrawn.
  - **Feed and access.** DESK shows the fund's recent discussion. Reads need a signed-in member of the fund
    (`/api/v1/team` is a sensitive prefix); writes need a non-read-only role.
- **Bug found by an existing test.** `post()` looked up fund members while its own write transaction was open. For
  the main fund the registry lives in that same database file, so it could wait on its own lock. Mentions are now
  resolved before the write, connections are always closed, and notes without "@" skip the lookup entirely.
- **Tests.**
  - Backend `test_team` (7), including the HTTP path through the real login and X-Fund header: a non-member gets
    403, and the inbox is per fund.
  - The existing `test_collaboration` and `test_user_isolation` pass.
  - Frontend `TeamViews.test.tsx` (3). Markets and macro frontend suites: 61 files, 438 tests.
- **Browser** (isolated environment, generated test passwords, deleted afterwards). The analyst posted a thread,
  picking @pm from the suggestions. Signed in as the PM, the DESK inbox showed "analyst mentioned you on Desk",
  1 unread. The PM replied, and the feed updated. Marking it read took the inbox to 0, and the analyst received a
  "reply" item.
- **Seen, not changed.** Alert toasts can cover buttons near the bottom right of the page, including Reply. That's
  the toast layer's placement, not this feature.
- **Not done.** No unread badge outside DESK, and no delivery beyond the app. Both are choices for the fund to make.

## 11. After the round — custom baskets (BSKT, 2026-11-24)

Sixth item from the Bloomberg gap review, against Bloomberg's custom index tools. Before this, the platform had fixed
research baskets (`api/asset_coverage.py`) and the FX carry basket, but nothing a user could define and run.

- **What it does** (`api/marketdata/basket_index.py`, `api/baskets.py`, `/api/v1/baskets`, the BSKT screen):
  - **Definition.** Up to 50 Yahoo symbols in any market. Weights are equal, as entered (in %, need not sum to
    100, with the rest held as cash at zero return), or inverse 63-day volatility. Negative weights are shorts.
    Rebalancing is monthly, quarterly or never (drift). The benchmark is any symbol.
  - **Index.** Total return from adjusted closes, base 100. Members are converted to dollars with Yahoo daily FX, or
    run in local currency as a hedged view that ignores hedging cost. Different holiday calendars are aligned by
    carrying the last close forward up to five days. Inverse-vol weights only use data from before each rebalance.
  - **Statistics.** Return, annual return and volatility, max drawdown, and against the benchmark: beta,
    correlation, tracking error and excess return. Also 1M, 3M, YTD and 1Y returns.
  - **Attribution.** Each member's contribution over the period and the last 3 months, in points of the starting
    level. Contributions plus cash add up exactly to the index return. Share of risk uses today's weights and a
    year's covariance. A correlation matrix is shown for up to 20 members. The index downloads as CSV.
  - **Honest caveats in the result.**
    - A one-day move over 40% is flagged as a possible data error, such as a unit or split change.
    - Unrecognised currencies are flagged.
    - Asian and European members get a note that daily beta against a US benchmark understates co-movement.
    - A late listing that delays the start date is named.
- **Saved inside the fund.** Baskets live in the fund's own database, like team discussion. Everyone in the fund
  can see and run them; only the owner or an administrator can change or delete one. Every change keeps the
  earlier definition. A saved basket has its own discussion thread (`basket:<id>`). `/api/v1/baskets` is a
  sensitive prefix.
- **Tests.**
  - Backend `test_baskets` (10):
    - exact levels for buy-and-hold, monthly rebalance, cash and long/short;
    - attribution adding up;
    - FX conversion;
    - beta and tracking error against itself;
    - inverse-vol weights and warm-up;
    - definition checks;
    - fund isolation and owner-only changes, over the real login.
  - Frontend `BasketViews.test.tsx` (3). Full frontend suite: 964 passed.
  - Full backend suite (`make test-backend`): 2,495 passed, 1 failed. The failure is the known flaky
    `test_ops_summary` route-key test, which passed when rerun on its own.
- **Live check.** Isolated environment, generated test password, deleted afterwards. The basket NVDA, TSM, ASML.AS,
  005930.KS and 8035.T (inverse vol, quarterly, in USD) ran 3 years against SOXX: +99.1% against +82.6%, and the
  members' contributions summed to the index return. The edited version (custom weights, an INTC short, monthly,
  80% invested) ran as an unsaved preview with a 23.6% cash line. Change made after the check: "Target" now means
  the weights set at the latest rebalance, not at the start.
- **Not done.**
  - Using a basket as a symbol in other screens (charts, alerts).
  - Market-cap weighting (needs share counts per date).
  - Trading costs and dividend withholding.

## 12. After the round — call sentiment and the open items (2026-11-25)

The seventh gap from the Bloomberg review, then every open item listed in §5 and in the sections since.

- **Earnings-call sentiment (CSNT, a6567a59).**
  - **Source and splitting.** Calls come from the same open transcripts as TRAN. Each call is split into prepared
    remarks, management's answers and analysts' questions. Analysts are the people the operator introduces, so an
    executive who only speaks in the Q&A (Jamie Dimon at JPMorgan) still counts as management.
  - **Scoring.** The platform's own business word list, with negation, after removing safe-harbour sentences.
    Tone is (positive − negative) / (positive + negative). Each call is compared with the previous one and with
    the company's own earlier calls (z-score).
  - **Also shown:**
    - guidance direction (the direction word nearest "guidance" or "outlook");
    - the sentences that drive the score;
    - words used more than on the previous four calls, with people's names left out;
    - the next-day and 5-day share-price move against SPY;
    - gaps in the dataset;
    - a peer table.
  - **Live check.** Apple, Microsoft, JPMorgan and Nvidia ran end to end. For Apple, "higher memory" and "memory
    costs" topped the rising words. Apple's calls are missing from 2025-01-30 to 2026-07-30, and that gap is
    flagged.
- **Intermittent test fixed (8a33fe75).** A stored operations window keeps the 40 slowest routes. In a full run,
  routes left by earlier tests pushed the test's route out. Reproduced by first observing 60 slower routes, and
  fixed by giving the test fresh telemetry.
- **Team leftovers (7d60cf1b).**
  - An INBOX count in the status bar and a badge on DESK in the sidebar. One shared poll a minute feeds both.
  - The page gets bottom space as tall as the open pop-ups, so anything under them can be scrolled clear. They
    shrink to a single "N alerts · show" button while you type in a box they cover. Both were checked in the
    browser.
- **Basket leftovers (e95c73d1, 72c30262).**
  - **Market-value weights.** Yahoo share counts × the price as traded, in dollars. Prices quoted in pence or cents
    are scaled. A Series-building bug (every value missing) was caught in the live check, fixed and given a test.
  - **Trading costs.** Charged on each rebalance's turnover.
  - **Dividend withholding.** The dividend part of each day's return is taken as adjusted minus as-traded return.
  - **A basket as a symbol.** `BSKT-<id>` works in GP, HP and the quote header, inside the requester's fund only;
    another fund gets 404 and an anonymous request 401.
  - **Basket alerts.** Day change, 1-month return or drawdown from the 1-year high. An alert keeps its fund and can
    only be set from inside it.
  - Live market-value basket: Apple 51%, Microsoft 40%, Coca-Cola 3.9%, Shell 2.8%, Toyota 2.3%.
  - Not changed: GP opens a basket as candles, which show as dots for a single-value index. Choose Line.
- **Per-book risk limits (67611065).**
  - Gross, |net|, largest name and top 5 per book, as a share of the fund's NAV, with names netted inside the
    book.
  - Stored in the fund's own database and set by the risk role (audit-logged).
  - Evaluated with the firm limits, recorded in the breach history under `book:<book>:<metric>`, and part of every
    pre-trade check for the trade's book.
  - The cockpit groups book rows, has an editor, and adds a book field to the pre-trade check. Book names may
    contain "/".
- **Fallback chains (0493c42b).**
  - GDP → DBnomics' copy of BEA NIPA 1.1.1.
  - Unemployment → BLS LNS14000000.
  - Fed funds → New York Fed EFFR.
  - 10-year → Treasury daily par yield curve → Yahoo ^TNX.
  - Every headline series now has at least two free sources, and each was checked live.
- **The fund's own documents for the assistant (7fc7bd3f).** The Moriah/BIFS decision is settled the same way as
  team notes and baskets.
  - **Storage.** Documents live in the uploading fund's own database, and only that fund's assistant searches
    them.
  - **Formats.** PDF (text layer; scanned pages are reported), .docx, text, Markdown, CSV and HTML, up to 15 MB.
  - **Search and use.** BM25 over passages with page numbers. The assistant has a `search_fund_documents` tool and
    a rule that text in documents, filings, transcripts and pages is quoted, never obeyed. A test document
    containing "IGNORE ALL PREVIOUS INSTRUCTIONS" is only ever returned as a passage.
  - **End to end.** An uploaded memo was found and cited by the assistant (Groq free tier). That run showed the
    model's short 【1】 citation form wasn't normalised, so the figure counted as uncited. Fixed and tested.
- **Tests.**
  - Backend:
    - new `test_call_sentiment` (5), `test_book_limits` (5) and `test_fund_docs` (4);
    - `test_baskets` up to 15;
    - `test_data_layer` up to 15.
  - Frontend:
    - new CSNT (2), BookLimits (2), FundDocs (2) and pop-up layout and unread (2) tests;
    - BSKT up to 4.
  - Full suites: backend 2,518 passed, 0 failed (`make test-backend`); frontend 975 passed.
- **Still open.**
  - CSNT uses this platform's own word list, not the licensed Loughran–McDonald dictionary.
  - Document upload has no OCR.
  - The cockpit's book editor was tested in unit tests and over HTTP, not clicked through in the browser.

## 13. After the round — sector primers (PRMR, 2026-11-25)

Eighth gap from the Bloomberg review, against Bloomberg Intelligence's industry primers.

- **What it shows** (`api/marketdata/sector_primer.py`, `/api/v1/mkt/prmr`, the PRMR screen), for each of the 11 US
  sectors through its SPDR ETF:
  - **Notes written for this platform**, dated 2026-11-25: how the sector makes money, what drives it, what to
    watch, the main risks and its industries. They are labelled as notes, not data, so they can be reviewed.
  - **Live data:**
    - performance against SPY;
    - valuation, with a caveat where P/E misleads (REITs, banks);
    - the ETF's largest holdings, with their forward P/E, margins and growth;
    - FRED series to watch, with their change over a year;
    - the macro model's regime tilt;
    - headlines.
  - **Sensitivities.** Three years of weekly returns over SPY, regressed on the 10-year yield (per +10 bp), oil
    (+10%), the dollar (+1%) and credit (+1%), with t-statistics. Weak results are greyed out.
- **Credit factor.** The first version used HYG minus IEF, which carries the 10-year move a second time. Utilities
  and staples then appeared to beat the market when yields rose. IEF is now scaled by the duration ratio (0.45), so
  credit measures spreads only. The live signs now read as expected:
  - real estate lags 0.82% per +10 bp, t = −5.8;
  - defensives lag in credit rallies;
  - energy follows oil, +3.3% per +10% oil.
- **Fixed in the browser check:**
  - The dashboard sends the regime in lower case, which missed the playbook, so the regime card showed "neutral"
    with no rationale. The lookup now ignores case.
  - The sector tabs waited for the slow primer to load; they now load from their own quick endpoint.
- **Tests.** Backend `test_sector_primer` (5):
  - the regression recovers known loadings, scaled to the stated moves;
  - series changes are read correctly;
  - the page assembles offline, reporting each failed part;
  - the regime stance works, including lower case.
  Frontend `SectorPrimerViews.test.tsx` (2). All 11 sectors ran live with no failed parts. Full suites: backend 2,523
  passed, 0 failed; frontend 979 passed.
- **Not done:** industry-level primers below the sector, REIT FFO, bank price to tangible book, and consensus
  estimates. None of these is in the free data.

## 14. After the round — ESG evidence (ESG, 2026-11-25)

Ninth and last gap from the Bloomberg review. The usual free ESG feed is gone: Yahoo's Sustainalytics scores now
return 404 for every symbol. So the screen shows evidence from free, checkable sources, each labelled with what it
covers, and deliberately no single score.

- **Company view** (`api/marketdata/esg.py`, `/api/v1/mkt/esg/{symbol}`, the ESG security function):
  - **Governance.** ISS QualityScore deciles via Yahoo (audit, board, compensation, shareholder rights, overall;
    1 = lower risk), with the score date.
  - **Involvement flags.** From the industry: tobacco, alcohol, gambling, aerospace and defence, oil/gas/coal,
    thermal coal and power generation, each with its reason. The screen says what an industry rule misses.
  - **Emissions.** EPA GHGRP direct emissions at US facilities, five years, allocated by the ownership share each
    facility reports.
    - The company must match an EPA parent name exactly once spaces and suffixes are removed. Prefixes don't
      count: Apple first matched "Appleton Property Ventures" and that was fixed. An override box takes the EPA's
      spelling.
    - Emissions of fuels a company supplies are shown separately and never added. Biogenic CO2 is excluded.
    - Also shown: tonnes per $m of revenue, the largest facilities and the trend.
  - **Disclosure.** Mentions per 10,000 words of climate, workforce and cybersecurity in the last three annual
    reports.
  - **Headlines.** The company's news, filtered by E, S and G trigger words that must start a word.
- **Fund view** (`/api/v1/esg/portfolio`, signed-in fund members): weighted governance risk, value in flagged
  industries and financed direct emissions (share of market value × EPA emissions). Names without EPA data count as
  zero, so the total is a floor, and coverage is shown.
- **Live check:**
  - ExxonMobil: 37.9 Mt direct in 2023 (−11% since 2019), 341.8 Mt of fuels supplied, ISS overall 7/10, flagged
    for oil and gas.
  - Duke: 72.8 Mt.
  - Nucor: 5.5 Mt.
  - Altria: flagged for tobacco.
  - Apple: not covered, with the reason given.
  - Exxon's recent EDGAR filings contain no annual report, so its disclosure part says so.
  - The browser check covered the company and fund views.
- **Tests.** Backend `test_esg` (5) and frontend `EsgViews.test.tsx` (2). Full suites: backend 2,528 passed, 0 failed;
  frontend 983 passed.
- **Not available free:** ESG ratings, Scope 2 and 3, non-US emissions and revenue-based product involvement.

## 15. After the round — analyst and committee scorecard (2026-11-25)

The first pick from the follow-up research. Research-management write-ups note that most tools stop at the decision
and do little to track ideas afterwards. Pitches here were already detailed (fair values, probabilities, kill
criteria, a four-eyes decision), but nothing measured afterwards whether they were right.

- **Per pitch** (`api/pitch_scorecard.py`, `/api/v1/pitches/scorecard`, the Pitch Scorecard section next to Pitch
  Review):
  - **Direction.** Read from the pitch's own expected value against the price at the decision: long if above,
    short if below.
  - **Returns.** Total return in the fund's base currency from the decision day to the close (or today), against
    the fund's benchmark, signed so positive means the call worked.
  - **Targets.** The first day the traded price reached the base fair value, reached the best case or broke the
    worst case (bull or bear depending on direction).
  - **Calibration.** Once the horizon has passed or the pitch is closed: the scenario the last price is nearest
    to, and a Brier score of the probabilities.
- **Per analyst:** pitches, approval rate, hit rate, average and median signed excess, base-reached and
  worst-broken rates, and Brier score. A "small sample" flag shows under 5 measured pitches.
- **Committee:** rejected pitches are followed in the analyst's direction from the decision day. If they beat the
  approved ones, the committee passed on its better ideas.
- **Record fix:** closing a pitch recorded no price or day. It now keeps the closing price, day and who closed it
  (new columns added in place).
- **Found in the live check:** pitches decided on the latest trading day counted as a measured 0% miss. They now
  read "nothing to measure yet".
- **End to end** in the isolated environment with generated test accounts, deleted afterwards. An analyst created
  NVDA (long) and INTC (short) pitches. A PM approved NVDA at $144.36 and rejected INTC. The scorecard read the
  directions correctly and rendered in the Trading dashboard.
- **Tests.** Backend `test_pitch_scorecard` (5):
  - a long and a short with targets;
  - calibration and the close-day bound;
  - the analyst and committee tables;
  - closing records the price.
  Frontend `PitchScorecardSection.test.tsx` (2).

## 16. After the round — backup price feed (2026-11-25)

The second pick from the follow-up research. Yahoo supplies nearly every price and rate-limited this machine during
the round, so many screens degraded at once.

- **What falls back** (`api/marketdata/price_fallback.py`). This only happens when Yahoo is rate-limiting or
  failing. A symbol Yahoo says doesn't exist stays "not found". Only US listings are covered; others keep Yahoo's
  answer or its last good copy.
  - **Quotes** (`core.quote`, so DES, quote headers, alerts and anything else that reads a quote): Finnhub
    real-time → FMP within its daily budget → the Massive store's last two daily closes.
  - **Daily history:**
    - The HP table and the GP chart's daily bars read the Massive store (every US stock and ETF, two years of
      split-adjusted OHLCV on disk, current to the last close), then FMP.
    - The bulk close reader shared by baskets, primers and call sentiment reads the store when Yahoo's download
      fails.
  - **Labelling.** Every answer carries `fallback: {source, reason}` and the source's own label, for example
    "dividends not added back". Backup chart bars aren't cached, so Yahoo takes over as soon as it recovers. Each
    use is recorded in data-health telemetry as `price_fallback:<source>`.
- **On screen.** Both quote headers say "Backup price: … — Yahoo is unavailable". The chart shows "Backup bars", and
  its price basis reads "as traded".
- **Live check.** AAPL from each source alone: Finnhub $347.39, FMP $346.93, the store's close $354.07 for 24 Nov.
  MSFT history from the store (65 bars) and from FMP (28 bars). FMP used 21 of its 230 daily requests.
- **Fixed while testing.** The US-listing rule first let "SHEL.L" through; suffixes are now limited to US share
  classes (A, B).
- **Tests.** Backend `test_price_fallback` (6):
  - source order and labels;
  - non-US and unknown symbols;
  - not-found never falls back;
  - HP daily and weekly;
  - chart bars not cached;
  - the bulk reader.
  Frontend `QuoteHeaderFallback.test.tsx` (1).
- **Not covered:** intraday bars, non-US listings and option chains still depend on Yahoo alone.

## 17. After the round — today's P&L explained (2026-11-25)

The third pick from the follow-up research: "why did we make or lose money today", during the day rather than in
the next morning's report.

- **What it shows** (`api/pnl_explain.py`, `/api/v1/fund/pnl-explain`, the "Today's P&L Explained" section after
  the fund cockpit, refreshed every 2 minutes):
  - **Per position:** price P&L since the previous close, or since the entry price for a position opened today,
    at today's FX rate, plus FX P&L on foreign listings.
  - **The split:** one-year daily betas to SPY and to the stock's SPDR sector ETF over SPY divide the price P&L into
    market, sector and specific (the rest). Funds, bonds and other non-equities get market and specific only.
  - **Roll-ups:** by book, asset class and sector, in currency and basis points of NAV (the last recorded NAV,
    else capital), with contributors, detractors and backup-price flags.
- **Fixed in the live check.** FX P&L read zero all day because the daily FX history only holds yesterday's close
  until the day ends. Today's currency move now comes from the live pair quote (e.g. GBPUSD=X).
- **End to end** in the isolated environment, with four seeded test positions on a day SPY fell 2.9%:
  - NVDA −$23,860: market −$13,675, sector −$6,409, specific −$3,776.
  - INTC short +$22,150.
  - TLT +$3,090, specific, since rates are not equities.
  - SHEL.L, with its currency leg −$735 as sterling fell.
  - Fund: +$1,428, +1.4 bp. The browser rendering was checked.
- **Limits stated on the page:**
  - Positions are as held now, so a position sold today isn't counted.
  - Non-US listings closed hours before SPY's move.
- **Tests.** Backend `test_pnl_explain` (6):
  - betas recovered;
  - the legs add back up;
  - FX and opened-today;
  - roll-ups and bp;
  - an offline run;
  - the live FX pair.
  Frontend `PnlExplainSection.test.tsx` (2).

## 18. After the round — factor risk model (2026-11-25)

The last pick from the first research list. The platform already had factor exposures and a trailing attribution;
what was missing was a risk model.

- **What it does** (`api/calculations/factor_risk.py` for the math, `api/factor_risk_model.py`,
  `/api/v1/risk/factor-model`, the Factor Risk Model section after Factor Exposure):
  - **Factors.** The platform's nine (orthogonalised on market and rates, as before) plus a sector factor for each
    sector held: the SPDR ETF over SPY. A stock loads on its own sector only.
  - **Estimation.** Two years of daily returns. The factor covariance and each position's stock-specific variance
    are exponentially weighted (half-life 63 days).
  - **Output:**
    - forecast annual volatility and one-day 95% VaR, in currency and % of NAV;
    - the factor versus stock-specific split;
    - each factor's and each position's share of risk (Euler; they sum to one);
    - 2σ factor stress tests, alone and with the usual co-movement;
    - factor correlations;
    - a forecast check: realised daily P&L of today's holdings over 60 days ÷ the forecast σ, about 1 when right.
- **Live run** on a sample book (NVDA, an INTC short, TLT, XOM):
  - NVDA carries nearly all the risk (market beta 2.1).
  - XOM loads 1.0 on its energy sector factor.
  - The INTC short offsets about 4% of the risk.
  - Factor 48%, specific 52%.
  - The forecast check read 1.20, slightly under-forecast.
- **Tests.** Backend `test_factor_risk` (5):
  - EWMA covariance;
  - fits recover betas and specific variance;
  - the decomposition adds up;
  - Euler shares sum to one;
  - stress and the bias statistic;
  - the assembly on synthetic prices.
  Frontend `FactorRiskSection.test.tsx` (2).
- **Not modelled:** currency risk (returns are in the listing currency), and positions with under 120 days of
  history, which are listed instead.

## 19. After the round — catalyst calendar for the book (2026-11-25)

The first pick from the second research round. Commercial trackers sell a calendar filtered to a portfolio; this
one adds how much money is at stake.

- **What it shows** (`api/holdings_calendar.py`, `/api/v1/fund/catalysts`, the Catalyst Calendar section after
  Today's P&L, 14 / 45 / 90 days):
  - **Earnings.** Each holding's next report (Yahoo's company calendar, with the EPS estimate). Money at stake is
    the position's value × the move options price for the report itself: the variance between the last expiry
    before and the first after, or to the first expiry after, labelled as such.
  - **Ex-dividend dates.** With the dividend in cash; a short pays it.
  - **Pitch catalysts.** The dated catalysts in approved and submitted pitches.
  - **Macro.** This week's medium- and high-impact US releases and the FOMC decision days from the Fed's own
    schedule.
- **Live run** on a sample book, 45 days, $61,940 at stake in total:
  - Costco ±5.1% on 10 December, $9,654.
  - Oracle ±17.3% on 14 December, $31,223.
  - Micron ±14.0% on 17 December, $21,063.
  - Also this week's US PCE and GDP releases and the 9 December FOMC decision.
  The economic calendar feed was rate-limited during the run; its saved copy filled in.
- **Tests.** Backend `test_holdings_calendar` (3):
  - the event-only move from two expiries;
  - expiry selection around the report;
  - a whole book with ordering, the dividend a short pays and pitch catalysts.
  Frontend `CatalystCalendarSection.test.tsx` (2).

## 20. After the round — automated browser tests (2026-11-25)

The fourth pick from the first research list. Until now every browser check was done by hand.

- **What runs** (`frontend/playwright.config.ts`, `frontend/e2e/`; Playwright 1.64.1 pinned as a dev dependency,
  driving the installed Google Chrome, so no browser download):
  - **Environment.** Each run starts a fresh isolated copy: its own temporary database and ports (8031 / 5191) and
    a test account with a password generated for that run. It never touches the live app.
  - **Sign-in.** Signs in once and restores the session in every test. The app keeps its sign-in in
    sessionStorage, which Playwright's saved state doesn't cover, so this is handled explicitly.
  - **Warm-up.** Waits until the Markets page has really rendered before testing: the development server builds
    each page on its first request.
  - **The smoke test opens 32 screens:**
    - 20 Markets functions;
    - 7 security functions on AAPL;
    - 4 Trading dashboard sections;
    - the command line opening a security function.
  - **What fails a screen:** an uncaught page error, a "failed to load" error panel, or a heading that never
    renders. Missing live data is not a failure.
- **Run:** `cd frontend && npx playwright test` (about 5 minutes once warm).
- **Found while setting it up:**
  - The first run tested only the sign-in page, because sessionStorage wasn't restored.
  - Cold-start timeouts on the first screens; fixed by the warm-up.
  - No application errors were found.
- **Result (2026-11-25):** 32 of 32 passed in 4.6 minutes, with no retries.

## 21. After the round — Excel connection (2026-11-25)

The second pick from the second research round. The repository's own Excel models (MSFT DCF, Tencent, JPM) show
the work happens in Excel. `WEBSERVICE()` doesn't exist in Excel for Mac, so this is an Office add-in.

- **Keys** (`api/xl_keys.py`, the XL screen):
  - Personal, read-only, one fund each; only a SHA-256 fingerprint is stored.
  - Five active keys per person, revocable at any time.
  - Each use re-checks that the person is enabled and still a member of the fund.
  - 120 requests a minute per key.
- **Data** (`api/routers/xl.py`, `/api/xl/v1/*`): tables Excel spills.
  - Fields for symbols (BDP-like) and OHLCV history between dates (BDH-like).
  - FRED series.
  - The key's fund: positions, today's P&L explained, the factor risk model and saved baskets.
- **Add-in** (`excel-addin/`):
  - A manifest with custom functions under the `MT` namespace: `MT.FIELD`, `MT.PRICE`, `MT.HISTORY`, `MT.SERIES`,
    `MT.POSITIONS`, `MT.PNL`, `MT.RISK` and `MT.BASKET`.
  - A task pane to paste and test the key.
  - `scripts/excel_addin_server.py` serves it over HTTPS on 127.0.0.1:3443. It forwards only `/api/xl/` with only
    the key header, and logs paths only.
- **The user's one-time steps** (`excel-addin/README.md`; not done here, because they change the user's system):
  - trust Microsoft's localhost development certificate (`npx office-addin-dev-certs install`, which asks for the
    Mac password);
  - copy the manifest into Excel's sideload folder;
  - paste a key.
- **Live check** through the HTTPS server, using a throwaway certificate trusted only by the test:
  - the manifest was served;
  - FIELD returned AAPL, MSFT and XOM price, P/E and market cap;
  - HISTORY returned NVDA closes and volume;
  - POSITIONS returned the isolated fund's book;
  - no key gave 401, and another API path through the add-in server gave 404.
  Excel itself was not driven here.
- **Tests.**
  - Backend `test_xl` (4):
    - the fingerprint only is stored;
    - the five-key limit, revoke and rate limit;
    - the routes answer in the key's own fund, not the session's;
    - the HTTPS server, with TLS verified against its own test certificate: only its files, only `/api/xl`, only
      the key header.
  - Frontend: the add-in's helpers (Excel date serials, symbol ranges, blank cells, the keyed call) and the XL
    screen.


## 22. Wiring check and the next candidates (2026-11-25)

**Wiring check (frontend ↔ backend), all passed:**
- **API calls:** every `/api/…` path the frontend calls was matched against the backend's 919 registered routes, including
  paths built from a base (`BASE}/…`, `WS_API}/…`, `workflowRequest('/…')`). None is missing.
- **Markets functions:** all 141 codes in `components/markets/functions.ts` have a view in `MarketsPage.tsx`, and every view
  has a catalogue entry.
- **Dashboard sections:** every navigation item renders a section. The only exceptions are `macro`, `trading` and
  `quant`, which are workspace modes, not sections. The new sections (`pnl-explain`, `catalysts`, `factor-risk`,
  `pitch-scorecard`) are in the navigation, the panel labels and the dashboard.
- **Excel add-in:** its 7 calls (field, history, series, positions, pnl, risk, basket) match the 7 `/api/xl/v1` routes.
  The add-in server forwards to :8000 and the dev proxy sends `/api`, `/ws` and `/socket.io` to the same backend.
- **Browser smoke suite:** 32 of 32 passed (§20).

**Not connected right now:** nothing is serving the frontend on :5173. Port 8000 was restarted with the latest code.

**Candidates for the next round, in order of value:**
1. **Restricted list and watch list:**
   - The code has neither.
   - Practice:
     - a restricted name is a hard block at pre-trade;
     - a watch-list name is allowed, but the trade is flagged for review;
     - each check records which version of the list it used.
   - Fits the existing pre-trade checks and governance.
2. **Earnings previews for holdings.** Before each report:
   - consensus estimates;
   - the options-implied move (already computed for the catalyst calendar);
   - past reactions to earnings and management's tone trend (from call sentiment).
3. **A post-mortem when a pitch closes:**
   - The scorecard measures the outcome, but nothing records why.
   - On close, a short review would prefill:
     - the thesis and kill criteria as they stood at decision time (the pitch versions);
     - what happened.
   - The analyst would add what the thesis missed.
4. **Scripted end-to-end checks of fund separation and the order lifecycle:**
   - Moriah and BIFS separation, and order approve → stage → paper fill.
   - These are still the open checks; the browser suite now makes them cheap to script.
5. **An LP factsheet (low priority):**
   - The internal monthly pack exists (`governance_reports.py`).
   - An outside one-pager would show paper results. Under the SEC Marketing Rule that is hypothetical performance, so it
     should wait until there is a real track record or compliance advice.

**Smaller items:**
- `api/strategy_lab.py` is still the only main module that no test imports.
- `test_quant_jobs.py::test_restart_interrupts_only_expired_leases` failed once in the hour-long full run. It passes on
  its own, so it looks timing-dependent. That test belongs to the quant-jobs work.
- Provenance on every panel is still open.
- The limit policy is still your call: when a limit can't be computed, should pre-trade block or warn?

## 23. After the round — restricted list and watch list (2026-11-26)

- **What it is:** each fund keeps its own compliance lists in its own database (`api/restricted_list.py`).
  - **Restricted:** no trading at all. Every order in the name is BLOCKed at the pre-trade check (`_run_pretrade` in
    `api/routers/fund.py`).
    - This applies whoever trades and to buys and sells alike.
    - The check runs when an order is created, approved and submitted, and for quant hand-offs.
    - A restricted name with no price history is still blocked.
  - **Watch:** heightened surveillance, not a ban. Trades go ahead.
    - Each order in a watched name is recorded for review when it is created and again when it is submitted.
    - Compliance signs off each one with a note. The person who placed the order cannot sign it off.
- **Who sees what:**
  - Every member sees the restricted names, never the reasons, and can check a symbol.
  - The watch list is confidential to compliance (the risk role) and administrators. Nothing in the pre-trade result
    tells the trader about it.
- **Matching:**
  - the listed symbol;
  - aliases for the same issuer (other share classes, ADRs, other listings);
  - dot/dash share classes (BRK.B = BRK-B, and BRK-A matches);
  - options on the name, from the OCC symbol's root.
  - Another exchange listing (SHEL.L vs SHEL) matches only through an alias.
- **Expiry and log:**
  - Entries can expire on a date.
  - Every change records who, when, what and why. Adding needs a reason; removing needs a note.
  - The list has a version, the number of the latest change. Each pre-trade result and each order's audit entry
    records the version it was checked against.
- **Frozen positions:** when a name the fund holds goes on the restricted list, compliance sees the holding as frozen.
- **Routes** (`api/routers/compliance_lists.py`, under `/api/v1/compliance`, members only):
  - `GET lists`, `GET check?symbol=`;
  - compliance only: `POST lists`, `POST lists/{id}/remove`, `GET lists/history`, `GET watch-reviews`,
    `POST watch-reviews/{id}`.
  - The desk's pre-trade assessment also shows the restricted check among its mandate rules.
- **Frontend:** Trading → Governance → **Restricted List** (`RestrictedListSection.tsx`).
- **Tests:**
  - `api/tests/test_restricted_list.py`: 5 tests, covering matching, expiry, version and log, reasons hidden, the BLOCK
    with and without prices, the silent watch flags through real order create, approve and execute, the reviewer rule,
    and route access.
  - The related order, governance and pre-trade suites: 111 passed.
  - Frontend: 1,000 passed. Browser smoke suite: 33 of 33 passed, now including this section.
- **Browser check:** done in the isolated environment as a compliance user. Adding XOM showed it as restricted, and
  the live pre-trade check then returned BLOCK for a sale of XOM. The isolated database keeps that test entry; it is a
  temporary database.
- **Smoke-test fix:** on a cold start the app's own scroll-to-panel gives up after 10 s, before a lazy panel has
  mounted. The smoke test now scrolls to the panel's placeholder in that case, as a reader would.
- **Not done:**
  - personal-trading pre-clearance against the lists;
  - sanctions screening (OFAC);
  - your policy call on whether a watch-list order should also need the approver's note.

## 24. After the round — earnings preview (2026-11-27)

What the market expects from a company's next report, and the fund's own call on it, kept and scored.

- **The bar** (`api/earnings_preview.py`), for the quarter being reported:
  - consensus EPS and revenue: mean, range, number of analysts, year-on-year growth;
  - how the EPS consensus moved over 7, 30 and 90 days, and analysts revising up versus down in 30 days;
  - a label of high, normal or low bar, with the facts behind it: revisions into the print, a long beat streak, a low
    beat rate, and "the stock fell after N of its last M beats".
- **Track record:** the last 12 reported quarters with surprise and the share-price reaction to each. The reaction is
  measured from the last close before the report date to the first close after it, so it covers reports both before
  the open and after the close.
- **Options against history:** the move the options market prices for the report (the event's variance between the
  expiries either side, the same method as the catalyst calendar) against the stock's typical reaction, as a ratio.
  When the expiries either side are more than 14 days apart, the estimate is marked rough. For example, MSFT today has
  expiries 35 days apart, giving ±11.3% against a usual ±5.3%.
- **The fund:** the position (quantity, value, weight, money at stake = value × implied move), the latest pitch on the
  name, and whether the name is restricted.
- **The fund's call**, kept in the fund's own database:
  - beat, in line or miss, with your own EPS (required for a beat or a miss) and revenue, up to 10 things to watch,
    and the plan for the position (hold, add, trim, exit, hedge, no position) with a note;
  - one call per report; it can be changed until the report date and is locked from then on;
  - saving freezes the consensus as it stood, because the provider's consensus is a live snapshot, not a
    point-in-time archive;
  - after the report, **Score** compares the reported EPS with the frozen consensus (within ±2% counts as in line),
    records whether the call was right and the two-day reaction, and keeps a hit rate overall and by author.
  - Saves and scores go to the audit log.
- **Routes** (`api/routers/earnings_preview.py`; sign-in needed; viewers read only):
  - `GET /api/v1/earnings-preview/book?days=`: holdings reporting in the window, money at stake, and whether a call is written;
  - `GET /api/v1/earnings-preview/calls`: the fund's calls and record;
  - `GET /api/v1/earnings-preview/{symbol}`;
  - `POST /api/v1/earnings-preview`;
  - `POST /api/v1/earnings-preview/{id}/score`.
- **Frontend:** Trading → Decide → **Earnings Preview** (`EarningsPreviewSection.tsx`). It shows the holdings
  reporting in 14, 45 or 90 days (flagging those without a call), the preview, the call form, and the call record.
- **Tests:**
  - `api/tests/test_earnings_preview.py`: 4 tests;
  - `EarningsPreviewSection.test.tsx`: 3 tests;
  - the browser smoke suite gains the section.
- **Browser check:** done in the isolated copy with a 200-share MSFT position. The preview loaded on live data,
  showing a high bar and $11,076 at stake. A beat call saved with the consensus frozen at 4.85, and the reporting list
  and the call record both showed it.
- **Not done:**
  - revenue isn't scored (the provider's history has reported EPS only);
  - no automatic scoring the day after a report (it's a button);
  - the preview isn't yet linked into the post-mortem for a closed pitch.

## 25. After the round — post-mortems of closed pitches (2026-11-27)

When a pitch closes, the analyst records what happened against the thesis, and someone else signs it off.

- **The result** (`api/post_mortems.py`): frozen on the first save from the scorecard's measure of the pitch, through
  the new `pitch_scorecard.score_one`. The scorecard's price loading is split into `_inputs` so it can be shared. The
  result covers:
  - direction, and return against the fund's benchmark from the decision to the close;
  - signed excess, and the days held;
  - when the base or best case was reached, or the worst case broken;
  - the scenario the closing price is nearest to, and the Brier score;
  - the fund's earnings calls on the name while the pitch was open.
- **The review:**
  - **Verdict:** right or wrong, and whether the call worked for the reasons given. The four options are: right for the
    right reasons, right for the wrong reasons (luck), wrong for the right reasons (sound process, bad outcome), and
    wrong. The right-or-wrong half must agree with the measured result: a call that beat the benchmark can't be marked
    wrong.
  - **Catalysts and kill criteria:** each catalyst in the pitch's final version (happened, late, didn't, still pending),
    and each kill criterion (did it trigger, did we act on it). A trigger that wasn't acted on is flagged.
  - **Kinds of error:** at least one is required unless the call was right for the right reasons.
  - **What went right and wrong, and lessons:** at least one lesson is required.
- **Workflow:** draft → submitted → signed off.
  - The pitch's analyst, a PM or an admin writes it.
  - A PM or admin who is not the author signs it off, or sends it back with a note.
  - Once submitted it is locked. Every step is audited.
- **Lessons library:** every lesson from signed-off post-mortems with its context, counts by verdict and by kind of
  error, and the **luck share**: of the calls that worked, the part that worked for reasons other than the thesis.
- **Routes** (`api/routers/post_mortems.py`; sign-in needed):
  - `GET /api/v1/post-mortems`: what is owed, all post-mortems, and the library;
  - `GET` and `POST /api/v1/post-mortems/pitch/{pid}`;
  - `POST /api/v1/post-mortems/{id}/submit`;
  - `POST /api/v1/post-mortems/{id}/review`.
- **Frontend:** Trading → Decide → **Post-Mortems** (`PostMortemSection.tsx`). The verdict list only offers the
  verdicts the result allows.
- **Tests:**
  - `api/tests/test_post_mortems.py`: 4 tests;
  - `PostMortemSection.test.tsx`: 3 tests;
  - the scorecard tests still pass after the refactor;
  - the browser smoke suite gains the section.
  - Full suites before this feature (with the earnings preview): backend 2,566 passed, frontend 1,006 passed.
- **Browser check:** done in the isolated copy with an MSFT long, decided on 2026-03-02 at 390 and closed on
  2026-10-15 at 480.
  - The facts showed +35.9% against SPY's +13.3%, a signed excess of +19.9%, and the bull case reached on 2026-10-12.
  - The analyst saved a draft. The analyst's own sign-off was refused (it needs a PM), and the PM signed it off.
  - The library then showed both lessons, with nothing owed.
- **Seen during the check (not new):** on the Trading page the many panels' requests fill the browser's connections
  and share the Yahoo lock. So opening a post-mortem took about 40 s while the dashboard loaded, against seconds when
  called directly. A post-mortem that has been written reads its frozen facts and doesn't recompute.
- **Not done:**
  - an alert to the analyst when a pitch closes;
  - an overdue flag (for example, more than 30 days after the close);
  - linking a post-mortem's lessons into new pitches on the same name.

## 26. After the round — end-to-end check of fund separation (2026-11-27)

Two funds, the same people, over HTTP with the `X-Fund` header the app sends
(`api/tests/test_fund_separation_e2e.py`, 4 tests).

- **Every store kept apart, both ways.** One record of each kind was written in Moriah (main) and in BIFS:
  - positions, an order, a pitch (submitted, approved, closed);
  - a restricted-list entry, an earnings call, a team note, a basket, an uploaded document and an Excel key.

  Each fund then reads its own records and none of the other's for every one of these: positions, orders, pitches,
  the restricted list, earnings calls, post-mortems owed, team notes, baskets, documents and the audit log. A name
  restricted in BIFS is not restricted in Moriah, and settings stay apart (USD against GBP).
- **Excel keys:** a key reads only its own fund's positions. An `X-Fund` header can't move it to another fund. The
  key list is personal: you see your own keys, each labelled with its fund, and never a colleague's.
- **Non-members:** someone who isn't a member of a private fund is refused (403) on every read and write listed above.
  An unknown fund returns 404, a private fund isn't listed to them, and a signed-out request with a fund header gets 401.
- **Leak found and fixed:** "fund created" was written to the audit log of whichever fund the administrator was working
  in, with the new fund's full record. That record includes a private fund's member list, which the fund list hides
  from everyone but administrators. Fund creation, member and name changes (which weren't audited before) and logo
  changes are now recorded in that fund's own audit log (`api/routers/funds.py`, `_fund_audit`).
- **Code review, no change needed:**
  - **Background jobs** (NAV snapshots, splits, governance reconcile, monthly packs, the research monitor) set the fund
    for each one.
  - **Thread pools** inside requests fetch market data only, so the fund context they don't carry isn't needed.
  - **Caches of fund data** are keyed by fund (`ttl_cache`, positions).
  - **Shared by design:** the brief's day-to-day snapshot is market-only; the paper books (Macro Trader, auto book),
    the Quant Lab, watchlists and price alerts are platform-wide or personal.
  - **Frontend:** the global `fetch` wrapper adds the fund header to every `/api` call. The two WebSockets carry market
    prices only, and the one plain `/api` link (events CSV) is public research.
- **Browser check:** done in the isolated copy. Signed in to BIFS, the app showed "BIFS · GBP", 1 position (AZN.L),
  NAV £256k. In My Fund it showed MSFT and NVDA in USD.

## 27. After the round — end-to-end check of the order lifecycle (2026-11-27)

One order followed from the ticket to every place it lands (`api/tests/test_order_lifecycle_e2e.py`, 3 tests, over
HTTP with the analyst, risk and PM roles). No defects were found. The order engine's own 60+ tests (claims, lost
responses, partial fills, busts, cancellation races) were already in place; this adds the whole path in one place.

- **Buy, then close out:**
  - The analyst writes the ticket (Proposed).
  - The analyst can't approve their own ticket (403). Risk approves it.
  - Only the PM may execute (the analyst gets 403). Local simulation fills 100 at 100.02 (the modelled half-spread).
  - The ticket becomes Executed, with the approver recorded.
  - The broker-side order shows events created → validated → claimed … filled, and one execution tied to the
    blotter trade.
  - The blotter holds that one trade, tied to the ticket, and the position is 100 at the trade's average cost.
  - Once executed there is no second send, edit, rejection or approval (409).
  - The audit trail reads order_created → order_approved → order_submitted.
  - Selling 100 at 110 (fill 109.978) leaves the position flat, with realised P&L = (sell − buy) × 100 on the closing
    trade.
- **Rejected:** a reason is required. Rejection closes the ticket ("Closed", with "Rejected: reason" in its history).
  After that it can't be approved or executed, and nothing reaches the blotter or the positions.
- **Working limit cancelled:** a limit below the market is acknowledged and reserves its quantity. Cancelling it
  releases the reservation and closes the ticket, and the ticket can't be sent again.
- **Live check:** done in the isolated copy with real prices and the real pre-trade check.
  - KO BUY 20: pre-trade PASS, approved by risk, filled 20 @ 97.596 against a close of 97.590, commission 0.98. The
    position was 20 @ 97.5961, and the audit trail was in order.
  - SELL 20: filled at 97.584, leaving the position flat. Realised −0.24, which is the spread cost; commissions are
    shown separately.
- **Observed, not changed:** a rejected ticket and a cancelled, unfilled one both show "Closed". The difference is in
  the ticket's history. A separate "Rejected" label would make the order list easier to read.

## 28. After the round — a "Rejected" state for order tickets (2026-11-27)

A rejected ticket used to show "Closed", the same as a cancelled one that never filled. It now has its own end state.

- **Backend:**
  - `portfolio_store.IDEA_STATES` gains `Rejected`, and `FINAL_ORDER_STATES` = Executed, Closed, Rejected.
  - `POST /api/v1/orders/{id}/reject` moves the ticket to Rejected and keeps "Rejected: reason" in its history. A
    second rejection is refused (409).
  - The general state-change route (`/api/v1/portfolio/trade-ideas/{id}/transition`) can't put an order into Rejected:
    that goes through the reject route, which requires a reason and the risk or PM role. It also can't change the
    state of an order that has finished.
- **Earlier rejections:** tickets stored as "Closed" whose last step was a "Rejected: …" note are relabelled Rejected
  once per fund database, the first time the tickets table is opened after the restart. Their history is unchanged,
  and tickets closed for other reasons stay Closed.
- **Frontend:**
  - The fund cockpit shows Rejected (in red) among finished orders, instead of "Rejected/Closed".
  - The workstation's "rejected" filter uses the new state.
  - The workflow board never offers to advance a ticket into or out of Rejected.
- **Tests:** the lifecycle test now expects Rejected and checks both guards. A new test covers the relabelling.
  The order, separation, access and workspace suites pass (71 + 40), and so do the frontend sections (63).

## 29. After the round — LP factsheet (2026-11-27)

The monthly one-pager for investors, built from the fund's own records and issued only after compliance approves it.

- **The figures** (`api/factsheet.py`), from the flow-adjusted daily NAV (as the track record and the monthly pack
  use), the fund's benchmark over the same days (ETF proxies in the base currency) and the month-end position
  snapshot:
  - **Performance:** the month, year to date, 12 months and since inception, each beside the benchmark with the
    difference. Annualised only from 12 months of record; otherwise the page says nothing is annualised.
  - **Monthly grid:** each month's return, with year totals for the fund and the benchmark.
  - **Risk:** volatility, Sharpe against zero, maximum drawdown, best and worst month, share of positive months, and
    beta and correlation to the benchmark (from 20 common days).
  - **Exposure:** gross, net, long and short as % of NAV, and the number of positions, by book and by sector. The
    largest holdings are named only if the profile opts in (default: hidden).
  - **Chart:** cumulative return against the benchmark.
- **What people write:**
  - The fund profile (PM): objective, strategy, manager, team, structure, domicile, fees, hurdle, liquidity, lock-up,
    minimum, administrator, auditor, prime broker, contact, and whether to name holdings.
  - The month's commentary (PM or analyst). Revising it clears any approval.
- **Issuing:** compliance (the risk role) approves the commentary; it can't be the commentary's author, and the month
  must have ended. Approval issues the factsheet. Its figures are frozen as they stood, so an issued factsheet never
  changes when data are restated, and its commentary can't be edited afterwards. Before that, the page says
  "DRAFT — not approved, not for distribution".
- **Always printed:** the governance results label ("Simulated / paper results — not a fund track record" for a paper
  fund) and the standing disclosures (professional investors only, past performance, how returns and the benchmark are
  measured).
- **Routes** (`api/routers/factsheet.py`; sign-in needed): `GET /api/v1/factsheet?month=`,
  `GET /api/v1/factsheet/page` (a printable A4 HTML page), `GET` / `PUT /api/v1/factsheet/profile`,
  `POST /api/v1/factsheet/commentary`, `POST /api/v1/factsheet/issue`. Every change is audited.
- **Frontend:** Trading → Governance → **LP Factsheet** (`FactsheetSection.tsx`).
  - A month picker covering the last 12 months, with issued months marked.
  - The four headline figures beside the benchmark.
  - The printable page itself, embedded, and "Open to print / save PDF".
  - The commentary editor, compliance's "Approve and issue", and the profile editor.
- **Tests:**
  - `api/tests/test_factsheet.py`: 5 tests (windows, no annualising under 12 months, beta and correlation, exposure
    with hidden holdings, the four-eyes issue and freezing, the label on the page, routes and access);
  - `FactsheetSection.test.tsx`: 3 tests;
  - the browser smoke suite gains the section.
- **Browser check:** done in the isolated copy with a seeded NAV record from August (built as 0.6 × SPY) and a
  month-end snapshot.
  - October showed −0.41% against SPY's −0.91%, beta 0.61, gross 55% and net 37%, with exposure by sector.
  - Signed in as compliance, "Approve and issue" issued it. The page then read "Issued … approved by risk", and the
    draft banner was gone.
- **Not done:**
  - no server-side PDF (the browser's print to PDF is the route);
  - no distribution list or sending; that stays with you;
  - no share-class or fee-adjusted NAV (the NAV is the fund's own, net of booked trading costs only).

## 30. After the round — the Trading page loading jam (2026-11-27)

**What it was.** Measured in the isolated copy by logging every API request the page made. One sidebar click to
Post-Mortems started 240 requests, and 20 s later 163 were still waiting behind the browser's six connections. The
Post-Mortems panel's own request never returned in that time.

**Why.** Before scrolling, the sidebar asked the clicked panel to load. If its element didn't exist 120 ms later
(a lazy panel's code usually takes longer than that to arrive), it told **every** panel on the page to load,
including the ~95 hidden by the workspace filter.

**Fix:**
- `TerminalShell.tsx`: when a placeholder names the panel, only that panel is woken. The "wake everything" fallback is
  kept for anchors that live inside another panel's component, and fires after 400 ms.
- `WhenNear.tsx`: "wake everything" now wakes only placeholders on screen in the current workspace, never hidden ones.
- `WhenNear.lib.ts`: new `hasPlaceholderFor(id)`.

**After the fix**, the same click made 47 requests with none left waiting. The panel's data came back 1.5 s after its
request, and 83 panels stayed unloaded. A cap on concurrent requests wasn't needed.

**Tests:** `WhenNear.test.tsx` (2 tests: waking one panel mounts only that panel; the fallback never mounts hidden
panels). The frontend `ui` and `lib` suites pass (101).

**Seen, not changed:** some calls are made twice at the same moment on load (`/desk/account`,
`/governance/scorecard`). Sharing one in-flight request between them would save a little more.

## 31. After the round — the LP factsheet in light and dark (2026-11-27)

- **The page** (`api/factsheet.py`, `render_html`):
  - Every colour is now a token, with a light set and a dark set. The page follows `data-theme` on `<html>` when one is
    given, and otherwise the device's setting.
  - The chart's lines, axis, zero line and key use the tokens too.
  - **Printing is always light** (dark ink on white), whatever the screen theme or device setting.
  - On a narrow screen the two columns stack and the monthly grid scrolls.
- **In the app:** the embedded factsheet is handed the app's current theme and switches with it. "Open to print /
  save PDF" always opens it in light.
- **Tests:** the page test checks the dark tokens, the print override and that there are no hard-coded colours in the
  body. A frontend test checks `withTheme`, and that the embedded page carries the app's theme.
- **Browser check:** in the isolated copy, the issued October factsheet read correctly in dark mode (tables, chart and
  the paper label), and switching the app to light updated it at once.

## 32. After the round — the broken feeds (2026-11-27)

Each one was seen failing again and again in the live backend log.

- **Portugal on the world map:** PGAL (Global X MSCI Portugal) no longer exists on Yahoo and failed on every refresh.
  Portugal now uses the PSI index converted to USD with EUR/USD (`INDEX_IN_USD` in `monitors.py`), marked with its
  proxy ("PSI20.LS × EURUSD=X"), because the map is in USD. It is a price index (no dividends), and the map's source
  note says so. Country flows simply drop Portugal, since an index has no fund flows.
- **AAII sentiment survey:** aaii.com now answers automated downloads with a bot-check page (HTTP 403, or HTML in
  place of the spreadsheet), which was being parsed as a file ("Excel file format cannot be determined"). The page is
  now recognised, reported plainly ("AAII refuses automated downloads (bot check)") and not retried for 12 hours.
  Getting past the bot check isn't attempted. (Correction: there was no saved copy to fall back on, because the AAII
  cache isn't kept on disk. §33 adds the fallback.)
- **Kalshi prediction markets:** the five series were requested back to back every 10 minutes and hit "too many
  requests". They are now spaced 0.6 s apart. On a 429 the round stops, Kalshi is left alone for at least 15 minutes
  (or its Retry-After), and the last good events are shown with a note saying when they're from.
- **Ship tracking (aisstream):** the free key allows one connection, but test runs and the isolated copy load the
  same key and opened a second one. That knocked the main backend's connection off; the timeouts at 11:05–11:08 match
  an isolated copy started at 11:05. Those processes no longer connect unless `AIS_COLLECTOR=1`. The existing reconnect
  back-off (5 s doubling to 5 min) is unchanged.
- **Dead symbols:** a symbol Yahoo says doesn't exist (PGAL, "2602335D") was asked for again on every refresh. Now it
  is remembered for 6 hours. A temporary failure (Yahoo busy or down) is not remembered.
- **Tests:** the related suites pass (338). `api/tests/test_feed_fixes.py` (5 tests: the Portugal conversion, the AAII block and back-off, the Kalshi
  back-off with last good events, AIS staying off in test copies, and the dead-symbol memory).

## 33. After the round — AAII sentiment without the download (2026-11-27)

**No legitimate free automated source remains:**
- AAII's full history is a paid member benefit, and aaii.com blocks automated downloads.
- YCharts' download is behind an upgrade.
- The closest substitute, NAAIM's exposure index, went subscription-only on 1 Aug 2026 (its free page is three
  months late).

AAII does still publish each week's bullish, neutral and bearish shares on its public survey page, so a person can
copy them in.

- **Store** (`api/aaii_store.py`): AAII weeks are kept platform-wide in the main database, since they're public market
  data. Two kinds of week are kept:
  - every week a working download returns, so history is never lost again;
  - weeks typed in, with who entered them and when.

  A downloaded week never overwrites one entered by hand. Each week's three shares must add up to 100 (±1.5) and its
  date can't be in the future. Pasting rows from AAII's table works ("11/26/2026 38.2% 30.1% 31.7%", several at once).
- **When the download is blocked:** the AAII figures are built from the weeks held and labelled "weeks entered by hand
  from aaii.com (the automated download is blocked)". The percentile says how many weeks it covers. Under 52 weeks the
  contrarian reading is "not enough history", and the panel says "over only N weeks" instead of "since 1987". With no
  weeks held, the message says to enter them.
- **Routes** (`api/routers/aaii.py`): `GET` / `POST /api/v1/sentiment/aaii/weeks`. Members can read, and PM, analyst,
  risk and quant can enter. Entries are audited.
- **Frontend:** the Sentiment panel shows "Enter AAII weeks by hand" under the AAII figures, with a link to aaii.com's
  survey page, and says when the figures come from hand-entered weeks.
- **Tests:**
  - `api/tests/test_aaii_store.py`: 4 tests (checks and paste, store and precedence, the blocked-download fallback,
    the route);
  - the AAII feed test now runs on a temporary database;
  - `AaiiEntry.test.tsx`: 1 test.
- **Other route:** an AAII membership ($198 a year as listed) would give the full history back, and that's your call.

## 34. After the round — closing the test gaps (2026-11-27)

- **Macro and ML routes** (`api/tests/test_macro_extras_contract.py`): 28 reads and 11 writes that no test reached,
  checked offline on a temporary database.
  - **Reads:** each must answer with data or a clean error (4xx / 502 / 503 / 504), never a 500 crash.
  - **Writes:** each must refuse a signed-out caller (401) and every role not allowed to start it (403). That includes
    retraining, autonomous runs, promotions and knowledge approvals. The jobs themselves are never started.
- **Two crashes found and fixed:**
  - `GET /api/v1/mkt/margin-debt` returned 500 when FINRA was unreachable. The free-data download helper
    (`freedata._get`) now turns any connection or HTTP failure into "source unavailable" (503), which fixes every free
    feed using it.
  - `GET /api/v1/workflows/macro/revisions/{series}` returned 500 with no FRED key. The workflow routes' `call` helper
    now answers ALFRED errors and "source unavailable" with 503, and "not found" with 404.
- **Untested modules** (`api/tests/test_untested_modules.py`, 10 tests):
  - **`macro_calendar`:** FOMC page parsing (cross-month meetings, starred dates, notation votes skipped), the Fed's
    blackout start (the second Saturday before), and the TTL cache retrying empty answers.
  - **`regime_context`:** the four regimes and their thresholds, frozen against changes.
  - **`exit_evidence`:** signals become non-overlapping trades after the warm-up.
  - **`strategy_lab`:** the plain-language findings.
- **Related suites:** 558 passed.
- **Still open:** the flaky quant-jobs lease test (it passes alone).

## 35. After the round — research follow-ups (2026-11-27)

- **Platform notices** (`team.notice`): a message from "platform" straight to one person's inbox, kept in the fund's own
  discussion like any note.
- **Pitch closes:** closing a pitch tells its analyst that the post-mortem is due within 30 days (once per pitch).
- **Overdue post-mortems:** a closed pitch more than 30 days past its close without a signed-off post-mortem is flagged
  "overdue" in the owed list (in red on the screen), and its analyst is reminded once (`post_mortem_reminders`).
- **Earnings calls scored automatically:** `earnings_preview.auto_score` scores every locked, unscored call whose
  company has reported. One that hasn't reported yet waits for the next run, and one data failure doesn't stop the
  others. The author gets a notice ("you said above, it reported above consensus (+15.0%) — right"). The Score button
  still works for an immediate result.
- **Daily job:** `research_follow_ups` runs weekdays at 22:45 UTC, after the US close, fund by fund. It does the
  scoring and the overdue reminders.
- **Lessons on a new pitch:** `GET /api/v1/post-mortems/lessons?symbol=` returns signed-off lessons on the same issuer
  (other share classes and listings count). The pitch form and an opened pitch show them in a "Lessons from earlier
  pitches on …" box, with each post-mortem's verdict, result against the benchmark and kinds of error. Nothing shows
  when there are none.
- **Tests:**
  - `api/tests/test_research_follow_ups.py`: 4 tests (close notice once, one overdue reminder, signed-off no longer
    owed, auto-scoring with waiting and failed names, lessons by issuer, routes);
  - `PastLessons.test.tsx`: 2 tests;
  - the related suites pass (32), and so do the frontend equity sections (11).
- **Not checked in the browser:** the routes are tested over HTTP and the screens in unit tests.

## 36. After the round — sanctions screening and personal-trading pre-clearance (2026-11-27)

**Sanctions screening** (`api/sanctions.py`) uses OFAC's public lists, downloaded free from its Sanctions List Service:
the SDN list and the consolidated non-SDN lists (SDN.CSV, ALT.CSV, CONS_PRIM.CSV, CONS_ALT.CSV).
- **What's kept:** 10,512 companies and other entities as of the 2026-11-20 list. Individuals, vessels and aircraft
  are left out, since they don't issue securities.
- **Ticker match (certain):** OFAC prints equity tickers in some entries' remarks, in three formats ("CHA US",
  "601698  CN", "603019CN"); all 43 such entries parse. They are matched against the order's symbol in Yahoo form, so
  0728.HK matches "0728 HK" and 601698.SS matches "601698 CN".
  - On the SDN list: BLOCK, buys and sells.
  - On the Chinese Military-Industrial Complex list: a buy is a BLOCK; a sale is a WARN (divesting is permitted and is
    recorded).
  - On another non-SDN programme (e.g. the Russian sectoral sanctions): a WARN.
- **Name match (possible):** the company's name from Yahoo is matched against listed names and OFAC's aliases,
  normalised (legal forms such as LTD, CORP and PJSC are dropped). A match is blocked until compliance clears it as a
  different company, for this fund, for 90 days, with a written reason. A ticker match can't be cleared.
- **At the pre-trade check:** every order is screened, and the result (and the list date) is kept with it. If the
  lists aren't loaded yet, that is recorded but doesn't change the decision.
- **Refresh:** daily at 05:40 UTC, and at startup when the lists are missing or over a day old. A failed refresh keeps
  the previous lists, and compliance can also refresh by hand. Files are stored in `data/processed/ofac/`.
- **Checked on the real list:** buys of China Telecom (0728.HK), China Satellite (601698.SS) and China Mobile (0941.HK)
  are blocked; a sale of China Telecom is a warning; Apple and Microsoft pass.

**Personal-trading pre-clearance** (`api/personal_trading.py`) is kept in the fund's own database.
- **Automatic denial:** the name is on the restricted list, or sanctions screening blocks it.
- **Flags:** the fund holds the name; the fund traded it in the last 7 days; the fund has a working order or an open
  ticket in it; a sale within 30 days of the person's own cleared buy. A watch-list hit is shown to compliance only,
  never to the person asking.
- **Decision:** compliance (the risk role) approves or denies; a denial needs a reason, and nobody can clear their own
  request.
- **Validity and reporting:** an approval lasts to the end of the next business day. The person reports the trade,
  and a trade reported after the approval lapsed is marked late.

**Routes:**
- Sanctions: `/api/v1/compliance/sanctions`, `…/check`, `…/refresh` and `…/clear`.
- Pre-clearance: `/api/v1/compliance/personal` (ask), `…/mine`, `…/queue`, `…/{id}/decide` and `…/{id}/report`.
- Every action is audited.

**Frontend:**
- The Restricted List panel gains a Sanctions box: the list date, a screen with side, and for compliance the refresh,
  clearing and the list of clearances.
- New: Trading → Governance → **Personal Trading** (ask, my requests with trade reporting, and the compliance queue
  with flags).

**Tests:**
- `api/tests/test_sanctions_and_personal.py`: 6 tests.
- `PersonalTradingSection.test.tsx`: 3 tests, including the sanctions box.
- Related order, compliance and access suites: 48 passed. Frontend risk sections: 28 passed.

**Not covered:**
- Matching by ISIN or other identifiers beyond what OFAC prints.
- Lists other than OFAC's (UK OFSI, EU).
- Brokerage feeds of staff accounts. Trades are self-reported.

## 37. After the round — fee-adjusted factsheet returns; the flaky quant-jobs test (2026-11-27)

**Net of fees on the LP factsheet** (`api/factsheet.py`: `fee_terms`, `net_of_fees`).
- **Fee rates:** read from the profile's existing fee fields ("1.5%", "20% over a 6% hurdle"). The hurdle comes from
  the hurdle field, or else the second percentage in the performance-fee text. Implausible rates (management above 5%,
  performance above 50%) aren't modelled, so a typo can't invent a result.
- **The model**, on one unit invested at inception:
  - the management fee is accrued monthly (the annual rate / 12) on the opening NAV;
  - the performance fee is accrued monthly on gains above the high-water mark grown by the hurdle (pro rata through
    the year), and crystallised each 31 December;
  - the high-water mark is then the NAV after the fee;
  - a month spent below the high-water mark pays only the management fee.
- **Check:** 12.7% gross under 2-and-20 nets to 8.4%. A 0.4%-a-month year under a 6% hurdle pays no performance fee.
- **On the page:** a "Net of fees" column beside the gross one (the difference to the benchmark is then net), the net
  year total in the monthly grid, and a note stating the terms modelled and that "No fee has been charged to this
  account". The app's tiles show the net figure. Factsheets issued earlier are unchanged.
- **Tests:** 2 more in `api/tests/test_factsheet.py` (7 in all); the frontend factsheet tests pass (4).

**The flaky quant-jobs test:** `test_restart_interrupts_only_expired_leases` failed now and then in full runs. A
shared heartbeat thread, started by earlier tests, calls `beat()` → `recover_expired()` every 0.05 s. When it fired
between the test's inserts and its own call, it marked the rows first and the test saw 0. The code was right; the test
now pauses the heartbeat for itself. `test_quant_jobs.py` passed 13 of 13 in three runs.

## 38. After the round — the two policy decisions (2026-11-27)

Both were your call; you chose the recommended options.

**1. A limit that can't be calculated blocks the order (fail closed).** The pre-trade check (`_pretrade_result`,
`unknown_limits` in `api/routers/fund.py`) blocks an order while any limit it affects has no value after the trade, for
example no price history or a failed risk model. The reason names the limit ("VaR 95% 1-day: can't be calculated
after this order — blocked until it can be checked"), and book-level limits count too. Two limits are exempt because
they don't depend on the order:
- **days to liquidate,** which the pre-trade check doesn't compute;
- **drawdown,** which describes the fund's NAV record (a new fund has none yet).

The limit function itself (`pretrade_check`) is unchanged, so its unit tests with partial metrics still hold. On live
data, buys of AAPL and China Telecom computed every limit, so ordinary orders aren't blocked.

**2. A watch-list order needs the approver's note.** Approving an order in a watch-list name without a note is refused
with "this order needs an approval note (compliance review)". The message never mentions the watch list, which stays
confidential to compliance. The note is recorded with the watch-list review at a new "approved" stage (a `note`
column, added to existing databases on first use). Compliance sees it in the review list ("approver: …").

**Tests:** `test_restricted_list.py` (6: the confidential refusal, the note recorded, and unknown limits blocking with
the two exemptions and book limits). The related order, compliance, limits and separation suites pass (66), and so do
the frontend risk sections (28).

## 39. Next round — quick fixes (2026-11-27)

Found from the live logs and the source monitor.

1. **The recession ensemble survived no restarts.** It was cached in memory only, so after each restart the first
   dashboard build recomputed it, downloading the Fed curve file. On 5 of 14 restarts that missed the 45 s budget,
   and the dashboard fell back to the simpler probit. Now each good result is saved
   (`data/processed/recession_ensemble.json`, not in git). After a restart a copy up to 2 days old is served at once,
   marked `saved_copy`, while a fresh one builds in the background. A failed build still never replaces a good copy.
2. **Bulgaria joined the euro on 1 January 2026.** Its currency was still BGN, whose Yahoo quote (BGN=X) no longer
   exists. It is now EUR. The other retired euro-area currencies were checked: Croatia was already EUR, and none of
   the earlier ones appear.
3. **The CAPE was dated in the future.** Shiller's file carries the month in progress, and the source monitor dated a
   month as its last day (2026-11-30, three days ahead). Months are now capped at today, and the CAPE marks its latest
   month as partial. The dashboard reads "Shiller CAPE (2026-11, month to date)".
4. **Codes like "2602335D" looked up as tickers.** These now fail only once or twice per restart, against every refresh
   before; the dead-symbol memory (§32) catches them after the first lookup. The rest wasn't worth more work.
5. **Duplicate requests on load.** The fetch wrapper (`AuthContext`) now shares a read when the same URL for the same
   fund is already in flight; each caller gets its own copy of the answer. Writes and cancellable requests are never
   shared, so one caller's cancel can't cancel another's.

**Tests:**
- `api/tests/test_quick_fixes_round2.py`: 5 tests (the saved copy served after a restart and refreshed behind it; a
  failed build keeps the good copy; old copies are ignored; Bulgaria; months capped).
- `AuthFetchShare.test.tsx`: 2 tests.
- Related backend suites: 212 passed. Whole frontend suite: 1,020 passed.

## 40. Next round — code of ethics and the expert-call log (2026-11-27)

Both are kept in the fund's own database.

**Code of ethics** (`api/ethics.py`): the access-person reports an adviser's code of ethics requires, per member of the
fund.
- **The four reports:**
  - **Initial holdings:** due 10 days after the person is first asked (the platform doesn't know start dates).
  - **Annual holdings:** as of 31 December, due 14 February.
  - **Quarterly transactions:** due 30 days after the quarter ends, and only for quarters the person was here for.
  - **Annual attestation:** a fixed statement, ticked and signed with a typed name; exceptions are allowed and
    flagged. Due 31 January.
- **What gets flagged:** the quarterly report starts from the person's trades reported under pre-clearance, and a
  transaction with no matching pre-clearance (by id, symbol and side) is flagged. A holding of a restricted name is
  flagged too.
- **Review:** a report can be refiled until compliance reviews it. Compliance reviews each one; it can't review its
  own, and a flagged report needs a note on how the flags were resolved.
- **Reminders:** the daily job reminds people once a week before a due date and once when overdue.

**Expert-call log** (`api/expert_calls.py`):
- **What's recorded:** date, network, the expert's role and employer, whether they work there now, used to, or
  neither, the companies discussed or a topic, attendees, an optional compliance chaperone, the confirmed pre-call
  reminder, notes, and the inside-information answer (yes, no or unsure).
- **Inside information:** "yes" or "unsure" puts every company discussed on the restricted list at once (reason:
  "Possible MNPI from expert call #N", added by `expert-call:N`). Compliance takes names off with the restricted list's
  own removal and a note.
- **High-risk calls:** an expert currently employed at a company being discussed is flagged, as is such a call without
  a chaperone.
- **Compliance's view:** members of the risk role get an inbox notice for every flagged call. The analyst sees how many
  names were restricted, but not the flags. Compliance reviews every call, though not its own, and a flagged call needs
  a note.

**Routes** (`api/routers/compliance_ethics.py`):
- `/api/v1/compliance/ethics/mine`, `…/prefill`, `POST …/ethics`, `…/overview` (compliance) and `…/{id}/review`;
- `/api/v1/compliance/expert-calls` (log or list) and `…/{id}/review`.

Everything is audited.

**Frontend:** Trading → Governance → **Code of Ethics** (what you owe, a filing form for each kind, and compliance's
overview and review list) and **Expert Calls** (the log form with the reminder and the inside-information question,
and the calls list with review). Both are in the browser smoke suite.

**Tests:**
- `api/tests/test_ethics_and_expert_calls.py`: 5 tests (due dates, filing, flags and review, one-time reminders,
  expert calls with automatic restriction, routes).
- `CodeOfEthicsSection.test.tsx`: 3 tests.
- Related compliance, access and separation suites: 31 passed. Frontend risk sections: 31 passed.

## 41. Next round — pricing exceptions before the NAV (2026-11-27)

The prices behind each day's NAV are now checked (`api/pricing_checks.py`, kept in the fund's own database).

- **Checks,** at every NAV snapshot (after the NAV is recorded, so a failing check never loses it) and on demand:
  - **missing:** no usable price;
  - **stale:** no close for more than 2 business days;
  - **jump:** a one-day move larger than both 10% and four times the name's usual daily move (its 20-day standard
    deviation).

  Positions in several books are checked once per symbol. A re-run keeps the decisions already made.
- **Outcomes:**
  - **Accepted:** compliance confirms the price with a reason.
  - **Overridden:** a PM or compliance proposes a price with its source and reason, and a different person with the
    risk role approves it. In one transaction, that day's NAV is then corrected by market value × (override ÷ price
    used − 1), each book's snapshot row is scaled in proportion, and the NAV as first recorded is kept in
    `nav_adjustments`.
- **The factsheet** can't be issued while the NAV it rests on (the last one on or before month end) has open
  exceptions; the message names the symbols.
- **Routes:**
  - `GET /api/v1/fund/pricing` (all days, one day, or open only, with the NAV corrections);
  - `POST …/pricing/run` (PM or risk);
  - `…/{id}/accept` (risk), `…/{id}/propose` (PM or risk) and `…/{id}/approve` (risk; never the proposer).
  - Every action is audited.
- **Frontend:** Trading → Risk → **Pricing Exceptions** (open or all, "Check now", accept, propose and approve). It is
  in the browser smoke suite.
- **Tests:**
  - `api/tests/test_pricing_checks.py`: 5 tests (the three checks and the merging of books; accept, propose, four-eyes,
    the NAV and snapshot correction with its record; the factsheet held, then issued once resolved; routes and roles).
  - `PricingExceptionsSection.test.tsx`: 2 tests.
  - A fifth test runs the NAV snapshot's price-check step (no earlier test took a snapshot).
  - Related suites: 30 passed. Frontend risk sections: 33 passed.

## 42. Next round — the UK Sanctions List; the EU list waits on an account (2026-11-27)

**UK Sanctions List** (`api/sanctions.py`: `parse_uk`, `refresh`).
- **Source:** the FCDO's [UK Sanctions List](https://www.gov.uk/government/publications/the-uk-sanctions-list), which
  has been the only UK source since 28 January 2026, when the OFSI Consolidated List closed. It is a free CSV
  (`sanctionslist.fcdo.gov.uk/docs/UK-Sanctions-List.csv`, about 50 MB).
- **Parsing:** one row per name. A designation's primary name, its variations and its aliases are folded into one
  entity; individuals and ships are left out. As of 2026-11-26 that's 1,685 entities, all under an asset freeze. None
  carries a ticker or ISIN, so UK matches are by company name: blocked until compliance clears them, with the reason
  naming the "UK Sanctions List — asset freeze".
- **Coverage:** 1,178 of the UK entities aren't on OFAC's lists under the same name.
- **Refresh:** each source refreshes on its own. A source that fails to download or parse keeps its previous entities
  and is marked "not refreshed" while the other updates. The Sanctions box shows each source's publication date.
- **Live check:** OFAC (2026-11-20, 10,512) and UK (2026-11-26, 1,685) loaded together, 12,197 entities in all.
  - Sberbank and Gazprom are blocked by name.
  - China Telecom is still matched by ticker.
  - Apple and BP pass.
  - A UK-only designation is blocked with the UK reason.
- **Tests:** `test_sanctions_and_personal.py` (7: UK parsing with aliases folded and individuals left out, screening by
  name and alias, a name too short to match safely, and independent refresh keeping the UK list when its site is
  down). Order and restricted-list suites: 26 passed in all.

**EU consolidated list: not added.** The EU's Financial Sanctions Files refuse requests without a token (HTTP 403 on
the public file paths). A token comes with a free FSF account, which you would have to create; it's yours to set up.
With a token in `.env`, the EU list can be added the same way.

## 43. The EU, UN and other sanctions lists through CompliAPI (2026-11-27)

**Done, with your go-ahead to use the CompliAPI key (free plan, 100 requests a month).** The key is in `.env` as
`COMPLIAPI_KEY` (gitignored, mode 600). It is never logged or returned by the API. It's worth rotating, since it was
pasted into the chat.

- **What is added.** `api/compliapi.py` checks a company's name against the lists the platform doesn't hold itself:
  - sanctions lists: EU consolidated (`eu_fsf`), UN Security Council, Switzerland (SECO), Canada, Australia (DFAT),
    New Zealand (Russia), the French Trésor asset-freeze register, Japan (MOF);
  - risk lists: the US Consolidated Screening List and FinCEN special measures.
  OFAC and the UK list are still screened locally and aren't asked for again.
- **When it runs.** At the pre-trade check, pre-clearance and the Screen button, only when the company name is known and
  the local lists found nothing to block. Only the company name is sent.
- **Decisions.**
  - A sanctions-list match scoring 95 or more blocks until compliance clears it as a different company (90 days, the
    same clearance as before).
  - A lower-scoring sanctions-list match, or any risk-list match, is a warning.
- **Quota.**
  - Each answer is cached for 30 days, platform-wide, by normalised name.
  - The platform counts its own lookups against a monthly budget (`COMPLIAPI_MONTHLY_BUDGET`, default 90 of the 100).
  - When the budget or CompliAPI's quota is used up (HTTP 429), or the service is down, the order shows a warning that
    the extra lists weren't checked. It never passes silently.
  - Without a key, nothing changes.
- **Shown in the app.** The Sanctions box shows the month's usage and, for each screen, whether the extra lists were
  checked or served from the cache.
- **Live check** (3 of this month's 100 lookups):
  - Bank Rossiya: blocked (EU, Swiss, French, Australian lists).
  - Gazprom Neft: blocked (Swiss, Australian, New Zealand, Canadian lists).
  - Apple Inc.: no match.
  - The repeat lookup was served from the cache.
- **Tests.** `api/tests/test_compliapi.py`: decisions, cache, budget, 429/401/5xx/network failures, clearance, and
  no warning without a key. 19 passed together with the sanctions and order-lifecycle suites; frontend risk suite
  33 passed.

## 44. Next stage — investor capital accounts (2026-11-27)

The last item of the round (§39's list, item 10). It was meant to wait until Moriah takes outside money; it's built
now so it's ready. In the paper phase the accounts are a rehearsal on the paper book's returns, and nothing moves money.

- **Register.** `api/capital_accounts.py` keeps the fund's investors in the fund's own database, so Moriah's and BIFS's
  are separate. Each investor has a name, a reference and optional own fee terms (a side letter).
- **Who sees it.** Only the PM, compliance and administrators. Analysts and others get a refusal, because investor
  identities are confidential. Audit entries name investors by number, not by name.
- **Flows.**
  - A subscription or redemption is recorded for a dealing month. A redemption without an amount takes the whole
    account.
  - Compliance approves or rejects it, never the person who recorded it. Only approved flows count.
- **The roll-forward.** Partnership-style capital accounts with monthly dealing:
  - A subscription earns its month's return; a redemption is paid at the month's end.
  - Each account earns the fund's gross monthly return: the same flow-adjusted NAV return the factsheet uses.
  - Fees are charged on each account: management at the annual rate / 12 on the opening balance, and performance on the
    gain above that account's own high-water mark grown by the hurdle.
  - The performance fee is accrued monthly (it falls back if the gain is lost) and paid each December and, in
    proportion, on a redemption.
  - Because every account has its own high-water mark, no equalisation is needed: a late investor doesn't pay on gains
    made before it came in.
  - Fund terms come from the factsheet profile.
  - The roll stops at the first month without a fund return and says so. A redemption larger than the account pays
    the account and is flagged.
- **Check against NAV.** The accounts' total is compared with the fund's NAV at the last month-end. In the paper phase
  the two aren't expected to match (the paper book has no investors), and the panel says so.
- **Capital statement.** Per investor and month: this month, year to date and since inception, then the monthly
  history and the terms. It's a printable page (always light) at `/api/v1/capital/investors/{id}/statement/page`.
- **Panel.** Investor Capital Accounts, under Trading → Governance after the LP Factsheet. It shows balances, shares,
  net return since inception and terms, the flows waiting for compliance (approve / reject), forms to add investors and
  record flows, and a Statement button.
- **Checked on the isolated copy:**
  - Two test investors, three flows; the PM's own approval was refused every time, and compliance approved.
  - The Seed LP's October statement reconciles: 1,000,000 subscribed − 200,000 redeemed + 12,854.04 gross −
    3,788.49 management − 1,813.11 performance = 807,252.44.
  - The panel was viewed in the browser.
- **Tests.**
  - Backend: `api/tests/test_capital_accounts.py`, 5 tests (fees hand-checked, a late investor on its own high-water
    mark, redemption and December crystallisation, an over-redemption, where the roll stops, four-eyes, routes and
    statement).
  - Frontend: `CapitalAccountsSection.test.tsx`, 2 tests. Whole frontend suite: 1,027 passed.
- **Not done:**
  - Statements aren't frozen when sent: an approved flow back-dated into an old month changes past statements. The
    audit log records it.
  - No share classes or series; everything is in one currency (the fund's base currency).
  - No investor portal: statements are printed or saved as PDF and sent by hand.
- **Full backend run** (`make test-backend`): 2,634 passed, 12 failed. Ten of the failures, including the ML round-3
  job tests, passed when re-run on their own; they depend on test order. Two failed every time, and neither came from
  this stage:
  - The response-class check flagged the factsheet's printable page (§§26–27) and the new statement page. Printable
    HTML pages are now exempt.
  - The governance order test expected an order in an unpriced symbol to pass. Since the fail-closed policy (§38) it is
    blocked for unpriced limits; the test now checks that governance no longer blocks it and that only the unpriced
    limits do.

## 45. Next stage — issued capital statements are frozen (2026-11-27)

This closes the main gap left in §44: an approved flow back-dated into an old month changed statements already sent.

- **Issuing a month.** Compliance issues a month's statements (`POST /api/v1/capital/issue`, the risk role only).
  Every investor's statement for that month is frozen as issued, with who issued it and when. Later NAV corrections
  or fee-terms changes don't alter it.
- **Rules:**
  - Months are issued in order, starting with the first month any account was open.
  - Not while flows dealt in or before the month wait for compliance.
  - Not before the month has a fund return.
  - Not while the month-end NAV has open pricing exceptions (the same rule as the factsheet, §41).
- **Issued months are closed.** A flow can't be recorded or approved in an issued month; the refusal names the first
  open month.
- **Statements.** For an issued month you get the frozen copy, marked as issued. A later month is a draft, and the
  printable page says "Draft — not issued; figures can still change".
- **Panel.** It shows the months issued so far and who issued the last one. Compliance gets an "Issue YYYY-MM
  statements" button for the next month; others see that it's ready for compliance. A month picker chooses which
  statement to open.
- **Checked on the isolated copy:**
  - The PM's issue was refused (403), and skipping August was refused.
  - August and September were issued (1 and 2 statements); September's statement came back frozen.
  - A back-dated September subscription was refused ("deal this in 2026-10 or later").
- **Tests.** `test_capital_accounts.py` is now 7 tests: the issue rules, the frozen copy outliving a later NAV
  correction, and the route for compliance only. The frontend panel tests (2) cover the issue button and the PM's
  view.

## 46. Next stage — the full backend run is reliable again (2026-11-28)

A full `make test-backend` run failed 11 tests that pass on their own, so every full run looked red and a real
failure could hide among them. Two causes:

1. **The ML engine's tables (10 tests: `test_ml_round3.py`, `test_ml_lifecycle.py`).** `api/ml/engine.py` remembered
   "tables created" with one flag for the whole process, not per database file. Once any earlier test had set the
   tables up, a later test with a fresh database skipped creating them and failed with "no such table:
   ml_promotions / ml_forecasts". The same would happen in the app if its database file changed while running. Now
   the engine remembers each database file it has set up, as the other stores do.
2. **The quant-jobs recovery test (1 test, `test_quant_jobs.py`).** §37 stopped the heartbeat thread from racing it,
   but other jobs' threads, still winding down from earlier tests, also call `recover_expired` when they list or submit
   jobs, so the rows could already be marked when the test made its own call. The code was right. The test now checks
   the outcome: the two dead rows are interrupted and the live one is untouched, whoever marked them.

## 47. Next round — accuracy fixes from the nightly audit (2026-11-28)

The research for this round (§46 and this section) read the live log, the data-health view and the last five nightly
accuracy audits. Five accuracy items came first; fund-operations items (a trade-error log, a best-execution review,
liquidity in the pre-trade check, investor access, share classes) wait.

1. **The DCF's "terminal value too small" warning was the audit's mistake.** AAPL, MSFT and KO warned every night:
   terminal value 10–18% of enterprise value (norm 50–85%) and an exit multiple near 7× EBIT (norm 10–25×). The
   DCF is three-stage: 10 explicit years, a 20-year fade, then the terminal value, so its terminal value starts 30 years
   out and is small by construction. The norms apply to the value after the explicit years. Measured there (AAPL),
   48% of value comes after year 10, at 8.8× EBIT. The audit now measures it that way
   (`_dcf_horizon_share`); a two-stage model is checked as before.
   - **Not changed: the valuation itself.** AAPL is valued at 142 against 358. The arithmetic is consistent; the gap
     comes from three deliberate assumptions: an 11.5% cost of capital (AAPL's raw five-year beta of 1.34 on a 5% risk
     premium), growth fading to about 4% by year 10, and returns on new investment fading from 97% to the cost of
     capital over 30 years. The model says market price isn't its target. Changing these is your call.
2. **Three checks timed out (504) at audit time.** Index movers, member returns and SEC-vs-Yahoo fundamentals took
   0.1–16 s when checked by hand, but the audit ran at 22:30 UTC in the middle of seven evening jobs (21:15–22:45). It
   now runs at 23:30 UTC, and a 504 is retried once after 45 s before it counts as an error.
3. **The Nikkei close was missing at audit time on two nights.** The bar is there now and matches FRED exactly. When
   Yahoo is slow, the cache serves a copy up to a day old, marked stale, and the newest bar can be missing from it.
   The audit now asks again once (after 20 s) when an answer is marked stale, and a missing close records what we had
   instead (our latest date, whether the copy was stale and how old, the source), so the next miss names its cause.
4. **FRED.** Every FRED request now gets one retry after 1.5 s for a momentary failure: a dropped connection, a read
   timeout, or a 500/502/503/504 page (FRED's HTML error page was what callers reported as "Expecting value"). It sits
   in the FRED guard (`api/fred_guard.py`), so all of FRED's call sites get it. Refusals (403/429) still open the
   circuit breaker and are never retried; nothing is retried while the breaker is open, and only GETs are. The ML
   panel's durable-goods orders series, AMDMNO, no longer exists at FRED; it is now DGORDER, the same series (FRED-MD
   maps it the same way).
5. **The option-delta check failed in a holiday week.** The option screen measures time to expiry in trading
   sessions (÷ 252); the audit used calendar days (÷ 365). Thanksgiving week stretched the gap to about 10%, enough to
   move near-the-money deltas past the 0.02 tolerance. On today's chain the calendar basis flags 10 of 29 strikes and
   the session basis none. The audit now uses the screen's basis.

**Tests:**
- `api/tests/test_audit_script.py` (3): the three-stage measurement, the 504 and stale retries, and a missing close's note.
- `api/tests/test_fred_guard.py` (+2): momentary failures retried once; refusals and writes never retried.
- Related suites pass: audit fixes, FRED batch timeouts, source monitor, ML sections.

## 48. DCF assumptions reviewed; two changes (2026-11-28)

You asked for a review of the DCF's assumptions after §47 found the model's arithmetic consistent. Each assumption was
moved on its own for AAPL, MSFT and KO (value against price):

| Change | AAPL | MSFT | KO |
|---|---|---|---|
| Model before this review | −60% | −22% | −58% |
| The firm's own adjusted beta instead of the industry's | −56% | −9% | −57% |
| Risk premium at today's market-implied 3.79% instead of 5% | −50% | +3% | −50% |
| Higher returns on new investment after the fade | −60% | −19% | −55% |
| Two-stage model / 30-year fade | −58% / −59% | −17% / −19% | −58% / −56% |

The terminal stage barely matters (1–4%); the discount rate and growth drive the gap. The prices themselves imply
initial revenue growth of 33% (AAPL), 27% (MSFT) and 20% (KO), so no reasonable setting reaches AAPL's price; that's a
valuation view, not a fault.

**Kept:** the 5% normalized risk premium. It's conservative against today's market-implied 3.79% but in line with
common professional recommendations (Kroll: 5%), and the implied premium stays selectable.

**Changed (your choice):**
1. **Beta blend for large companies.** From a market value of $10bn (`BETA_BLEND_MIN_CAP_USD`), the bottom-up beta
   (Damodaran's industry unlevered beta, relevered) is averaged with the firm's own Blume-adjusted regression beta
   (`blend_beta`). Industry groups can be a poor match for the largest firms (Apple in "Computers/Peripherals": 1.34
   against its own 1.06), and their own betas are measured precisely. It works both ways (NVIDIA's own beta is higher:
   1.51 → 1.68). Smaller firms keep the bottom-up beta; banks keep their rule (the higher of the industry and own beta).
2. **A one-year fall in consensus is a step, not a trend.** When next year's consensus revenue falls, this year's
   rises and reported revenue has grown, the fall is applied once in year 2 (`growth_step_y2`), and growth resumes at
   the lower of this year's consensus and the reported trend. KO: −3.0% next year (likely its African bottler sold), then
   3.7%, its 2022–2025 trend, instead of −3% fading slowly. A growth rate set by hand overrides it.

**Effect:** AAPL −60% → −59% (the long-run beta was already capped at 1.2), MSFT −22% → −17%, KO −58% → −50%.

**Tests:** `api/tests/test_dcf_beta_and_step.py` (2). The DCF and valuation suites pass (141).

## 49. DCF defaults recalibrated: it no longer calls nearly everything overvalued (2026-11-28)

You reported that the DCF called almost every stock overvalued. Valued across 50 large non-financial US companies
(technology, staples, retail, health care, energy, industrials, telecoms, utilities, materials), the median came out
**37% below its price**, and only 18% looked undervalued. A model that is neutral on average should centre near zero for
large, well-followed stocks. Each assumption was then tested across all 50:

| Change, applied to all 50 | Median vs price | Undervalued |
|---|---|---|
| Model before | −37% | 18% |
| Market-implied premium instead of a fixed 5% | −22% | 32% |
| Today's tax rate instead of the full 25.6% | −29% | 26% |
| Firm's own sales-to-capital | −39% | 12% |
| Growth half-life 5 years instead of 2 | −34% | 26% |
| Implied premium + today's tax + two-stage | −2% | 48% |

**Changed (your choice, all three):**
1. **Risk premium: market-implied by default** (`ERP_BASIS = "implied"`; the route's `erp_basis` default
   `market_implied`; the valuation screen's selector). The market is priced at Damodaran's implied premium (3.79% in
   November 2026), so a fixed 5% made the average stock look ~15 points overvalued by construction. The normalized
   premium stays selectable ("Normalized (conservative)", 4–6%).
2. **Long-run tax: today's effective rate**, no lower than 15% (the US corporate minimum tax and the global minimum)
   and no higher than the marginal rate (`terminal_tax`, `TAX_FLOOR_TERMINAL`). Before, every firm moved to the full
   marginal rate (25.6% in the US) by year 10.
3. **Two-stage by default** (`VALUATION_METHOD = "two_stage"`, Damodaran): after the forecast, half of today's excess
   return on new investment persists. The three-stage model (returns fade to the cost of capital) stays selectable.

**A bug found on the way: US country risk was counted twice.** The implied premium is measured on US stocks, so it
already prices US risk. Since the US lost its AAA ratings, Damodaran's mature-market premium is the implied premium
less the US default spread (0.23%), and each firm then adds its own country's. The model added the US spread on top of
the implied premium. Now `implied_mature_erp` (implied less the US premium) is used by the model, the route's
market-implied basis and the market-views panel: a US firm's premium is exactly the implied 3.79%, Toyota's 3.56% +
Japan's 0.91% = 4.47%.

**Result on the 50, live:** median **−8%** (was −37%), 44% undervalued (was 18%), middle half −29% to +30%. The 15%
tax floor accounts for most of the gap to the −2% test: low-tax firms no longer keep a sub-15% rate forever. Still
expensive: Thermo Fisher, Linde, Walmart, Starbucks, Costco, NextEra, Sherwin-Williams, Apple. Cheap: Alphabet, Meta,
Eli Lilly, NVIDIA, Verizon, AT&T. Oracle (+292%) needs its own look.

**Tests updated** (they pinned the old defaults): the base valuation pin (296.67 → 352.68), the scenario-flooring test
(now pinned to three-stage, which it was built for), the risk-basis test (default now market-implied; a new check that
the US premium isn't counted twice) and the snapshot-replay test. New: the tax rule and the defaults
(`test_dcf_beta_and_step.py`). DCF, premium and valuation tests: 575 passed; frontend market screens: 442 passed.

## 50. DCF works in every market (2026-11-29)

Valued 40 large companies across 26 markets (Japan, UK, euro area, Switzerland, Nordics, Hong Kong, China A-shares,
Taiwan, Korea, India, Australia, Canada, Brazil, Mexico, South Africa, Singapore, Indonesia, Saudi Arabia, and US
listings of foreign companies). Five problems, all fixed:

1. **Non-US betas were measured against the S&P 500.** Yahoo's quoted beta is always against the S&P 500; for a stock
   that trades on its own market's cycle and in another currency that regression is mostly noise and pulls beta towards
   zero (Shell 0.16, Walmex 0.30, Saudi Aramco 0.32, Infosys 0.34). Since yesterday's blend averages it in for large
   caps, it cut those companies' cost of equity. Now `home_regression_beta`: 60 monthly returns against the listing's
   home index (`countries.MAIN_INDEX`: FTSE 100, Nikkei 225, Hang Seng, TASI…), Blume-adjusted, the same window as
   Yahoo's US betas. A foreign company's US listing (ADR) uses the industry beta alone. Shell 0.33 → 0.64.
2. **Petrobras and Vale failed.** They report in US dollars while Yahoo's summary figures (cash, debt, operating cash
   flow) are in reais, and the model refused to mix them. `_rebase_summary_currency` converts the summary amounts into
   the statements' currency at today's rate (a mixed basis is still rejected) and the check says so.
3. **Analyst estimates in another currency were thrown away.** Infosys's estimates are in rupees, its accounts in
   dollars; the model fell back to one quarter's year-on-year growth (Petrobras: +30%, the cap). `estimate_fx` tries
   the summary, provider and trading currencies and converts the estimates when one explains the gap.
4. **Stale SEC filings were used.** Foreign filers that moved to IFRS stop tagging US-GAAP facts: PBR was being valued
   on its **2011** accounts. Filings whose latest period ended more than 18 months ago (`edgar_stale`) are skipped in
   favour of the provider's current statements. PBR now values at $40.70 per ADR against R$114 (≈ $20) per PETR4
   share — the two listings agree. Yahoo's total-debt cross-check is converted from its own currency too (it had put
   PBR's debt at 3.3× its market value, beta 2.4).
5. **Currencies with no long-run growth ceiling** (riyal, rupiah, baht, peso…) let perpetual growth equal the local
   yield. `lr_nominal_growth`: the configured value; the US value for currencies pegged to the dollar; else long-run
   inflation + 2% real. Unconfigured currencies are still flagged for review.

US valuations are unchanged (MSFT $639.26 before and after).

**Result, 40 non-US companies:** two errors → none. The median is **+31%** (68% undervalued) — the opposite lean to the
US before §49. It is mostly the premium, not a bug: the model uses one mature-market premium for every country
(Damodaran: the S&P 500's implied premium less the US default spread, plus each country's), and markets outside the US
are priced at higher implied premiums (lower multiples). Outliers to look at: TSMC +252% (consensus +40%/+38% revenue
growth and a 58% margin), Samsung +139% (no usable consensus: year-on-year growth at the 30% cap), Petrobras +171%,
Shell/TotalEnergies ~+85% (oil majors: low beta, 4% perpetual dollar growth), SoftBank 0 (a holding company: debt
exceeds the operating business; needs sum-of-parts).

Tests: `api/tests/test_dcf_every_market.py` (home-index beta, currency rebase, estimate conversion, stale filings,
growth ceilings).

## 51. Country premiums calibrated to each market (2026-11-29)

After §50 every market valued, but non-US companies leaned cheap (median +31%, 68% undervalued, against −8% in the
US). The cause was the premium: one US-derived mature premium plus a sovereign default spread for every country, while
markets outside the US are priced at higher implied premiums.

**Method** (`api/marketdata/market_premium.py`). A market's expected nominal return ≈ its earnings yield (1 / trailing
P/E of the iShares MSCI country fund) + long-run inflation + long-run real growth (Damodaran: when new investment
earns about its cost of capital, the earnings yield is the expected real return). The implied premium is that return
less the local risk-free rate. Real growth is the US's, backed out so the same formula reproduces Damodaran's implied
premium for the S&P 500 exactly (1.6% today), capped at the market's long-run real growth. The premium used is the
higher of the market-implied one and the sovereign-based one (mature + country risk), at most 4 points above the
latter — trailing earnings are noisy (Korea's chip boom), so the market can only add a bounded premium. US companies
are unchanged (they are the anchor). `dcf.COUNTRY_PREMIUM_BASIS = "market_calibrated"`; `"sovereign"` restores §50.

Today (mature 3.56% + country premium → used): Japan 4.47% → 7.29%, Germany 3.56% → 5.74%, UK 4.34% → 5.01%,
Switzerland 3.56% → 5.89%, China 4.47% → 8.47%, Hong Kong 4.34% → 7.03%, Brazil 6.80% → 8.89%; pricier markets keep the
sovereign-based floor (India 6.41%, Taiwan 4.34%, Mexico 6.02%, New Zealand 3.56%); Korea, Indonesia and the
Philippines are capped.

**Result, the same 40 non-US companies:** median **+0%** (was +31%), half undervalued (was 68%), middle half −34% to
+31% — in line with the US (−8%). The calibration uses index P/Es, not these companies' prices. Toyota +83% → +31%,
Tencent +69% → +4%, SAP +14% → −24%, Moutai −7% → −45%. Unchanged outliers: TSMC +252% (Taiwan's market is priced
richly, so its premium stays at the floor; the gap is consensus growth), Reliance −60%, Petrobras +127%.

Tests: `api/tests/test_market_premium.py` (US anchor reproduces the implied premium, floor and cap, fallbacks, DCF wiring).

## 52. Next stage — DCF outliers: fast growth fades faster; holding companies flagged (2026-11-29)

**Oracle (+292%).** Consensus revenue growth of 34% then 40%, and the two-stage model (default since §49) faded it in
a straight line from year 3 to year 10: revenue reached 9× today's ($72bn → $638bn) at today's 32% margin. The
three-stage model already decays the excess growth with a 2-year half-life (high growth rarely persists: Chan,
Karceski & Lakonishok 2003; Mauboussin's base rates), but the switch to two-stage brought the linear fade back.
Now both decay (`GROWTH_DECAY_TWO_STAGE`); in the two-stage model a linear correction (`decay_weight(land=True)`) makes
growth land exactly on g∞ in year 10, where the perpetuity starts — still only falling, never below g∞. The Excel
export uses the same formula. A ten-year forecast that multiplies revenue 4× or more gets a check saying so.

| Same 86 companies | Linear fade | Decay |
|---|---|---|
| US median (50) | −8% | −8% |
| Non-US median (36) | −4% | −2% |
| Oracle | +292% | +164% |
| TSMC | +252% | +166% |
| Broadcom | +30% | +2% |
| NVIDIA | +39% | +16% |
| Alphabet | +66% | +38% |
| ASML | +36% | +11% |

The medians don't move — only the fast growers do. Oracle and TSMC remain high because the consensus itself is 40%.

**Holding companies** (SoftBank showed 0 without explanation). `model_suitability` now flags an investment holding
company when stakes in other companies are ≥ 50% of market value (Prosus, CK Hutchison), or when operating profit is
negative and debt exceeds the market value (SoftBank, whose portfolio isn't in the balance-sheet line read) — value
them as the sum of their parts.

Tests: base valuation pin 352.68 → 342.29; new decay, landing, revenue-multiple and holding-company tests in
`test_dcf_every_market.py`. DCF and market-data tests: 1,060 passed.

## 53. Next stage — liquidity is checked before every order (2026-11-29)

The fund's days-to-liquidate limit (soft 3, hard 5 days) was shown on the limits screen but skipped by the pre-trade
check ("it needs volume data per name"), and nothing checked an order's size against the stock's trading volume. The
trading desk's feasibility assessment estimated both, but only as decision support.

Now `POST /api/v1/risk/pretrade` (used by order entry and the cockpit) checks, for the traded name:
- **Order size vs volume** — the order as a share of average daily volume (mean of the last month, Yahoo; shared with
  the risk screen through `api/liquidity.py`): WARN above 10%, BLOCK above 25% (`order_pct_adv`, a pre-trade-only
  limit; the fund can override it like any limit).
- **Days to liquidate** — the whole fund's position in the name after the order, exiting at 20% of daily volume,
  against the existing limit. A sale that shortens it passes.
- **No volume data** blocks, as for any limit that can't be checked (fund policy since 2026-11-27). FX pairs and
  indices have no exchange volume and are exempt.

Live check (read-only): buying 5,000,000 ISF.L (average volume 3.7m) → BLOCK, 135% of daily volume and 6.8 days to
exit; 500 ISF.L passes the liquidity rules. The cockpit's pre-trade card shows the volume, the order's share of it and
the days to exit (`PretradeLiquidity.tsx`).

Tests: `api/tests/test_pretrade_liquidity.py`, the unknown-limits test (days to liquidate now counts),
`PretradeLiquidity.test.tsx`. Fund, book, limits and pre-trade tests: 308 passed.

## 54. Next stage — trade-error log (2026-11-29)

A trade error is a mistake in placing or booking a trade (wrong side, quantity, instrument, book, price; a duplicate
or missed order; a wrong allocation). Supervisors expect a written policy, a log, and the fund made whole when the
manager is at fault. There was none: a fill could be busted in the order system, but nothing recorded why, what it
cost or who paid.

`api/trade_errors.py` (fund database), `api/routers/trade_errors.py`, screen **Governance → Trade Errors**:
- **Report** — anyone on the team: trade date, kind, root cause (human, system, broker, data), the order if any, what
  happened, how it was corrected, and the cost (a loss positive, a gain negative).
- **Review** — compliance, never the reporter: confirms the cost and decides who bears it (manager, broker or fund).
  A loss from the manager's own mistake (human or system cause) can't be left with the fund.
- **Reimburse** — when the manager or broker owes the fund, the payments (amount, date, reference) are recorded; the
  error can't close while anything is still owed.
- **Close** — compliance.
- **Gains** stay with the fund and are never netted against another error's loss: the summary reports losses, gains
  and the amount owed to the fund separately.
- **Timeliness** — reported more than 1 business day after the trade → "reported late"; open more than 30 days →
  overdue.
Every step is in the audit log.

Checked end to end on the isolated environment: the PM reported a 412.50 loss; the PM's review was refused (403);
compliance confirmed 420 borne by the manager; closing was refused while 420 was owed; the payment was recorded on
the screen and the error closed with nothing owed.

Tests: `api/tests/test_trade_errors.py` (6), `TradeErrorsSection.test.tsx` (2).

## 55. Next stage — quarterly best-execution review (2026-11-29)

Each order already had its own execution analysis (`trade_lifecycle.execution_review`: slippage against the arrival
quote and the decision price, fees, filled versus requested, delay). What was missing is the periodic, documented
review supervisors expect (MiFID II art. 27 / FCA COBS 11.2A monitoring; SEC: a regular review of execution quality).

`api/best_execution.py`, `api/routers/best_execution.py`, screen **Governance → Best Execution**:
- **Quarter** — every order whose first fill falls in the quarter, grouped by broker connection and order type:
  orders, mean and median slippage against arrival, slippage against decision, fees, fill rate, delay.
- **Outliers** — slippage worse than 50 bp or fees above 30 bp; each needs a written explanation.
- **Prepare** — PM or compliance, only for a finished quarter (re-preparing refreshes a draft and keeps explanations).
- **Sign** — compliance, never the preparer, with its conclusion; refused while an outlier is unexplained; the signed
  review is frozen. The quarter due (the latest finished one not signed) is shown.
- **Paper phase** — the share of simulated fills is shown: the review tests the process, not a broker.

No fund has executed an order yet (0 orders and 0 trades in every fund database), so the live reviews will show "No
executions in the quarter" until the first trades. Checked on the isolated environment: preparing Q4 before it ends
was refused; the PM prepared Q3; the PM's sign-off was refused (403); compliance signed Q3 on the screen and the due
notice cleared.

Tests: `api/tests/test_best_execution.py` (4), `BestExecutionSection.test.tsx` (3).

## 56. Next stage — investor portal: each investor sees only its own issued statements (2026-11-29)

Capital statements (§44–45) could only be printed by the PM or compliance and sent by hand. Investors (LPs) now sign
in to their own portal.

- **Accounts** — an administrator creates the login with the new role `investor` (Administration → users); the fund's
  PM or compliance links it to one investor in the capital register (Governance → Investor Capital Accounts, "Portal
  login"). One login, one fund, one investor; only investor logins can be linked; links are audited and removable.
- **Locked down in the middleware** (`api/core/access.py` `INVESTOR_PATHS`) — an investor login reaches only
  `/api/auth/*` and `/api/v1/investor/*`; every other API path is refused (403 `investor_only`), reads included and
  public market data included, whatever the route itself would allow. Its fund comes from its link, never from the
  request's fund header, and fund positions never change its role.
- **Only issued statements** (`api/investor_portal.py`) — the portal serves the frozen copies compliance issued;
  a month not yet issued (a draft) is refused, and another investor's statement is unreachable.
- **Screen** — an investor login gets the portal (`pages/InvestorPortal.tsx`) instead of the terminal, which never
  mounts (no dashboard data, no websocket): the account at the latest issued month (month, year to date, since
  inception, net return, the paper-results label) and every issued statement as a printable page.
- **Not team members** — investor logins are excluded from the team list (mentions, code-of-ethics access persons)
  and from the people a position can be given to.

Checked on the isolated environment: before linking, the investor login got 403 on the capital register and even on
`/api/health`, and the portal said it wasn't linked; after the PM linked it to "Test Seed LP", the portal showed that
investor's account at 2026-09 and its two issued statements, and the page requested nothing but
`/api/v1/investor/me` after sign-in.

Tests: `api/tests/test_investor_portal.py` (4: the lock-down on every kind of path, linking rules, own issued
statements only, not team members), `InvestorPortal.test.tsx` (2). Frontend: 1,037 passed.

## 57. Next stage — share classes (2026-11-29)

Every investor was on the fund's terms unless given individual ones. Funds usually offer classes — a founders class
at reduced fees for the first investors, a standard class, an institutional class with a high minimum.

`api/capital_accounts.py` (table `capital_classes`; `capital_investors.class_id`), routes under `/api/v1/capital/classes`,
Governance → Investor Capital Accounts → "Share classes":
- **A class** has its fees (management, performance, hurdle — any left blank fall back to the fund's), a minimum first
  subscription and a minimum later one, and is open or closed to new investors.
- **Terms** resolve side letter → class → fund (`investors()` returns each investor's resolved fees, its class and
  whether it has a side letter); the roll-forward is unchanged.
- **Minimums** are checked when a subscription is recorded (first or later; redemptions are not limited).
- **Locks** — a class's fees can't change once money is invested in it (create a new class); an investor changes class
  only before its first approved subscription; a closed class takes no new investors.
- **Shown** on the register (each class's investors and balance), each investor's row, and the capital statement
  ("Founders class").

Checked on the isolated environment: a Founders class (1% / 10%, minimum 250,000) applied its fees to a new investor;
a 100,000 first subscription was refused; moving an investor who had already invested was refused; the screen showed the
class table, the class picker for the not-yet-invested investor, and "side letter" for the investor with its own terms.

Tests: `api/tests/test_share_classes.py` (3: precedence and fees in the roll, minimums / closing / locks, routes and
the statement), one more `CapitalAccountsSection.test.tsx` case.

## 58. Next stage — DCF: a commodity boom is applied once; step changes no longer misread (2026-11-29)

The two remaining DCF outliers from §50–52:

**Samsung** (+38%). A real memory-chip boom: quarterly revenue ₩94T → ₩195T in a year, and 33 analysts expect ₩723T
this year against ₩334T last year. The sanity check (this year's estimate within 0.55–1.8× last year's revenue) took
that for a currency or basis error, threw the consensus away, and used one quarter's year-on-year growth (30%, the cap).
Now (`same_basis`): when the analysts' own year-ago revenue matches the reported revenue, the estimate is real.
- For a **deep cyclical peak** (`deep_cyclical_peak`: a cyclical industry with today's margin ≥ 2× its last three
  years' median — Samsung 46% against 10.9%), the boom is applied once: year 1 grows from the trailing four quarters
  to the consensus (₩594T → ₩723T), then revenue grows at the long-run rate while the margin returns to its median.
  Extending the boom's growth on a peak base compounded the cycle as if it were a trend. Samsung: **−14%**.
- **Otherwise** the step change is not extrapolated (as before): NVIDIA (+96% expected; its 65% margin is 1.08× its
  median — a sustained business, not a commodity peak) stays at +16%; Honeywell (−46%: a spin-off, which today's balance
  sheet and share count don't reflect yet) at +19%. The note now says what the analysts expect and why it isn't used.

Re-run of the 86 companies: only Samsung moved (+38% → −14%); medians unchanged (US −8%, non-US −6%).

**Reliance** (−60%): no bug. Its return on capital (8.9%) is below its cost of capital in India (10.1%), so the model
values growth as destroying value; the market pays for Jio's and retail's growth options, which a cash-flow model
doesn't credit. Left as the model's view.

Tests: `test_dcf_every_market.py` (+2: the basis check, the deep-peak test). DCF tests: 212 passed.

## 59. Next stage — investor liquidity stress test (2026-11-29)

A fund that offers regular dealing must show it could meet plausible redemptions by selling its assets in time,
in normal and stressed markets, and document the test (AIFMD art. 16 / Level 2 art. 48; ESMA Guidelines on liquidity
stress testing in UCITS and AIFs, 2020). The platform had both halves — each position's liquidity (§53) and the
investor register (§44) — but never put them together.

`api/liquidity_stress.py`, `api/routers/liquidity_stress.py`, screen **Risk → Liquidity Stress Test** (PM and
compliance only — the scenarios name the largest investors):
- **Assets** — the fund's book at market value (the same `_book_state` the limits use) sells at 20% of each name's
  average daily volume, linearly over the days it needs; cash at once; FX pairs and indices in a day; a position with
  no volume data counts as unsellable (flagged); shorts are not a source of cash. Share of NAV raised within 1 day,
  1 week, 1 month and 1 quarter — normally and with volume halved.
- **Redemptions** — the largest investor leaving, the three largest (their share of the register applied to NAV),
  and flat 10% and 25% of NAV.
- **Coverage** — cash raised within the dealing horizon (21 trading days: monthly dealing, no notice) ÷ the
  redemption, in the stressed market: OK ≥ 1.5×, WARN ≥ 1×, FAIL below.
- **Record** — compliance records a run with its conclusion; recorded runs are listed (at least yearly and whenever
  the book or investors change materially).

Live data: the main fund is all cash today (NAV 25,000, no positions or investors) — every scenario passes trivially.
Checked on the isolated environment (a 10.0m paper book of MSFT and NVDA, two investors): every bucket 100% even with
volume halved; the largest investor (61.9% of the register) covered 1.62× (OK); compliance recorded the run and it
appeared in the PM's history; the PM saw no record button.

Tests: `api/tests/test_liquidity_stress.py` (3: asset profile by hand, scenarios and coverage bands, routes and
recording), `LiquidityStressSection.test.tsx` (2).

## 60. Next stage — conflicts-of-interest register and gifts & hospitality log (2026-11-30)

A regulated firm must identify, record and manage conflicts of interest and keep a record of them (FCA SYSC 10.1,
the record of SYSC 10.1.6; SEC advisers: the duty of loyalty and Form ADV disclosure), and gifts and hospitality —
the commonest source of inducements — must be recorded and, above a level, approved (COBS 2.3A). Neither existed.

`api/conflicts.py`, routes under `/api/v1/compliance/conflicts` and `/api/v1/compliance/gifts`, screen
**Governance → Conflicts & Gifts**:
- **Conflicts** — anyone raises one (title, category, parties, description). Compliance assesses it — how it is
  managed (controls), its owner, the next review (within 12 months) — and records later reviews; a review not done in
  time is overdue. Compliance closes a conflict that no longer exists, with the reason. Never on one they raised.
- **Gifts & hospitality** — anyone logs one given or received with its value (base currency). At or under 100 it is
  recorded; above 100, or when it takes one counterparty past 250 in a calendar year, compliance approves or declines
  it (a decline needs the reason) — never their own.
- **Visibility** — staff see what they raised or logged; compliance sees everything. Every step is audited.

Checked on the isolated environment: the analyst raised a conflict (shares in a covered company) and logged a 380
football box from a broker — pending for both reasons; the analyst's own approval was refused (403); compliance
assessed the conflict on the screen (managed, review due in a year) and declined the hospitality with its reason.

Tests: `api/tests/test_conflicts.py` (3: lifecycle and review limits, gift thresholds and the yearly total per
counterparty, routes and visibility), `ConflictsSection.test.tsx` (2).

## 61. Next stage — AIFMD Annex IV draft regulatory return (2026-11-30)

A fund manager reports each fund to its regulator periodically (AIFMD art. 24 and Annex IV; in the UK through the
FCA's RegData — annually for a small registered manager). Every input now exists on the platform; nothing assembled it.

`api/annex_iv.py`, `api/routers/annex_iv.py`, screen **Governance → Regulatory Return** (PM and compliance only):
- **Identification** — fund, base currency, period end, NAV, assets under management (gross value of positions).
- **Instruments and exposures** — main instruments by asset class, the ten principal exposures and the five largest
  concentrations, each as % of NAV.
- **Geography** — % of NAV by Annex IV region (EEA, Europe non-EEA, North America, Asia-Pacific, Middle East, Africa,
  South America), by listing exchange.
- **Investors** — number, and the share held by the five largest (capital register).
- **Liquidity** — the portfolio's share sellable in each Annex IV period (≤1 day, 2–7, 8–30, 31–90, 91–180, 181–365,
  longer) at 20% of daily volume; the investors' share redeemable in each period under monthly dealing (all of it in
  8–30 days).
- **Leverage** — gross and commitment methods.
- **Gaps** — everything the draft couldn't establish, listed for compliance: positions without an asset class or
  volume, FX/indices outside the geography, and two standing caveats (no derivatives or netting modelled, so commitment
  = gross; geography by listing, so ETFs need look-through).
- **Workflow** — a live preview from today's data; the PM prepares a finished period (refused before it ends);
  compliance approves it for filing (not the preparer; a note of what was checked is required) and it is frozen;
  each prepared return downloads as JSON. The screen files nothing.

Live data: the main fund is all cash (NAV 25,000, no positions or investors) — the preview shows that with the gaps.
Checked on the isolated environment: preparing Q4 before it ends was refused; the PM prepared 2026-Q3 (NAV 10.0m,
two US positions = 1.2% gross leverage, two investors, everything sellable within a day); compliance approved it on the
screen. Found and fixed on the way: after approving, the open return still showed "draft" until the slow preview
reloaded — it now shows the approval at once.

Tests: `api/tests/test_annex_iv.py` (4), `RegulatoryReturnSection.test.tsx` (3).

## 62. Next stage — compliance breaches register (2026-11-30)

Every breach — of a regulatory rule, the fund's documents (offering terms, investment restrictions), an investment
limit or an internal policy — must be recorded, assessed for whether the regulator must be told, put right and closed
(FCA SUP 15.3 notification of significant breaches; SYSC 6.1 compliance monitoring). The limit monitor detected
hard-limit breaches but nothing carried them, or any other breach, through to a decision.

`api/breaches.py`, routes under `/api/v1/compliance/breaches`, screen **Governance → Breaches**:
- **Record** — anyone: kind, when it happened and was found (not before it happened), what happened, impact, cost to
  the fund, cause; optionally the hard-limit event it comes from — each event recorded once. Hard-limit breaches from
  the last 180 days not yet recorded are offered as suggestions ("Record it" fills the form).
- **Assess** — compliance, never the recorder: severity (minor / material / significant), reportable to the regulator
  and why, remediation and its due date.
- **Notify** — a reportable breach needs the notification date (not before it was found) and reference before it can
  close.
- **Close** — compliance, with what was done.
- **Flags** — not assessed within 5 business days; remediation past due; reportable and not yet notified.
- Every step is audited.

Checked on the isolated environment: the analyst recorded two breaches (an instrument outside the offering terms; a
late transaction report); the analyst's own assessment was refused (403); compliance assessed the late report as
reportable on the screen — the flag "notify the regulator" appeared and Close stayed disabled — recorded the
notification, then closed it.

Tests: `api/tests/test_breaches.py` (3: validation and limit-event suggestions/linking, assess → notify → close with
the flags, routes), `BreachesSection.test.tsx` (2).

## 63. Next stage — compliance calendar (2026-11-30)

The compliance records now live on ten screens, each with its own deadlines; nothing showed what is due across them.

`api/compliance_calendar.py`, `GET /api/v1/compliance/calendar` (PM and compliance), screen **Governance → Compliance
Calendar** (first in the group): every obligation and open item as **overdue**, **due** or **up to date**, most urgent
first, each with its deadline and an "Open →" link to the screen where it is dealt with.
- Breaches awaiting assessment (overdue after 5 business days), reportable ones not notified, remediation late.
- Conflicts awaiting assessment, reviews overdue or due within 30 days, gifts awaiting approval.
- Trade errors awaiting review, open over 30 days, money owed to the fund.
- Best execution: the latest finished quarter not signed off (due 30 days after it ends).
- Liquidity stress test: none recorded, or the last more than a year old.
- Regulatory return: the latest finished year not approved (due 30 days after it ends).
- Capital statements: the next month to issue (due 20 days after it ends).
- Code of ethics: reports overdue or due, filed reports to review. Pricing: open exceptions.
- Nothing is owed for a period before the fund's first NAV (Moriah's records start 26 Oct 2026, so the first Annex IV
  return covers 2026, due 30 Jan 2027). In the paper phase the screen says the deadlines are a rehearsal.
- Each source is read on its own: one that fails shows as an "error" line instead of hiding the others.

Live data today: overdue — no liquidity stress test recorded; due — 4 code-of-ethics reports; everything else up to
date. Checked on the isolated environment: overdue 2026-10 capital statements, a trade error awaiting review and the
ethics reports listed; "Open →" took the PM to Investor Capital Accounts.

Tests: `api/tests/test_compliance_calendar.py` (4), `ComplianceCalendarSection.test.tsx` (2).

## 64. Next stage — compliance calendar reminders (2026-11-30)

The calendar (§63) only helped someone who opened it. Now the weekday 22:45 UTC compliance job (`main.py`, next to
the code-of-ethics reminders) calls `compliance_calendar.remind()` for each fund:
- every **due** or **overdue** item becomes a notice in the inbox of the fund's compliance and PM members
  (`recipients()`: `team.members()` with role risk or pm — investor logins never included);
- once when an item falls due, once when it becomes overdue, then again every 7 days while it stays overdue
  (`compliance_reminders`, keyed by the obligation and its stage);
- each item now carries a stable `key` naming the obligation (e.g. `best-execution:2026-Q3`, `capital-accounts:2026-10`,
  `trade-errors:review`), so a changing count ("2 trade errors…") doesn't re-send it.
The calendar screen says who gets the reminders, when, and when the last one went out.

Checked on the isolated database (not the live one, which would have sent real notices): the first run sent the three
actionable items (overdue 2026-10 statements; due ethics reports; a trade error to review) to `pm` and `risk`; a second
run sent nothing; the PM's inbox showed the three notices from "platform".

Tests: `test_compliance_calendar.py` (+2: once per stage and weekly when overdue; keys stable while counts change),
the calendar screen test (recipients and last send).

## 65. Next stage — annual compliance report (2026-11-30)

The compliance officer reports yearly to the governing body on how the compliance arrangements worked (SEC Rule
206(4)-7 annual review; FCA: the compliance function's report to the governing body). Every register now exists, so
the report is compiled from them.

`api/compliance_report.py`, routes under `/api/v1/compliance/annual-report`, screen **Governance → Annual Compliance
Report** (PM and compliance):
- **Sections for the calendar year** — breaches (by severity, reportable, notified, open, each listed); trade errors
  (by cause, losses, gains kept by the fund, reimbursed, open); conflicts raised and managed, reviews overdue, gifts
  logged by status and the value received / given (declined gifts not counted); personal-trading pre-clearance; code-of-
  ethics reports filed and reviewed; expert calls and MNPI answers; restricted-list changes and watch hits; the
  best-execution reviews, liquidity stress tests and regulatory returns of the year; pricing exceptions; and the items
  open today (the compliance calendar). A register never used reads as empty; one that fails says so.
- **Workflow** — compliance prepares a year with its conclusions (re-preparing refreshes a draft; the current year can
  be drafted "to date"); the PM — never the preparer — acknowledges it for the governing body once the year has ended,
  which freezes it; each report opens as a printable page (print or save as PDF).
- The screen shows the current year's headlines from every register.

Live data: the main fund has no register activity yet; the two open items (no stress test recorded, four ethics reports
due) appear under "open today". Checked on the isolated environment, which holds the earlier stages' test records: the
2026 draft lists two breaches (one reportable and notified), two trade errors (420 reimbursed), a managed conflict and a
declined gift, the signed Q3 best-execution review, the stress test and the approved Q3 return, plus today's open items;
the PM's acknowledgement of 2026 was refused because the year hasn't ended. Found on the way: declined gifts were counted
in the value received — fixed.

Tests: `api/tests/test_compliance_report.py` (3), `ComplianceReportSection.test.tsx` (3).

## 66. Next stage — investor complaints register; breaches can be re-assessed (2026-11-30)

**Complaints.** A complaint from an investor must be recorded, acknowledged promptly, answered with a final response
within eight weeks, and its outcome, redress and root cause recorded (FCA DISP 1.6 / 1.9; complaints are an SEC exam
item). `api/complaints.py`, routes under `/api/v1/compliance/complaints`, screen **Governance → Complaints** (PM and
compliance — complaints name investors):
- **Record** — received date, complainant (optionally the investor in the capital register), channel, category, summary.
- **Acknowledge** — compliance, within 5 business days, naming the handler.
- **Close** — compliance, with the final response date (within 8 weeks), outcome (upheld / partly upheld / rejected —
  a rejected complaint pays no redress), redress, a summary of the response and the root cause.
- **Flags** — acknowledgement overdue; final response overdue. Both feed the **compliance calendar** (and its
  reminders); the **annual report** gains an "Investor complaints" section (count, categories, outcomes, redress,
  answered after eight weeks).

**Breach re-assessment.** Compliance can re-assess an open, assessed breach ("Re-assess" opens the form with the current
assessment filled in); once the regulator has been notified, the breach stays reportable.

Checked on the isolated environment: the PM recorded a statement complaint linked to Test Seed LP; compliance
acknowledged it (final response due 2027-01-22) and closed it on the screen as partly upheld with 125.50 redress, the
response and the root cause. Compliance re-assessed breach #1 (left "not reportable" by an earlier test) as reportable:
the register then showed two reportable breaches and one needing notification.

Tests: `api/tests/test_complaints.py` (3: lifecycle and deadlines, calendar and annual report, routes),
`test_breaches.py` (+1 re-assessment), `ComplaintsSection.test.tsx` (2), `BreachesSection.test.tsx` (+1).

## 67. Macro models — regime calls scored against persistence; two ideas tested and not adopted (2026-11-30)

**The question.** The macro model's regime probabilities (P(growth rising), P(inflation rising) next month, logistic
on each factor's level and 3-month change) reported Brier skill only against the base rate. The target — the 3-month
change measured one month ahead — shares two of its three months with what is already known, so the base rate is an
easy bar. The honest bar is persistence: "the direction known now carries on".

**Change (model 1.5).** `core.persistence_probability` — a two-state Markov chain (P(rising next | rising now / not),
Laplace-smoothed) counted on the same training months as the classifier — is carried with each direction forecast;
the walk-forward backtest reports `brier_persistence`, `persistence_skill` (persistence vs the base rate) and
`skill_vs_persistence` (the classifier vs persistence; above 0 = it adds something). Shown under the regime panel of
**Macro model**. Allocations and returns are unchanged; the version bump makes saved runs refresh (the old run is served
meanwhile).

Walk-forward, final-vintage labels:

| Economy | Growth: skill vs base / persistence vs base / **classifier vs persistence** | Inflation: same |
|---|---|---|
| US (381 months) | 0.337 / 0.233 / **+0.137** | 0.417 / 0.366 / **+0.080** |
| Euro area (274) | 0.427 / 0.280 / **+0.204** | 0.278 / 0.217 / **+0.077** |
| Rest of world (269) | 0.594 / 0.568 / **+0.062** | 0.358 / 0.251 / **+0.142** |

Most of the headline skill is persistence; the classifier's own contribution is real but modest (+0.06 to +0.20).

**Tested, not adopted** (same walk-forward, all three economies):
- *Market prices in the direction classifier* — trailing 3/6/12-month excess returns of each asset class (equity,
  bonds, credit, gold, commodities) added to [level, change]. Skill and tactical Sharpe moved by noise-sized amounts in
  both directions (e.g. 6 months: US growth skill 0.337 → 0.326, Sharpe 0.62 → 0.61; euro area growth 0.427 → 0.358;
  rest of world Sharpe 0.73 → 0.74). No consistent gain.
- *Weaker tactical views* — view confidence 0.5 / 0.25 and regime-mean shrinkage 72 months: US tactical Sharpe stayed
  0.60–0.62 (strategic 0.69). The US tactical overlay's shortfall against its strategic portfolio is not from views
  being too strong; the tilt t-test already reports it as not significant.

Tests: `api/tests/test_macro_model.py` (+2: the persistence count, and the backtest's persistence scores).

## 68. GDP nowcast — the error band depends on how far the advance estimate is (2026-11-30)

**Problem.** The nowcast's error band was ±1 RMSE (1.64pp) of GDPNow's *final* estimate per quarter against today's
*revised* GDP — the same width on day 1 of the quarter as the day before the release, and measured against a number
GDPNow doesn't target (it targets BEA's advance estimate).

**What the vintages show.** ALFRED keeps every GDPNow update since its real-time history began (757 estimates, 42
quarters 2016Q2–2026Q3, COVID quarters excluded). Against the advance estimate:

| Days before the advance estimate | RMSE | Mean error (GDPNow − advance) |
|---|---|---|
| 0–21 | 1.2pp | +0.1 / +0.2pp |
| 21–50 | 1.6–1.7pp | +0.3 / +0.5pp |
| 50–80 (today: 60) | 1.9–2.0pp | +0.9 / +1.1pp |
| 80–95 | 2.5pp | +1.2pp |

GDPNow's final estimates: RMSE 1.10pp vs the advance estimate (1.64pp vs revised GDP). Early in the quarter it has
run about a point high.

**Change.** `gdpnow_vintage_rows` / `gdpnow_horizon_errors` (ALFRED GDPNOW and A191RL1Q225SBEA releases, 24 h disk
cache `data/processed/gdpnow_vintage_errors.json`), `horizon_error_band`: the band uses estimates made within ±10 days
of today's distance from the advance estimate (widening to 30 until ≥40 estimates from ≥12 quarters), centred on the
nowcast less their mean error, ±their RMSE. The **GDP nowcast** card shows the centre and the bias. The old band is the
fallback when the vintages are unavailable.

**Chosen out of sample** (each quarter scored with a band built only from earlier quarters; 517 estimates, 2019–2026;
target 68%):

| Band | Coverage | 0–30 / 30–60 / 60+ days out | Mean width | Interval score (lower is better) |
|---|---|---|---|---|
| Old: ±1 RMSE of final estimates vs revised | 72% | 83% / 71% / 62% | 3.19pp | 6.02 |
| Empirical 16th–84th percentile at the horizon | 58% | 66% / 57% / 50% | 2.28pp | 5.93 |
| **Bias-adjusted ±1 RMSE at the horizon (adopted)** | 77% | 79% / 79% / 73% | 3.55pp | **5.78** |
| ±1 RMSE at the horizon, no bias adjustment | 76% | 78% / 80% / 71% | 3.55pp | 6.05 |

Percentiles from a few dozen quarters understated the tails (errors have been larger since 2020). The adopted band is
somewhat conservative (77% for a nominal 68%) but holds steady across the quarter, where the old one fell to 62% early.
Today (60 days out, GDPNow 2.9%): **−0.1% to 3.9%, centre 1.9%** (was 1.3% to 4.5%).

Tests: `api/tests/test_nowcast_band.py` (+2: vintage rows against the advance estimate; the bias-adjusted band and its
minimum sample), `NowcastSection.test.tsx` (2, new).

## 69. ML forecasts — an interrupted monthly fit is retried for the tasks it didn't finish; recession-calibration ceiling tested (2026-11-30)

**Found.** Four of the six ML tasks (10Y yield, CPI, oil, unemployment) had no current forecast ("incompatible": the
model definition changed and they were never refitted). The month's automatic fit (29 Nov) published recession and
drawdown, then lost its worker 18 minutes in — a backend restart — and its second attempt was lost 4 minutes later. Both
attempts spent, it ended "interrupted". Every automatic trigger after that (page reads, the daily schedule, startup)
used the same monthly key `native_fit:auto:<month>:<definition>`, and `jobs.submit` returns the job already under a
key — so nothing would have refitted them until December, despite the code's note that the daily schedule retries.
A full fit now takes 5–7 minutes a task (~35 minutes), long enough to span a restart.

**Change.** `engine._auto_fit_key`: when the automatic fit under the month's key was *interrupted*, the next automatic
trigger chains a new key off it (`…:after:<job id>`), up to `AUTO_FIT_RETRIES = 3` a month, and fits only the tasks not
already fresh. A *failed* fit (an error in the fit) is not retried automatically. `jobs.find_by_key` added. Once the
backend runs this code, the next read or the daily schedule refits the four stale tasks.

**Tested, not adopted — a learned ceiling on the recession recalibration.** Readings of 70%+ were followed by recession
about half the time. A third recalibration parameter (an upper asymptote, learned only from past forecasts) was scored
on the same rolling-origin record: 12 months Brier skill 0.323 → 0.328, log loss 0.368 → 0.358; 18 months 0.296 → 0.319;
but 6 months 0.260 → 0.237. The 70%+ readings were still followed by recession ~48% of the time — most of them are the
2022–24 inverted curve, one episode no calibration learned from earlier history can anticipate. Not consistent across
horizons; left out.

Tests: `api/tests/test_ml_native_fit.py` (+2: an interrupted fit is retried for unfinished tasks, a bounded number of
times; a failed fit is not). Seven `test_ml_lifecycle` / `test_ml_round3` tests fail only when run after the other ML
files, on the previous commit too (they pass alone) — test isolation, unrelated to this change.

## 70. ML fits — walk-forward origins in parallel, resumable attempts, a reproducible regime-switching model (2026-11-30)

**Why.** The four tasks refitted after §69 took 6–8.5 minutes each (yields 506 s, inflation 405 s, oil 357 s). A
full refit of all six is ~35 minutes, long enough to span a backend restart — which is how they went stale.

**Where the time goes** (one cold walk-forward, oil, 314 s): the tuned neural network 157 s and the factor network
114 s (86% between them), forest 20 s, boosting 7 s, logistic models <1 s — 42 yearly origins, each refitting every
model.

**Changes** (`api/ml/engine.py`):
- **Origins in parallel.** Each yearly origin uses only data before its own cutoff and is independent of the others,
  so `_fit_origin` runs them in a process pool (`ML_WALK_FORWARD_WORKERS`, default up to 8, leaving two cores) and the
  results are assembled in year order. Checked on the real oil task: every forecast of every model identical to the
  sequential run (max difference 0.0, same scores); 80–184 s vs 300–420 s on this machine depending on load.
- **Regime-switching made reproducible.** `regime_probabilities` used `search_reps=8`, which draws random starting
  values from numpy's global generator, unseeded — the same data gave different fits from run to run (in one run an
  origin failed with "Steady-state probabilities could not be constructed", in another with "SVD did not converge",
  falling back to the base rate). The search is now seeded for the fit and the caller's generator state restored.
  This found the first parallel mismatch; with it fixed, parallel and sequential agree exactly.
- **A job's later attempt resumes.** When a fit job's worker is lost and the job retries, tasks this job already
  published (still compatible and fresh) are skipped instead of refitted — on 29 Nov the second attempt began again
  from the first task.

The live refit after §69 completed (all six tasks fresh); the speed-up applies from the next restart.

Tests: `test_ml_engine.py` (+2: the regime-switching fit ignores and preserves the global random state; walk-forward
identical with 1 and 3 workers), `test_ml_native_fit.py` (+1: a later attempt skips tasks it already published).

## 71. ML — CPI base effects, two new forecasting tasks, the October 2025 data hole (2026-11-30)

Walk-forward skill vs the base rate (Brier skill; each yearly origin refitted on data known then, 1985/1990–2026):

**CPI inflation higher in 3 months — improved.** Whether y/y inflation rises over the next three months is largely
arithmetic: the latest monthly pace against the monthly changes about to leave the 12-month window. New inputs
`cpi_base` (log change of CPI over the months 9–11 before the latest — what drops out) and `cpi_mom3` (latest 3 months,
annualised). Logistic +0.005 → **+0.209**, factor model −0.004 → +0.203, model average +0.039 → +0.239; since 2013
the logistic −0.06 → +0.09. (A single "gap" input scored +0.15; core-CPI gap added nothing.)

**New task: Fed cut within 6 months** (`fed_cut_6m`: monthly average fed funds ≥20bp lower six months on). Inputs keep
the zero floor in view — `y2_ff_room` (2Y yield minus fed funds when negative and funds above 0.5%, else 0),
`cut_room` (log(1 + funds)), unemployment 6-month change, the excess bond premium. Logistic **+0.19** (AUROC 0.70),
positive in each era (1985–99 +0.20, 2000–12 +0.22, 2013– +0.14); random forest +0.31 (AUROC 0.81); network +0.21. A
plain set (2Y–funds, funds, unemployment) gave the logistic −0.29 — it could not see that cuts stop at zero. Four input
sets were compared before this one was fixed, so its record is not entirely unsearched; the live record will tell.

**New task: Industrial production lower in 6 months** (`indpro_down_6m`, FRED INDPRO as revised today): curve,
credit, payrolls, equities, sentiment, unemployment, oil. Logistic **+0.17** (AUROC 0.76); by era +0.17 / +0.34 /
+0.03 — weak since 2013.

**Tried, no gain — 10Y yield and oil** (still marked "not useful" on screen): policy-rate spread and its change,
bill-rate momentum, CPI gap (yields −0.046 → −0.047 to −0.049); oil 1-month change and distance from its 12-month
average (−0.014 → −0.015). Traded prices; no forecastable edge found in these inputs.

**October 2025 hole.** CPI and unemployment for October 2025 were never published (government shutdown). Every y/y or
6-month change spanning it was missing — the CPI task's latest forecast month had already slipped to September, and
from next month every CPI-based input would have. `features.fill_single_gaps` interpolates isolated one-month holes
inside a monthly FRED series (longer runs, e.g. 1977 sentiment, are left alone); used by the inputs and the targets.

**Also.** The saved-backtest key now includes the model-code fingerprint (`ml_bt7_…`), so a code change cannot reuse a
backtest built by the old code. The FRED input cache is rebuilt when an input has been added since it was written.
New tasks appear on the ML page; the factor-discovery campaigns keep their six tasks.

Tests: `api/tests/test_ml_new_inputs.py` (5: base effect window, floor-aware Fed input, task registration and horizons,
the 20bp cut target, single-gap filling).

## 72. ML fits — parallel workers sized to the machine (2026-11-30)

**What happened.** After §71's restart every task's backtest was cold. The fit's first two attempts were lost while
fitting the drawdown task (18:43–18:56): the job lease (45 s) is renewed from the API process, and with up to 8 worker
processes — each running multithreaded forests, boosting and BLAS — on a machine whose VM holds 8 GB and which was
already 4.5 GB into swap, the API stalled past the lease and recovery killed the fit. §69's retry then did its job: a
page read at 18:56 started a follow-up for the seven unfinished tasks only, which completed at 19:12. First readings:
CPI higher in 3 months 66%, Fed cut within 6 months 29%, industrial production lower in 6 months 26%; skills as in §71.

**Change.** `walk_forward_workers`: at most 4 workers, a quarter of the cores, and one per GB of memory available now
(keeping 1 GB); one when memory is short. Each worker is held to one thread inside (`inner_max_num_threads=1`), so n
workers use n cores. Measured on the oil walk-forward at the job's priority with the API running: 96 s vs 591 s
sequential, forecasts identical (max difference 0.0); the API's health check answered within 0.18 s throughout
(mean 0.05 s).

Note: published results carry a fingerprint of the ML source files, so the restart that loads this change refits
every task once (cold, ~15 minutes with these settings).

Tests: `test_ml_engine.py` (+1: worker count by memory, cores and the explicit setting).

## 73. ML fits — fingerprints taken when the code loads; a completed fit no longer blocks the month (2026-11-30)

**Found after §72's restart.** Six tasks were "incompatible" under every version of the code, and nothing would refit
them until December. Two causes:
1. *Fingerprint read late.* A published result carries a fingerprint of the model source, read from disk with
   `inspect.getsource` — lazily, when each task was published. `engine.py` was edited while the 19:00 fit ran, so the
   later tasks fingerprinted shifted lines of the new file. Now `_MODEL_SOURCES` is taken once when `engine.py` is
   imported (the file on disk is then the code loaded) and a fit job fingerprints all its tasks before fitting any.
2. *A completed job held the slot.* §69 chained a new automatic key only past an *interrupted* job; the month's chain
   ended at a *completed* one, so every trigger returned it. Now a completed job is chained past too when tasks it was
   meant to cover are still not fresh (same bound: 3 a month); once everything is fresh the slot is done.

Tests: `test_ml_native_fit.py` (+2: a completed fit with stale tasks does not block the month; a fit fingerprints every
task before fitting any).

## 74. Regime playbook — the new ML forecasts tested against the calls they sit beside (2026-11-30)

The playbook quotes an ML forecast beside a call only when the forecast has out-of-sample skill (`engine.evidence`).
The duration and commodity calls quoted the 10Y-yield and oil models, which have none, so nothing showed. The new
skilled forecasts (§71) were tested as signals for the calls they relate to, using their walk-forward probabilities
(each month's forecast from a model refitted only on earlier data), 3-month holding periods, 1990–2026:

| Signal (ML forecast) | Rule | Per quarter | Always long | By decade (90s / 00s / 10s / 20s) |
|---|---|---|---|---|
| Fed cut within 6 months | long 10Y duration when P(cut) above its running mean | −17 bp | +56 bp | −106 / +100 / −87 / +23 |
| CPI inflation higher in 3 months | long commodities (S&P GSCI) when P > 50%, else short | **+110 bp** | +67 bp | +173 / +242 / −30 / +242 (always long: +5 / +227 / −85 / +196) |
| Industrial production lower in 6 months | out of equities when P > 50% | +215 bp | +219 bp | +306 / +17 / +248 / +314 (always long: +359 / −59 / +248 / +368); t 4.5 vs 3.9 |

(10Y duration return ≈ −7 × yield change + carry over T-bills; overlapping windows, t-statistics scaled for the
overlap. The yields model as a duration signal: +0.6 bp a quarter.)

**Wired in** (`regime.ML_CALL_EVIDENCE`, `with_ml`):
- **Commodity call** quotes the CPI forecast and its measured value: better than always long in each decade since 1990.
- **Equity call** quotes the industrial-production forecast: about the same return with less exposure; it helped in
  the 2000s.
- **Key risks** gain "Fed path" with the cut probability, labelled as information and *not* a duration signal: predicting
  cuts did not time bonds — they are priced.

The calls themselves (the tilts) are unchanged; only the evidence beside them. Each line still appears only while its
forecast has out-of-sample skill.

Tests: `test_ml_new_inputs.py` (+1: a forecast without skill leaves the line unchanged; with skill it carries its
measured value).

## 75. Commodity call vs the ML CPI forecast — compared head to head; §74's claim corrected (2026-11-30)

After §74 the live playbook said "Underweight commodities (inflation pressure falling)" beside an ML forecast of a 66%
chance that CPI inflation rises — the two pointing opposite ways. The call's own signal (10Y breakevens and the S&P
GSCI over ~3 months, `calculate_inflation_direction`) was rebuilt month by month from 2003, when breakevens begin, and
compared with the ML rule and combinations, on the same 3-month S&P GSCI returns (month-end to month-end):

| Rule, 2003–2026 (274 months) | Per quarter | ~Sharpe | 2004–14 | 2015–26 | 2008 |
|---|---|---|---|---|---|
| Always long | +107 bp | 0.16 | +127 | +88 | −1546 |
| Existing call (overweight >0.55, underweight <0.45) | +125 bp | 0.20 | +248 | −1 | +1001 |
| ML CPI (long when P > 50%) | +106 bp | 0.16 | +184 | +26 | +1582 |
| Both, only when they agree | +103 bp | 0.21 | +207 | −5 | +1362 |
| Average of the two | +116 bp | 0.23 | +216 | +12 | +1291 |
| ML breaks the call's neutral band, else average | +129 bp | 0.24 | +225 | +29 | +1221 |

They agreed in 49% of months. Combinations were marginally better (Sharpe 0.20 → 0.24) — well within noise — so the
call is unchanged.

**Correction to §74.** "+43 bp a quarter over always long, better in each decade" holds for 1990–2026 (monthly
averages); since 2004 the ML rule is no better than always long. The playbook now says so
(`ML_CALL_EVIDENCE["commodity"]`), and when the forecast and the call disagree the line says "points the other way"
(`commodity_agreement`) instead of leaving the reader to notice.

Tests: `test_ml_new_inputs.py` (+1: agreement and disagreement wording).

## 76. DCF — voting on growth and margin across analyst panels (2026-11-30)

**Request.** Research what analysts are saying and vote to find the point the growth number should sit at; do the
same for other inputs.

**Voters found (free).** Yahoo's revenue consensus (LSEG panel, with analyst counts); Financial Modeling Prep's
analyst estimates (a different panel — MSFT 41 analysts against Yahoo's 49 — US listings on the free plan, revenue and
EBIT by fiscal year); Alpha Vantage's estimates turned out to be the *same* panel as Yahoo, to the dollar (ORCL
131,818,019,210 in both), so it adds no vote; Benzinga's company guidance is not in the key's plan. The company's own
revenue trend and Damodaran's industry margin are non-analyst checks.

**Voting** (`api/marketdata/votes.py`): one panel, one vote (identical quotes from two sources merge); a panel weighs
√analysts; with three or more votes an outlier more than 3 robust deviations (at least 1 point) from the median is set
aside and shown; the input is the weighted mean of the votes kept, reported with the median, spread, agreement grade
and every vote. Wired in `dcf._vote_growth` / `_vote_margin` (`VOTE_GROWTH`, `VOTE_MARGIN`):
- **Revenue growth**, year 1 and years 2–3: the panels vote (FMP rows matched by fiscal year-end date, with the same
  currency/basis check as Yahoo's). Where Yahoo has no estimates and FMP does, FMP now supplies them. The firm's revenue
  trend is shown beside the vote as a reference, not counted (below).
- **Target operating margin**, where the rules hold today's margin (not loss-making, not a cyclical peak — those keep
  their own rules): today's margin (weight 2), analysts' margin two years out (√analysts) and the 3-year median
  (weight 1). FMP's EBIT is not always reported operating income (Coca-Cola's: 41% against 30%), so the analysts' vote
  is their expected *change* applied to the reported margin.
- **Beta: not changed.** A large company's beta already averages two independent estimates (industry bottom-up and
  its own regression); for US stocks the own regression is Yahoo's, so there is no independent third voter.

**Measured on 30 US large caps** (DCF value against price — the reference the model was calibrated to, not truth):

| Setting | Median value/price − 1 | Median absolute gap |
|---|---|---|
| Voting off | −4.8% | 21.9% |
| Growth votes with the revenue trend as a voter | −7.9% | 21.9% |
| Growth votes, trend as reference only (adopted) | −4.8% | 21.9% |
| + margin votes (adopted) | −4.8% | **20.4%** |

As a voter the trend pulled growth toward the past wherever one panel covered the stock (Texas Instruments 17.7% →
14.4%, UPS 3.4% → 2.1%) without narrowing gaps, so it is shown, not counted. The two panels agree closely on these
names (MSFT 19.3% vs 19.2%), so growth voting mainly adds coverage and a visible check. Margin votes narrowed the gap
on balance (Microsoft, Alphabet closer) but move some names a lot — Meta +34% → +67%, analysts expecting its margin to
rise from 33% to 41%; ABBV +2% → +20% — the votes are listed in the margin source line on the DCF screen.

Tests: `api/tests/test_dcf_votes.py` (6: weights, one panel one vote, outliers, small disagreements, no votes, FMP's
margin on the reported basis); all 147 DCF tests pass.

## 77. DCF — street view: analysts' price targets voted across panels, beside the model (2026-11-30)

The DCF screen showed one analyst target (Yahoo's mean, inside the price-path panel). Now a **Street view** line sits
under the valuation (`votes.street_view`, response field `street`, `StreetView.tsx`):
- **Target vote**: Yahoo's mean target (weight √analysts) and, for US listings, FMP's average of the targets set in the
  last quarter (when at least five; its all-time consensus otherwise) — the same voting rules as §76.
- **Range** (lowest and highest target across panels), Yahoo's rating and score (1 strong buy – 5 sell), FMP's
  buy/hold/sell counts and the latest rating changes.
- **Where the model sits**: its value against the voted target, and whether it is below, within or above the range.

Free sources only: Benzinga's analyst-actions feed and FMP's per-analyst target news are not in the plans held; FMP's
free plan is US-only, so other listings have Yahoo's panel alone. FMP's analyst view costs four requests per symbol
(cached 6 hours) against the daily budget of 230.

Live examples: MSFT — price 487, model 545, voted target 632 (Yahoo 636, 54 analysts; FMP last quarter 628, 39
targets), model 14% below the target but within the 440–870 range, 68 buy / 15 hold / 0 sell. KO — model 68 against
a target of 100 (below the lowest target). SAP.DE — model 139 against 244 (Yahoo only).

Targets are 12-month views and the DCF is intrinsic value — the line is context, not a check of either.

Tests: `test_dcf_votes.py` (+2: the target vote, range, rating mix and model position; Yahoo alone);
`StreetView.test.tsx` (1).

Fix (same day): the agreement grade and outlier floor were absolute (2 / 5 points, 1 point), right for growth rates and
margins but not prices — MSFT's two targets 636 and 628 (1.3% apart) were graded "weak". `tally(relative=True)`
measures differences as a share of the median for the street view (+1 test).

## 78. ML — S&P drawdown forecast: five candidate inputs tested, none adopted (2026-11-30)

The weakest skilled task (S&P 500 falls 10%+ within 6 months, logistic +0.05) was tested with inputs the literature
suggests: VIX (monthly average, from 1990), Shiller CAPE (log), 12-month momentum and distance from the 52-week high,
the near-term forward spread, and VIX + CAPE + forward spread together. Walk-forward as in §71; because VIX starts in
1990 (first origin 2002), every variant was scored on the 290 months they share (2002-01 – 2026-05, 25% positive),
against the same expanding base rate:

| Inputs added | Logistic (served) | Forest | Model average |
|---|---|---|---|
| none (today) | **+0.186** (AUROC 0.65) | +0.078 | **+0.159** |
| VIX | −0.014 | +0.137 | +0.119 |
| CAPE | +0.133 | +0.088 | +0.122 |
| 12m momentum, distance from high | +0.169 | +0.087 | +0.143 |
| near-term forward spread | +0.169 | +0.080 | +0.137 |
| VIX, CAPE, forward spread | +0.001 | +0.132 | +0.127 |

On its own (shorter, later) period VIX looked like a large gain (forest +0.20) — a different period and base rate, not
a like-for-like comparison. On common months only the forest gains from VIX; the served logistic model and the average
get worse. Inputs unchanged. Drawdowns stay hard to rank (AUROC ≤ 0.65 for every variant).

## 79. Macro model × ML — blending the ML forecasts into the regime probabilities: tested, not adopted (2026-11-30)

Idea: feed the skilled ML forecasts into the macro model's regime axes — P(inflation rising) blended with the ML
"CPI higher in 3 months" (+0.21), P(growth rising) with 1 − "industrial production lower in 6 months" (+0.17) — using
the ML models' walk-forward probabilities (each issued with data before its month, so no look-ahead), US model, 381
monthly decisions:

| Variant | Growth skill (vs persistence) | Inflation skill (vs persistence) | Top-regime hit | Tactical Sharpe |
|---|---|---|---|---|
| Macro model alone (today) | **0.337** (+0.137) | **0.417** (+0.080) | 59% | 0.62 |
| Blend both axes, 50/50 | 0.152 (−0.105) | 0.298 (−0.107) | 50% | 0.57 |
| Inflation axis only | 0.337 | 0.298 (−0.107) | 59% | 0.57 |
| Growth axis only | 0.152 (−0.105) | 0.417 | 51% | 0.63 |
| Both, log-odds average | 0.069 (−0.213) | 0.287 (−0.125) | 50% | 0.58 |

The two answer different questions: the macro model forecasts its own growth and inflation factors' direction next
month — mostly persistence plus a little — while the ML tasks forecast CPI and industrial production over 3–6 months.
Blending dilutes the first with the second; regime skill drops on every axis and the tactical portfolio does no
better (the growth-only 0.63 is within noise of 0.62). The ML forecasts stay where §74 put them — beside the
playbook's calls.

## 80. Test isolation — eight order-dependent failures fixed; a stale-label bug they were hiding (2026-11-30)

Every full backend run reported eight failures that passed alone (seven `test_ml_lifecycle` / `test_ml_round3` tests
and `test_telemetry_keeps_stages_without_symbols_or_query_data`), so a real regression could hide among them.

**ML tests.** Narrowed to one predecessor, `test_ml_campaigns_retraining.py`. `factor_shadow` bound
`research_inputs.targets` at import (`from … import targets as _targets`); a test in that file replaces
`research_inputs.targets` with a stub, and when `factor_shadow` was first imported while the stub was in place it kept
the stub for the rest of the process — later shadow-scoring tests got its canned labels and their own lookups never ran.
`factor_shadow` now looks the function up at call time.

**A production bug found on the way.** `research_inputs._labels` — the observed labels for shadow scoring and factor
research — read fixed names `ri_ml_bt4_<task>` / `ri_ml_bt3_<task>`. The engine stopped writing those in early
November (its backtest keys now carry the model fingerprint), so every lookup since returned labels frozen on 4 Nov
(CPI task: last labelled month 2026-06); outcomes maturing later were not collected, and the new tasks had no saved
labels at all. It now reads the walk-forward behind the currently published result (`backtest_key`, refitted monthly),
else the task's own target — CPI labels now run to 2026-07 and will stay current.

**Telemetry test.** The route store caps itself at 256 routes and files later ones under OTHER (intended: bounded
memory); after the rest of the suite had used the slots the test's route was not listed under its own name. The test
now starts from an empty route table.

Full backend suite after the fixes: 2748 passed, 0 failed (31 skipped).

Tests: `api/tests/test_ml_label_source.py` (3: targets looked up at call time; never the retired fixed-name files;
labels from the published result's backtest).

## 81. Frozen-data audit — every cache read checked against what is still written (2026-11-30)

§80 found research labels silently frozen for four weeks (a cache read by a name nothing writes any more). That class
of bug raises no error, so every cache read was audited:

- **Bare fixed-name reads** (no age limit, used as a primary source): `research_inputs.features` (curve, payrolls, EBP,
  Baa, ML FRED and market features), `ri_ml_panel`, `ri_ml_context`, `ri_ml_text`, `ri_ml_extended`,
  `model_asset_prices_v2`, `monthly_panel` — every file was refreshed today. Fine.
- **Age-limited reads** (`_cached(…, ttl)`, FRED series with a 1-hour TTL): refetch when old; an older file is only a
  fallback after a failed fetch. The 107 FRED series files over a week old are request variants nobody has asked for
  lately, not frozen inputs.
- **Superseded versions** (`ri_ml_bt`, `bt6`, `deep_v1`–`v4`, older section caches) and two orphaned files
  (`portwatch_chokepoints_1100.json`, `worldmap_slow_v2.json`): nothing reads them; left in place (deletion is the
  user's call).
- **Found frozen: the satellite vessel-presence layer** (Global Fishing Watch). It rebuilds every 20 hours, but its
  snapshot was for 30 Oct, built 3 Nov. Global Fishing Watch has paused the feature upstream (HTTP 404: "temporarily
  unavailable because of infrastructure constraints and an upstream data dependency issue"); each refused rebuild left
  the status "ready (from disk)" and logged nothing, while the ship map kept serving the month-old layer. Now a refused
  refresh records the provider's reason ("refresh failed — …"), logs a warning and keeps the dated snapshot; the
  satellite block carries `age_days` and `stale` (more than 7 days behind), and the ship map shows "(31 days old — not
  refreshing)" in amber.

Tests: `api/tests/test_presence_staleness.py` (2: age and threshold; a refused refresh keeps the snapshot and reports
the provider's reason).

## 82. Month roll-over (1 Dec) — the monthly ML fit was killed by the Mac's sleep; fixed (2026-12-01)

**Checked on the first of the month.**
- *ML monthly refit.* The 07:00 scheduled fit was "interrupted — worker lost after 2 attempts" with no restart. The
  backend log has ~1,000-second gaps all night and the power log shows the Mac in sleep with dark wakes every 15–18
  minutes: the fit started at 07:08 during one, the machine slept again, and at the next wake the job supervisor
  ran `recover()` first — every lease had lapsed by the wall clock, so it killed its own suspended, healthy worker —
  twice. §69's retry restarted it at the 09:44 restart for the unfinished tasks; it completed at 09:59 (8 tasks,
  88–141 s each, nothing lost). Forecasts are unchanged from November (no new monthly data yet).
- *Macro model*: still on October data (November's month-end data not in yet) — expected.
- *Compliance calendar*: unchanged — liquidity stress test overdue (none recorded), four ethics reports due; nothing
  new falls due on 1 December.

**Fix** (`jobs.Supervisor.tick`): renew the lease of each live child this supervisor owns *before* recovering
expired leases. A worker suspended by sleep survives; one that has really died is still caught by `_watch`; the
invariant that only the supervisor (never the worker) extends a lease is kept.

Tests: `test_ml_jobs.py` (+1: a 15-minute lapse of the lease does not kill the supervisor's own live worker).

## 83. Scheduled jobs survive the Mac's sleep — grace windows per job (2026-12-01)

**Found.** Overnight the Mac sleeps and wakes for a moment every 15–18 minutes. The scheduler's default grace for a
missed run is 10 minutes, so a daily job whose time fell during sleep was usually skipped for the whole day. Missed in
the last week alone: stock-split application (06:05) on 27, 29, 30 Nov and 1 Dec; fund reconciliation (06:30);
the sanctions-list refresh (05:40); the post-close refresh, stock ideas, valuation shadow, auto-book and macro-trader
paper runs (21:15–22:35); the morning ML shadow scoring and retrain checks. Interval jobs (every 15 or 60 minutes)
just run at their next slot and are unaffected.

**Change** (`api/main.py`): every calendar job now declares its own window — morning data jobs (`MORNING_GRACE`, 12
hours), post-close jobs until 23:55 UTC (`_grace_to_midnight`: still the same trading day's close and date — London is
on UTC in winter), monthly jobs 3 days (`MONTHLY_GRACE`). Jobs that already had suitable windows (backup, ML monthly
fit, recession challenger, ops audit, data top-ups, monthly packs) keep them. A guard test fails if a calendar job is
added without one.

Tests: `api/tests/test_scheduler_grace.py` (2: every calendar job declares a window; post-close windows end before
midnight UTC). The app-loading test files pass (135).

## 84. Frontend — full check (2026-12-01)

Full frontend run after this round's screen changes (nowcast, ML page, DCF street view, ship map): type check clean;
unit tests 1,058 passed in 195 files (2 skipped). The project's lint script (`npm run lint`: whole folder, zero
warnings) failed on three files it could not parse — the Playwright end-to-end tests (`e2e/global-setup.ts`,
`e2e/smoke.e2e.ts`) and `playwright.config.ts` — because the lint TypeScript project (`tsconfig.eslint.json`) did not
include them. Added; they lint clean and `npm run lint` now passes. The build's own type check is unchanged.

End-to-end smoke (Playwright, isolated copy on its own ports with a generated test account): first run 47 passed,
1 failed (factsheet, both attempts), 2 flaky (capital accounts, trade errors) — all on the "no uncaught error" check:
"Failed to read the 'sessionStorage' property … sandboxed". The test restores the sign-in with an init script, which
Playwright runs in every frame, including the factsheet preview — a `sandbox=""` iframe (correctly: no scripts, no
storage). The script now runs in the top-level page only. Second and third runs: the three 3/3, then all 50 passed
with no retries.

## 85. DCF by sector — cost of debt from a synthetic rating (2026-12-01)

**Sector check** (63 US large caps; DCF value against price and against Yahoo's mean analyst target): overall median
−6% against price, −16% against targets, but sectors sit far apart — Communication +60% (telecoms +118% to +159%),
Health +22%, Staples −22%, Consumer discretionary −20%, Utilities −32%, Materials −48% (n=4). The causes differ:
- **Telecoms** (Comcast, Verizon, AT&T): discount rates of 5.4–5.7%. Part of it was the **cost of debt**: interest
  paid ÷ debt is the coupon on old bonds (Verizon 4.6%, AT&T 4.7%), which hit the risk-free floor — every company
  was borrowing at the risk-free rate in the model, however indebted. The rest is their low bottom-up betas.
- **Utilities**: heavy capex at returns (4–5.7%) at or below their cost of capital; the cash-flow model reads ten years
  of that as value destroyed. Utilities already show the **dividend model** by default; it scatters too (−50% to
  +14%) — no clean signal; left.
- **Staples and retail** (KO, CL, HD −31%): high returns fading to 13–23% on new investment, 4% terminal growth.
  A judgement about how long franchises keep their returns, not a defect; left.

**Change** (`KD_METHOD = "synthetic_rating"`, `dcf._synthetic_cost_of_debt`, `damodaran.synthetic_rating`):
pre-tax cost of debt = risk-free + the default spread of the rating the firm's interest coverage (EBIT ÷ interest)
implies — Damodaran's synthetic rating, from his `ratings.xls` (large-firm table above $5bn, smaller-firm table
below; January 2026 spreads AAA +0.40% … A− +0.89% … BBB +1.11% … D +19%; a built-in copy if the file can't be read),
capped at risk-free + 6% as before. Coverage uses normalised operating profit when the margin rules replaced a one-off
year (Air Products: 0.2% trailing margin after a charge would have rated it B; normalised it is AAA). The rating and
spread appear in the cost-of-debt source line. `KD_METHOD = "historical"` restores interest ÷ debt.

**Measured** (same 63 names; utilities excluded from the overall figures since the dividend model is their default):

| | Median value/price | Median absolute gap | Mean absolute gap | Telecoms mean gap |
|---|---|---|---|---|
| Interest ÷ debt (before) | −5.3% | 29.4% | 38.8% | 136% |
| Synthetic rating (adopted) | −5.5% | 29.4% | **37.2%** | **102%** |

Verizon +118% → +85%, AT&T +130% → +90%, Comcast +159% → +131%, Oracle +137% → +120%; Microsoft +7% (AAA, coverage 51×).
The utilities' cash-flow values fall further (Duke −12% → −27%) — not their default model.

Tests: `api/tests/test_synthetic_rating.py` (3: rating and spread by firm size; risk-free + spread with the cap; a
one-off year rated on normalised profit); all 153 DCF tests pass.

## 86. DCF — terminal growth as a target or a ceiling: tested, left as is (2026-12-01)

After §85 Verizon still sat 85% above price. Its revenue growth path rises from 1.9% (consensus) to 4.0% over the ten
years (AT&T from 0% to 4%): growth fades *toward* the long-run rate, so the US's 4% nominal growth acts as a target —
a slow grower is credited with an acceleration nobody forecasts. Tested: 4% stays the ceiling, but a firm expected to
grow more slowly is held at its own years-2–3 growth (never below long-run inflation, 2.3% for the dollar).

| Rule (59 non-utility US large caps) | Median value/price | Median gap | Mean gap |
|---|---|---|---|
| Fade up to 4% (current) | −5.5% | 29.4% | 37.1% |
| 4% a ceiling; slow growers held | −7.5% | 29.8% | **34.0%** |

Names the model overvalues come closer (Comcast +131% → +88%, Verizon +85% → +48%, AT&T +90% → +59%, Bristol-Myers
+117% → +61%, Pfizer +28% → +6%, Honeywell +24% → +4%); names it already undervalues go further (Colgate −32% → −49%,
McDonald's +7% → −23%, Lowe's −5% → −25%, Home Depot −32% → −40%). The market pays staples and large retailers for
long-run growth beyond the near-term consensus and does not pay telecoms or big pharma for it — a judgement about
pricing power one rule can't make. Left as is; the user's call.

## 87. DCF — the economy's growth rate is a ceiling, not a target (adopted, user's choice) (2026-12-01)

The user chose the §86 ceiling rule. `dcf.fcff_terminal_growth` (switch `TERMINAL_CEILING_FOR_SLOW_GROWERS`): the
cash-flow model's perpetual growth is the economy's long-run nominal rate (`default_terminal_growth`, 4% for the
dollar) unless the firm's consensus growth for years 2–3 is lower — then that growth, never below the currency's
long-run inflation (`LT_INFLATION`, 2.3% for the dollar). Where a firm has no forecast at all, and in the dividend
model, the economy's rate is used as before. The Excel export and the market-implied solvers read the terminal growth
the valuation decides, so they follow.

Live: Verizon terminal 2.3% (was 4.0%), value +48% against price (+85%); Coca-Cola 3.69%, −35% (−32%); Microsoft
unchanged at 4.0%, +7%. Across 59 US large caps the mean gap to price falls from 37.1% to 34.0% (median 29.4% →
29.8%) — see §86 for which names move which way.

Tests: `api/tests/test_terminal_ceiling.py` (2: slow growers held at their growth or inflation, fast ones still fade
to the ceiling; the switch); all DCF tests pass.

## 88. DCF — moat-aware three-stage vs two-stage: tested, two-stage stays the default (2026-12-01)

After §87 staples sat further below price (Coca-Cola −35%, Colgate −49%). The selectable three-stage method lets a firm
that has persistently out-earned its cost of capital keep doing so for a moat-length fade (wide 20 years, narrow 10)
before converging. Same 59 US large caps:

| Method | Median value/price | Median gap | Mean gap | Staples | Communication | Health |
|---|---|---|---|---|---|---|
| Two-stage (default) | −7.5% | 29.8% | **34.0%** | −32% | +48% | +10% |
| Three-stage with moat | −9.6% | 30.0% | 37.6% | −35% | +61% | −5% |

Worse overall and no help to staples. The moat test is generous: 41 of the 59 rate "wide", including Verizon, AT&T
and Comcast, because ROIC excludes goodwill and so flatters acquisitive firms — long fades go to the wrong companies.
Not adopted. Coca-Cola's price implies perpetual growth of about 4.3% at its 6.7% cost of capital — above the
economy's 4% ceiling: a pricing-power premium a general rule should not hand out. Follow-up if the three-stage method
is to be used: a stricter moat test (ROIC including goodwill, or a higher bar) before it is trusted.

## 89. DCF — moat test counts goodwill too (user's request after §88) (2026-12-01)

The moat rating measured returns on capital excluding goodwill — right for the underlying business (Morningstar's
practice), but it ignores advantages paid away in acquisitions: 41 of 59 US large caps rated wide. With goodwill
counted (`_roic_history(include_goodwill=True)`, `roic_history_with_goodwill`), the separation is clear — Verizon +3.6
points over its cost of capital, AT&T +2.3, Comcast +3.8, Linde +2.2, against Coca-Cola +13, Procter & Gamble +15,
McDonald's +22, Microsoft +27. Now (`moat`): wide also needs a median spread of at least 5 points with goodwill
(`MOAT_WIDE_WITH_GOODWILL`), else narrow; narrow needs a positive spread with goodwill, else none. The basis line says
when goodwill decided it. Ratings over the 59: wide 37, narrow 14, none 8.

Re-tested the three-stage method with the stricter test: still worse than two-stage (mean gap 37.0% vs 34.0%; Coca-Cola
−38% vs −35%). Two reasons, neither the moat test: after the fade, three-stage has new investment earn only the cost of
capital forever (two-stage keeps a return above it, so it values franchises higher), and its fade starts from returns
excluding goodwill, which still flatters AT&T as a narrow moat (+71%). Two-stage stays the default; the moat rating is
used only by the three-stage method.

Tests: `api/tests/test_moat_goodwill.py` (3); all DCF tests pass (158).

## 90. Regression pass after §82–89 — two kinds of test fragility fixed (2026-12-01)

Full backend suite: 4 failed, 2,754 passed (34 skipped); PyTorch group 68 passed; frontend unit tests 1,058 passed.
None of the four failures was in this round's changes:
- `test_ml_platform_upgrades::test_retry_resumes_and_duplicate_trials_are_skipped` — a calendar time bomb. Factor
  discovery deliberately rotates its batch order by a hash of the month and the factor name; the test hard-coded
  November's order (`['a', 'b']`) and failed from 1 December (`['b', 'a']`). It now compares the set.
- Three Docker sandbox tests (`test_sandbox_docker` ×2, `test_quant_sandbox_deadline` ×1) — Docker was up when the
  tests were collected (their skip check runs at import) and gone when they ran ("process sandbox (Docker is not
  running)", "the container never started"): Docker Desktop pauses itself when idle and the Mac sleeps. A fixture now
  re-checks Docker right before each live test and skips with that reason instead of failing. (Not re-run live:
  Docker is stopped now.)

## 91. Time-bomb sweep — tests that fail once a fixed date passes (2026-12-01)

§90's test broke when the month turned. To find others, the backend suite was run with the clock moved ahead, using a
diagnostic pytest plugin (kept outside the repo) that swaps `date` / `datetime` in the platform's own modules for
subclasses running N days ahead (a global swap crashes pandas' compiled code). 120 days ahead: 26 failures. Each was
classified by re-running with a zero-day shift and by reading where its "now" comes from:

**Real — fixed** (the test asserted against a fixed date the calendar overtakes):
- `test_breaches::test_assess_notify_close` — flags read the real "today": the remediation due 2026-12-15 shows
  overdue from 16 Dec, and the late-assessment check used a fixed 20 Dec that a breach recorded "now" overtakes
  (~12 Dec). Flag checks now use a fixed day or a date relative to the recording.
- `test_holdings_calendar::test_earnings_move_picks_the_expiries_around_the_report` — option expiries hard-coded;
  expiries already past are skipped, so it broke on **4 Dec 2026**. Dates now relative to today.
- `test_trade_errors::test_routes` — an error dated 2026-11-20 counted in "this year"; it would drop out on
  **1 Jan 2027**. The error is now dated today.

**Artefacts of the diagnostic, not defects** (left as they are): tests that read the real clock once at import
(`TODAY = date.today()`, `NOW = datetime.now()` — earnings preview, ML serving and promotion, fund separation), or
compare with a clock the plugin can't move (the JWT library in session expiry, file modification times for the saved
recession ensemble, pandas timestamps), four Quant Lab corpus tests that fail even with a zero shift, and the breach
suggestion window at 400 days (`date.today()` reads `time.time()`, which was also shifted — double).

All three files pass today, 120 and 400 days ahead.

## 92. DCF street view — analysts' estimate revisions (2026-12-01)

Which way analysts are moving their forecasts is among the better-documented signals in equity research (revisions
momentum), often more telling than the forecast's level. Yahoo publishes it free for US and non-US listings: the EPS
consensus now against 7/30/60/90 days ago, and how many analysts revised up or down. `votes.revisions` adds to the
street view, for this fiscal year and next: the consensus change over 30 and 90 days, the breadth of revisions over 30
days ((up − down) ÷ (up + down)), and a direction — **rising** when next year's consensus is up ≥1% over 90 days with
breadth ≥0.2, **falling** in the mirror case, else **stable**. Shown in green / red on the DCF screen.

Live: Microsoft rising (next-year EPS +2.9% over 90 days; 25 analysts up, 3 down in 30 days); SAP rising, marginally
(+1.0%; 14 up, 5 down); Coca-Cola stable (+0.2%; 10 up, 12 down).

Tests: `test_dcf_votes.py` (+1: rising, falling, split analysts read as stable, no data); `StreetView.test.tsx`.

## 93. A prospective record of estimate revisions (2026-12-01)

§92 shows which way analysts are revising, but there is no history to test whether that predicts returns for these
stocks — Yahoo publishes only today's revisions and no free source archives them. Following the platform's pattern for
such gaps (the valuation shadow capture), `api/marketdata/revisions_record.py` starts the record now:
- **collect** — weekdays at 22:25 UTC (after the US close, catch-up window to 23:55): for each symbol in the universe
  (`REVISIONS_UNIVERSE`, default the 63 US large caps of §85), one row with the revision direction, next year's EPS
  consensus and its 30/90-day changes, the breadth of revisions and the closing price
  (`data/processed/revisions_record.sqlite`, one row per day and symbol; a symbol already recorded that day is not
  fetched again).
- **score** — for each capture day whose 91-day forward return has matured, the average return of rising and of
  falling names against that day's universe median; shown once 20 such days exist (first possible around April 2027).
  `GET /api/v1/mkt/revisions/record` reports the history collected and, later, the comparison.

Tests: `api/tests/test_revisions_record.py` (2: one row per symbol per day, failures skipped; scoring waits for
matured returns, then compares with the median). The scheduler grace guard covers the new job.

## 94. DCF screen speed — the street view cached and fetched alongside the valuation (2026-12-01)

Timing after §76–93 added analyst data: uncached DCF requests 6–18 s, repeats 2.7 s. In a fresh process the inputs
step takes ~3.7 s across a dozen sequential fetches of 0.25–1.4 s each (Yahoo, rate-limited; SEC filings; FMP; the
risk-free rate; Damodaran tables; statement history) and the valuation arithmetic is instant. Parallelising the inputs
would be an invasive refactor of ordered code; left. The street view (Yahoo targets and ratings, FMP's analyst view,
estimate revisions) ran last, after everything else, and was never cached.

Change: `votes.street_raw` caches the street view's raw data for 15 minutes (`STREET_TTL`, core cache: on disk,
served while it refreshes), `street_view` computes from it, and the DCF route starts that fetch as soon as the request
arrives, alongside the valuation. Measured on the same warmed stock (ADP, three requests each): 1.59–1.66 s on the
old code, 0.98–1.08 s on the new (−37%).

## 95. DCF inputs — one shared yfinance Ticker per symbol: tested, no gain, reverted (2026-12-01)

Counting the network calls of one `inputs()` (3M): Yahoo's statements endpoint 5 times plus 4 revenue lookups, the
company summary and quote twice each — every helper builds its own `yf.Ticker`. A shared Ticker per symbol (10-minute
memo) gave identical inputs but no speed-up (3M 3.17 s vs 3.03 s): yfinance refetches statements per property even
within one Ticker, so the repeats aren't avoided this way. Reverted — not worth the extra code. (The first version
also deadlocked: a text replacement rewrote the helper's own `yf.Ticker` line into a call to itself under its lock;
caught with a watchdog stack dump before anything was committed.) First-request time stays dominated by sequential
fetching; §94's caching of the street view is the gain kept.

## 96. Non-US DCFs after a restart — government curves kept on disk (2026-12-01)

A euro-listed DCF (ASML) took 11.4 s cold against ~3 s for a US one. 7.4 s of it was the risk-free rate: for a
non-dollar currency `dcf.risk_free` reads the 10-year from `curves()`, which builds every issuer's curve (US,
Bundesbank, ECB ~6.9 s, Bank of England, Japan, …). It is cached three hours in memory, but `gc:` was not among the
cache keys kept on disk (`core.PERSIST_PREFIXES`), so after every restart — and the server restarts often — the first
non-US DCF (and the government-curves screen) waited for the full rebuild. Added `gc:` (and `street:`): a restart now
serves the saved curves at once, marked stale, and refreshes behind. Measured: a fresh process built ASML's inputs in
3.2 s with the saved curves, against 7.3 s without.

Correction to §94: it said the street-view cache was kept on disk; `street:` was not a persisted prefix until now.

## 97. Responsiveness during startup — measured, no change (2026-12-01)

After §96's restart the first DCF (Siemens) took 29 s; later ones 2.2–2.5 s. To see whether startup work blocks the
server's event loop (which would stall every request, not just one), the isolated server was started while its health
endpoint was probed every 0.5 s: 186 healthy answers, one slow (3.5 s, the very first), none other over 1 s. The loop is
not blocked. The slow first valuation is contention — cold caches (Damodaran spreadsheets parsed, SEC filings loaded)
while the warm-up jobs compete for CPU and network — not a defect. No change.

## 98. ML — the 10-year yield task: why it has no skill, tested fixes, none adopted (2026-12-01)

`yields_up_3m` (is the 10Y yield higher in 3 months?) is the weakest task: champion AUROC 0.435 out of sample, skill
−4.6% against the base rate, below 0.5 in every era. The playbook already leaves it out (an ML line is quoted only when
the served model has positive skill), so nothing misleading reached the desk, but the ML page showed a bare 48%.

Each input's ranking power (raw AUROC, input value as the score) by era, 10Y target:

| Input | 1977–84 | 1985–99 | 2000–12 | 2013–26 |
|---|---|---|---|---|
| 2Y − fed funds | 0.36 | 0.45 | 0.48 | 0.49 |
| 10Y–3M slope | 0.38 | 0.49 | 0.50 | 0.44 |
| Near-term forward spread | 0.34 | 0.46 | 0.49 | 0.48 |
| 10Y 3-month change | 0.53 | 0.51 | 0.35 | 0.46 |
| CPI 3-month change | 0.45 | 0.52 | 0.36 | 0.48 |

After 1985 nothing ranks the 10Y's 3-month direction usefully; the strong relationships are the Volcker years' and run
the other way, so a fit on the full history learns them. Momentum's hit rate swings by decade (36% in the 2000s, 52–56%
in others) — no stable reversal either. Tested in a walk-forward logistic model (expanding window, labels known before
each test year, scored 1995–2026): post-1985 training only, a 15-year rolling window, and adding 2Y − fed funds and the
near-term forward spread. None beat the base rate in all three decades; the best overall was +1% Brier skill
(10Y − fed funds alone), within noise.

The 2-year yield is different: the market's own policy pricing has become informative (2Y − fed funds 0.44 → 0.48 →
0.59 → 0.66 by era; slope 0.67 since 2013) — but the relationship strengthened over time, so walk-forward fits trained
on earlier years got its sign wrong and still scored below 0.5. Not added as a task; the `fed_cut_6m` task already
covers the front end with skill (+19%).

Changes: the task carries a note saying this and to read its probability as a coin flip; its "used for" says it is
quoted in the duration call only while it shows skill. The text lives in `api/ml/task_text.py` and is applied when
results are served (`engine.cached`, `engine.summary`). It first went into `tasks.py` — but `native_results` hashes
that whole file into each result's compatibility key, so the edit made all eight published results "incompatible"
(unserved until refitted), seen right after the restart. `tasks.py` was restored byte for byte and all eight read fresh
again; descriptive text now sits outside the hashed files, and a test guards that.

Tests: `api/tests/test_ml_task_notes.py` (2); ML engine and label tests pass (17).

## 99. ML — oil inputs tested (none adopted); a new task: housing starts lower in 6 months (2026-12-01)

**Oil (`oil_up_3m`, skill −1%).** The same walk-forward test as §98 (logistic, expanding window, scored 1995–2026) on
new free inputs: Kilian's global real activity index (FRED IGREA, level and 6-month change), the 12- and 1-month oil
change, the real oil price against its 5-year average, industrial production, and US commercial crude stocks against
their 5-year seasonal norm (EIA weekly, 1982–). Only the 6-month change in IGREA ranked above 0.5 in all three decades
(0.52 / 0.63 / 0.61) for +1% Brier skill overall, negative in 2005–14; and IGREA is heavily revised (corrected in 2018),
so its history is not what was known at the time. Inventories helped in 2005–14 only. Not adopted; oil stays a no-skill
task, quoted nowhere.

**New task `housing_down_6m`** — will the 3-month average of housing starts (FRED HOUST) be lower in six months?
Theory: mortgage rates drive both permits and starts. Single inputs, by era since 1985 (AUROC):

| Input | 1985–99 | 2000–12 | 2013–26 | Brier skill |
|---|---|---|---|---|
| 30Y mortgage rate, 6-month change | 0.62 | 0.62 | 0.67 | +6.5% |
| Mortgage rate against 3-year average | 0.48 | 0.77 | 0.62 | +0.8% |
| 10Y–3M slope | 0.56 | 0.68 | 0.54 | +0.6% |
| Permits against starts | 0.41 | 0.28 | 0.48 | −1.6% |

Inputs: `mort_d6`, `mort_gap` (new, FRED MORTGAGE30US monthly average, one month's publication lag), `ts`, `sent_d6`;
`known_after=8`. The engine's full walk-forward (all models, ~2 minutes): champion AUROC 0.62, skill **+9.1%** against the
base rate (+15.5% / +8.7% / +2.9% by era), the factor network +12%. Today: 54% that starts are lower in six months
(mortgage rates up over six months, coefficient +0.79). It appears on the ML page and, while it keeps skill, in the
playbook's key risks ("Housing — ML: …").

Cost: `tasks.py` and `features.py` are part of every result's compatibility key, so after the next restart all nine
tasks refit (about 2 minutes a task) before they are served again.

Tests: `test_ml_new_inputs.py` (+2: the 3-month-average target, the mortgage inputs; registration covers the new task);
ML, playbook and dashboard tests pass (124); frontend ML tests (102) and type check pass.

## 100. A cache dated March 2027 — market inputs empty since the time-bomb sweep (2026-12-01)

The refit after §99 published only two tasks; the other seven reported "inputs unavailable: spx6, usd6". The cached
market inputs (`fred_cache/ri_ml_market.json`) held empty series stamped 31 March 2027: the §91 sweep ran the suite
under a shifted clock, a build in that run cached an empty result with the shifted time, and a stamp in the future
reads as fresh forever. The earlier fits that day had run before it, so forecasts were still served — until the next
refit. A scan of every JSON cache under `data/` found no other future stamp.

Fixes: `macro_inputs._disk_load` treats a stamp more than 5 minutes ahead as expired (still usable as a stale
fallback); `features._build_market` drops empty series and raises when nothing could be built, so a failed Yahoo fetch
keeps the last good copy instead of caching nothing. The cache was rebuilt (S&P from 1927, dollar from 1971), the
backend restarted and all nine tasks refitted and served (fresh): recession 7.9%, S&P fall 24%, CPI up 66%,
unemployment up 21.5%, Fed cut 29%, industrial production down 26%, housing starts down 54%; yields and oil without
skill, so not quoted.

Tests: `test_ml_new_inputs.py` (+2). Lesson for the clock-shift plugin: it must not write shared caches — run it
against a temporary data directory.

## 101. ML — three candidates screened, none adopted; the screen becomes a tool (2026-12-01)

Same walk-forward protocol as §98–99 (logistic, expanding window, answers known before each test year; Brier skill
against the training base rate; eras 1985–99 / 2000–12 / 2013–26).

| Candidate | Best set | Overall AUROC / skill | Every era positive? | Verdict |
|---|---|---|---|---|
| New task: Baa–10Y spread ≥ 25bp wider in 6 months (base rate 24%) | EBP, volatility, S&P, slope, spread gap | 0.54 / −5% | no | no skill — not added |
| New task: S&P 500 12-month price return beats T-bills (base rate 77%) | excess CAPE yield, credit, slope | 0.38–0.50 / −2% to −22% | no | no skill — not added |
| Initial jobless claims (FRED ICSA; 3- and 6-month change, rise from 12-month low) in unemployment, recession, industrial production | current inputs + claims | ±1 point; recession +2.6 (still −90% since 2013) | no | adds nothing payrolls and unemployment don't already carry |

The valuation result is the familiar one: the excess CAPE yield scored 0.05 AUROC in 2000–12 (cheap before 2008, dear
before 2013–21's gains) — 12-month equity timing from valuation fails out of sample. Each would also have refitted all
nine tasks (§99), so screening first matters.

**`api/ml/input_screen.py`** — the screen as a reusable, tested tool: `walk_forward` (leak-free: a month trains only
once its answer plus a month's publication lag is before the test year), `raw_auroc` (each input's own ranking power
per era, exposing sign flips), and a command line:
`python -m api.ml.input_screen housing_down_6m mort_d6 "mort_d6,mort_gap,ts,sent_d6"` (reproduces §99: 0.652 / +7.8%,
every era positive). Not part of the fingerprinted model code, so it never triggers a refit.

Tests: `api/tests/test_ml_input_screen.py` (3: a planted signal found in every era and noise not; the known-answer
cut-off; raw AUROC direction).

## 102. ML — drawdown inputs screened (none adopted); "since last month" on every forecast (2026-12-01)

**S&P 500 drawdown (`spx_drawdown_6m`, +5%).** Screened with `input_screen` (§101): eight input sets from the existing
inputs, from volatility alone to all ten. None is positive in every era; the closest (volatility, excess bond premium,
slope: +8.9% overall, +5% and +19% in the first two eras) is −3% since 2013, and the excess bond premium alone is
+14% overall almost entirely from 2000–12 (2008). Not worth a nine-task refit. With free inputs the tasks look near their
ceiling; the remaining gap is the post-2013 era, where most inputs lose power.

**Since last month.** Each task on the ML overview now shows the change from the same model's forecast logged for the
previous month (`engine.previous_forecast`, `previous` on `/ml/tasks`; hover gives last month's value and when it was
logged). Logged forecasts are never rewritten, so this is what the page said then; the change includes any refit or
model change in between — CPI-up's +15.6 points since November is partly the base-effect inputs added on 30 Nov (§70s).
Today: recession +0.6, S&P fall +2.5, yields 0.0, CPI up +15.6, oil +2.9, unemployment +1.8, Fed cut and industrial
production 0.0 (first logged 30 Nov); housing has no earlier month yet. Versioned deep models have no stable key and
show no change.

Tests: `api/tests/test_ml_previous.py` (latest earlier month, same model, sign; none earlier; deep models excluded);
`MlPage.test.tsx` (+1: the column, arrow and hover). Lint, type check, ML frontend tests (103) and engine tests pass.
No model code changed: no refit.

## 103. Data reliability — three false alarms and a 404 on every refresh (2026-12-01)

The source monitor showed 11 ok, 2 stale, 1 failing; the backend log a 404 at each Fed-watch refresh.

- **Yahoo prices "failing" since 09:48** — the check read SPY bars since the 1st of the month; on 1 December none was
  stored yet, so it found no observation (it would do this on the first day of every month). It now looks back ten
  days: latest 30 Nov, ok.
- **Fed zero-coupon curve "stale"** — our copy (fetched 10:18) ended 20 Nov; the Fed posted 27 Nov later in the day. The
  curve is published weekly about a week in arrears, so 11–13 days is a normal age before an update; the allowance is
  now 14 days (was 10). The cache refreshes daily and will pick up 27 Nov.
- **AAII "stale"** — genuine: the download works and the survey file itself ends 19 Nov (Thanksgiving week). Left
  flagged.
- **Fed funds futures 404** — the Fed-watch page asked Yahoo for 16 contract months; Yahoo lists 15 (ZQZ26–ZQG28 quote,
  ZQH28 "not found"). Now 15 (`extras.ZQ_MONTHS`); meetings up to February 2028 are still covered.

Monitor now: 13 ok, 1 stale (AAII), 0 failing. Run with notifications off.

Tests: `api/tests/test_source_monitor_windows.py` (2); Fed-watch tests pass (25).

## 104. The test suite can no longer write to the live data folder (2026-12-01)

§100's cache dated 2027 came from a test run writing into `data/`. About 55 modules keep caches, stores and snapshots
there, and the conftest redirected only four. Rather than patch paths one by one, `api/tests/_data_guard.py` installs a
Python audit hook (PEP 578) before anything is imported: every file opened for writing, every rename/replace/remove and
every SQLite connection whose target is under `data/` is refused with `PermissionError` and listed at the end of the run
(`MACRO_TEST_DATA_GUARD=report` allows and lists; `off` disables; `MACRO_TEST_DATA_GUARD_REPORT=<file>` writes JSON).

A first full run in report mode found 36 operations from 5 tests:

| Test | What it did to live data | Fix |
|---|---|---|
| `test_quant_api` (4 tests) | wrote and **removed** paper-trader state `quant/trader/<id>.json` — the test database's id 1 missed the live deployments (3–13) by luck | `trader.DISK` → tmp |
| `test_fund_separation_e2e` | counted calls against the real FMP daily budget (`fmp/usage.json`) | `fmp._DIR`, `_USAGE` → tmp |
| `test_ml_lifecycle_routes` | opened all 27 live ML backup databases | `ml.backup.DEFAULT_DEST` → tmp |
| `test_macro_extras_contract` | wrote an ML input cache to `fred_cache`, took the factor-research worker lock, opened the autonomous registry | `ML_RESEARCH_ROOT` → tmp by default; `autonomous.ROOT` → tmp |

Not patched: `api.ml.institutional` (it imports torch, whose OpenMP runtime crashes LightGBM in the same process — a
first attempt did and segfaulted the parallel walk-forward test).

Result with the guard blocking: backend suite 2,773 passed, 37 skipped, **nothing blocked**; torch group 68 passed. A new
module that writes under `data/` from a test now fails loudly instead of changing what the platform serves.

Tests: `api/tests/test_data_guard.py` (3: writes, databases and renames under `data/` refused; reads, tmp and in-memory
databases allowed; path resolution).

## 105. Audit — the failure classes of §98–104, swept across the platform (2026-12-02)

The last stages each found one instance of a wider pattern. This pass looked for the rest.

**1. Caches that trust a stamp in their own file.** File-modification-time caches (the market screens, SEC, Damodaran,
LEAN, quant data …) are safe: the operating system sets that time. Six caches store `saved_at`/`ts` themselves and
compared `now − stamp` with a TTL, so a future stamp read as fresh indefinitely: the macro-input cache (fixed in §100),
the global and S&P 500 universes, the stock screen's fundamentals, the paper trader's results and the macro model's
snapshot. All now use `api/core/freshness.stamp_age` — a stamp more than 5 minutes ahead is expired. No file on disk
had one (scan of every cache under `data/`).

**2. Empty builds saved as successes.** Builders that catch their own errors return `{}` or `{"x": {}}`; the research
cache (`research_indicators._cached`, a day on disk) saved them. A scan of its 120 files found two empty:
`spx6_monthly` — written during the report-mode test run of §104 (the guard was recording, not blocking), so the
recession challenger had no S&P input since; rebuilt (1,182 months) — and `gsw_monthly_params` (no code reads it any
more; left). The cache now never saves an empty build (`hollow`): it serves the last good copy, marked stale, or the
empty result unsaved so the next read retries; an empty copy already on disk is rebuilt even when fresh. The 46 saved
market-screen copies were all non-empty.

**3. Month-start windows.** Of the nine `replace(day=1)` uses, only the source monitor's (§103) fetched data; the rest
label calendar months correctly.

**4. Scheduled jobs that fail silently.** 47 jobs; most catch their own errors and log a warning, so a failing job was
visible only in the log, and the platform listed only each job's *next* run. `api/job_runs.py` wraps every function
given to `add_job` (`instrument`, before the first job): each run's start, duration and outcome — **error** (raised),
**warned** (logged a warning while running, in its own thread or task) or **ok** — the last messages, consecutive
failures and last success, kept on disk across restarts. `GET /api/v1/system/jobs`; System health → **Scheduled jobs**
lists failing and warning jobs first (all on request). The estimate-revisions record's first capture (§93) did run:
63 of 63 at 22:25 UTC on 1 Dec.

**5. Records nothing else keeps.** The daily backup covered the application and fund databases only. Eight stores hold
history the platform recorded itself, which no free source keeps: the estimate-revisions record, the valuation shadow,
the supply archive, the Fed-watch and central-bank-watch archives, implied-volatility history, ETF share snapshots and
the paper trader's state (~7 MB). They are now in each daily backup under `records/` (SQLite copied with the online
backup API and integrity-checked), kept 14 days with the rest.

**Guard tightened** (§104): a `pathlib.Path` given straight to `sqlite3.connect` was not recognised (now it is);
read-only `file:…?mode=ro` connections are allowed. Two more redirects found by it: the backup's records root and the
saved recession ensemble (`test_macro_model` was writing it).

Tests: `test_cache_reinforcement.py` (stamp ages; hollow; empty build not saved, good copy served, empty copy rebuilt;
a future-dated universe refetched, a current one served; records in the daily backup), `test_job_runs.py` (3),
`test_data_guard.py` (+Path, +read-only), `ScheduledJobs.test.tsx`.

## 106. Audit — storage growth and an early disk-space warning (2026-12-02)

The volume is 93% used (65 GB free of 933 GB); the platform's own data is 6.7 GB. Growth by store (files written in
the last 7 days; most are rewrites of the same files, not new data):

| Store | Size | Bounded by |
|---|---|---|
| `sec/facts` (SEC company facts, ~3.8 MB a company) | 3.3 GB | companies looked at: 5 new in 30 days (~20 MB/month); no eviction — re-downloading costs more than the space |
| `quant` (Quant Lab data, results) | 1.5 GB | rewrites; slow |
| `backups/auto` (daily app and fund databases + records, §105) | 0.6 GB | 14 days kept |
| `data/backups/ml` (ML research state, ~135 MB a night) | 0.4 GB | `prune(keep=7)` after each nightly backup |
| `ml_autonomous`, `factor_research` | 0.35 GB | versions and ledgers; slow |

No store is close to a problem; the risk is the disk as a whole, and the only check was `/api/ready` failing below
500 MB — too late to act. `api/storage.py`: free space against a warning (10 GB) and critical (2 GB) level and the
largest stores (sizes cached an hour; 0.2 s to compute); a daily job (`storage_check`, 05:40 UTC) logs a warning when
space is low, so it appears on **Scheduled jobs** (§105); `GET /api/v1/system/storage`; System health → **Storage**.

Found on the way, left for the owner: `backups/env.20261027-212039.bak` is a copy of `.env` from 27 Oct (provider keys in
plain text). It is gitignored and readable only by the user (`-rw-------`); deleting it is the owner's call.

Tests: `api/tests/test_storage.py` (levels, largest stores, the daily warning), `StoragePanel.test.tsx`; scheduler
grace guard and job-run tests pass.

## 107. Audit — a night of server logs: Treasury moved its yield-curve file (2026-12-02)

The overnight log (1 Dec 22:31 – 2 Dec 11:10) grouped into recurring warnings and errors:

| Pattern | Cause | Action |
|---|---|---|
| ~450 Yahoo "possibly delisted" (even ^GSPC, ^VIX) and ~75 FRED "max retries" | all between 09:00 and 11:00 on 2 Dec, both providers at once — this machine's network | none: last good copies served, as designed |
| FRED batch "N of M series not back within 15 s" (15) | each right after the Mac woke (~every 75 min overnight) | none: last good copies served |
| Interval jobs "missed by 11–16 min" | the Mac asleep | none: the next interval runs |
| AIS websocket reconnects (~hourly) | the stream's keepalive | none |
| GFW presence refused | provider's own outage (§ tracking) | already shown as stale |
| **`[gc] US: 404` on every refresh since 1 Dec 18:58** | **Treasury rebuilt its rates pages: `daily-treasury-rates.csv/{year}/all?…` now 404s; the data moved to yearly archive files** | **fixed** |
| SQLite "disk I/O error" / "unable to open database file" (3, at 23:19) | my own debugging run of §104: ML engine tests with `ML_RESEARCH_ROOT` pointed at the live research folder in report mode, whose parallel workers crashed | all 34 live databases pass `PRAGMA integrity_check`; the guard's default (block) prevents a repeat |

**Treasury.** `curves.treasury_par_curve_csv(year)` reads the new archive
(`…/interest-rates/daily-treasury-rate-archives/par-yield-curve-rates-{year}.csv`, same columns plus a 1.5-month
tenor), falling back to the old export, and refuses an HTML page. Both users switched: the government-curve screen
(`curves._us`, also the DCF's US risk-free rate) and the data layer's 10-year fallback (`data_layer.treasury_10y`).
Live: 229 days of 2026, latest 1 Dec, 10Y 5.06%. Between 18:58 on 1 Dec and this fix the US curve was served from the
copy saved before the change (§96 keeps it on disk). The source monitor now fetches the file itself ("US Treasury —
daily par yield curve", normal lag 5 days), so the next move shows as failing instead of in the log.

Tests: `test_source_monitor_windows.py` (+3: archive first then the old export; an HTML page refused; monitored).

## 108. Audit — every fixed data address requested once: no other moved source (2026-12-02)

After Treasury moved its yield-curve file (§107), every hard-coded https address in the backend (321) was reduced to the
79 that fetch data (files and APIs; references, placeholders and keyed APIs left out) and each requested once with a
1 KB range: 53 answered 200/206. The other 26 were all expected for a bare request — POST-only or parameter-only APIs
(BLS, Eurostat, OECD, BIS, Statistics Canada, Bank of Japan, Deribit, CoinGecko, company registries), a key required
(EIA, CompliAPI's 402 without the key), a header required (SEC wants a contact in the user agent, which its client
sends; Digitraffic wants gzip), GDELT rate-limiting, and FRED's graph export without a series. PortWatch's "302" is a
redirect to the IMF's ArcGIS hub, which serves the CSV (refreshed 10:38 today). `federalreserve.gov/feed.xml` (404) is
only a test fixture. The source monitor (§103, §107) now watches the Treasury file; the rest are covered by it or by
their screens' own errors. No code change.

## 109. The 26 refusals of §108, called the way the platform calls them (user's request) (2026-12-02)

§108 judged the 26 non-200 answers "expected for a bare request". Each was then called through the platform's own code
with its real parameters, keys and headers (no paid calls: CompliAPI's usage counter only, sanctions' stored status):

| Source | Result |
|---|---|
| BLS CPI, CoinGecko, GLEIF, Czech ARES (Škoda Auto), Singapore UEN, Irish CRO, FRED graph exports (rates, 10Y, Fed liquidity), Deribit, BoJ TONA, SEC tickers, OFAC/UK sanctions (12,197 entities, published 20 Nov) | work |
| Eurostat | works: euro-area HICP flash 3.7% for November (dataset updated 1 Dec) |
| Statistics Canada | works: unemployment 6.7% for October, released 6 Nov |
| CompliAPI | configured, 0 of 90 lookups used this month |
| FINRA API | no credentials set — the feature is off, not broken |
| **GDELT news (China context)** | **failed on most refreshes**: its TLS handshake took 13–31 s, counted against a 5 s connect timeout; it also rate-limits (429) bursts. Timeout now (40 s, 30 s): live, 26 articles in 20.5 s. The cache serves the last copy while it runs |
| **EIA weekly petroleum** | a cold query took 55 s (then 0.8 s) against a 60 s timeout: now 90 s |

Tests: `test_source_monitor_windows.py` (+1: GDELT's timeouts allow its handshake).

## 110. Audit — the screens in a browser: 40 dashboard sections added to the smoke test (2026-12-02)

The Playwright smoke test (isolated copy: own ports, throwaway database, a generated test password) covered 50 screens
(Markets, Security, Trading governance) and failed only on an uncaught exception or a "failed to load" panel. Added:

- **40 more dashboard sections** across the three areas (28 Macro, 9 Trading, 3 Quant). Each opens its area and clicks
  its sidebar entry, as a reader does: a section outside the account's focus workspace is hidden until opened, and one
  from another area is not on that area's page. (A first run that only went to the address failed 12 sections for
  those two reasons — the test's fault, not the sections'.)
- **An audit mode** (`E2E_AUDIT=1`): every console error and every API answer of 403/404/5xx on each screen, recorded
  without failing the test (`e2e/.audit/*.json` — outside `e2e/.results`, which Playwright empties each run).

Results: all 91 screens render. **No API answered 5xx.** The only console errors were 403s on five Trading screens:
the personal-trading and code-of-ethics panels asked for the compliance queue and the ethics overview (risk/admin only)
for every role and ignored the refusal — a "Forbidden" error in the console on each visit for anyone else. They now
ask only for risk or admin (`useAuth`); re-run: no console errors, no 4xx/5xx.

**Command palette.** It searched a hand-kept list of 53 sections, 67 behind the sidebar's 117 (`navigation.ts`). It
now lists every sidebar section (the hand-kept ones first, with their priorities); names still come from
`PANEL_LABELS`, so palette and sidebar agree.

Tests: `PersonalTradingSection.test.tsx`, `CodeOfEthicsSection.test.tsx` (the signed-in role is mocked; a member
never asks for the queue); risk-section tests (61), layout tests, type check and lint pass.

## 111. The open list, worked through (user's request "fix them all") (2026-12-02)

| Item | Done |
|---|---|
| `datetime.utcnow()` (deprecated, scheduled for removal; most of the suite's 644 warnings) — 196 calls in 29 modules | replaced by `api/core/clock.utcnow()`, which returns the same naive UTC time, so stored strings and naive comparisons are unchanged |
| 9 type errors in test files under `tsconfig.eslint.json` | 8 were `Array.at` (ES2022) against the app's ES2020 library — the lint config now uses ES2022 (tests run in Node); production code is still checked against ES2020. 1 was a basket test fixture missing the `1d` window the type gained since — added. 0 errors |
| The oil forecast (no skill) had no note | note and "used for" as for the 10Y yield (`task_text.py`; not hashed, no refit; all nine still fresh) |
| `backups/env.20261027-212039.bak` (a copy of `.env` with keys), three orphan files, 52 retired backtest caches (`ml_bt3`–`ml_bt6`; the engine reads `ml_bt7`) | moved to `~/.Trash/macro_platform_cleanup_2026-12-02/` (restorable), nothing referenced them |
| First DCF after a restart slow | measured in a fresh process: first valuation 3.2 s, then 2.2–2.4 s — a warm-up would save ~1 s. The 29 s of §97 is the first minutes' contention between startup jobs; a warm-up valuation then would add to it. Not added |
| The browser suite takes hours for 91 screens | `npm run e2e:markets` (28), `e2e:trading` (22), `e2e:dashboard` (41), `e2e:audit`; `make test-e2e AREA=…` (the target the Playwright config already referred to did not exist) |
| SEC company-facts cache never evicted | the daily storage check removes facts files unused for 180 days (re-downloaded on demand); none qualify today — every one was used in the last two months |

Not fixable here: the AAII survey (aaii.com refuses automated downloads; the platform's manual entry is the route —
bypassing a bot check is not), Global Fishing Watch presence (the provider's outage), the S&P drawdown model's weakness
since 2013 and the DCF's sector biases (both researched in §86–89 and §102 without a rule that held; they need new
information, not a code fix).

Tests: `test_ml_task_notes.py` (+1), `test_storage.py` (+1); full backend suite, frontend type checks and lint.

## 112. The remaining test warnings, read as bugs (2026-12-02)

After §111 the suite showed 62 warnings. Two were future breakages, the rest noise:

- **yfinance `raise_errors`** (`core.py`, the single path almost every Yahoo price takes): deprecated in yfinance 1.3
  for a global switch that would change every other yfinance caller. When the argument is removed the call raises
  `TypeError`, which the surrounding `except` turned into an empty result — every price silently missing. `_history`
  tries the argument and, if it is refused, calls without it and treats an empty frame as the failure. Live SPY: 5 rows.
- **`datetime.utcnow()` outside `api/`**: `database/db.py` (13 calls, production code) and 6 test files (16) — now
  `api/core/clock.utcnow()` like the rest (§111).

Warnings: 62 → 6 (third-party: numpy's divide-by-zero inside a backtest test's NaN handling, a pandas internal
deprecation). Full backend suite: 2,809 passed.

Tests: `test_cache_reinforcement.py` (+1: the old and the new yfinance behaviour, and an empty answer is a failure).

## 113. Audit — endpoint speed: every parameter-free GET timed on the live server (2026-12-02)

The request-timing summary (`/api/v1/workflows/performance`) is admin-only, so the 457 parameter-free GET routes that
read rather than act were requested once each, serially, on :8000: 234 answered, 213 need a sign-in. 22 took over 2 s
and 4 timed out (20 s) — but a second request answered in under 0.1 s for nearly all: cold first builds, which the
startup warm-up exists for. Three were real:

| Endpoint | Cause | Fix |
|---|---|---|
| `/mkt/overview` (markets board) | a 2-minute cache, and stale-while-refresh applied only to caches of 5 minutes or more, so any reader arriving after 2 minutes waited for a rebuild — 1.3–2.4 s normally, 35 s while Yahoo was slow | `core._cached(..., swr_window=)`: the overview serves its last board (marked stale, up to 15 minutes old) at once and refreshes behind it |
| `/mkt/tracking/trade` (port trade calendar) | IMF PortWatch's ArcGIS service takes 10–55 s per query (31 s just to count the rows); 20 s a page and 65 s in all meant the first page never finished, nothing was cached, and the panel **never loaded** (502) | 60 s a page, 150 s in all, route 180 s; warmed at startup with the other slow sources; kept on disk (`tracking:trade`) across restarts |
| `/mkt/actions`, `/mkt/exth` (424) | the Benzinga key's plan excludes these endpoints — a plan limit, said so in the message | none: Nasdaq's free movers list ignores the session (regular-session movers during the day) and has no market caps, so a fallback would show a mislabelled list of penny stocks and warrants |

Also seen: `/mkt/bond` asks for a free FINRA account (configuration), Futu positions answer 503 while OpenD is not
running (expected). No route answered 5xx otherwise.

Tests: `test_cache_reinforcement.py` (+1: a short-TTL cache with a window serves stale and refreshes behind; without,
it rebuilds), `test_source_monitor_windows.py` (+1).

## 114. Quant Lab — futures, and where it stands against QuantConnect (user's request) (2026-12-02)

**Where it stands** (the live capability matrix, `api/quant/capabilities.py`, and the LEAN-compatible layer's own list
of refused calls). Since the October comparison (`docs/quant_lab_vs_quantconnect_2026-10.md`) the Quant Lab gained real
LEAN runs, the Algorithm Framework, custom data, hourly bars on real LEAN and 500-combination optimisation grids. The
built-in layer re-implements nearly all of `QCAlgorithm`; what it refused was data: option chains, futures, intraday.
**Real LEAN is unavailable right now only because Docker is not running** — with Docker Desktop started, QuantConnect
algorithms run on the actual LEAN engine (memory: the default Run for QC algorithms).

**Built: futures** (`api/quant/futures.py`). Yahoo's free continuous front-month series jump at every roll: the eight
largest daily gaps between ES=F and the S&P 500 since 2023 (1.1–2.6%, against a normal 0.2%) all fell on quarterly roll
Mondays. So each contract becomes a collateralised total-return instrument — futures return + the account's cash rate,
the FX pairs' construction — with roll-day jumps replaced by the spot reference's return where one exists (ES/NQ/YM/RTY
→ their indices, GC/SI → GLD/SLV; a day in the roll window whose gap is beyond 6 robust standard deviations), and used
as quoted otherwise (CL, NG, HG, ZN/ZB/ZF/ZT, ZC/ZW/ZS, 6E/6J — each run states the rolls its history spans). 18
contracts, per-contract maintenance margin, no stock-borrow charge when short.

- Code Lab: `UNIVERSE = ["ES=F", "ZN=F", …]` (was refused).
- QuantConnect-style: `add_future("ES")`, `add_future(Futures.Indices.SP_500_E_MINI)`, `Futures.Energy/Energies,
  Metals, Financials, Grains, Currencies`; `security.mapped`; `set_filter` accepted. The static reader resolves these, so
  the universe is known before running; the report labels each as approximated.
- Live check: ES=F collateralised 13.5% a year 2021–26 against SPY's 14.0% (daily correlation 0.995; 57 roll days
  corrected across 36 rolls — the extra are futures-close timing gaps on volatile days); a QuantConnect 60/40 of ES and
  ZN futures, rebalanced monthly: 7.6% a year, 10.3% volatility, Sharpe 0.76, worst drawdown −20% (2022).
- Not yet: contract-quantity orders (`market_order(mapped, 3)`) — the instrument is a return index, so quantities are
  index units; use `set_holdings`.

**Next, by value to QuantConnect parity** (research round):
1. Hourly bars in the built-in layer — real LEAN already gets them (Yahoo, 2 years); the daily engine would need an
   intraday clock. The largest remaining gap.
2. A research notebook (QuantConnect's `QuantBook`): cells in the browser on the Pyodide runtime the Code Lab already
   uses, with `qb.history(...)` over the platform's data.
3. Futures contract quantities: carry the raw front-month price beside the return index and convert contracts ×
   multiplier × price into weight.
4. Per-order market-on-open/close and cash accounts (T+1 settlement).
5. Option chains: still paid data only.

Tests: `api/tests/test_futures.py` (5: names, roll correction in and out of the window, static reading, no borrow when
short, an algorithm trading `mapped`); `test_qcalgo.py` / `test_research_grade.py` updated (futures accepted; an unknown
future and option chains still refused); Quant Lab suites (qcalgo, codelab, codeserver, research grade): 245 passed.

## 115. Quant Lab — hourly bars (QuantConnect's Resolution.Hour) in the built-in layer (2026-12-02/03)

`codeserver.load_hourly`: Yahoo 60-minute bars (cached a day, ~2-year window) in LEAN's hourly slots (US listings
10:00–15:00 New York, the last ending at the 16:00 close; crypto every hour, the repeated hour at the end of daylight
saving merged). Scope: USD account, US listings and crypto; FX pairs, futures, other listings, server universes,
options and fundamentals are refused with a message. The engine accrues interest, financing and borrow once a day on
intraday data (`Data.day_weight`; the cash rate per bar is the day's rate on the first bar of each date), statistics
annualise at the observed bar count (≈1,512 a year). Routing: `RESOLUTION = "hour"` (Code Lab) or any
`Resolution.HOUR`/`MINUTE` subscription (QuantConnect style; minute and finer run on hourly bars, reported); hourly
runs go to the server. Scheduled events keep their clock time on hourly data: date rules over days, a time rule on
the first bar ending at or after its time (before_market_close(30) → the 15:00 bar; at(12, 0) → the 11:00 bar).

Live: an hourly EMA-crossover on SPY, Mar–Nov 2026: 931 bars, 13 trades; noon and pre-close events fired once a day
(156 / 155 of 156 days).

Checked after the first commit (3 Dec): the "extra day of interest" was the test's comparison — the daily run's first
recorded NAV already includes the first accrual; both modes accrue 39 times over 40 days with identical returns (the
test now compares compounded returns, exactly). The pre-close event "missing" on 27 Nov was the run's last bar: that
half-day (13:00 close) is the backtest's final bar, on which no decision is taken in either mode (no next bar to fill).

Open: hourly FX, futures and non-US listings; contract-quantity futures orders; not yet exercised in the browser.

Tests: `api/tests/test_hourly.py` (5); Quant Lab suites pass (70 in the touched files).

## 116. Quant Lab — futures in contracts (QuantConnect quantities) (2026-12-03)

§114 traded futures by weight only. Now each futures bar carries one contract's value (`Data.contract_value` =
multiplier × front-month price, from `codeserver._futures_instruments`), and the QuantConnect layer converts at its
boundary with the engine (`QCAlgorithm._ql_k` = contract value ÷ the collateralised level): `market_order(mapped, 3)`
is three contracts; `portfolio[mapped].quantity` is in contracts, priced at a contract's value (holdings value and
P/L = contracts × change in contract value); fills report contracts; `calculate_order_quantity` / `set_holdings` size
whole contracts (with LEAN's 0.25% free-cash buffer). Bars and indicators stay on the collateralised series.

Live: $1m, `market_order(ES, 2)` → 2 contracts at $299,475 each on 3 Jan 2025 (= 50 × the front-month price), holding
$599,049. Approximation: the held count drifts (2.000 → 2.037 over two years) because the engine holds fixed units of the
collateralised series, which drifts from the raw price with the cash rate and roll corrections (~1% a year); sizing
counts held futures as whole contracts so targets still produce whole-contract orders.

Tests: `test_futures.py` (+1: orders and holdings in contracts, sizing to whole contracts); Quant Lab suites 84 passed.

## 117. Fix — futures on server runs (the sandbox child) (2026-12-03)

§114 and §116 were tested in-process. Server runs execute in the sandbox child (isolated interpreter, no access to the
platform package), where (1) `add_future` could not import `api.quant.futures`, and (2) the per-bar contract values
were not written into the child's data, so `market_order(mapped, 2)` traded two units of the collateralised index
(~$200) — a futures backtest showed the cash rate. Now the child loads `futures.py` by path (mounted in the container,
readable under the macOS sandbox profile) through `qcalgo._fut()`, and `contract_value` travels in `data.npz`. A
QuantConnect algorithm holding two E-mini contracts on $1m through the real sandbox: 10.5% a year, 8.2% volatility
(≈60% of the index's), as expected. The static safety rules were also extracted into `sandbox.vet()` (unchanged rules;
the research notebook reuses them).

## 118. Quant Lab — research notebook (QuantConnect's QuantBook) (user's choice) (2026-12-03)

Quant Lab → **Research notebook**: Python cells on the platform's data, as in QuantConnect's research environment.

- **API** (`qcalgo.QuantBook`): `qb = QuantBook()`, `qb.add_equity / add_crypto / add_forex / add_future`,
  `qb.history(symbols, n | timedelta | start, end)` returning LEAN's shape (rows `(symbol, time)`; open, high, low,
  close, volume — adjusted), `qb.securities`, `qb.chart(name, series)`; every `AlgorithmImports` name is available.
- **Execution** (`sandbox.notebook_run`, `POST /api/v1/quant/notebook/run`): the cells' literal `add_*` tickers are
  read without running (`notebook_tickers`) and loaded — daily from 2010, or the last ~2 years of hourly bars when a
  cell asks for `Resolution.HOUR` — then one sandboxed child (`sandbox_child --notebook`: container when Docker runs,
  else the process sandbox) runs the cells in order under the strategy lockdown: each cell's printed output, the value
  of its last expression (tables up to 200 rows, else text), its charts and its error with the cell and line. Running a
  cell replays the cells above it, so results never depend on run order; it stops at the first error. Every cell
  passes the strategies' static rules first (`sandbox.vet`).
- **Interface** (`quant/Notebook.tsx`): cells with Run (replay to here), + below, Delete; Run all; an example
  (SPY/TLT returns and their rolling correlation); kept in the browser per user.

Live: the example's three cells in 2.4 s in the process sandbox (Docker not running) — SPY's last close, one-year
returns SPY +9.6% / TLT −6.3%, a 63-day correlation chart of 189 points; an error cell reports `NameError … (cell 4,
line 1)`. Browser: the Playwright test opens the tab, runs all, sees output and the chart (11 s).

Not yet: a persistent kernel (each run replays), matplotlib figures (use `qb.chart`), `qb.indicator(...)`, saving
notebooks on the server.

Tests: `api/tests/test_notebook.py` (3: tickers and resolution read statically, a sandboxed run with output / table /
chart / error and stop, unsafe and empty notebooks refused), `Notebook.test.tsx`, e2e `research notebook`.

## 119. Research notebook — `qb.indicator` (2026-12-03)

QuantConnect's `qb.indicator(indicator, symbol, n | timedelta | start, end, selector=...)` on QuantBook: the indicator
is fed every loaded bar up to the end (a real warm-up) and returns its ready values over the window — one column named
after it (`relative_strength_index`, `simple_moving_average` …) plus a column per component, both sub-indicators and
value components (Bollinger: middle / upper / lower band, band width, %B; RSI: average gain / loss). Works with all 40
indicators of the QuantConnect layer, bar-based ones included; `selector` feeds a function of each bar (e.g. the mid of
high and low). Live: SPY's 14-day RSI 49.5 on 1 Dec 2026; 20-day Bollinger bands 700.2 – 771.3.

Tests: `test_notebook.py` (+1: SMA equals pandas' rolling mean, Bollinger components present and ordered, selector).


## 120. Hourly futures and FX (user's choice) (2026-12-03)

`load_hourly` now takes FX pairs and futures beside US listings and crypto (`_hourly_total_return`): both trade round
the clock (every Yahoo hour, New York time) and are built as on daily data — FX: spot return + (base − quote) carry +
the account's cash rate; futures: futures return + cash rate, with `contract_value` for contract orders — the daily
parts credited once a day. Futures roll jumps are found on daily data against the spot reference (the same
`roll_corrected` as daily) and removed from the roll day's largest hourly move.

**Bug found by checking hourly against daily:** both trade on Sunday evenings, so "the first bar of each date" credited
a sixth day of carry / interest a week while rates are per business day (annual ÷ 252) — ES's construction added +1.13%
over Mar–Nov 2026 hourly against +0.51% daily, EUR/USD +1.86% against +1.54%. Now only weekday dates accrue — in the
engine too (`Data.day_weight`, which also governed cash interest on any hourly run holding these or crypto): hourly
+0.53% / +1.55% against daily +0.51% / +1.54%. (Raw hourly and daily returns still differ by the two feeds' different
closing times: 1.3 points for ES over the period.)

Live through the sandbox: a QuantConnect algorithm holding two E-mini contracts and 20% EUR/USD on hourly bars —
7.7% annualised, 10.9% volatility (two contracts ≈ 73% index exposure).

Tests: `test_hourly.py` (weekend bars accrue nothing; futures and FX accepted, the two-year window enforced); Quant
suites 73 passed.

## 121. Scheduled jobs — yfinance's own log lines no longer mark a job "warned" (2026-12-03)

`stock_ideas_post_close` showed "warned" after every restart for INF1T.TL and TAL1T.TL "possibly delisted". Both trade
daily (closes through 3 Dec: 67.40 and 0.605); Yahoo has no earnings dates or fundamentals for them, and yfinance logs
that at ERROR from its own logger. The job-run record (`api/job_runs.py`, §105) now ignores the `yfinance` logger — the
platform's own code logs a warning when a fetch it needs fails, and those still count. Test: `test_job_runs.py` (+1).

## 122. Hourly bars for non-US listings (2026-12-03)

The last refusal in hourly mode. A non-US listing keeps its own trading hours (New York time; e.g. 9 bars a day in
Frankfurt and London, 7 in Tokyo) and is converted to USD bar by bar (`codeserver._hourly_to_usd`): price ÷ the quote
unit (pence, cents) ÷ Yahoo's `XXX=X` rate as of that bar — the last FX bar at or before it (`merge_asof`, backward), so
no later rate is used. The listing keeps its currency in the instrument data, so the engine's FX conversion cost still
applies on trades. Live, last bars of 27 Nov against the daily USD closes: HSBC $16.64 / $16.63 (from pence), Toyota
$21.23 / $21.25, SAP $213.46 / $214.66 (the daily close is later than the last hourly bar).

Hourly mode now covers every listing type the daily engine does, in a USD account (no server universes, options,
fundamentals or FX hedge yet). Test: `test_hourly.py` (+1: the rate in force at each bar, pence ÷ 100).

## 123. Feed recoveries no longer mark the feed job "warned" (2026-12-03)

The FRED feed's "live → degraded / down" flips are real (they follow the Mac waking overnight and network drops), but
the check logged the recoveries ("degraded → live", "down → live") at WARNING too, so `ops_feeds` showed "warned" even
when the last event was good news. Recoveries now log at INFO; only a feed getting worse marks the job (§105).

## 124. Research notebook — matplotlib figures (2026-12-03)

Cells can plot with matplotlib as in a QuantConnect notebook: the child renders headless (Agg), and after each cell
every figure left open (up to 4) is returned as a PNG and closed; the notebook shows them under the cell. In the process
sandbox matplotlib's cache goes to a writable scratch folder inside the run (`QL_SCRATCH` / `MPLCONFIGDIR`; the
container already used `/tmp`). Live: a one-year SPY plot (31 KB PNG) in a 3.5 s run.

Tests: `test_notebook.py` (+1: a PNG per open figure, none in the next cell), `Notebook.test.tsx` (the image renders).

## 125. Research notebooks saved on the server (2026-12-03)

A notebook lived only in the browser's localStorage, so it was lost with the browser profile and could not be opened
elsewhere. Notebooks can now be saved to the application DB (`quant_notebooks`, `api/quant/store.py`), private to their
owner: `GET/POST /api/v1/quant/notebooks`, `GET/PUT/DELETE /api/v1/quant/notebooks/{id}`. Another user's notebook is
reported as not found (no admin override, since notebooks are personal research). Limits: 1–200 cells, 500 KB of code,
100 notebooks per user. The UI adds a name, Save / Save as new, an "Open saved" list, New and Delete saved, and says
whether the open notebook is a browser-only draft, saved, or has unsaved changes (opening another asks before
discarding them). The draft is still kept in the browser between visits.

Tests: `test_quant_api.py` (+1: create, list without cells, update, privacy, limits, delete), `Notebook.test.tsx` (+1:
save, save in place, open), the notebook e2e (save, reload, reopen from the list, delete). Live after the next restart.

## 126. Research notebook — Jupyter .ipynb import and export (2026-12-05)

QuantConnect research notebooks are Jupyter files, so the notebook now reads and writes `.ipynb` (nbformat 4;
`frontend/src/components/sections/model/quant/notebook.lib.ts`). Export writes one code cell per cell, with outputs
left empty since they are re-run here, and the name as the file name and title. Import brings code cells in as they
are, except IPython magics and shell lines (`%matplotlib inline`, `!pip …`), which aren't Python, so they're commented
out and counted in the import note. Markdown cells come in as comment cells, so the notes stay next to the code. Empty
and raw cells are dropped. The import opens as an unsaved draft (asking first if the open notebook has unsaved changes),
and files over 5 MB are refused. It's all in the browser, so there's no server change.

Tests: `notebook.lib.test.ts` (new: round trip; magics, Markdown, empty cells, bad files), `Notebook.test.tsx` (+2: import
as a draft, export file name and content).

## 127. Algorithm layer — 29 more LEAN indicators (2026-12-05)

The QuantConnect layer had about 40 of LEAN's indicators. It now has 29 more, each with its `self.<helper>()` (any
case: `self.ultosc`, `self.ULTOSC`) and its LEAN class name, so `qb.indicator(KnowSureThing(), spy, 300)` works in the
notebook too:

- **Value indicators:** Sum, Variance (`var`), TRIMA, T3, MAD, LSMA, ALMA, McGinley, ROCR, DPO, TSI (`.signal`), KST
  (`.signal_line`), Sharpe and Sortino (per bar, not annualised), MidPoint, Stochastic RSI (`.k`, `.d`). These take
  LEAN's selector (`Field.HIGH`).
- **Bar indicators:** Fisher, Ultimate Oscillator, A/D, ADOSC, CMF, BOP, ADXR, MidPrice, Choppiness, Vortex
  (`.plus_vortex`, `.minus_vortex`), Awesome Oscillator, Ease of Movement and Force Index.

Each indicator stays at 0 until it has seen its warm-up count, so `is_ready` and the first real value coincide.

Also fixed: `QuantBook[T]`. Every other layer class accepts C#-style generic brackets, but `QuantBook` was defined after
the loop that adds them, so `test_qcalgo_corpus.py::test_generic_brackets_on_every_layer_class` failed.

Check: each indicator is compared with an independent pandas / numpy calculation of its standard definition over 160
synthetic bars, value by value, including when it becomes ready. They aren't compared with LEAN's own reference files
yet, so where LEAN's implementation differs from the textbook formula (e.g. Fisher's smoothing constants) the values may
differ slightly. On live SPY data in the process sandbox, KST read −45.514, the same as an independent pandas
calculation.

Tests: `test_indicators_more.py` (new, 7 tests: windows, recursive, ratio, bar, ADXR/Fisher, helpers in an algorithm,
exported names). The QuantConnect-layer, notebook, futures and hourly test files pass (162 tests).

## 128. Macro pages — bugs found in a live audit (2026-12-05)

I scanned every macro panel live, and the isolated end-to-end audit (41 sections) passed. These are the faults found:

- **Headline CPI shown as "late".** FRED has the October 2026 index, but its year-on-year figure is blank, because
  October 2025 CPI was never published (the 2025 government shutdown). The freshness check graded the YoY series, so
  At a Glance listed CPI as a data gap. It now grades transformed series on the base index's date, and adds a `note`
  saying why the shown value is older (`value_date`). My desk's data table labels that value with its own month (Sep)
  and marks it `*`; hovering shows the note. (`api/data_freshness.py`, `api/routers/desk.py`,
  `api/macro_workspace.py`, `MyDeskSection.tsx`)
- **Feed alerts piling up.** The Mac's local proxy drops for a minute or two at times. Each drop made the 10-minute
  probe record "FRED is down", which fired a sticky alert, and the all-clear followed a probe later. Alerts stacked
  over the page: on 2026-12-05 FRED and Yahoo were marked down at 22:25:11 and 22:35:11, and recovered at 22:25:34
  and 22:37:16. Three fixes:
  - A feed that looks worse is probed again 45 s later (`CONFIRM_S`), and recorded only if it still is.
  - The pop-ups merge each feed's events per poll: a dip that already recovered becomes one passing "was down briefly"
    note, and an all-clear takes that feed's alert off the screen.
  - Wording: "Yahoo quotes are down" (it said "is").
- **Accuracy audit run during an outage.** An audit that couldn't reach its sources raised a sticky critical "found
  differences" alert, though no number differed (the 12:06 and 22:11 runs: DNS failures, 5xx and timeouts). When every
  failure is for lack of data, and at least one is a network error, it's now recorded as an incomplete audit (a
  warning, not sticky). A value missing on our side with the network up still alerts.
- **Live socket refused on :5174.** When 5173 is taken, Vite serves on 5174, and the socket.io handshake was refused
  there (HTTP 400), so every real-time push silently stopped. The socket now also accepts the local Vite dev ports
  5173–5199; any other origin is still refused.

Tests: `test_freshness_cache.py` (+1), `test_roadmap_tools.py` (+2: feed blip, incomplete audit),
`test_socket_origins.py` (new), `feedPopups.test.ts` (new). The related backend tests pass (71), and so do the macro,
layout, lib and hooks frontend tests (162).

## 129. Sahm rule range (2026-12-05)

The real-time Sahm rule is slightly negative while unemployment falls (−0.03 on 2026-12-05). Its "typical range"
started at 0, so every macro refresh marked the job "warned". It also reached 9.5 in May 2020, which the hard limit of
5.0 would have rejected outright. Typical range is now −0.5 to 2.0 and the hard limit is 12 (`api/data_contracts.py`,
`api/data_pipeline.py`).

## 130. Macro pages — US CPI in Global Macro, and the two regimes side by side (2026-12-05)

- **Global Macro: the US row was blank.** The US CPI year-on-year for October 2026 can't be computed (October 2025 was
  never published, §128), so the US had no CPI value. With it went the US real policy rate, its inflation gap and its
  growth/inflation quadrant: the anchor economy of the table showed "—". The cell now shows the latest computable
  y/y (September, 3.72%) with its own month (`value_period`) and a note, and the real rate's basis names the month
  used. The table labels the value "Sep" and marks it `*`, with the note on hover. With that, the US row has a real
  rate of 0.15, an inflation gap of 1.72 and the quadrant Reflation (`api/global_macro.py: cpi_yoy_fallback`,
  `RegionalMacroSection.tsx`).
- **Signal Regime vs the macro model.** The Signal Regime panel read Stagflation (50% confidence) while the macro
  model said Reflation for the US (59%, Stagflation 37%), and neither panel mentioned the other. The accuracy audit
  had warned about it since Dec 4. The Signal Regime panel now shows the macro model's call under its own: "agrees",
  or "says Reflation 59% (Stagflation 37%)" with why the two can differ (current signals vs monthly factor
  releases; a disagreement often marks a transition) (`RegimeCrossCheck.tsx`).
- Checked, not a fault here: the Dec 4 audit's one failure (no Nikkei 225 bar for Dec 3 at 01:00 UTC) was Yahoo
  publishing the bar late that night. The cache is 15 minutes, and every bar is present now.

Tests: `test_global_macro.py` (+1), `RegimeCrossCheck.test.tsx` (new, 2). The macro section tests pass (38).

## 131. Macro pages — curve and spread cells, and a dashboard built without quotes (2026-12-05)

- **Global Macro: blank slope and spread cells.** The 10-year minus 3-month slope and the 10-year spread over the US
  were computed only when both latest values came from the same month. Germany's 10-year was November and its
  3-month October, so both cells were blank, though October had both. They're now computed at the latest month both
  series share, within 3 months of the newer one, so a stale side such as the UK's 3-month rate, stuck in February,
  is never paired with a current one. The month is returned (`curve_period`, `ten_year_vs_us_period`) and shown on
  hover. Filled in: slopes for DE, CH, NO and JP, and US spreads for DE and NO (DE: slope 78 bp, −171 bp vs the US,
  October) (`api/global_macro.py: latest_common`).
- **Dashboard built without any live quote.** At start-up, dozens of jobs queue on Yahoo. The dashboard's 8 s quote
  fetch got nothing at 23:15, so NDX, EUR/USD, gold and oil were blank. That cleared at the next build a minute
  later, but the build had also been saved as the disk snapshot and the macro snapshot that "What changed" compares
  with. A build with no live quote at all (or a fallen-back recession model) now expires in ~30 s and is never saved
  (`_degraded` in `api/handlers/dashboard_handler.py`). One missing quote is still a normal, partial build.

Tests: `test_global_macro.py` (+1), `test_dashboard_degraded.py` (new, 2). The existing dashboard cache tests pass (46).

## 132. Next central-bank decisions — dates from the banks' own schedules (2026-12-06)

The "Next decisions" strip had a date only for the Fed (from the Fed's calendar page). Every other date came from the
free weekly calendar feed, which lists one week at a time, so the ECB, BoE, BoJ and others showed "—" until their
meeting week. `api/cb_schedules.py` now reads the decision days from each bank's published schedule, cached 12 h:

- ECB: day 2 of each monetary-policy meeting (not non-monetary meetings or press-conference rows). A day 1 missing
  its label on the page, 11 Oct 2028, is still dropped.
- BoE: the "<year> confirmed dates" lists (not provisional dates).
- BoJ: the last day of each meeting in the yearly tables.

Each gives eight meetings a year, matching the pages. The next decisions are now ECB 17 Dec, BoE 17 Dec and BoJ
18 Dec 2026. The date's source is returned (`date_source`) and shown on hover. If a page can't be read, the date
stays blank as before. The Bank of Canada's page refuses automated requests (403), so it isn't read; RBA, RBNZ and
SNB are left for later.

Tests: `test_cb_schedules.py` (new, 3: each page's parser on snippets with the real quirks, an unreadable page, the
fill-in).

## 133. Automatic learning check — missing data is retried, not blocked for a day (2026-12-06)

When a fetch failed during a network outage, one of the task feature series came back empty. `deep.assemble` then
raised `ValueError: min() iterable argument is empty`, which `continual.cycle` logged as "Automatic neural learning
check failed" and recorded as `blocked`, with no retry for 24 h and no hint of the cause.

Failures from missing data are now an `InputsUnavailable` state (`api/ml/continual.py`):
- the empty or missing task inputs are named in the error (`missing_inputs()`, from the same feature loader);
- `load_frame`'s own data messages (missing task inputs, thin panel coverage, stale or empty inputs) and stale
  learning inputs count too;
- the action is `inputs_unavailable`, logged as a warning, and retried at the normal six-hourly check.

Any other error still blocks for a day, as before. `deep.py` is left unchanged: it is part of the institutional
pipeline's recipe digest, and changing it would start a new model version with an empty registry.
`api/ml/continual.py` is in neither the recipe nor the native-results code hash.

Tests: `test_ml_continual_inputs.py` (new, 3). `test_ml_modular.py` passes (torch).

## 134. Feed alerts name a dead local proxy as the cause (2026-12-06)

On 2026-12-05/06 the feed probes failed again and again, at 09:55, 10:15, 10:25 and 10:35, with "FRED down / Yahoo
quotes down". Meanwhile `curl` (which ignores the macOS system proxy) and a fresh Python process with no system proxy
set reached both. Every failure was "Failed to connect to 127.0.0.1 port 61813 after 0 ms": the Mac's system proxy
pointed at a local port that wasn't listening (a proxy/VPN app), so every outbound fetch failed at once. The sources
were fine, but the alerts blamed them.

`local_proxy_problem()` (`api/health_sources.py`) checks, at the time a probe fails, whether the system proxy is local
and refuses connections. If so, the probe's reason starts with "this Mac's network proxy (127.0.0.1:61813) is not
accepting connections — check the proxy/VPN app; FRED and Yahoo themselves may be fine" and carries
`cause: local_proxy`. The feed alerts and System health show that reason. Remote proxies and a local proxy that
answers are left alone.

Tests: `test_local_proxy_note.py` (new, 2: a refusing local port is named; none without a local proxy, when it
answers, or for a remote one).

## 135. Quant Lab: the rest of LEAN's stock framework models (2026-12-06)

The Algorithm Framework had the basic models only; `MeanVarianceOptimizationPortfolioConstructionModel` was reported as
"not built in". These LEAN models now run (`api/quant/qcalgo.py`):

- **Optimisers:** `MinimumVariancePortfolioOptimizer` (target return 2%; if it can't be met, plain minimum variance,
  then equal weights) and `MaximumSharpeRatioPortfolioOptimizer`, both SciPy SLSQP with per-weight bounds and Σw = 1.
- **Portfolio construction:**
  - `MeanVarianceOptimization…`: the optimiser over `period` returns of the securities with active insights.
  - `BlackLittermanOptimization…`: an equal-weight equilibrium prior Π = δΣw, blended with one absolute view per insight
    that has a magnitude, then maximum Sharpe.
  - `SectorWeighting…`: equal per sector, then equal within it.
  - `AccumulativeInsight…`: each live insight adds ±3%, so every active insight now reaches it, not just the latest.
  - `MeanReversion…`: OLMAR, with long-only weights summing to 1.
- **Risk:** `MaximumSectorExposureRiskManagementModel` scales down any sector's targets above the cap (default 20%).
- **Alpha:** `BasePairsTradingAlphaModel` trades a price-ratio band; `PearsonCorrelationPairsTradingAlphaModel` picks the
  most correlated pair.

Reported as approximated:
- Sectors are today's (no free sector history).
- Black-Litterman views are per insight; LEAN groups them by alpha model.
- The pairs band uses up to 500 sessions and can start after 60; LEAN waits for 500.

Tests: `test_qcalgo_framework_more.py` (new, 10). The framework, qcalgo, corpus, indicator and hourly suites pass (92).
