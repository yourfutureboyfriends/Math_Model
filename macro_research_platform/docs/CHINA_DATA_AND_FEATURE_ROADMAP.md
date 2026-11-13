# Free China transport data and program roadmap

Research date: 11 November 2026. Implementation updated: 12 November 2026.

## Free methods and implemented integration

| Source | What it supplies | Coverage and access | Integration |
| --- | --- | --- | --- |
| CAAC monthly KPIs | Carrier passengers, cargo/mail carried, airport cargo throughput and airport movements | Public English PDF releases; delayed monthly statistics, not tracking positions | Discover the latest three releases, parse supported labelled measures, retain monthly/YTD columns and source hashes, convert 10,000-unit values |
| Ministry of Transport | National and selected port cargo, foreign-trade cargo and container throughput | Public XLSX releases; cumulative January-to-report-month values | Discover latest release, read the published worksheet, retain national total separately from ports, convert tonnes and TEU |
| adsb.lol | Recent receiver-observed aircraft around Chinese hubs | Free public API; ODbL, volunteer coverage, no guarantee of complete mainland or ocean coverage; provider requests contact for production use | Explicit hub query, shared rate gate and 60-second server cache; add valid fresh fixes to the flight map |
| Existing OpenSky and regional queries | Receiver position samples | Access and coverage limits remain; an empty sample is not zero flights | Existing map integration retained; provider-clock handling corrected in regional sweeps |
| adsb.fi | Community receiver positions | Personal/non-commercial usage unless otherwise agreed; public rate limit one request/second | Existing connector migrated from deprecated regional v2 to v3; not represented as an unrestricted commercial data source |
| Hong Kong Civil Aviation Department | Aircraft movements, passengers and freight since 1998 | Public official statistics; Hong Kong is a separate reporting jurisdiction | Source link provided; this release does not claim an automated Hong Kong workbook adapter |
| Existing IMF PortWatch / Global Fishing Watch | Estimated port trade and historical AIS presence | Different statistical definitions and clocks; applicable source access terms | Existing separate panels retained; never substituted for official measured cargo or live vessel fixes |

No paid credentials, account registrations or commercial feeds are activated by the China panel. Public access does not establish unrestricted redistribution rights. Mainland passenger/cargo aggregates do not fill gaps in individual aircraft or ship locations.

## Implemented interface

Markets → Shipping tracker or Flight tracker → **China transport — free official data**. Load the panel on demand. Both statistical sources fail independently. Last successful source snapshots persist locally; a bundled, inspected September 2026 snapshot is the initial fallback. Retained values display capture time and an explicit failure to verify a newer release. Source pages and attachments remain linked, and values with unsupported layouts are withheld. Exports include retrieval time, source URLs, hashes and reporting periods. The flight panel additionally supports manual receiver samples for PVG, CGO, EHU, CAN, SZX, PEK and HKG. Freshness and altitude filters still apply after adding reports to the map.

Aircraft movements count take-offs and landings, not unique aircraft or unique flights. Carrier cargo/mail carried differs from airport cargo throughput. TEU measures containers, not cargo tonnage or export value. Port totals must not be added to their constituent ports. Changes in receiver counts cannot be read directly as changes in economic activity.

## Applied research

Open **China research & surveillance** inside the China transport panel on either tracker. Private captures, disclosure links and review state use the existing authenticated fund/account scope.

| Feature | Delivered behaviour | Evidence requirements and limits |
| --- | --- | --- |
| Publication and revision alerts | Explicit capture of official releases; immutable versions, exact numeric changes, separate baseline/new-period/revision/attachment-change events, review controls and raw attachment downloads | Capturing is manual. Server receipt time establishes when this system knew a release. Retained snapshots and newly backfilled periods are labelled; neither creates historical knowledge. |
| China activity dashboard | Month-aligned captured CAAC and MOT measures, on-demand official NBS manufacturing PMI, and a separate PortWatch trade proxy | Monthly carrier cargo, cumulative port throughput, diffusion indices and daily estimates retain separate definitions and windows. Missing observations remain missing. |
| Coverage-aware map diagnostics | Feed acquisition failures, stale diagnostics, provider limits and empty regional samples shown separately | Comparable receiver footprints are unavailable, so traffic-collapse alerts are withheld. Zero observations do not establish zero activity. |
| Lunar New Year comparisons | Complete January–February carrier cargo comparisons; on-demand daily PortWatch comparisons around the 2026 and 2025 Lunar New Year dates, using matched terminal cohorts | Official calendar links are displayed. Missing/conflicting daily observations remain missing; incomplete provider responses withhold totals. This is not a full seasonal adjustment or a claim of identical receiver coverage. |
| Company and portfolio exposure links | Dated disclosure URL, company, port/hub/corridor, qualitative or quantified exposure, optional same-company investment case and pinned release version; current holding relevance | User assertions require review. Unknown exposure remains unknown; no automatic causal or P&L attribution. Event links show current research relationships. |
| Multilingual disruption discovery | On-demand English/Chinese original-language GDELT reports, canonical URL/title deduplication, original report links and indexing timestamps | Reports are unverified discovery. Indexing time is not event time; a headline does not confirm operational impact. |
| Source terms and health registry | Dated use/attribution notes, source clocks, cache budgets, documentation links and versioned registry capture alongside releases | A reviewed terms summary is not a licence grant. Existing diagnostics show acquisition failures; unsupported source layouts fail explicitly. |
| Transport nowcast validation | Expanding AR(1) versus persistence, first-observed vintages, availability checks, out-of-sample errors and empirical error ranges | Requires 36 training pairs and 12 test months. Backfilled historical documents do not create past forecasts. No production forecast is deployed; sufficient data and model review remain necessary. |

### Usage

1. Load the China transport panel, then select **Capture releases & check changes** to establish an account baseline or compare subsequent releases. Capture does not schedule background monitoring.
2. Review events and download their exact source attachments. Add sourced company exposure links to connect releases with investment cases and current portfolio relevance.
3. Use Activity for official monthly context and optional holiday comparisons; Disruptions for manual news discovery; Source health for acquisition diagnostics and terms.
4. Validation remains explicit about insufficient evidence until a genuine first-observed history supports testing. The engine does not fabricate missing values or forecast performance.

Raw attachments are content-addressed and checksum-verified. A bundled inspected snapshot supports initial fallback; it remains visibly retained. Official websites and volunteer APIs can be unavailable, and public sources do not provide complete mainland aircraft or cargo manifests.

## Primary sources

- CAAC KPI releases: https://www.caac.gov.cn/English/Research/Data/KPIS/
- Example inspected CAAC release: https://www.caac.gov.cn/English/Research/Data/KPIS/2026year/202610/t20261020_231897.html
- MOT port releases: https://www.mot.gov.cn/shuju/tongjishuju/gangkoutuntuliang/
- Example inspected MOT release: https://xxgk.mot.gov.cn/jigou/zhghs/202610/t20261026_4226689.html
- Hong Kong CAD: https://www.cad.gov.hk/english/statistics.html
- adsb.lol API: https://api.adsb.lol/docs and https://www.adsb.lol/docs/open-data/api
- adsb.fi endpoints and terms: https://github.com/adsbfi/opendata/blob/main/README.md
- OurAirports airport coordinates: https://ourairports.com/airports/ZHEC/ and https://ourairports.com/airports/ZHCC/
- NBS manufacturing PMI and sub-index definitions: https://www.stats.gov.cn/english/PressRelease/202611/t20261103_1965735.html
- IMF PortWatch trade methodology research: https://www.imf.org/en/publications/wp/issues/2026/05/19/nowcasting-country-level-trade-estimates-using-imf-portwatch-576176
- Official 2026 Lunar New Year calendar: https://www.labour.gov.hk/eng/news/latest_holidays2026.htm
- Official 2025 Lunar New Year calendar: https://www.labour.gov.hk/eng/news/latest_holidays2025.htm
- ALFRED vintage support: https://fred.stlouisfed.org/docs/api/fred/alfred.html
- GDELT DOC API: https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/amp/

## Local development service

The current preview uses the updated main API on loopback port 8000 and Vite on 5173. The API preview runs with `--lifespan off` to avoid starting trading jobs, collectors and schedulers during interface verification. Normal application startup is required for those background services. The optional Vite `VITE_CHINA_API_PORT` override is not needed for this setup or deployment.
