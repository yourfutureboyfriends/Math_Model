# Research → OMS hand-off contract (not yet satisfied — hand-off unavailable)

State checked 2026-11-15 against commit `f0b2e13f` ("Trading: order management system …"): the OMS is committed
(`api/oms/`, `api/routers/oms.py`). Its single entry point is an **approved trade idea** (blotter, four-eyes approval
in `api/routers/fund.py`), claimed atomically by `api/oms/service.claim()` with a stable client order id
`MM-<fund>-<idea>-<attempt>`. Execution modes (`api/oms/modes.py`): `local_simulation` (default), `broker_paper`
(Alpaca paper, credentials + account check), `read_only_live` (data only); `live` is disabled (`LIVE_ENABLED = False`).

The Quant workspace does **not** route anything into the OMS. A Quant deployment is a paper simulation in the Quant
Trader; its frozen hand-off record (`quant_deployments.handoff`) says `oms.available = false`. The hand-off stays
unavailable until every requirement below is met. No second execution ledger may be created: executions,
positions and reconciliation belong to the OMS only.

| Requirement | Required content | Status today |
|---|---|---|
| Frozen strategy version | deployment id, `version`, `spec_hash`, `engine_version`, code hash, the decision record (`paper_decisions` id, `inputs_asof`, `weights_hash`, context with calendar, convention, cutoff) the order implements | Available in Quant (`quant_deployments`, `paper_decisions` from scheduled capture) |
| Account and execution mode | fund, OMS account/book, `execution_mode` ∈ {local_simulation, broker_paper}; never `live` | Not mapped: Quant deployments have a fund and a Quant book, not an OMS account |
| Instrument identity | each target symbol resolved by `api/oms/instruments.identify()` to a contract record (asset class, venue, currency, price unit, tick / lot when known); blocked classes (FX, futures, options, indices) refused; unresolved symbols block the whole intent | Not done: Quant symbols (Yahoo convention, option columns, FX) have no mapping status recorded |
| Sizing | target weights × the OMS account's NAV → share quantities with lot rounding, against the OMS's own positions (not the Quant paper NAV) | Not done |
| Approval and risk controls | one trade idea per instrument through the existing four-eyes approval and the fund's governance rules (halt, approved instruments, no short / leverage, order-size limits); governed models at the required gate | Existing in Trading; not invoked by Quant |
| Idempotent intent identifiers | `QNT-<deployment>-<inputs_asof>-<symbol>` stored on the trade idea, so re-running a decision cannot create a second idea; the OMS client order id remains the OMS's own | Not done |
| Ownership of executions / positions / reconciliation | the OMS ledger only; Quant reads fills back for reporting (broker-execution evidence) and never books them | Quant has no execution ledger (kept that way) |
| Evidence summary on the idea | evidence category counts (prospective / retrospective), last decision time, corrections, capability card | Available in Quant |

The Quant paper ledger's simulated fills are local paper accounting and must never be imported into the OMS ledger
as executions.

Until then: no broker-paper or live order is created from Quant, and no UI offers to send one.
