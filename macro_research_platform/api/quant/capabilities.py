"""
What a Quant run actually used and supports — derived from the run's own result and provenance, not from
hard-coded claims (docs/QUANT_UPGRADE_AUDIT.md Q12).

`for_result(result)` → the per-run card shown beside every result: engine, runtime, data basis and one row per
capability with a status:
  supported     implemented and used for this run
  approximated  implemented with a stated simplification
  modelled      computed from a model, not observed market data (e.g. option prices)
  not_used      available but this run did not use it
  unsupported   not available in this workflow — operations depending on it are blocked or labelled
  unknown       the stored result does not say (older results)

`matrix()` → the workspace-level matrix for the Research tab (one line per engine / data capability, each tied to
the module that implements it).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _row(cap: str, status: str, detail: str) -> Dict[str, str]:
    return {"capability": cap, "status": status, "detail": detail}


def engine_of(res: Dict[str, Any]) -> Dict[str, str]:
    """Which engine produced a result: real LEAN, the platform's QuantConnect-compatible layer, or the native engine."""
    prov = res.get("provenance") or {}
    if res.get("engine") == "lean" or prov.get("engine") in ("QuantConnect LEAN", "QuantConnect LEAN (unmodified)") or str(prov.get("runtime") or "").startswith("QuantConnect LEAN ("):
        return {"id": "lean", "label": "QuantConnect LEAN (actual engine, Docker image)",
                "version": str(prov.get("image") or prov.get("engine") or "unknown image")}
    if (res.get("qc") or {}).get("api_version") or prov.get("api_version"):
        return {"id": "lean_compatible", "label": "Platform LEAN-compatible layer (re-implementation of the QCAlgorithm API, daily)",
                "version": str((res.get("qc") or {}).get("api_version") or prov.get("api_version"))}
    return {"id": "native", "label": "Platform Code Lab engine", "version": str(prov.get("engine_version") or "unknown")}


def for_result(res: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The capability card of one stored result."""
    res = res or {}
    prov = res.get("provenance") or {}
    eng = engine_of(res)
    rules = prov.get("market_rules") or {}
    costs = prov.get("costs") or {}
    rows: List[Dict[str, str]] = []
    runtime = res.get("runtime") or prov.get("runtime")
    rows.append(_row("Simulation vs record", "supported",
                     "Historical simulation net of modelled costs — not a track record. Prospective paper evidence exists only "
                     "for deployments (Quant Trader), and broker execution evidence does not exist in this workspace."))
    if eng["id"] == "lean":
        rows.append(_row("Engine", "supported", "Unmodified QuantConnect LEAN in Docker on the platform's daily data; LEAN's own "
                                                "fill and fee models apply; the platform's look-ahead, capacity and PBO checks do not run on it."))
    elif eng["id"] == "lean_compatible":
        rows.append(_row("Engine", "approximated", "The platform's re-implementation of the QCAlgorithm API on daily bars — not LEAN. "
                                                   "Fills, fees and scheduling follow the platform engine; see the line-by-line API report."))
    else:
        rows.append(_row("Engine", "supported", f"Platform Code Lab engine {eng['version']} (decisions at the close, fills at the next "
                                                "observed session)."))
    adj = prov.get("adjustment")
    rows.append(_row("Price basis", "supported" if adj else "unknown", adj or "Not recorded with this result."))
    if prov.get("membership"):
        m = prov["membership"]
        rows.append(_row("Point-in-time universe", "approximated",
                         "S&P 500 membership as of each snapshot, including later-removed names; removed names without free price "
                         f"history are dropped ({len((m or {}).get('dropped') or []) if isinstance(m, dict) else 'n/a'} dropped) — "
                         "the remaining survivorship effect is reported."))
    elif prov.get("universe_selection"):
        rows.append(_row("Point-in-time universe", "not_used", prov["universe_selection"]))
    else:
        rows.append(_row("Point-in-time universe", "unknown", "The stored result does not say how the universe was chosen."))
    dl = prov.get("delisting_events")
    rows.append(_row("Delistings", "supported" if dl is not None else "unknown",
                     f"{len(dl)} listing end(s) settled at the last close less the delisting haircut ({costs.get('delist_haircut', '—')})."
                     if dl is not None else "No delisting information recorded with this result."))
    no_corp = (rules or {}).get("no_corporate_action_data") if isinstance(rules, dict) else None
    if isinstance(rules, dict) and rules:
        rows.append(_row("Corporate actions", "approximated" if no_corp else "supported",
                         "Splits and dividends from adjusted prices with ex-date frames for traded share prices"
                         + (f"; no corporate-action data for {len(no_corp)} listing(s) — adjusted prices only" if no_corp else ".")))
    else:
        rows.append(_row("Corporate actions", "approximated" if adj else "unknown",
                         "Adjusted (total-return) prices; no separate corporate-action ledger recorded." if adj else "Not recorded."))
    rows.append(_row("Calendar and timezone", "approximated",
                     "Daily bars on each listing's own exchange-local dates; no intraday data, auctions or time-of-day; a global "
                     "universe trades on the union of its calendars."))
    rows.append(_row("Sessions and market rules", "supported" if rules else "unknown",
                     "Board lots, tick sizes, venue taxes and settlement by market (api/quant/market_rules.py)." if rules else
                     "Not recorded with this result."))
    rows.append(_row("Fees and spread", "supported" if costs else ("supported" if eng["id"] == "lean" else "unknown"),
                     "Commission, modelled half-spread, square-root impact, venue taxes" if costs else
                     ("LEAN's own fee model" if eng["id"] == "lean" else "Cost settings not recorded.")))
    rows.append(_row("Liquidity", "approximated" if costs.get("max_participation") else ("not_used" if costs else "unknown"),
                     f"At most {costs.get('max_participation')} of average daily value traded per day; capacity estimated from impact."
                     if costs.get("max_participation") else "No participation limit set for this run."))
    rows.append(_row("Shorting", "approximated" if costs else "unknown",
                     f"Borrow fee {costs.get('borrow_fee', '—')} a year{' with hard-to-borrow tiers' if costs.get('borrow_tiers') else ''}; "
                     "locate availability and recalls are not modelled." if costs else "Not recorded."))
    ccy = prov.get("account_currency") or res.get("account_currency") or "USD"
    rows.append(_row("Price units and currency", "supported",
                     f"Account in {ccy}; listings converted at as-of FX; minor-unit (GBp/ZAc/ILA) bars rescaled "
                     f"({len(prov.get('minor_unit_bars_rescaled') or {}) if isinstance(prov.get('minor_unit_bars_rescaled'), dict) else 0} listing(s))."))
    opts = prov.get("option_expansion") or (rules.get("options") if isinstance(rules, dict) else None)
    rows.append(_row("Options prices", "modelled" if opts else "not_used",
                     "Black–Scholes–Merton prices from the underlying, its short rate and implied-volatility indices (or realised "
                     "volatility × an implied/realised ratio) — modelled, NOT historical option quotes." if opts else
                     "No options in this run."))
    rows.append(_row("Historical option quotes", "unsupported",
                     "No free history of option quotes; the Options research tab uses its own recorded chain snapshots only "
                     "from the day recording began."))
    return {"engine": eng, "runtime": runtime or ("server" if eng["id"] == "lean" else "unknown"), "rows": rows,
            "account_currency": ccy}


def matrix(lean_status: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The workspace capability matrix, tied to implementing modules (and real LEAN's availability here)."""
    lean = lean_status or {}
    return {"engines": [
        {"id": "native", "label": "Code Lab engine (browser and server sandbox)", "status": "supported",
         "module": "api/quant/codelab.py", "detail": "One file runs in the browser (Pyodide) and in the server sandbox; daily bars, "
                                                     "close decisions, next-session fills, every modelled cost."},
        {"id": "lean_compatible", "label": "LEAN-compatible layer", "status": "approximated", "module": "api/quant/qcalgo.py",
         "detail": "QCAlgorithm API re-implemented on the Code Lab engine (daily); unsupported calls raise with a message."},
        {"id": "lean", "label": "QuantConnect LEAN (actual)", "status": "supported" if lean.get("available") else "unsupported",
         "module": "api/quant/leanrun.py", "detail": (f"Docker image {lean.get('image')}" if lean.get("available") else
                                                      f"Unavailable here: {lean.get('reason') or 'Docker or the LEAN image is missing'}.")},
        {"id": "paper", "label": "Prospective paper tracking", "status": "supported", "module": "api/quant/trader.py",
         "detail": "Frozen, versioned deployments; days recorded once and bound to spec / engine / data (paper_daily)."},
        {"id": "broker", "label": "Broker execution", "status": "unsupported", "module": "—",
         "detail": "No Quant deployment sends orders. Live execution is disabled."}],
        "data": [
        {"capability": "Point-in-time S&P 500 membership", "status": "approximated", "module": "api/quant/membership.py",
         "detail": "TRADABLE_UNIVERSE = 'SP500_PIT'; other universes are today's lists (survivor-selected, labelled on each run)."},
        {"capability": "Delistings", "status": "approximated", "module": "api/quant/codelab.py",
         "detail": "A listing that ends is settled at its last close less a haircut; free data lacks most delisted histories."},
        {"capability": "Corporate actions", "status": "approximated", "module": "api/quant/corpactions.py",
         "detail": "Adjusted total-return prices; split / dividend frames for traded share prices where available."},
        {"capability": "Point-in-time fundamentals", "status": "supported", "module": "api/quant/codeserver.py",
         "detail": "SEC filings as of their filing date (US listings)."},
        {"capability": "Options", "status": "modelled", "module": "api/quant/options.py",
         "detail": "Modelled Black–Scholes–Merton prices; not historical quotes."},
        {"capability": "Futures", "status": "approximated", "module": "api/quant/futures.py",
         "detail": "18 continuous front-month contracts on free data, collateralised; roll jumps replaced by the spot "
                   "reference for equity indices, gold and silver, unadjusted otherwise (each run counts its rolls)."},
        {"capability": "Intraday data", "status": "approximated", "module": "api/quant/codeserver.py (load_hourly)",
         "detail": "Hourly bars (Yahoo 60-minute, ~2 years) for US and non-US listings (converted at the hourly FX rate), "
                   "crypto, FX pairs and futures in a USD account "
                   "— RESOLUTION = 'hour' or Resolution.HOUR; minute and finer run on hourly bars. Daily otherwise."}]}
