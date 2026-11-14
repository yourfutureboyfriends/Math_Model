# Product upgrade round — 2026-11-14

Private-company sourcing first, then reliable alerts and collection, request correctness, connected research, source
evidence and operational diagnostics. Commits: 8d7ec7d7 (stages 1–2), 2e034097 (stage 3) and the stage-4 commit that
adds this file. Nothing was pushed, deployed, sent to an external destination or traded.

## 1. Audit — what was verified before building

| Observed point (from the brief) | Verified in code | Finding |
|---|---|---|
| `InvestmentSourcing.tsx` uses `/api/v1/mkt/screen` and "Find listed candidates" | Yes | Company discovery was a public-stock screener with market-cap / P/E columns |
| `api/pe/market.py` builds listed-company LBO defaults | Yes | Ticker-based; applies a take-private premium |
| `peShared.lib.ts` requests: no timeout; JSON parse failure → `{}` | Yes | Also no cancellation, no retry policy, no uncertain-write handling |
| `usertools.py` records alerts triggered before `notify.deliver` | Yes | Delivery was a fire-and-forget call after the commit; failures only logged; every owner's alert went to the installation-wide webhook/email |
| `telemetry.py` keeps process-local statistics | Yes | Lost on every restart; no persisted windows |
| `var_model.py` returns zero when data is insufficient | Yes | `historical_var`, `parametric_var`, `monte_carlo_var`, both ES functions returned `0.0`; any matrix with ≥1 row produced a "VaR" |
| Investment cases, document comparison, snapshots, macro releases, monitoring, security identities, execution reviews exist | Yes | Versioned fund/owner-scoped store, evidence pins with checksums, event inbox, bundle export, append-only release ledger |

### Capability matrix (before → after)

| Capability | Before | After |
|---|---|---|
| Private-company discovery | **missing** (listed screener as proxy) | working (UK, Companies House adapter; fixtures only — see §3) |
| Company identity without ticker | missing | working (`GB:companies_house:<number>`; manual records for other jurisdictions) |
| Separate classification (legal form / listing / control / status / deal evidence) | missing | working, each with source and retrieval time; listing and deal availability stay "unknown / no evidence" |
| Shortlist duplicates, versions, uncertain saves | defective (silent overwrite, duplicates possible) | working (409 on duplicate identity or stale version; idempotent create; reconciliation endpoint) |
| Listed-company cases after migration | existing | working, classified "Listed company (proxy)"; listed screener kept as a separate opt-in tool |
| Private company in the LBO workbench | missing | working without ticker, price or premium; revenue/EBITDA empty unless entered |
| PE request handling | defective | working (timeout, cancellation, malformed errors, auth/permission messages, bounded read retries, uncertain writes) |
| Alert delivery | defective (not durable, not scoped) | working: transactional outbox, leases, backoff, exhaustion, per-owner opt-in, delivery ids |
| Receipt collection visibility | incomplete (no waiting/outcome view) | working: waiting inputs, start, latest permitted time, outcome classes, older-copy reasons |
| Book VaR with too little data | defective (0 = "no risk") | working: < 20 observations → unavailable with reason; method/sample/horizon reported |
| Evidence-version deep links, version diff | incomplete (versions stored, no link/diff API) | working |
| "What changed since my last review" | missing | working (review trigger, explicitly not a verdict) |
| Research package per case | incomplete (whole-archive bundle only) | working |
| Private-company subject in cases | missing (symbol required) | working |
| SEC original vs amended | incomplete (original kept, later versions discarded) | working (later versions kept beside the original; TTM lists its quarters) |
| Macro revision comparison | incomplete (ALFRED functions, no reproducible comparison or ledger link) | working for PAYEMS, CPIAUCSL, UNRATE, INDPRO, GDPC1 (provider stubbed in tests) |
| Persisted operational summaries, restarts visible | missing | working (15-minute windows; diagnostics view) |
| Request correlation | missing (claimed in ARCHITECTURE.md) | working (`X-Request-ID`) |

## 2. Changes by workspace

**PE** — `api/pe/registry/{base,companies_house}.py`, `api/pe/opportunities.py`, `api/routers/pe.py`,
`frontend/src/components/pe/{PrivateCompanyDiscovery,InvestmentSourcing,Workbench,peShared.lib}.tsx/ts`.
Default company discovery is the registry (filters: name, number, registered-office location, SIC, status, legal form,
incorporation dates; 20 per page, ≤100, offsets ≤5,000). No market-cap / P/E / revenue filters: the registry has no
financial coverage, and the page says so. A profile shows legal name and number, form, status, incorporation,
SIC, registered office (labelled as such), accounts dates and type, filing history with links, persons with significant
control (bands as filed), charges, source link and retrieval time. "Research this company" carries the identity and a
registry capture into the case; financial fields stay blank. The listed screener lives in a collapsed "Listed companies —
public comparables and take-private analysis" section that loads only when opened.

**Alerts** — `api/alert_outbox.py`, `api/notify.py` (`send`), `api/marketdata/usertools.py`, scheduler job
`alert_outbox`, `GET /api/v1/mkt/alerts/deliveries`. States: triggered (alert row) → pending → attempting → delivered /
retry / exhausted; acknowledgement = the alert's existing in-app "seen" flag.

**ML operations** — `api/ml/operations.py` (`slot_waits`, `collection_outcome`, `older_inputs` in receipt results),
`frontend/src/components/ml/Ops.tsx` (Schedules detail; Platform diagnostics). Schedule times, catch-up windows and all
gates unchanged. Outcome classes: Collected — new data · Collected — no new data · Partial (an input came from an older
copy because its refresh failed) · Failed · Missed. Series that were read but fail data-quality contracts are reported
separately and do not make a collection "partial".

**Risk** — `api/calculations/var_model.py`, `api/routers/book.py`, `VaRStressSection.tsx`. Book VaR remains a
non-negative potential loss in currency (documented difference from Risk Analytics' signed tail returns).

**Research** — `api/workflows/workbench.py`, `api/routers/research_workbench.py`, `ResearchWorkbench.tsx`;
`api/providers/{sec_edgar,alfred}.py`, `api/workflows/macro_releases.py`, `api/routers/macro_research.py`.

**Operations** — `api/ops_summary.py`, `api/routers/ops_diagnostics.py`, `api/main.py` (request ids, flush job),
counters in the registry adapter and the market-data refusal path.

## 3. Provider coverage and set-up

| Provider | Status here | Set-up |
|---|---|---|
| Companies House (UK) | **Not configured** — the live app shows the set-up state; no search runs | Free key at developer.company-information.service.gov.uk → `COMPANIES_HOUSE_API_KEY=<key>` in `macro_research_platform/.env` → restart the backend. Rate limit 600 requests / 5 min |
| Other jurisdictions | No adapter | Manual company record with a link to the official registration |
| Alert webhook / email | Not configured | `ALERT_WEBHOOK_URL` and/or `ALERT_SMTP_*`, plus `ALERT_EXTERNAL_OWNERS=<user,…>` (or `*`) to opt accounts in |
| ALFRED | Uses the existing FRED key | Revision comparison verified only with a stubbed provider in this round |

The Companies House adapter was tested only against synthetic fixtures in the documented response format
(`api/tests/fixtures/companies_house/`). **The live API has not been called; live integration is unverified.**

## 4. Verification

### Automated (final code)

See §7 (filled from the final runs).

New tests this round: `test_private_company_registry.py` (17), `test_private_company_routes.py` (3),
`test_alert_outbox.py` (7), `test_book_var_availability.py` (8), `test_connected_research.py` (8),
`test_ops_summary.py` (3), additions to `test_ml_operations.py` (+6), `test_field_alerts.py` (fixture moved to the
outbox); frontend `PrivateCompanyDiscovery.test.tsx` (4), `peShared.api.test.ts` (5), `CollectionDetail.test.tsx` (2),
`ChangesView.test.tsx` (1).

### Browser (signed-in admin session, read-only on live data)

| Check | Result |
|---|---|
| PE → Company opportunities | Private discovery is the default; set-up state names the key and says nothing is substituted; 0 requests to `/mkt/screen` or `/mkt/meta`; listed tool collapsed |
| Registry search via the session | HTTP 424 `missing_credentials` |
| Alert delivery policy | No destinations configured; nothing can be sent externally |
| ML schedules | Receipt runs listed with outcome classes; no wait in progress |
| Book VaR | Unavailable with reason (no positions) — not zero |
| `X-Request-ID` | Present on API responses |
| Restore | Your tab was left where you had navigated it (PE → Company opportunities); all 52 saved settings identical |

Not exercised in the browser: creating a shortlist entry or a private-company case (would write to the live fund),
opening a live registry profile (no key), the research package download, the LBO hand-off. All are covered by
isolated tests. One observation: straight after a backend restart the PE page stayed on "Loading PE…" once; a fresh
navigation loaded it and it did not recur. Cause not established.

## 5. Known limitations and deferred items

* Live Companies House integration unverified (no key). SIC codes are shown as codes (no description table bundled).
* Only the UK has an adapter; no global private-company coverage is claimed.
* Filed accounts are listed as documents; no financial extraction (iXBRL parsing) — figures must be analyst inputs.
* Alert delivery is at-least-once; a receiver must de-duplicate by delivery id.
* `useApiData` / Markets `useJSON` / ML loaders / PE `api()` remain four request mechanisms; TanStack Query is used where
  it already was (ML) and was not rolled out further.
* Ops summaries are snapshots every 15 minutes; the first window of a process appears after its first flush.
* ALFRED revision comparison covers five series; ledger comparison matches by reference month only.
* Imported vintages and restated SEC values are evidence of what was published, not of prospective collection or
  predictive skill.

## 6. Daily-use guide (additions)

1. **Find a private company**: PE → Company opportunities → Discover private companies → filters → Profile → read the
   classifications and caveats → "Research this company".
2. **Qualify it**: add sourced financials with their period and currency; set status to *Analyst-qualified*; mark
   *Documented* only with a dated link to a sale or fundraising notice.
3. **Model it**: "Model a buyout in the LBO workbench (private · no market data)", then replace the template structure.
4. **Track it**: Markets → Research workspace → Investment cases → subject "Private company"; pin evidence versions;
   use *What changed* before each review and *Package* to keep a record.
5. **Check operations**: ML → Jobs & health → Schedules (receipt waits and outcomes) and Platform diagnostics (restarts,
   provider refusals, alert deliveries).

## 7. Final automated results

Code: 2e034097 plus the stage-4 working-tree changes (ops summary, request ids, diagnostics view, collection-outcome fix).

| Check | Result |
|---|---|
| Backend (offline; command as in ACCEPTANCE_RELIABILITY_ROUND §1) | **2,205 collected · 2,175 passed · 29 skipped · 1 failed · 0 errors · 0 deselected** (941 s) |
| The failure | `test_data_sources.py::test_first_filed_value_wins_and_ttm` compared TTM rows for exact equality; stage 3 added provenance keys (`derived`, `method`, `components`) with unchanged values. The test now checks the original fields and the provenance; that file re-run: 6 passed. The full suite was not re-run for this commit — the next round's final run covers it. |
| Skips | the same 29 environment gates (network / live dashboard / opt-in scans) |
| Frontend unit/component | **122 files, 804 passed, 0 failed** |
| Type check | 0 errors |
| Lint | 1 error found (import order in `Ops.tsx`), fixed; 0 errors after |
| Production build | built, exit 0 |
