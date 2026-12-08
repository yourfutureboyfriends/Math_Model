# Macro Terminal for Excel

Custom functions that read the platform from Excel (Mac or Windows), read-only:

| Function | Returns |
|---|---|
| `=MT.PRICE("AAPL")` | the latest price |
| `=MT.FIELD("AAPL,MSFT","price,pe,market_cap")` | a table, one row per symbol (a range of symbols works too) — like BDP |
| `=MT.HISTORY("AAPL","2025-01-01",,"close,volume","1d")` | date plus fields, oldest first — like BDH |
| `=MT.SERIES("CPIAUCSL","2020-01-01")` | a FRED macro series |
| `=MT.POSITIONS()` · `=MT.PNL()` · `=MT.RISK()` | your fund's positions, today's P&L explained, the factor risk model |
| `=MT.BASKET(3,"2y")` | a saved custom basket's index |

Fields for `FIELD` are the data grid's: price, change_pct, market_cap, pe, forward_pe, pb, ps, ev_ebitda, div_yield, beta,
eps, revenue, gross_margin, op_margin, roe, debt_equity, rev_growth, target, rating, sector, industry, country, name …

## Set up (once)

Run these from the project folder (`macro_research_platform/`).

1. **Create a key** in the app: Markets › My tools › **XL** (Excel connection) › Create key. It reads the fund you are
   in, is shown once, and can be revoked there.
2. **Trust a localhost certificate** (Excel only loads add-ins over HTTPS). This installs Microsoft's development
   certificate into your keychain and asks for your Mac password:
   ```
   cd frontend && npx --yes office-addin-dev-certs install && cd ..
   ```
3. **Start the add-in server** whenever you use the functions (the platform backend must be running):
   ```
   sh scripts/py.sh scripts/excel_addin_server.py
   ```
   It serves this folder at https://localhost:3443 and forwards only `/api/xl/...` to the backend (127.0.0.1:8000).
4. **Install the add-in in Excel for Mac** (sideload):
   ```
   mkdir -p ~/Library/Containers/com.microsoft.Excel/Data/Documents/wef
   cp excel-addin/manifest.xml ~/Library/Containers/com.microsoft.Excel/Data/Documents/wef/
   ```
   Restart Excel → Home › **Macro Terminal** › **Connect** → paste the key → *Save and test*.

On Windows: share a folder containing `manifest.xml`, add it under File › Options › Trust Center › Trusted Add-in Catalogs,
then Insert › My Add-ins › Shared Folder.

## Security

- Keys are read-only, per person and per fund; only a fingerprint is stored. Removing someone from the fund or
  disabling them stops their key. 120 requests a minute per key.
- The add-in server binds to 127.0.0.1, serves only the files listed in it, forwards only `/api/xl/`, and passes on
  only the `X-MT-Key` header. Its log shows request paths only — never keys or queries.
- The key is kept in Excel's add-in storage on this computer; *Forget* in the task pane removes it.
