"""Append-only UK event sleeve. All monetary fields are in GBP unless labelled."""

from datetime import datetime, timezone, timedelta
import json
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, FiniteFloat
from api.portfolio_store import _conn
from api import blotter_store
from api.quant.paper_ledger import marked_nav


class Event(BaseModel):
    event: Literal["UK CPI", "Bank of England"]
    release: AwareDatetime


class Forecast(Event):
    kind: Literal["forecast"]
    symbol: Literal["GBPUSD=X", "IGLT.L"]
    thesis_id: str | None = None
    forecast: FiniteFloat
    consensus: FiniteFloat | None = None
    consensus_source: str = ""
    opening_observed: AwareDatetime | None = None
    deployment_id: int | None = Field(default=None, gt=0)
    baseline_source: str = Field(min_length=1)
    market_pricing: str = Field(min_length=1)
    baseline: FiniteFloat
    tilt: FiniteFloat
    capital: FiniteFloat = Field(gt=0)
    price: FiniteFloat = Field(gt=0)
    observed: AwareDatetime
    source: str = Field(min_length=1)
    invalidation: str = Field(min_length=1)
    duration: FiniteFloat | None = Field(default=None, gt=0)
    cost_bps: FiniteFloat = Field(ge=0)


class Observation(Event):
    kind: Literal["result", "mark", "fill"]
    value: FiniteFloat
    observed: AwareDatetime
    source: str = Field(min_length=1)


class Decision(Event):
    kind: Literal["decision"]
    action: Literal["trade", "hold", "reject"]
    rationale: str = Field(min_length=1)
    version: int


Entry = Forecast | Observation | Decision


def key(e):
    return e.event + " " + e.release.astimezone(timezone.utc).isoformat()


def connect():
    c = _conn()
    c.execute("""CREATE TABLE IF NOT EXISTS uk_macro_entries
              (id INTEGER PRIMARY KEY, event TEXT, token TEXT UNIQUE, body TEXT,
               recorded TEXT, author TEXT, idea INTEGER)""")
    return c


def rows(c, event):
    return [
        dict(
            json.loads(r["body"]),
            id=r["id"],
            recorded=r["recorded"],
            author=r["author"],
            idea=r["idea"],
        )
        for r in c.execute(
            "SELECT * FROM uk_macro_entries WHERE event=? ORDER BY id", (event,)
        )
    ]


def review(history):
    f = next((r for r in reversed(history) if r["kind"] == "forecast"), None)
    d = next((r for r in history if r["kind"] == "decision"), None)
    fill = next((r for r in history if r["kind"] == "fill"), None)
    mark = next((r for r in reversed(history) if r["kind"] == "mark"), None)
    result = {"increment_gbp": None, "status": "Insufficient recorded history"}
    if not f:
        return result
    fx = f["symbol"] == "GBPUSD=X"
    q, p = f["tilt"], f["price"]
    # FX units are GBP base units financed by a USD liability.
    result["risk"] = (
        {
            "GBP exposure": q,
            "USD exposure": -q * p,
            "GBP P&L at +1% spot": q * (1 - 1 / 1.01),
        }
        if fx
        else {
            "GBP per +1bp": -q * p * f["duration"] / 10000,
            "GBP P&L at +25bp (duration estimate)": -q * p * f["duration"] / 400,
        }
    )
    if not d or not mark or (d["action"] == "trade" and not fill):
        return result
    m = mark["value"]

    # The baseline is an opening holding, marked at the forecast reference.
    # Cash finances ETF purchases in GBP. For FX, the USD leg is translated
    # at the same closing spot in both books, including for short positions.
    def position_value(units, entry):
        return units * (1 - entry / m) if fx else units * m

    baseline_units = f["baseline"]
    opening_cash = f["capital"] if fx else f["capital"] - baseline_units * p
    holdings = {"quant": {"value": position_value(baseline_units, p)}}
    base_nav = marked_nav(opening_cash, holdings)
    macro_cash = opening_cash
    cost = 0.0
    if fill:
        units = f["tilt"]
        entry = fill["value"]
        notional = units if fx else units * entry
        cost = abs(notional) * f["cost_bps"] / 10000
        macro_cash -= cost
        if not fx:
            macro_cash -= notional
        holdings["discretionary"] = {"value": position_value(units, entry)}
    macro_nav = marked_nav(macro_cash, holdings)
    return dict(
        result,
        status="Valued",
        baseline_gbp=base_nav - f["capital"],
        macro_gbp=macro_nav - f["capital"],
        increment_gbp=macro_nav - base_nav,
        cost_gbp=cost,
        valuation_at=mark["observed"],
        decision_id=d["id"],
        fill_id=fill["id"] if fill else None,
        mark_id=mark["id"],
        forecast_id=f["id"],
    )


def quant_context(deployment_id, as_of):
    from api import funds
    from api.quant import store

    deployment = store.get_deployment(deployment_id)
    if not deployment or deployment.get("fund") != funds.CURRENT.get():
        raise ValueError("Choose a quant deployment linked to the current fund")
    contexts = [
        d["context"]
        for d in store.decisions(deployment_id).values()
        if d.get("context") and datetime.fromisoformat(d["recorded_at"]) <= as_of
    ]
    if not contexts or any(ctx.get("account_currency") != "GBP" for ctx in contexts):
        raise ValueError("The deployment needs recorded GBP ledger decisions")
    ctx = contexts[-1]
    from api.quant import calendars

    if (
        ctx.get("calendar_group") not in calendars.GROUPS
        or (ctx.get("execution") or {}).get("convention") not in calendars.CONVENTIONS
    ):
        raise ValueError("Missing quant execution calendar or convention")
    return ctx


def matched_close(deployment_id, observed, group):
    from api.quant import calendars, store
    from zoneinfo import ZoneInfo

    session = observed.astimezone(ZoneInfo(calendars.GROUPS[group][0])).date()
    row = store.ledger_rows(deployment_id).get(session.isoformat())
    if (
        row
        and row["status"] == "final"
        and row["nav"] is not None
        and calendars.close_utc(group, session) == observed
    ):
        return row
    return None


def event_file(event_key, history):
    summary = review(history)
    forecast = next((r for r in reversed(history) if r["kind"] == "forecast"), {})
    deployment = forecast.get("deployment_id")
    if deployment and summary.get("valuation_at"):
        try:
            ctx = quant_context(
                deployment, datetime.fromisoformat(forecast["recorded"])
            )
            group = ctx["calendar_group"]
            opening = matched_close(
                deployment,
                datetime.fromisoformat(
                    forecast.get("opening_observed") or forecast["observed"]
                ),
                group,
            )
            closing = matched_close(
                deployment, datetime.fromisoformat(summary["valuation_at"]), group
            )
            if not opening or not closing:
                raise ValueError(
                    "Awaiting matching final quant closing NAV and event mark"
                )
            valuation = json.loads(closing["payload"]).get("valuation", {})
            if forecast["symbol"] == "IGLT.L" and forecast["symbol"] in valuation:
                mark = next(r for r in history if r["id"] == summary["mark_id"])
                if abs(mark["value"] - valuation["IGLT.L"]["close_account"]) > 0.000001:
                    raise ValueError(
                        "Gilt mark differs from the quant book closing price"
                    )
            pnl = closing["nav"] - opening["nav"]
            summary.update(
                quant_book_gbp=pnl,
                combined_book_gbp=pnl + summary["increment_gbp"],
                opening_row_hash=opening["row_hash"],
                closing_row_hash=closing["row_hash"],
            )
        except ValueError as exc:
            summary["book_status"] = str(exc)
    return {"key": event_key, "history": history, "review": summary}


def events():
    with connect() as c:
        return [
            event_file(k, rows(c, k))
            for (k,) in c.execute(
                "SELECT event FROM uk_macro_entries GROUP BY event ORDER BY MAX(id) DESC"
            )
        ]


def append(e: Entry, token: UUID, author: str):
    if isinstance(e, Forecast) and e.deployment_id:
        ctx = quant_context(e.deployment_id, datetime.now(timezone.utc))
        opening = matched_close(
            e.deployment_id, e.opening_observed or e.observed, ctx["calendar_group"]
        )
        if e.opening_observed and e.opening_observed > e.observed:
            raise ValueError(
                "Proposal observation must follow or coincide with the quant opening close"
            )
        if not opening:
            raise ValueError("Use the timestamp of a final GBP quant ledger close")
        if abs(e.capital - opening["nav"]) > 0.01:
            raise ValueError("Opening capital must equal the linked closing NAV")
        holdings = json.loads(opening["payload"]).get("holdings", {})
        marked = json.loads(opening["payload"]).get("valuation", {}).get(e.symbol, {})
        if (
            e.symbol == "IGLT.L"
            and e.baseline
            and (e.opening_observed is None or e.opening_observed == e.observed)
            and abs(e.price - marked.get("close_account", 0)) > 0.000001
        ):
            raise ValueError(
                "Use the recorded GBP closing price for the opening gilt holding"
            )
        if e.baseline != holdings.get(e.symbol, 0):
            raise ValueError("Opening units must match the linked ledger")
        if ctx.get("costs", {}).get("cost_bps") != e.cost_bps:
            raise ValueError("Execution costs must match the linked ledger")
    blotter_store.init_db()
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        body = e.model_dump_json()
        prior = c.execute(
            "SELECT body FROM uk_macro_entries WHERE token=?", (str(token),)
        ).fetchone()
        if prior:
            if prior[0] != body:
                raise ValueError("Submission ID already used")
            return
        now = datetime.now(timezone.utc)
        history = rows(c, key(e))
        forecasts = [r for r in history if r["kind"] == "forecast"]
        decision = next((r for r in history if r["kind"] == "decision"), None)
        fills = [r for r in history if r["kind"] == "fill"]
        idea = None
        if hasattr(e, "observed") and e.observed > now:
            raise ValueError("Observation time is in the future")
        if isinstance(e, Forecast):
            if (
                e.thesis_id
                and not c.execute(
                    "SELECT 1 FROM macro_theses WHERE id=?", (e.thesis_id,)
                ).fetchone()
            ):
                raise ValueError("Unknown thesis")
            if decision or (e.consensus is not None and not e.consensus_source.strip()):
                raise ValueError("Forecast is locked or consensus source is missing")
            if e.symbol == "IGLT.L" and e.duration is None:
                raise ValueError("Gilt ETF requires observed modified duration")
        elif not forecasts:
            raise ValueError("Record the forecast first")
        elif isinstance(e, Decision):
            f = forecasts[-1]
            if decision or e.version != f["id"]:
                raise ValueError("Decision already recorded or forecast changed")
            if e.action == "trade":
                if not f["tilt"] or now - datetime.fromisoformat(
                    f["observed"]
                ) > timedelta(days=1):
                    raise ValueError(
                        "Trade requires a nonzero tilt and a mark within 24 hours"
                    )
                idea = c.execute(
                    """INSERT INTO pm_trade_ideas
                    (symbol,direction,thesis,rationale,suggested_size,book,created_by,created_at,updated_at,state_history,side,quantity,order_type)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        f["symbol"],
                        "LONG" if f["tilt"] > 0 else "SHORT",
                        key(e),
                        e.rationale,
                        abs(f["tilt"])
                        * (1 if f["symbol"] == "GBPUSD=X" else f["price"]),
                        "UK Macro Paper",
                        author,
                        now.isoformat(),
                        now.isoformat(),
                        json.dumps(
                            [{"state": "Proposed", "by": author, "at": now.isoformat()}]
                        ),
                        "BUY" if f["tilt"] > 0 else "SELL",
                        abs(f["tilt"]),
                        "MARKET",
                    ),
                ).lastrowid
        elif e.kind == "result":
            if e.observed < e.release or any(
                r["kind"] == "result"
                and datetime.fromisoformat(r["observed"]) >= e.observed
                for r in history
            ):
                raise ValueError(
                    "Results must follow release and previous publication times"
                )
        else:
            if (
                not decision
                or e.value <= 0
                or e.observed < datetime.fromisoformat(decision["recorded"])
            ):
                raise ValueError("Positive mark or fill required after the decision")
            if e.kind == "fill" and forecasts[-1].get("deployment_id"):
                from api.quant import calendars

                ctx = quant_context(
                    forecasts[-1]["deployment_id"],
                    datetime.fromisoformat(forecasts[-1]["recorded"]),
                )
                expected = calendars.execution_instant(
                    ctx["calendar_group"],
                    e.observed.date(),
                    ctx["execution"]["convention"],
                )
                if e.observed != expected:
                    raise ValueError(
                        "Fill time must match the linked quant execution convention"
                    )
            if e.kind == "fill" and (fills or decision["action"] != "trade"):
                raise ValueError("No open paper trade")
            if e.kind == "mark" and decision["action"] == "trade" and not fills:
                raise ValueError("Record the paper fill first")
            if any(
                r["kind"] in ("mark", "fill")
                and datetime.fromisoformat(r["observed"]) > e.observed
                for r in history
            ):
                raise ValueError("Observation predates latest fill or valuation")
        if e.kind == "fill":
            idea = decision["idea"]
            ticket = c.execute(
                "SELECT state,state_history,executed_trade_id FROM pm_trade_ideas WHERE id=?",
                (idea,),
            ).fetchone()
            if (
                not ticket
                or ticket["executed_trade_id"]
                or ticket["state"] not in ("Proposed", "Under Review", "Approved")
            ):
                raise ValueError("Blotter ticket has already been executed or closed")
            trail = json.loads(ticket["state_history"] or "[]")
            trail.append(
                {
                    "state": "Closed",
                    "at": now.isoformat(),
                    "by": author,
                    "reason": "Paper fill recorded in UK event sleeve",
                }
            )
            c.execute(
                "UPDATE pm_trade_ideas SET state='Closed', updated_at=?, state_history=? WHERE id=?",
                (now.isoformat(), json.dumps(trail), idea),
            )
        c.execute(
            "INSERT INTO uk_macro_entries(event,token,body,recorded,author,idea) VALUES(?,?,?,?,?,?)",
            (key(e), str(token), body, now.isoformat(), author, idea),
        )


def opening_snapshots():
    """Offer only final closes the current fund can actually link to a forecast."""
    from datetime import date
    from api import funds
    from api.quant import calendars, store

    snapshots = []
    for dep in store.list_deployments():
        if dep.get("fund") != funds.CURRENT.get():
            continue
        rows_by_day = store.ledger_rows(dep["id"])
        if not rows_by_day:
            continue
        try:
            ctx = quant_context(dep["id"], datetime.now(timezone.utc))
        except ValueError:
            continue
        day = max(rows_by_day)
        row = rows_by_day[day]
        cost = (ctx.get("costs") or {}).get("cost_bps")
        if row["status"] != "final" or row["nav"] is None or cost is None:
            continue
        payload = json.loads(row["payload"])
        snapshots.append(
            {
                "id": dep["id"],
                "name": dep["name"],
                "capital": row["nav"],
                "observed": calendars.close_utc(
                    ctx["calendar_group"], date.fromisoformat(day)
                ).isoformat(),
                "baseline_source": f"Quant ledger {dep['id']} / {day} / {row['row_hash']}",
                "cost_bps": cost,
                "holdings": payload.get("holdings", {}),
                "gilt_close": (payload.get("valuation", {}).get("IGLT.L") or {}).get(
                    "close_account"
                ),
            }
        )
    return snapshots
