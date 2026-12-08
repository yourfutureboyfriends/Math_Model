# Connected research workspace

Open Markets → My workspace → Research desk (`#mkt/rdesk`).

## Delivered workflows

1. Data inspection: market source bars expose captured metadata and bounded numeric-field inspection. Missing provider, date, units, currency, definitions and accounting basis remain explicit.
2. Portfolio-aware briefing: review status, linked investment cases and known direct invested weights determine a transparent priority score. Unavailable exposures remain unknown.
3. Investment cases: thesis, expectations, catalysts, invalidation, assumptions, risk review, decision and outcome; optimistic version control and exact evidence-version references with hashes.
4. Documents: import pasted or text-file report/transcript passages with original source URLs; compare matching instruments/document types, retaining exact text offsets and citations.
5. Linked workspaces: company, earnings, macro and portfolio presets, shared date context and saved layouts. Date range propagates to price charts. Currency, benchmark, return basis and scenario notes are research instructions; they do not automatically convert data or override model calculations.
6. Historical archive replay: server receipt and immutable version timestamps govern eligibility. Historical Launchpad mode replaces live pane contents with archived records; no capture means no reconstructed history.
7. Execution review: explicit expected, arrival and execution prices, side, quantity, fees, financing, borrow costs and dated FX inputs. Missing cost inputs prevent a complete net-cost claim. Paper and user-imported broker records are distinguished.
8. Performance and recovery: identical active GETs share work within the authenticated fund/session; successful replies have a short cache, manual refresh bypasses it. Market view modules load on demand. Archive validation pins saved versions and commits progress atomically, allowing restart from the last checkpoint.

## Boundaries

Documents and execution records are supplied by the user and are not independently verified. SHA256 checks establish archive integrity, not external source accuracy or investment approval. Historical replay does not provide uncaptured vendor vintages or reconstruct previously unavailable prices. Archive validation is resumable; arbitrary quant strategy execution is not resumed mid-calculation. Quant progress is persisted periodically and early cancellation is persisted.

All workbench endpoints use verified account and fund scope under `/api/v1/workflows/workbench`. Routes cover cases, briefing, documents/comparison, replay, execution review, coverage, bundles and archive jobs.

## Verification

Focused backend and frontend tests cover archive integrity, account isolation, optimistic edits, exact document offsets, cutoff leakage, execution arithmetic, checkpoint recovery, shared request cancellation, saved layouts, case forms and registered page mounting. TypeScript and production builds are also checked. The production build still reports large existing application chunks; lazy market views reduce eager market-module loading but do not remove every large shared dependency.
