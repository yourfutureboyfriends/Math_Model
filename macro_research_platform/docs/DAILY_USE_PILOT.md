# Two-week daily-use pilot — checklist and defect log

Start: the first working day after this round (2026-11-16). End: two weeks later. Local use only; nothing here
places orders or moves money.

## Daily (≈10 minutes)

| # | Check | Where | Expected |
|---|---|---|---|
| 1 | Sign in; the top bar shows LIVE or STALE, not ERROR | Any workspace | If ERROR: note the time, press Refresh data once, log it |
| 2 | Open one sidebar entry low in the list (e.g. Trading → Risk Analytics) | Sidebar | The view lands on that panel and stays there |
| 3 | Risk Analytics → Returns | Trading | VaR/CVaR read "x.xx% loss" (or "gain" if even the tail gained), "worst k of n days", method under *How VaR and CVaR are measured* |
| 4 | Watchlist (`W`) | Markets | Each row has a price date (or a time for live crypto); "old" only on bars more than 4 days back (2 for crypto); footer names the source and the response time |
| 5 | Export (97) on the watchlist once a week | Markets → W | CSV has Source, Feed and Fetched-at columns and the `#` note rows; numbers are plain numbers |
| 6 | One Markets page you rely on | Markets | Content within a few seconds, or a stated reason (e.g. a provider refusal) — never an endless "Loading…" |
| 7 | ML → Jobs & health → Operational status | ML | Note any degraded component and any missed schedule; do **not** treat elapsed days as reliability |
| 8 | PE workbench, when used | PE | Sources = uses; a negative-equity exit shows the wipe-out warning, MOIC 0.0×, IRR −100% |

## Weekly

* Run the latency probe once with the app freshly started and once warm, appending to the log:
  ```bash
  .venv/bin/python macro_research_platform/scripts/measure_markets_latency.py --samples 3 --upstream --log macro_research_platform/data/latency_markets.jsonl
  ```
* Look at ML → Jobs & health → Schedules: count runs that were `catch_up` (submitted late because the app was not
  running at the due time) and `missed`.
* Confirm a new verified backup exists for each day the app ran (`data/backups/ml/<UTC stamp>`).

## Defect log (copy one block per issue)

```
Date / time (local):
Workspace and page (e.g. Markets → W, Trading → Risk Analytics):
Signed in as (role only, no password):
Intended task:
Expected behaviour:
Actual behaviour:
Data / source timestamp shown on screen (price date, "retrieved", "as of"):
Reproduction steps:
  1.
  2.
  3.
Severity:  P0 wrong number or data loss | P1 blocks the task | P2 workaround exists | P3 cosmetic
Evidence (screenshot path, exported CSV, console message):
Recurs? (first time / seen before on …):
```
