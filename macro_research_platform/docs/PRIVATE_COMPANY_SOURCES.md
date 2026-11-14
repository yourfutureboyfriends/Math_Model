# Private-company sources worldwide — research and capability matrix

Researched 2026-11-14. "Live-checked" = one read-only request from this machine returned real records on that date.
"Documented only" = access conditions taken from official pages or known requirements, not exercised here. Nothing
was purchased, no account was created, and no CAPTCHA, login or paywall was bypassed.

Legend — **Discovery**: search by name/filters returns matching companies. **Lookup**: fetch one company by its number.
**Fin**: financial figures. **Own**: ownership / control. **Pub/priv**: whether the source itself classifies listing.

## 1. Implemented integrations (this round)

| Source | Jurisdictions | Discovery | Lookup | Fin | Own | Access | Auth | Licence / terms | Pub/priv | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| [GLEIF LEI API](https://www.gleif.org/en/lei-data/gleif-api) (`api.gleif.org/api/v1`) | Worldwide, **only entities holding an LEI** | Yes (name, full text incl. non-Latin, country, legal form, status) | Yes (LEI) | No | Yes — direct and ultimate accounting-consolidation parents | REST JSON | None | [CC0](https://www.gleif.org/en/meta/lei-data-terms-of-use); no implied endorsement; availability not guaranteed | No (legal form only) | **Live-checked** |
| [Recherche d'entreprises](https://www.data.gouv.fr/dataservices/api-recherche-dentreprises) (`recherche-entreprises.api.gouv.fr`) | France (Sirene + RNE) | Yes (name, NAF, department, legal form code, employee band, status) | Yes (SIREN) | Partial (`finances`: CA / résultat net where published) | No (directors not used) | REST JSON | None | Open government data (Etalab); rate limit not officially published — users report 429s, so the adapter limits itself | No | **Live-checked** |
| [Brønnøysund Enhetsregisteret](https://data.brreg.no/enhetsregisteret/api/dokumentasjon/en/index.html) | Norway | Yes (name, org form e.g. AS/ASA, NACE, municipality, foundation date, employees) | Yes (org. no.) | No (accounts are a separate register) | Group flag (`erIKonsern`) only | REST JSON, nightly bulk | None | [NLOD 2.0](https://data.norge.no/nlod/en/2.0) | Org form ASA = public limited (not necessarily listed) | **Live-checked** |
| [PRH YTJ open data v3](https://avoindata.prh.fi/en/ytj/swagger-ui) | Finland | Yes (name, company form, business line, registration dates, location) | Yes (Business ID) | No | No | REST JSON | None | PRH open data (CC BY 4.0) | No | **Live-checked** |
| [CRO Open Data](https://opendata.cro.ie/) companies dataset | Ireland | Yes (full-text over name/address; type, status, NACE) | Yes (company number) | No (financial-statements dataset exists, not integrated) | No | CKAN datastore API + CSV | None | CC BY 4.0 | `company_type` (Private / PLC …) | **Live-checked** |
| [ARES](https://ares.gov.cz/) economic subjects | Czech Republic | Yes (name, legal form, CZ-NACE) | Yes (IČO) | No | No | REST JSON (POST search) | None | Public administration open data | No | **Live-checked** |
| [data.gov.sg — ACRA/UEN entities](https://data.gov.sg/) | Singapore | Yes (name full text; entity type, status, issue date, postal code) | Yes (UEN) | No | No | CKAN-style datastore API | None (low no-key rate limit; [key available](https://guide.data.gov.sg/developer-guide/api-overview/api-rate-limits)) | [Singapore Open Data Licence 1.0](https://data.gov.sg/open-data-licence) — attribution required | Entity type only | **Live-checked** |
| [Companies House API](https://developer-specs.company-information.service.gov.uk/) | UK | Yes (advanced search) | Yes | Accounts are documents (not extracted) | PSC (control bands) | REST JSON | **API key (free)** | Open Government Licence | No | Fixture-tested; **no key here** |
| [Corporations Canada](https://ised-isde.canada.ca/site/corporations-canada/en) federal API | Canada (federal corporations only; not provincial) | **No** | Yes (corporation number) | No | No | REST JSON | None for lookup | Open Government Licence – Canada | No | **Live-checked (lookup only)** |

## 2. Researched, not integrated

| Source | Jurisdiction | What it offers | Blocker |
|---|---|---|---|
| ABN Lookup web services | Australia | Name search, ABN lookup | Needs a registered GUID (free, but registration) — [abr.business.gov.au](https://abr.business.gov.au/Tools/WebServices) |
| ASIC company dataset | Australia | Weekly CSV of all companies (ACN, type: APTY = proprietary/private, status) | Bulk download (~hundreds of MB); not imported this round — [data.gov.au](https://data.gov.au/data/dataset/asic-companies) |
| NZ Companies Office API | New Zealand | Search, entity details, shareholdings | Subscription key via api.business.govt.nz (free registration) |
| Corporate Number Web-API (NTA) | Japan | Name search, corporate number | Application ID required (registration, approval takes time); bulk download alternative |
| gBizINFO | Japan | Corporate info incl. some financial items | API token (registration) |
| OpenDART | South Korea | Disclosures of listed and externally audited companies (incl. some private) | API key (registration) |
| MCA21 / data.gov.in company master | India | Company master data by state | No public MCA API; data.gov.in needs a key; datasets are periodic snapshots |
| NECIPS (国家企业信用信息公示系统) | Mainland China | Registration facts | Website only, CAPTCHA; automated access not permitted — **manual records only** |
| ICRIS / e-Search | Hong Kong | Company particulars | Paid per search; no free API — **manual records only** |
| Handelsregister / Unternehmensregister | Germany | Register extracts | No free API; terms restrict automated retrieval — GLEIF covers LEI holders; otherwise manual |
| KVK Handelsregister API | Netherlands | Search, profiles | Paid API key |
| CVR (Virk) | Denmark | Full register | System-to-system credentials on application |
| e-Business Register open data | Estonia | Daily bulk files | Bulk only; not imported this round |
| KBO/BCE open data | Belgium | Monthly bulk | Registration for download; not imported |
| Receita Federal CNPJ open data | Brazil | Full CNPJ base (bulk, very large) | Bulk only; third-party lookup APIs (e.g. BrasilAPI) return partner personal data and are not official — not used |
| CIPC | South Africa | Company search | Paid / registered access |
| State registries (Delaware, etc.) / SEC EDGAR | United States | No national company registry; EDGAR covers SEC filers (mostly public; Form D shows private offerings) | Per-state websites (many CAPTCHA/paid); EDGAR Form D not integrated this round |
| OpenCorporates | Many | Aggregated registers | Free API only for qualifying open-data projects; otherwise paid — not used |

## 3. Country/region capability matrix (as shipped)

| Region | Discovery works | Lookup only | Manual sourced record |
|---|---|---|---|
| UK & Ireland | Ireland (CRO); UK when `COMPANIES_HOUSE_API_KEY` is set | — | Any |
| Continental Europe | France, Norway, Finland, Czech Republic; LEI holders everywhere (GLEIF) | — | Germany, Netherlands, others |
| US & Canada | LEI holders (GLEIF) | Canada federal (number) | US state registries, provincial Canada |
| HK, mainland China, Singapore | Singapore (data.gov.sg); LEI holders (GLEIF) | — | Hong Kong, mainland China |
| Japan, Korea, India | LEI holders (GLEIF) only | — | National registries (keys/registration required) |
| Australia & NZ | LEI holders (GLEIF) only | — | ABN/ASIC/NZ (key or bulk) |
| Latin America | LEI holders (GLEIF) only | — | National registries |
| Middle East & Africa | LEI holders (GLEIF) only | — | National registries |

GLEIF discovery returns only entities that hold an LEI — typically larger companies, regulated entities, funds and
issuers. It is real discovery in every region but far from complete coverage of private businesses.

## 4. Expansion backlog (realistic)

1. Register free keys/IDs the user controls: Companies House (UK), ABN Lookup (AU), NZ Companies Office, Japan NTA, OpenDART.
2. Bulk imports with nightly refresh: ASIC (AU), Estonia, Brreg full set, Brazil CNPJ (needs storage planning).
3. Filed financials: CRO financial statements (IE), Brreg annual accounts register (NO), Companies House iXBRL accounts.
4. US private fundraising evidence from SEC Form D data sets (quarterly bulk), as *fundraising evidence*, not discovery.
5. Manual-import templates per jurisdiction (CSV with source URL per row).

## 5. Verification (2026-11-14)

### Live read-only checks (one query each, from this machine)

| Adapter | Query | Result |
|---|---|---|
| GLEIF | "Toyota Boshoku", JP | 1 record; Japanese legal name kept; legal form 株式会社 → classification **unknown** (listed and unlisted share that form) |
| France | "boulangerie" | 8,357 matches with private-form filter; SARL/SAS forms → private evidence; filed revenue / net income where published |
| Norway | "bakeri" | 321 (AS) results; employee count with register date; group flag |
| Finland | "leipomo" | 537 (OY) results; ceased companies shown as ceased (status cannot be filtered) |
| Ireland | "bakery" | 233 active private companies (after fixing the dataset's `"Normal "` status value) |
| Czech Republic | "pekarna" | 150 s.r.o. results |
| Singapore | "bakery" | 1,409 results; legal form unknown by design (source does not distinguish private from public "Local Company") |
| Canada | 4359372 | lookup returned the corporation; name search not available |
| UK | — | not live-checked: no Companies House key in this environment |

In the browser (signed-in admin, read-only), "solar" across France, Norway, Singapore and Japan with GLEIF on: 7 sources
answered in 14 s, 86 results shown, each with its own count and hidden-by-classification counts (Singapore hidden by
default, Japan 20 of 23 hidden as unknown). A French profile showed filed figures with currency, period and an unstated
scope. "Research this company" → "Model a buyout" opened the workbench with no ticker, EUR, and empty revenue/EBITDA.
375 px layout: no horizontal overflow.

**Defect found and fixed during the browser pass**: the workbench mount effect runs twice in development; the second
run lost the pending private company and the illustrative defaults (USD, revenue 500, EBITDA 100) overwrote it — the same
race affected the Markets "LBO" hand-off. Fixed by reading the hand-off without consuming it and ignoring superseded
runs; regression test `WorkbenchHandoff.test.tsx` renders under StrictMode.

Not exercised in the browser: saving to the live fund's shortlist (would write to your data) — covered by isolated
HTTP tests (idempotent create, duplicate decision round trip, 409 on stale versions, tenant isolation).

### Remaining country-level gaps

UK discovery needs a key; no discovery for Germany, Netherlands, Spain, Italy, Sweden, Denmark, Switzerland, Belgium,
Austria, Poland, Portugal, Luxembourg, Estonia, the US (no national register), Mexico, Brazil, Chile, Colombia,
Argentina, Hong Kong, mainland China, Japan, Korea, India, Australia, New Zealand, Middle East and Africa beyond GLEIF's
LEI holders. Filed financials are connected only for France (where published). Ownership: GLEIF consolidation parents
and UK PSC (corporate controllers) only.


## 6. Discovery coverage vs private-status verification coverage

Finding companies and establishing that they are private are separate abilities.

| Source | Can find companies | Private-status evidence | Parent / group evidence |
|---|---|---|---|
| GLEIF | worldwide, LEI holders only | ISO 20275 legal form, only where the form name is unambiguously private or public | direct / ultimate accounting-consolidation parent (profile) |
| France | yes | legal category code (SARL / SAS = private; SA = public form) | none |
| Norway | yes | org form (AS = private; ASA = public form) | group flag only — role not stated |
| Finland | yes | company form (OY / OYJ) | none |
| Ireland | yes | CRO company type | none |
| Czech Republic | yes | legal form code (112 / 121) | none |
| Singapore | yes | **none** ("Local Company" covers both) | none |
| Canada (federal) | lookup only | **none** | none |
| UK (key needed) | yes | company type (ltd / plc) | corporate PSC (profile) |

Measured live on 2026-11-14 (first page of one query each, legal-form filter off, all categories included):

| Source | Query | Results | Private evidenced | Unknown | Public form |
|---|---|---|---|---|---|
| France | boulangerie | 20 | 19 | 0 | 1 |
| Ireland | bakery | 20 | 20 | 0 | 0 |
| Czech Republic | pekarna | 20 | 17 | 3 | 0 |
| Finland | leipomo | 69 | 42 | 27 | 0 |
| Norway | bakeri | 20 | 1 | 19 (mostly sole traders / other forms) | 0 |
| Singapore | bakery | 20 | 0 | 20 | 0 |
| GLEIF Germany | solar | 20 | 15 | 5 | 0 |
| GLEIF Japan | solar | 20 | 0 | 20 | 0 |
| GLEIF United States | solar | 20 | 0 | 20 | 0 |
| GLEIF Brazil | solar | 11 | 3 | 8 | 0 |
| GLEIF South Africa | solar | 7 | 1 | 5 | 1 |

These are single samples, not coverage rates. In Singapore, Japan and the US, discovery works but private status is
not verified; those results appear only when "Classification unknown" is included.

## 7. Private-company → LBO hand-off and persistence (verified)

* No template company figures or public-market inputs: no ticker, price, market cap or take-private premium. Template
  structure assumptions (multiple, leverage, rates) are labelled as such.
* The company's currency and registry identity are kept.
* Revenue / EBITDA, in order of precedence:
  1. Analyst-entered shortlist figures, with their stated basis.
  2. Otherwise the latest filed figure of the same metric, only in the model's currency and in plain currency units.
     It is labelled with its period, kind, source and extraction, and as an annual figure, not LTM.
  3. Otherwise blank, with the reason: a currency mismatch with no conversion, other units, or EBITDA not reported.
* The hand-off opens a new, unsaved model. A kept session draft and saved pipeline deals are never modified.
* Tests:
  * `privateLboInputs.test.ts` (5)
  * `WorkbenchHandoff.test.tsx` (2, under React StrictMode)
  * Isolated save → reload → update → reload over HTTP with a throwaway account and database
    (`test_private_company_routes.py::test_save_reload_update_keeps_identity_currency_and_sourced_financials`)
  * Reopen from the reloaded record → hand-off payload (`InvestmentSourcing.test.tsx`)
  * The live fund's shortlist was not modified.

## 8. Final automated results (2026-11-14)

| Check | Result |
|---|---|
| Backend, offline suite — run 1 (worldwide round before the category split) | 2,226 collected · 2,197 passed · 29 skipped · 0 failed · 0 errors · 0 deselected |
| Backend, offline suite — run 2 (final code of this round) | 2,228 collected · **2,198 passed · 29 skipped · 1 failed** · 0 errors · 0 deselected |
| The run-2 failure | `test_pyflakes_gate.py`: undefined name `e` at `api/routers/fund.py:947` — a file being edited concurrently by the separate Trading session, not part of this round. Every test of this round passed. |
| Skips | the same 29 environment gates (network / live dashboard / opt-in scans) |
| Frontend (final code) | 124 files, **814 passed**, 0 failed; type check 0 errors; lint 0 errors; production build OK |

The backend run 2 tree also contained the Trading session's uncommitted work-in-progress (order-management modules,
`execution.py`, `fund.py`, `main.py`); that work is not part of this commit.
