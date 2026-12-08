# Broker-paper trial plan and live-execution readiness

Status on 2026-11-15: **live execution is disabled** (`api/oms/modes.py`: `LIVE_ENABLED = False`; `EXECUTION_MODE=live`
resolves to `live_refused`; `mode: live` on an execute request → 409). **No broker-paper order has ever been sent by
this code.** Every broker test below is **NOT RUN**. Fixture-broker and fake-broker results are not evidence of
broker-paper behaviour.

Integration round 2026-11-15 (TRADING_CAPABILITY_AUDIT.md §7): the plan below is unchanged and ready to be put forward for
authorisation. It should be requested only on a revision whose repository gates pass: the lint gate currently fails on
warnings, so local simulation is **not accepted** yet. The trial must run on the same revision it is authorised for.

## A. Alpaca paper trial — plan (NOT RUN; needs separate, explicit authorisation)

### A.1 Authorisation (all required before any request reaches Alpaca)
- Written approval from the fund naming: the person running the trial, the date/time window, the Alpaca **paper**
  account number, the symbols and the maximum quantities below. Recorded in the fund's audit log
  (`audit_store.add_decision`, kind `broker_paper_trial_authorised`) before the first order.
- Credentials: paper keys only, placed by the account holder in the server's `.env` (`ALPACA_API_KEY`,
  `ALPACA_SECRET_KEY`), never typed into the app or a chat. `ALPACA_PAPER_ACCOUNT` set to the authorised account.
- Run on an isolated instance: scratch `DATABASE_URL`, `OMS_RECONCILER=1`, `EXECUTION_MODE=broker_paper`,
  `OMS_FIXTURE_BROKER` unset.

### A.2 Account and endpoint verification (stop if any fails)
1. `GET /api/v1/oms/status?verify=true` → `modes.broker_paper.verification` shows `paper: true`, environment
   `https://paper-api.alpaca.markets` (hard-coded in `adapters.PAPER_URL`), account = `ALPACA_PAPER_ACCOUNT`,
   status ACTIVE.
2. Negative checks: wrong `ALPACA_PAPER_ACCOUNT` → 503 and nothing sent; keys removed → 503, no simulation.
3. Asset metadata for each trial symbol: `GET /api/v1/oms/instrument/{sym}?mode=broker_paper` → `rules.available`,
   `tradable: true`, exchange not OTC.

### A.3 Scope
- Instruments: US-listed, highly liquid ETFs only — SPY, QQQ (NMS stocks; Rule 612 increments apply).
- Order types: market, limit; stop and stop-limit only in step 7. TIF: day. Session: regular hours only (the adapter
  does not support extended hours). No brackets (not implemented for this adapter), no fractional quantities, no short
  sales.
- Size: 1 share per order (step 4: 5 shares). Maximum outstanding exposure at any moment: 10 shares in total across
  symbols, at most 3 working orders. Abort if any position exceeds 10 shares.

### A.4 Cases (each: client order id, broker order id, OMS events, Alpaca dashboard screenshot)
| # | Case | Expected | Result |
|---|---|---|---|
| 1 | Market buy 1 SPY in regular hours | acknowledged → filled; one execution `<broker id>:cum:1`; position +1 at Alpaca's `filled_avg_price`; fee source `not_reported` | NOT RUN |
| 2 | Limit buy 1 SPY ≥ 5% below the market | HTTP 200 `acknowledged` (not 409); stays working; reservation 1 | NOT RUN |
| 3 | Cancel case 2 | `cancel_pending` until Alpaca reports `canceled` → `cancelled`; reservation released | NOT RUN |
| 4 | Marketable limit buy 5 QQQ near the open (partial fills possible but not guaranteed) | any partial fills recorded once each as cumulative increments; repeated reconciles add nothing | NOT RUN |
| 5 | Market sell to flatten cases 1 and 4 | positions return to 0 at Alpaca and in the platform book | NOT RUN |
| 6 | Lost response: block the POST response at a local proxy after Alpaca accepts | `submission_unknown`; reconcile by `client_order_id` finds the order; Alpaca shows exactly one order | NOT RUN |
| 7 | Stop / stop-limit sell 1 SPY far from the market, then cancel | acknowledged → cancelled; prices on the $0.01 grid | NOT RUN |
| 8 | Restart: stop the API after claim and again after acceptance; start with the reconciler | both settled from the database by client order id; no second order at Alpaca | NOT RUN |
| 9 | Reconnect: drop network for 60 s with a working order | lookups fail with "reconcile failed", nothing changes state; settles after reconnect | NOT RUN |
| 10 | Sub-penny limit (e.g. 450.123) | refused locally before sending (increment check) | NOT RUN |

### A.5 Evidence and pass criteria
- After every case: platform positions equal Alpaca paper positions for the trial symbols (`/v2/positions`); every
  Alpaca fill appears exactly once in `oms_executions` and `trades`; no Alpaca order exists that the OMS cannot name by
  client order id; reservations equal the remaining quantity of working orders.
- Pass: all cases match their expected column. Any mismatch is a fail and stops the trial.

### A.6 Stop conditions and cleanup
- Stop on: any unexpected fill, overfill, position > 10 shares, an order at Alpaca without an OMS record, an error not
  listed above, or the authorised window ending.
- Cleanup: request cancel for every working order (`/api/v1/oms/cancel-all`), confirm `canceled` at Alpaca
  (`GET /v2/orders?status=open` empty), flatten trial positions with market sells, verify both books at 0, record the
  outcome in the audit log, remove the keys from `.env`.

### A.7 Limits of a paper trial
Alpaca paper fills are simulated by Alpaca: queue position, partial-fill patterns, slippage and rejections differ from
live markets; fees are not reported per order. A passed trial verifies protocol handling (ids, statuses, reconciliation,
recovery), not execution quality.

## B. Live-execution readiness checklist (all open)

Governance: written authorisation of live trading and its limits; passed paper trial on the same revision; live account
pinned and verified by the adapter, with refusal tests for every other account; a code change (not configuration) to
enable live routing.

Order lifecycle: live adapter with client ids and lookup-before-retry; per-fill execution records (IBKR TWS:
`execDetails` with execId corrections, separate `commissionReport`, `reqExecutions` recovery — IB Gateway returns only
executions since midnight; IBKR Web API `cOID` / reply confirmations: **unverified**, IBKR Campus pages refused automated
access); duplicate and out-of-order handling verified against real broker message behaviour; cancel/replace;
broker-hosted brackets verified and labelled apart from application-managed exits.

Risk: venue tick and lot tables (Rule 612's amended $0.005 tick for tight-spread NMS stocks takes effect on the first
business day of November 2027 per SEC Release 34-105656 — the current rule would then be too strict for those names);
broker buying power / margin enforced; short-sale locate; kill switch tested end to end; limits on broker-confirmed
positions.

Data: live entitlements for every executable venue; `live` quote status required for market orders; reconciliation by
contract id (implemented for IBKR read-only) with breaks halting execution.

Operations: monitored reconciliation loop; backups covering `oms_*` and `trades`; runbook for `submission_unknown`,
overfills, unexpected exposure incidents, busts; per-order audit export.
