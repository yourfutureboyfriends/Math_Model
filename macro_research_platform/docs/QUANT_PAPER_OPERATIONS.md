# Quant local paper operations

Modules: `api/quant/calendars.py` (sessions), `api/quant/paper_schedule.py` (scheduled decision capture),
`api/quant/paper_ledger.py` (decision-based accounting), `api/quant/sandbox.py` (bounded execution).
Everything here is a **local paper simulation**: no order reaches a broker, the OMS hand-off is unavailable
(`docs/QUANT_OMS_HANDOFF_CONTRACT.md`) and live execution is disabled.

## 1. Scheduled decision capture

* **Opt-in per deployment** (`PUT /api/v1/quant/trader/deployments/{id}/capture` — owner or admin; enable, pause /
  resume, execution convention `next_open` | `next_close`). Enabling is refused for unsupported calendars.
* **Scheduler**: APScheduler job `quant_paper_capture` every 5 minutes in `api/main.py`
  (`MACRO_PAPER_CAPTURE=0` disables it). Nothing depends on anyone opening a page; reading
  `GET …/deployments/{id}/paper` or the Quant Trader book never records a decision or stores ledger rows.
* **Window**: inputs session = the latest session whose close + 45 minutes has passed (exchange time, see §3);
  cutoff = the estimated execution instant of the next session − 5 minutes.
* **Idempotency and ownership**: one row per deployment × spec hash × inputs session (`paper_capture_runs`,
  UNIQUE); a conditional claim with a 15-minute lease means one worker computes it; failures are retried on later ticks
  (at most 5 attempts) until the cutoff. The decision itself is first-record-wins (`paper_decisions`).
* **Missed windows**: at or after the cutoff an unrecorded window is `missed`; a computation that finishes after the
  cutoff is `missed` and records nothing. Restart catch-up only considers the current window — past windows are never
  decided after the fact.
* **Status** (UI: Quant Trader card → "Decision ledger and scheduled capture"): enabled / paused, calendar group or
  the unsupported reason, the current window (inputs, cutoff), next window opening, last success, last failure with
  the error, missed windows, recent runs.

What a decision records (`paper_decisions.context`): deployment id and version, spec hash, engine version, instrument
identity (listing currency, quote currency, unit divisor, country, asset class — or "unavailable", never guessed),
calendar group, execution convention with the estimated session / instant / cutoff, account currency, cost
assumption (`cost_bps` per side and its basis), FX convention, inputs session, when the inputs became available (the
session close), the data's last date, when the data was loaded, and the decision time.

## 2. Decision-based accounting (the authoritative paper account)

`paper_ledger.compute` never re-runs a strategy and never recomputes historical targets. For each observed session after
deployment it:

1. finds the decision whose inputs session is the previous observed session and checks **eligibility**: same spec hash;
   recorded after the deployment was frozen; the strategy's data ended on the inputs session; recorded after that
   session's close; recorded at least 5 minutes before the execution instant of this session (calendar, convention).
   Ineligible decisions are shown with the reason and not executed; holdings carry over;
2. **simulated execution** (eligible decision): units sized at the execution price to reach target weight × NAV at that
   price; fills at the session open (`next_open`) or close (`next_close`); cost = `cost_bps` × |notional|; FX of the
   execution date; fractional units; no impact, borrow or cash interest (stated);
3. **holdings and cash** after execution; 4. **valuation** at the session close with FX; 5. **return** = NAV / previous
   NAV − 1. The return attributable to a decision begins at its execution price.

Missing execution prices, closes or FX make the session `pending` with the reason; nothing after it is computed — never
a zero return. The latest session is `provisional`. Final rows are stored once by the scheduler (`paper_ledger`); a later
recomputation that differs (vendor revision) is logged in `paper_corrections` and the stored row is kept. Default prices
come from the platform loader in the account currency (observed bars only; as-of FX, opens at the previous FX close).

The older simulation re-run record (`paper_daily`) is kept and labelled as such; it is not the paper account.

## 3. Calendars, time zones and eligibility

Supported venue groups and regular hours are listed in `api/quant/calendars.py` (US, LSE, XETRA, EURONEXT, TSE, HKEX,
ASX, TSX, CRYPTO). Instants are computed per date with `zoneinfo`, so **daylight-saving** changes are handled (e.g. the
US close is 20:00 UTC on 30 Oct 2026 and 21:00 UTC on 2 Nov 2026; London opens 07:00 UTC before 25 Oct 2026 and 08:00
after). **Holidays** are not predicted: trading days are the dates the price data contains, and the scheduling window
uses a weekday estimate only to plan; the ledger's eligibility uses the real next session (a holiday makes the
execution later, never earlier). **Continuous** instruments (crypto) use UTC days: open 00:00, close 24:00 UTC.
**Mixed calendars** (instruments from more than one group), indices, FX and futures are rejected for capture
(explicit error); such deployments have no scheduled decisions and no prospective ledger.

Remaining limitations: the inputs-availability proof rests on the recorded data-last date and load time from the
platform's own data loader — a vendor can still revise a bar after it was used (revisions surface as corrections);
early closes and auction times are not modelled; regular-session hours only.

## 4. Bounded sandbox execution

Every Docker sandbox run carries labels `macro.quant.sandbox=1`, `.job=<job id>`, `.worker=<process>`,
`.started`, `.deadline` and runs under coreutils `timeout -s KILL <deadline>` **inside the container**, so the
wall-clock deadline (CPU budget + 90 s, capped by `QUANT_SANDBOX_DEADLINE_S`) holds even if the API process dies; the
container is `--rm` and keeps the existing no-network, read-only, unprivileged, CPU / memory / pids limits. The process
sandbox (no Docker) arms `SIGALRM` before exec for the same deadline. A timeout is reported as "Timed out … wall-clock
deadline". Cancellation kills the container (`docker kill`). Reconciliation (`sandbox.reconcile_containers`, at API start
and every 2 minutes; also from the job heartbeat) kills only containers carrying the label whose deadline passed or whose
job is no longer running; unlabelled containers are never touched.

Tested (`api/tests/test_quant_sandbox_deadline.py`, deliberately non-terminating strategy, 12 s deadline): normal
timeout; cancellation; the parent process killed with SIGKILL and nothing restarted — the container was gone within the
deadline; restart reconciliation kills an owned container of an ended job and one past its deadline and leaves an
unlabelled container running.
