# Supply-chain evidence operations

The Markets supply-chain panel reads reviewed issuer documents and the local supply archive. The application scheduler checks each UK procurement feed hourly. Each source starts with the previous UTC day on first run, commits only fully downloaded publication windows and catches up by up to three days per run. A failed feed retries its outstanding day independently. The trade and ownership archive is stored under data/processed/supply_archive.sqlite.

Run these commands from macro_research_platform with the project Python environment.

| Operation | Command |
|---|---|
| Run due UK imports | `python -m api.marketdata.supply_archive` |
| Archive a GLEIF profile, direct/ultimate parents and reporting exceptions | `python -m api.marketdata.supply_archive --lei LEI` |
| Load an authorised shipment extract | `python -m api.marketdata.supply_archive --shipments extract.csv` |
| Recheck TSMC bilingual supplier names against the reviewed list | `python scripts/import_tsmc_suppliers.py` |
| Score the labelled direction-and-retrieval panel | `python -m scripts.benchmark_supply_retrieval` |

Set SUPPLY_SHIPMENT_CSV to a provider-delivered local CSV for hourly ingestion. Replace the delivery atomically when new records arrive. Shipment CSV columns are provider, shipment_id, shipper, consignee, departure (YYYY-MM-DD), origin, destination, goods and source_url (HTTPS). One row represents one shipment; use a stable row identifier for multi-line extracts. Physical movements appear in their own disclosure panel. Retain the original source and applicable display rights. A live vendor subscription or delivery must supply these records.

Group queries match an archived parent name or LEI. The group view includes observations of linked members under their own names. Observations become available on the date imported. A two-language release counts as one source. The evaluation labels test six source-specific directions across three documents; the scores describe only those labels.
