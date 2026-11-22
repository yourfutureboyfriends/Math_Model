# Valuation audit, 20 November 2026

The sample uses responses retrieved from the running local terminal on the audit date. Financials, quotes and peer inputs are provider snapshots, potentially cached. Every scenario for an issuer uses the same captured inputs and FX. The running API predates the latest checkout, so fixes were verified against the checkout through FastAPI's HTTP test client. The authenticated watchlist endpoint returned 401. SPY was taken from the previously visible watchlist. It is excluded from operating-company counts.

## Case results

Fair values and differences are in trading currency per share. Parentheses contain upside or downside against the captured quote. No analyst overrides were applied to these comparisons. The bullish house preset adds five percentage points to initial sales growth and two to target margin. The bearish preset subtracts five and three respectively.

| Issuer | Financial source and period | Quote | Base | Bullish | Bull Δ | Bearish | Bear Δ |
|---|---|---:|---:|---:|---:|---:|---:|
| Microsoft | SEC EDGAR TTM through 2026-09-30 | USD 494.885 | 384.01 (−22.40%) | 487.91 (−1.41%) | +103.90 | 294.65 (−40.46%) | −89.36 |
| Tencent | Yahoo Finance fiscal year ended 2025-12-31 | HKD 344.00 | 428.93 (+24.69%) | 539.40 (+56.80%) | +110.47 | 333.75 (−2.98%) | −95.18 |
| Caterpillar | SEC EDGAR TTM through 2026-09-30 | USD 523.6575 | 495.55 (−5.37%) | 662.54 (+26.52%) | +166.99 | 349.00 (−33.35%) | −146.55 |
| JPMorgan | Yahoo Finance TTM, period end unavailable | USD 318.14 | 283.45 (−10.90%) | Outside FCFF preset | — | Outside FCFF preset | — |

One of three bullish operating-company cases was below its quote. Zero of three were below Base. JPM used excess-return valuation. The separate DDM workflow applies to dividend payers; dividend distributions from an ETF previously triggered the same workflow. SPY returned 142.18 against 708.92 under that inappropriate model. The checkout rejects instruments identified as ETFs before building a company model.

All four company reports lack quote observation times. The older quote records did not carry a per-field provider label. The ingestion path uses Yahoo Finance regular-market or current price. The checkout now records the field and, for a regular-market price, its corresponding observation time when available. It does not backfill historical payloads with today's date.

## Attribution and evidence

Growth-first attribution reprices near-term sales growth against the base margin, then reprices the margin on the changed sales path. The second contribution includes the interaction. This explains the change from Base, rather than attributing the market's price to a particular belief.

| Issuer | Growth contribution to bullish value | Margin contribution | Interpretation |
|---|---:|---:|---|
| MSFT | USD 84.49 | USD 19.41 | Coherent remaining gap of USD 6.97. Under the bullish margin and other fixed assumptions, the solver requires 25.75% constant early growth. The preset gives 24.32% in year one and 25.66% thereafter through year three. |
| 0700.HK | HKD 84.39 | HKD 26.08 | Largest uplift from operating growth. Statements and risk-free input use CNY. The annual basis is explicit because four matching quarters were unavailable. |
| CAT | USD 107.92 | USD 59.07 | Growth drives the majority of the change. The recorded target margin holds today's margin. Whether that margin survives a machinery cycle is an analyst judgment. |

All three captured starting sales forecasts use analyst estimates. Captured capital turnover combines firm and industry data, including a period-aligned firm ratio for Tencent. MSFT and CAT use US benchmarks. The captured Tencent record identifies Emerging Markets, while the current provider mapping requests China for a China domicile. The audit retained the original benchmark for comparability. A fresh China-table retrieval was not independently verified.

Tencent's archived USD-per-unit rates are 0.15012310445 for CNY and 0.12757542729 for HKD. Base value was CNY 364.505943 per reported share and HKD 428.928715 per quoted share. The conversion uses quoted price and market capitalisation as a share-unit proxy. The archive records the FX values without an observation timestamp. No issuer-specific depositary ratio was independently verified. No audited issuer traded in pence. The current model labels the share count as the shares used in valuation and records Yahoo's implied or ordinary outstanding-share field on new intakes. A diluted-share reconciliation to the filing remains a desk data dependency.

## Independent reconciliation

For MSFT, every annual FCFF in the 30-year explicit-plus-fade schedule was rebuilt from the starting revenue and captured assumptions. For the explicit years, revenue growth, operating margin, tax and the blend between capex and sales-to-capital investment determine cash flow. During the fade, NOPAT grows at the fading rate and reinvestment is based on return on new capital. Cash flows were discounted at the annual rate path with mid-year timing. Figures below are USD billions except per-share amounts.

| Step | Amount |
|---|---:|
| Starting revenue | 346.445 |
| Year-one revenue, EBIT, operating tax | 413.378, 194.718, 39.479 |
| Year-one NOPAT less reinvestment | 155.239 − 116.490 |
| Year-one FCFF / present value | 38.749 / 36.760 |
| PV of all forecast cash flows | 2,444.971 |
| PV of terminal value | 412.394 |
| Enterprise value | 2,857.365 |
| Debt, cash and non-operating investments | −106.454, +64.509, +36.348 |
| Equity value | 2,851.768 |
| Reported share count, billions | 7.426195 |
| Value per share, USD | 384.014666 |

The terminal uses 4% growth, 10.75049% mature WACC and 10.75049% return on new capital. Terminal reinvestment consumes approximately 37.21% of next-year NOPAT. The reported minority-interest source was missing and the bridge used zero. CAT used zero for unavailable non-operating investments. The checkout explicitly flags these assumptions. No numerical discrepancy appeared through quoted value using these conventions.

## Export and verification

Both direct GET exports and browser-style POSTs were exercised against the checkout. Cached opening fair values for all four companies agreed with the corresponding API response within USD/HKD 0.000001 per share. Direct bullish exports for MSFT and Tencent matched their scenario results. Inspection found no external-link or VBA package parts in those two direct workbooks.

A manual 50% MSFT target margin replaced the bullish margin adjustment. The comparable base was 406.705136, growth added 89.938673 and the margin preset added zero. Raising the exported workbook's margin to 51% and recalculating using Moriah's own workbook calculator produced 506.3467247104507 against 506.3467247104508 from the API. This is an internal parity check. Desktop Excel automation was unavailable, LibreOffice was absent and the browser-control connection was unavailable. A desktop save/reopen and actual UI download remain open.

The checkout bounds posted bodies at 2 MiB before JSON parsing, validates forecast and sensitivity geometry, and checks core inputs and results against their archived record where present. Supplemental research remains displayed-snapshot evidence. Unarchived exports receive a provenance label and an independent comparison between the generated workbook result and the submitted headline. An altered archived fair value returned HTTP 422 and an oversized body HTTP 413. Focused tests cover zero-equity export and literal text. A complete security assessment and provider-data audit are outside these observed checks.

Controlled share-unit fixtures checked a GBP issuer quoted in pence (100 quote units per GBP of ordinary-share value) and a USD depositary line representing two GBP ordinary shares at USD 1.25 per GBP (factor 2.5). Removing recorded FX correctly made the valuation unavailable. These fixtures verify arithmetic and missing-data handling; the exact depositary entitlement still requires security-master evidence for a real listing.

## Files changed during this audit

- `api/marketdata/dcf.py` — instrument eligibility, quote and share provenance, fixed-snapshot currency conversion, missing equity-bridge disclosures.
- `api/routers/marketdata.py` — base-record selection, growth/margin comparison and bounded export requests.
- `api/workflows/model_archive.py` — shared checksum-verified archive reader.
- `api/marketdata/valuation_export.py` — report validation, archived core binding and unarchived workbook reconciliation.
- `api/marketdata/dcf_excel.py`, `api/marketdata/equity_excel.py`, `api/marketdata/valuation_layout.py` — share labels, numeric driver checks and literal heading handling.
- `frontend/src/components/markets/SecurityFunctions.tsx`, `frontend/src/types/markets/valuation.ts`, `frontend/src/pages/MarketsPage.tsx` — scenario attribution, snapshot selection and ticker-specific view state.
- `api/tests/test_dcf_excel.py` — focused regression checks.
- `docs/VALUATION_AUDIT_2026-11-20.md` — findings and verification record.
