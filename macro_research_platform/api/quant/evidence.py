"""
Evidence categories for Quant research — what kind of evidence a performance number is, so a backtest is never
presented as a track record. docs/QUANT_UPGRADE_AUDIT.md (Q2, Q3).

  in_sample                  a historical backtest of a specification chosen with the same history in view
  historical_oos             historical evaluation with selection out of sample (walk-forward, untouched holdout)
  retrospective_post_freeze  the dates after a freeze date, taken from a LATER re-run (current code, engine and
                             possibly revised data) — informative, but recomputed each time, not recorded
  prospective_paper          a paper day whose DECISION was recorded (paper_decisions) before the session began, by the
                             frozen deployed specification; its return is recorded once (paper_daily) and never
                             recomputed. Recording delay of the return is reported separately.
  retrospective_reconstruction  a paper day reconstructed without such a decision (catch-up, late decision, legacy)
  broker_execution           fills reported by a broker. Not produced anywhere in the Quant workspace today:
                             every deployment is a local paper simulation, so this category is never assigned here.

Existing results keep their numbers; they are labelled, not upgraded. Paper days recorded before this round have no
version binding and are reported as `legacy_unbound`.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

PROSPECTIVE_MAX_LAG_DAYS = 4          # recorded within 4 calendar days of the session (a weekend + a holiday)

CATEGORIES: Dict[str, Dict[str, Any]] = {
    "in_sample": {
        "label": "In-sample historical research",
        "limitations": ["The specification was chosen with this history in view; returns are simulated net of modelled "
                        "costs and overstate what a live book would earn."]},
    "historical_oos": {
        "label": "Historical out-of-sample (walk-forward / holdout)",
        "limitations": ["Selection is out of sample, but the data, the universe and the strategy idea are historical; "
                        "this is still a simulation, not a record."]},
    "retrospective_post_freeze": {
        "label": "Retrospective post-freeze evaluation",
        "limitations": ["Computed from the latest re-run, not recorded when it happened: a later engine, code or data "
                        "revision changes these numbers.",
                        "Not a prospective track record."]},
    "retrospective_reconstruction": {
        "label": "Retrospective paper reconstruction",
        "limitations": ["No decision was recorded before the session: the day was reconstructed by a later run of the frozen "
                        "specification (catch-up, a late decision, or recorded before decision logging existed)."]},
    "prospective_paper": {
        "label": "Prospectively recorded paper performance",
        "limitations": ["Paper simulation: fills are modelled at the next session's price with modelled costs; no orders "
                        "reach a broker.",
                        "A record of a few months is dominated by noise."]},
    "broker_execution": {
        "label": "Broker execution evidence",
        "limitations": ["Not available in the Quant workspace: no deployment sends orders to a broker."]},
}


def describe(category: str) -> Dict[str, Any]:
    """{category, label, limitations} for a category id."""
    c = CATEGORIES[category]
    return {"category": category, "label": c["label"], "limitations": list(c["limitations"])}


def of_backtest(provenance: Optional[Dict[str, Any]]) -> str:
    """A stored backtest's category from its record type: walk-forward / holdout → historical_oos, else in_sample."""
    rt = str((provenance or {}).get("record_type") or "").lower()
    return "historical_oos" if ("walk-forward" in rt or "out-of-sample" in rt) else "in_sample"


def _d(x: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(x)[:10])
    except (TypeError, ValueError):
        return None


def _today() -> date:
    return datetime.now(timezone.utc).date()


def retrospective(since: str, dates: List[str], evaluated_at: Optional[str]) -> Dict[str, Any]:
    """Facts for a post-freeze segment cut from a re-run: observations, elapsed time, freshness — and its category."""
    post = [d for d in dates if str(d)[:10] > since]
    out = describe("retrospective_post_freeze")
    s, last, ev = _d(since), _d(post[-1]) if post else None, _d(evaluated_at)
    out.update(observations=len(post), first=post[0][:10] if post else None, last=last.isoformat() if last else None,
               elapsed_days=(last - s).days if (s and last) else 0,
               evaluated_at=evaluated_at, stale_days=(_today() - ev).days if ev else None)
    return out


def classify_day(day: str, inputs_asof: Optional[str], decision: Optional[Dict[str, Any]], spec_hash: Optional[str],
                 deployment_created_at: Optional[str], group: Optional[str] = None) -> Dict[str, Any]:
    """Classify one simulation-record paper day at the moment it is recorded (stored, never revised).

    prospective_paper only when ALL hold — otherwise retrospective_reconstruction with the failing reason:
      * the instruments share a supported session calendar (api/quant/calendars.py) — else conservative;
      * a decision for this day was recorded at the time (paper_decisions, inputs as of the prior session);
      * it was recorded after the inputs session CLOSED and before the day's execution instant (the session open, or
        the convention the decision declares) minus the decision margin — exchange time zone and daylight saving
        included; not a UTC date boundary;
      * it was made by the deployed specification and after the deployment was frozen.
    Recording delay of the return is a separate field (recording_lag_days). Missing evidence is never filled in.
    The authoritative paper account is the decision ledger (api/quant/paper_ledger.py), which applies the same rule."""
    from api.quant import calendars as cal
    from api.quant import paper_ledger as pl
    r = lambda why: {"evidence": "retrospective_reconstruction", "decision_timely": False, "reason": why}   # noqa: E731
    if not inputs_asof:
        return r("no prior session known for this day")
    if not decision:
        return r("no decision was recorded at the time (reconstructed by a later run, e.g. catch-up after a gap)")
    ctx = decision.get("context") or {}
    group = ctx.get("calendar_group") or group
    conv = (ctx.get("execution") or {}).get("convention") or "next_open"
    if not group or group not in cal.GROUPS:
        return r("instrument calendar unknown or unsupported — cannot show the decision preceded execution")
    if not (str(inputs_asof)[:10] < str(day)[:10]):
        return r("decision inputs do not pre-date the session")
    rec = pl._ts(decision.get("recorded_at"))
    if rec is None:
        return r("decision time unknown")
    closed = cal.close_utc(group, date.fromisoformat(str(inputs_asof)[:10]))
    if rec < closed:
        return r(f"decision recorded before its inputs session closed ({closed.isoformat()})")
    ex = cal.execution_instant(group, date.fromisoformat(str(day)[:10]), conv)
    if rec > ex - pl.DECISION_MARGIN:
        return r(f"decision recorded {rec.isoformat()}, not before the execution at {ex.isoformat()}")
    if not decision.get("spec_hash"):
        return r("decision has no specification binding")
    if spec_hash and decision["spec_hash"] != spec_hash:
        return r("decision made by a different specification")
    frozen = pl._ts(deployment_created_at)
    if frozen and rec < frozen:
        return r("decision pre-dates the frozen deployment")
    return {"evidence": "prospective_paper", "decision_timely": True,
            "reason": f"decision recorded after the inputs closed and before execution at {ex.isoformat()} by the frozen specification"}


def paper(deployed_at: str, rows: Iterable[Dict[str, Any]], expected_dates: Optional[List[str]] = None,
          today: Optional[date] = None) -> Dict[str, Any]:
    """Evidence summary of a deployment's recorded paper days (paper_daily rows).

    Uses the classification stored when each day was recorded:
    * prospective: `evidence == 'prospective_paper'` (decision recorded before the session; see classify_day)
    * retrospective: recorded with `evidence == 'retrospective_reconstruction'` (reconstructed, catch-up, late decision)
    * legacy_unbound: recorded before classification existed — retrospective, not verifiable
    * late_results: prospective days whose RETURN was written more than PROSPECTIVE_MAX_LAG_DAYS after the session
      (decision timeliness and recording delay are separate)
    * missing: sessions of the strategy's own calendar after deployment that have no recorded day
    """
    today = today or _today()
    rows = sorted(rows, key=lambda r: r["date"])
    pros = [r for r in rows if r.get("evidence") == "prospective_paper"]
    retro = [r for r in rows if r.get("evidence") == "retrospective_reconstruction"]
    legacy = [r for r in rows if not r.get("evidence")]
    late = [r for r in pros if (r.get("recording_lag_days") or 0) > PROSPECTIVE_MAX_LAG_DAYS]
    recorded = {r["date"] for r in rows}
    missing = [d for d in (expected_dates or []) if d > deployed_at and d not in recorded]
    last = _d(rows[-1]["date"]) if rows else None
    start = _d(deployed_at)
    out = describe("prospective_paper")
    out.update(observations=len(rows), prospective_observations=len(pros), retrospective_observations=len(retro),
               late_results=len(late), late_recorded=len(late), legacy_unbound=len(legacy),
               missing_sessions=len(missing), missing_dates=missing[-20:],
               first=rows[0]["date"] if rows else None, last=last.isoformat() if last else None,
               elapsed_days=(today - start).days if start else None,
               days_since_last_record=(today - last).days if last else None, max_lag_days=PROSPECTIVE_MAX_LAG_DAYS,
               retrospective_reasons=sorted({r.get("evidence_reason") or "" for r in retro} - {""})[:5])
    if retro:
        out["limitations"].append(f"{len(retro)} day(s) have no decision recorded before the session (reconstructed later, "
                                  "e.g. catch-up after nobody opened the book): retrospective, not counted as prospective.")
    if late:
        out["limitations"].append(f"{len(late)} prospective day(s) had their return written more than {PROSPECTIVE_MAX_LAG_DAYS} "
                                  "days after the session; the decision was timely, the return was computed later.")
    if legacy:
        out["limitations"].append(f"{len(legacy)} day(s) were recorded before decision logging existed: retrospective and "
                                  "not verifiable.")
    if missing:
        out["limitations"].append(f"{len(missing)} session(s) of the strategy's own calendar have no recorded day.")
    if not rows:
        out["limitations"].append("No recorded day yet.")
    out["limitations"].append("This is the simulation re-run record; the decision ledger (recorded decisions executed with "
                              "the declared model) is the authoritative paper account. Decisions are recorded only by the "
                              "opt-in scheduled capture.")
    return out
