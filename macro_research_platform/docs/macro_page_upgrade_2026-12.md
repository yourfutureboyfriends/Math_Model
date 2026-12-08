# Macro page — audit and staged upgrade plan (2026-12-07)

Scope: the Macro workspace of the Macro Terminal (`?mode=macro`, `frontend/src/lib/navigation.ts` `AREAS[0]`:
53 panels in six groups — Overview, Releases, Economies, Models, Cross-asset, Scenarios) and the backend paths
that feed it. Earlier audits (`MACRO_UPGRADE_AUDIT.md`, 2026-11-15, findings F1–F20) fixed most data-state and
labelling problems; this round looks at **coverage and correctness against what an institutional macro desk
expects**, with the constraint that every source must be free and every new feature must cover the major
markets worldwide, not just the US.

Method: an isolated app (own SQLite DB, API on :8031, Vite on :5191, `scripts/isolated_env.sh` with
`MACRO_ISOLATED_*` overrides — the live server on :8000 was not touched), each workspace tab read in the
browser, every backing endpoint called directly, and the code read for each panel's source. Today = 2026-12-07.

## 1. What each section shows, its source and freshness

Freshness below is what the isolated app returned on 2026-12-07 (latest observation / build).

### Overview
| Panel | Shows | Source → API | Freshness / state | Verdict |
|---|---|---|---|---|
| At a Glance (`macro-glance`) | Regime, 12-mo recession prob., composite, GDP nowcast, US 10Y, VIX, What-changed, upcoming releases | `/api/dashboard` (FRED, Yahoo) + `/api/v1/freshness` | Built 10:42 UTC; 17/17 US series graded FRESH | Works. **Bug:** the upcoming-release list shows *Nonfarm payrolls / Unemployment / Sahm 2027-01-01* (New Year's Day) and *Fed funds monthly avg 2027-01-02* (a Saturday) — estimated dates are not business days and the jobs-report rule ignores holidays (BLS will publish on 2027-01-08). |
| Daily Brief, Key Metrics, Composite Signal, Anomalies, Market Hours | Model outputs from the dashboard payload; `/api/v1/anomalies`, `/api/market-hours` | dashboard | Current | Works. Key-metric "growth 16%" is the equity-momentum growth score, not GDP — labelled as a score, fine. |

### Releases
| Panel | Shows | Source | Freshness | Verdict |
|---|---|---|---|---|
| Economic Calendar (ECO / WECO) | World + US calendar, consensus, previous, actual, surprise | Forex Factory weekly feed (recorded since 2026-10-10), actuals from ALFRED, StatCan, ONS/BoE, UMich | This week; past 2 weeks 43 events | Good. World view covers 8 economies only (feed limit). |
| Release Ledger, Macro Monitoring | User-entered expectations, rule alerts | `workflow/macro` ledger | — | Works (empty in a fresh DB, as expected). |
| Macro Event Dataset | US CPI/payroll events since 2015, surprise proxy, reactions, CPI ridge nowcast | ALFRED + Yahoo, `/api/v1/research/events*` | Built 06:44 UTC, latest event 2026-11-10 | Works; surprise is an honest proxy (no licensed consensus). US-only by design. |

### Economies
| Panel | Shows | Source | Freshness | Verdict |
|---|---|---|---|---|
| Global Macro (`regional-macro`) | 25 economies: policy rate, CPI, unemployment, GDP, 10Y, 3M, real policy rate, quadrant | BIS (policy, CPI), OECD, national sources → `/api/v1/global-macro` | Mostly FRESH. **Gaps:** HK and SG almost empty; unemployment missing for CN, IN, BR, ID, ZA; UK unemployment CRITICAL (2026-08) and UK 3M CRITICAL (2026-02); KR, IN policy CRITICAL; ID 3M CRITICAL (2025-12) | Correct where present; coverage is 25 of the 50 markets in `api/markets.COUNTRIES`. **No business-survey / PMI-type indicator for any economy.** |
| Regional Equity Regimes (`international`) | US/EU/UK/JP "regime" | Equity momentum only | Current | Weak: four regions, equity momentum labelled as a macro regime (it says so). Superseded by Global Macro. |
| Global Markets, Global Correlations | Index levels/returns, correlations | Yahoo | Current | Works. |
| Financial Conditions (`liquidity`) | "Liquidity score" 0.56 | 60 % DXY, 40 % fed funds − 10Y; NFCI shown as reference only | Current | **Weak model:** a desk reads liquidity from the Fed balance sheet, reserves, RRP and the TGA (net liquidity), not from DXY. |
| Debt Cycle | BIS credit/debt cycles (~40 economies) | BIS | Quarterly | Works. |

### Models
Macro Model (US / euro area / RoW, walk-forward), Regime Engine, Playbook, Transition Matrix, Regime Outlook,
Four Quadrants, GDP Nowcast, Ensemble, Signal Stack/Story/Interpretation, Alt-data, Stream Agreement, Valuation,
Expected Returns, Long-run returns, Sentiment.

* GDP Nowcast: Atlanta Fed GDPNow 3.1 % and NY Fed 2.97 % for 2026Q4, bias-adjusted error band from 182 past
  GDPNow vintages — institutional quality. **US only**; no nowcast for any other economy.
* Regime labels disagree and the page says so: headline regime *Stagflation* (equity-momentum growth score),
  Macro Model *Reflation 59 %*, quadrant model *Reflation*. The quadrant panel calls its fourth state
  "Deflation" while the transition matrix calls the same state "Slowdown" (Low, wording).
* Recession: ensemble 7.2 % (AUROC 0.88 OOS per the model card), components and history present. Good.

### Cross-asset
| Panel | Source | Verdict |
|---|---|---|
| Yield Curve (`yield-curve`) | `/api/rates`: US = FRED CMT, 11 tenors, daily. **UK, DE, JP, CA, AU = two points (3M, 10Y) from OECD MEI monthly averages** — UK 3M last 2026-02, JP 3M 2026-09, 10Y 2026-10 | **High-value gap.** The app already has official *daily* curves for US, DE, euro AAA, UK, JP, CA, AU (`api/marketdata/curves.py`, `/api/v1/mkt/gc`, Markets mode) — the Macro panel does not use them. |
| Fixed Income | `/api/rates`: credit spreads (IG 93 bp, HY 348 bp), breakevens 2.11 %, 5y5y 2.10 % | Works. |
| FX Monitor, Commodities | Yahoo + `/api/fx-rates`, `/api/commodities` | Works (Yahoo FX lag handled by `market_dates.align_daily`). |
| Cycle & Systemic Risk | NTFS, EBP, turbulence, absorption ratio | Works; turbulence 15.8 above 75th pct flagged in My Desk. |
| Risk Indicators, Correlation, Advanced, Reflexivity, Transmission, Sector/Factor rotation, COT, CTA, News, Event Vol | dashboard payload / own endpoints | Load without errors; not individually re-verified beyond loading in this round. |

### Scenarios
Macro Scenarios and Macro Studio (thesis → screen → trade bridge, UK pilot desk). Work; out of scope here.

### Cross-cutting
* A "FRED is down / Yahoo quotes are down" toast appeared at first load of the isolated app while every FRED
  series graded FRESH a minute later — the toast fires on the first failed request of a cold start (Low).
* Central banks: next meeting + market-implied move for the Fed (fed funds futures) and BoJ (curve), dates for
  ECB/BoE/BoJ from their own pages; statement tone and speeches for the Fed and others (`/api/v1/mkt/cbwatch`).
  Good. Implied paths are missing for ECB/BoE (no free futures feed) — acceptable.

## 2. Gap analysis against an institutional macro desk

| Desk expectation | Status | Gap |
|---|---|---|
| ECO / WECO calendar with consensus & surprises | Present (8 economies, free weekly feed) | Coverage limited by feed — acceptable |
| GDP nowcasts | US (GDPNow + NY Fed) | No non-US nowcast; no free source → use leading indicators instead |
| Central-bank tracking | Present (dates, implied Fed/BoJ, tone) | OK |
| Inflation & labour detail | US detail rich; global headline CPI + unemployment for 25 | Core CPI abroad missing (later stage) |
| **Yield curves** | US daily; others monthly two-point | **Daily official curves exist but are unused on the Macro page** |
| Credit | US IG/HY/EM OAS | OK |
| FX | Present | OK |
| **Liquidity** | DXY-weighted score | **No Fed balance-sheet / reserves / RRP / TGA net-liquidity view** |
| **Global PMIs / business cycle** | **None** | **No survey or leading indicator by country; no global diffusion** |
| Recession & regime models | Present, evaluated, disagreements disclosed | OK |

## 3. Staged upgrade plan (ranked by value)

Each stage: backend + frontend tests (pytest; vitest, tsc, eslint), a check in the isolated app, its own commit.

| Stage | What | Why it ranks here | Size |
|---|---|---|---|
| **1. Global business cycle (PMI proxy)** | New `api/business_cycle.py` + `GET /api/v1/macro/business-cycle` + Macro panel "Global Business Cycle" (Economies group). Per economy: OECD Composite Leading Indicator, OECD Business Confidence (manufacturing survey, the PMI-type series) and Consumer Confidence — level vs the long-run 100, 1- and 3-month change, OECD cycle phase (expansion / slowdown / contraction / recovery), observation month and freshness. World diffusion: share of economies with rising business confidence, CLI above 100. Covers every market in `api/markets.COUNTRIES` that the OECD publishes (~44 of 50) and lists the rest as uncovered. | Fills the largest gap (no PMI / survey data anywhere) and is global by construction. One free SDMX request per indicator. | M |
| **2. Official daily curves on the Macro Yield Curve panel** | `/api/rates` takes non-US curves from `api/marketdata/curves.py` (BoE, Bundesbank, ECB AAA, MoF JGB, BoC, RBA; daily, many tenors, 1W/1M change) and falls back to the OECD two-point monthly curve only when an issuer fails, labelled as such. | Removes stale data (UK 3M from February) from a core desk screen; code already exists. | S |
| **3. Release dates on business days** | Estimated release dates roll off weekends and US federal holidays; the jobs report follows the BLS rule (third Friday after the reference week, a week later when that is New Year's Day, the day before for other holidays). | Correctness: today the page tells a user payrolls are due on New Year's Day. | S |
| 4. US net liquidity | Fed total assets (WALCL) − reverse repo (RRPONTSYD) − Treasury General Account (WTREGEN), reserves (WRESBAL), 4/13-week change, in the Financial Conditions panel; score reweighted with disclosure. | Fixes a weak model on a core panel; FRED-only. | M |
| 5. Global core inflation & labour detail | Core CPI (OECD/BIS where published), wage growth for G10; unemployment for CN/IN/BR via national sources. | Rounds out inflation/labour coverage. | M |
| 6. Housekeeping | Quadrant "Deflation"/"Slowdown" wording; retire or relabel Regional Equity Regimes; cold-start provider toasts. | Low. | S |

Stages 1–3 are implemented in this round (see §4); 4–6 are left.

## 4. Progress log

(updated as stages land)

* **Stage 1 — Global Business Cycle (done).** `api/business_cycle.py`, `GET /api/v1/macro/business-cycle`, panel
  `business-cycle` (Economies group, after Global Macro). Live check 2026-12-07 in the isolated app: latest month
  Oct 2026, **37 of 50 markets covered** (OECD does not publish HK, SG, TW, MY, TH, PH, SA, QA, KW, EG, IS, VN, AR —
  listed in the panel, not filled in), business confidence rising in 58 % of 33 fresh economies, 49 % above 100,
  phases 14 expansion / 8 downturn / 9 slowdown / 5 recovery. Aggregates (OECD, G20, G7, euro area, major-five
  Asia) shown separately. Tests: `api/tests/test_business_cycle.py` (8), `BusinessCycleSection.test.tsx` (5).
  Follow-up: national surveys for the uncovered Asian markets (e.g. Taiwan's NDC indicators, Singapore EDB) if a
  free machine-readable source is found.
* **Stage 2 — Official daily curves on the Macro Yield Curve panel (done).** `/api/rates` now builds UK, DE, euro
  AAA (new tab), JP, CA and AU from the issuers' daily curves (`api/marketdata/curves.py`) via
  `dashboard_sections.official_curve`, with 1W/1M-earlier curves; an issuer that fails falls back to the monthly
  OECD curve and the panel says which basis each curve uses (green "official daily curve" / amber fallback or
  "unavailable — reason"). The official build has a 15 s budget per request and finishes in the background when
  it overruns. The ECB fetch was 11 parallel requests that drew 503s / 30 s timeouts; it is now one SDMX request
  for all tenors (90 s timeout). Live check: UK = SONIA + 5/10/20Y gilts dated 2026-12-02 (was a 3M point from
  February), DE 9 tenors, JP 15, CA 6, AU 4, all dated 2–4 Dec; euro AAA verified directly (11 tenors, 2026-12-04)
  — the copy cached before the fix expires within 3 h. Tests: `api/tests/test_official_curves.py` (7),
  `YieldCurveSection.test.tsx`; `test_rates_curve_consistency.py` now stubs the official fetch (hermetic).
* **Stage 3 — Release dates on publication days (done).** `api/release_calendar.py`: the jobs report (payrolls,
  unemployment, real-time Sahm) follows the BLS rule — third Friday after the reference week, a week later on New
  Year's Day, the business day before on another holiday (reproduces 8 Jan 2021 and 2 Jul 2020); every other
  estimated monthly/quarterly/weekly date rolls off weekends and US federal holidays (observed). Agency-scheduled
  dates from FRED's release calendar are unchanged. Live check: next payrolls 2027-01-08 (was New Year's Day),
  fed funds monthly average 2027-01-04 (was Saturday 2 Jan). Tests: 11 new cases in `test_release_calendar.py`.

* **Stage 4 — US net liquidity (done).** `dashboard_sections.net_liquidity` (Fed total assets − TGA − overnight
  reverse repo, $bn on H.4.1 Wednesdays, with reserve balances; 4/13/52-week changes; trend by the 13-week change
  ±$100bn) → `liquidity.netLiquidity` in the dashboard payload → a card at the top of Financial Conditions. The
  DXY/curve model score is **not** reweighted: it feeds the signal stack and the ensemble, whose evaluations were
  run on its current definition; it is now labelled "dollar & curve" and sits under net liquidity. Live check:
  $5.77tn for the week of 2026-12-02 (= 6,737.8 − 962.7 − 0.9, matches the raw H.4.1 figures), −$17bn over 4
  weeks, +$178bn over 52, reserves $2.91tn. Tests: `api/tests/test_net_liquidity.py` (4), `NetLiquidityCard.test.tsx` (3).

* **Stage 5 — Core inflation and labour gaps (done).** Global Macro gains a "Core % y/y" column with each
  economy's own published core measure, stated on the value: US CPI-U less food and energy (FRED; the October value
  uses the documented Oct-2025 shutdown fallback), Canada CPI-trim (Bank of Canada Valet), euro area + DE, FR, IT, ES,
  NL, SE, NO, CH and TR HICP excl. energy, food, alcohol & tobacco (Eurostat `prc_hicp_minr`, the ECOICOP-2 dataset),
  GB, AU, KR from the OECD. **15 of 25 economies covered**; JP, NZ, HK, SG, CN, IN, BR, MX, ID, ZA have no free
  machine-readable core series and are listed as gaps. Brazil unemployment now comes from IBGE (PNAD Contínua, 14+,
  rolling quarter; 5.1 % for Aug–Oct 2026). China (NBS blocks automated requests; DBnomics' copy stops at Feb 2026)
  and India (MoSPI API errors) stay uncovered. Wage growth was not added: no free cross-country monthly source with
  current data was found (OECD/ECB wage series are quarterly and lag 1–2 quarters). Tests:
  `api/tests/test_global_core_inflation.py` (6), a core-definition case in `RegionalMacroSection.lib.test.ts`.

* **Stage 6 — Housekeeping (done).** The Quadrants panel shows the API's "Deflation" state as "Slowdown" (with the
  definition on hover), matching the regime engine, transition matrix and playbook. "International Macro" is renamed
  "Regional Equity Regimes" in the sidebar, command palette and labels, moved from Economies to Cross-asset, and its
  help says it reads equity momentum only. The "FRED / Yahoo is down" alerts were checked against
  `data/processed/monitor/events.jsonl`: they were real failures of the live server's 10-minute feed probe
  (11:15–11:29 and 11:35–11:39 UTC), coinciding with restarts and heavy test runs against FRED/Yahoo from the same
  machine, already filtered by the 45 s confirmation in `api/ops_monitor.py` — so no change: muting them would also
  hide real outages.

* **Follow-up — curve retries.** A curve build missing an issuer was cached for 3 h, so one slow ECB answer blanked
  the euro-area tab for hours. `curves.curves()` now retries each missing issuer on its own in a background thread
  (callers never wait), at most every 10 minutes, and merges a curve it gets until the next full build has it; the
  tab shows the retry's own error meanwhile. At 2026-12-07 ~12:00 UTC the ECB data API answered 503 to every request,
  so the euro AAA curve will appear once it recovers. Tests: two cases in `api/tests/test_official_curves.py`.

* **Round 3 — national sources for the gaps (in progress).** A deeper search found keyless official sources:
  Japan CPI less fresh food and energy (Statistics Bureau 2025-base time series via e-Stat file download; 2.18 % Oct
  2026), Brazil IPCA-MS core (BCB SGS 4466, 12-month compounded; 4.41 %), China CPI excluding food and energy and the
  urban surveyed unemployment rate (NBS English press releases, parsed; 0.8 % and 5.1 % Oct), India PLFS monthly
  unemployment (MoSPI API, CWS 15+; 4.9 % Oct). Module `api/marketdata/national_stats.py`; tests
  `api/tests/test_national_stats.py` (7). Core inflation now covers **18 of 25** Global Macro economies; China and India
  unemployment filled. Remaining core gaps: India (no official core measure), Mexico (INEGI/Banxico need a free
  registered token), Indonesia (BPS key), South Africa (Stats SA publishes PDF/Excel only), New Zealand (quarterly,
  Stats NZ key).
  Hong Kong (Census and Statistics Department web-table API: composite CPI 2.2 %, underlying CPI 2.0 %, SA
  unemployment 3.8 %, real GDP +5.2 % y/y in Q3) and Singapore (SingStat Table Builder API: CPI 1.9 %, MAS core 1.5 %,
  SA unemployment 2.0 % in Q3, real GDP +6.1 % y/y) went from almost empty rows to full macro rows; core inflation
  now covers **20 of 25** economies. HK/SG bond yields stay blank: HK has issued no 10-year Exchange Fund Notes since
  2015 and MAS publishes no documented yield API.
  **Wage growth** column added for 12 economies, each with its own measure named on the value: US Atlanta Fed median
  wage tracker (3.9 %, Sep), UK ONS regular pay KAI9 (3.5 %), Canada LFS average hourly wage (StatCan vector
  2132579; 2.4 %, Nov), Australia ABS Wage Price Index (3.5 %, Q3), euro area and DE/FR/IT/ES/NL/SE/NO Eurostat
  hourly wages and salaries (labour cost index; EA 3.6 % Q3), with the ECB wage tracker's forward quarters in the
  euro-area tooltip (2.8 % for 2026-Q4). Japan's Monthly Labour Survey has no machine-readable listing reachable here.
  **Weekly Activity Trackers** panel (Models, after GDP Nowcast; `api/activity_trackers.py`,
  `GET /api/v1/macro/activity-trackers`): US Weekly Economic Index (FRED WEI; 3.75 for the week of 28 Nov),
  Bundesbank Weekly Activity Index (SDMX API; 0.73, week of 23 Nov) and the Czech National Bank Rushin index (xlsx;
  0.75, week of 2 Nov), each with its scale, 4/13-week change and a one-year sparkline. Checked and left out: OECD
  Weekly Tracker (under revision, no data since 2023), WIFO weekly index (file ends July 2026), NIESR GDP tracker (PDF
  only). Tests: `api/tests/test_activity_trackers.py` (4), `ActivityTrackersSection.test.tsx` (2).
  **Business cycle outside the OECD:** Taiwan's NDC leading index with the trend removed (data.gov.tw dataset 6099;
  104.6 in Oct, expansion) joins the main table and the world breadth, since it is on the same 100 = trend basis as the
  OECD CLI (marked †). Malaysia (OpenDOSM leading index y/y and its diffusion index; latest Aug, graded stale) and
  Singapore (SingStat quarterly business expectations, net balances; manufacturing +24, services +15 in Q3) appear in a
  separate "national indicators" block with their own units, kept out of the breadth figures. Board coverage: 38 of 50
  on the OECD scale plus 2 national. Still uncovered: Hong Kong (the C&SD business tendency survey downloads only
  through a JavaScript page), Thailand (Bank of Thailand API needs a registered key), Philippines (BSP surveys are
  quarterly PDFs), Saudi Arabia, Qatar, Kuwait, Egypt (only licensed PMIs), Iceland, Vietnam, Argentina (the
  datos.gob.ar API returned HTTP 521 on 2026-12-07; its UTDT consumer-confidence series is worth retrying).

## 4b. Round 4 — new global datasets (Bloomberg-gap sources)

The terminal already covers ~200 Bloomberg-style functions in Markets mode (WIRP, BTMM, AUCT, ECFC, CDSX, SPF, GC,
FWCV, CRED, EIA, TIC…). A gap check found six cross-country datasets a macro desk uses that were missing, all free and
keyless; they share one module (`api/global_data.py`, `GET /api/v1/macro/dataset/{id}`) and one panel component
(`GlobalDatasetSection`):

| Panel | Source | Latest (2026-12-07) |
|---|---|---|
| Central-Bank Balance Sheets | FRED (WALCL, ECBASSETSW, JPNASSETS), SNB data portal, FX FRED H.10 | Fed/ECB/BoJ/SNB $18.2tn, −2.5 % in 12 m at constant FX |
| Supply Chain & Policy Uncertainty | NY Fed GSCPI (xls); Davis Global EPU (xlsx) | GSCPI 1.08σ (Nov, 89th pctile); GEPU Jul |
| Job Postings (Indeed) | Indeed Hiring Lab GitHub CSVs, 11 economies | to 13 Nov (tracker updates ~monthly) |
| House Prices | BIS WS_SPP real and nominal y/y | 44 economies, 2026-Q2 |
| Currency Valuation (REER) | BIS WS_EER real broad, vs 10-year average | 47 economies, Oct |
| Commodity Prices (World Bank) | Pink Sheet xlsx (link scraped from the WB page) | 26 series incl. LNG, iron ore, fertilisers, Nov |
| Government Debt & Deficits | IMF WEO via the DataMapper API (debt and overall balance, % GDP, with projections) | all 50 markets, 2026–2031 |
| US Federal Finances | Treasury Fiscal Data API (debt to the penny, average rates); MTS and BEA via FRED | 12 m deficit $2.1tn (6.4 % GDP), debt $40.8tn, avg rate 3.63 %, interest 4.0 % GDP |

The IMF API refuses a browser-style User-Agent (403) and accepts the library default, so that call sends none. Two bugs found by the tests before commit: a one-cell spreadsheet row broke the Pink Sheet header search, and a prior
value of exactly 0 (common for the GSCPI) was treated as missing in the change columns. Tests:
`api/tests/test_global_data.py` (9), `GlobalDatasetSection.test.tsx` (2). Checked and not used: ICI money-market fund
assets (site refuses automated requests), CPB World Trade Monitor (no stable data URL found), BoJ Time-Series API (works
keyless since Feb 2026 — FRED's BoJ mirror used instead for consistency; the BoJ API is the fallback).

## 5. What is left

* Needs a free registered key (your call to register): Mexico core inflation (INEGI or Banxico SIE token), Indonesia
  core inflation and unemployment (BPS Web API key), Thailand business sentiment (Bank of Thailand API key), New
  Zealand core inflation (Stats NZ API key), Japan wages (e-Stat API app ID).
* No official source: India core inflation (MoSPI publishes no core measure); Gulf and Egypt business surveys (licensed
  PMIs only).
* Retry later: Argentina (datos.gob.ar API down), Hong Kong business tendency survey (JavaScript download page).
* HK and SG bond yields (no current 10-year Exchange Fund Notes; no documented MAS yield API).
