"""Prospective issuer observations and a frozen-network valuation overlay for six-month drawdown."""
from api.core.app_db import connect as connect_db
import json
import logging
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

from api.workflows.evidence import digest

DB = Path(__file__).resolve().parents[2] / "data/processed/valuation_shadow.sqlite"
DEFAULT_UNIVERSE = (
    "MSFT,AAPL,NVDA,JPM,BAC,GS,CAT,DE,UNP,NEE,DUK,XOM,CVX,"
    "UNH,JNJ,PG,KO,WMT,AMZN,HD,LIN,FCX,PLD,AMT"
)
VERSION = "valuation-breadth-v2"


def sector_neutral_signals(rows):
    """Cross-sectional sector-neutral z-score normalization of issuer valuation signals.
    Strips sector mean tilt so downstream cross-sectional alpha stays sector-neutral."""
    from collections import defaultdict
    import math as _m

    by_sec = defaultdict(list)
    for r in rows:
        sig = r.get("signal")
        if sig is not None and _m.isfinite(float(sig)):
            by_sec[str(r.get("sector") or "Unknown")].append(float(sig))
    stats = {}
    for sec, vals in by_sec.items():
        mu = sum(vals) / len(vals)
        var = sum((v - mu) ** 2 for v in vals) / max(len(vals), 1)
        stats[sec] = (mu, max(_m.sqrt(var), 1e-6))
    out = []
    for r in rows:
        sig = r.get("signal")
        sec = str(r.get("sector") or "Unknown")
        if sig is None or not _m.isfinite(float(sig)) or sec not in stats:
            out.append({**r, "neutral_z": None})
        else:
            mu, sd = stats[sec]
            out.append({**r, "neutral_z": round((float(sig) - mu) / sd, 4)})
    return out


def universe():
    return tuple(dict.fromkeys(s.strip().upper() for s in os.getenv("VALUATION_SHADOW_UNIVERSE", DEFAULT_UNIVERSE).split(",") if s.strip()))


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = connect_db(DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS observations(
        day TEXT, symbol TEXT, observed TEXT, sector TEXT, signal REAL, payload TEXT,
        PRIMARY KEY(day,symbol))""")
    return c


def capture(report):
    from api.marketdata.valuation_research import research
    i, v = report["inputs"], report["valuation"]
    metrics = research(i, v)["measures"]
    values = [m["value"] for m in metrics]
    if v["model"] == "fcff":
        signal = values[2]
    elif v["model"] == "excess_return":
        justified, observed = values[:2]
        signal = 100 * (observed / justified - 1) if justified and observed is not None else None
    else:
        signal = values[1] - values[2] if None not in values[1:3] else None
    now = datetime.now(timezone.utc).isoformat()
    archive = v.get("_model_archive") or {}
    evidence = {"model": v["model"], "model_version": archive.get("engine_sha256") or digest(
        Path(__file__).with_name("valuation_shadow.py").parents[1].joinpath("marketdata/dcf.py").read_text()),
        "fair_value_quote": v.get("per_share"), "archive": archive.get("id"), "observed_at": now, "period_end": i.get("as_of"),
        "filing_available_at": i.get("filing_available_at"), "quote_time": i.get("price_date"),
        "price": v.get("price"), "currency": i.get("currency"), "quote_currency": i.get("price_currency"),
        "metrics": metrics, "assumptions": v["assumptions"], "snapshot_digest": digest(i),
        "source": i.get("source"), "version": VERSION}
    with closing(connect()) as c, c:
        c.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)",
                  (now[:10], i["symbol"], now, i.get("sector"), signal, json.dumps(evidence, allow_nan=False)))


async def collect():
    from fastapi import HTTPException
    from api.routers.marketdata import _dcf_core
    results = {}
    for symbol in universe():
        with closing(connect()) as c:
            if c.execute("SELECT 1 FROM observations WHERE day=? AND symbol=?", (datetime.now(timezone.utc).date().isoformat(), symbol)).fetchone():
                results[symbol] = "already captured"
                continue
        try:
            report = await _dcf_core(symbol, growth=None, years=None, terminal_growth=None, target_margin=None,
                sales_to_capital=None, ronic=None, discount=None, beta=None, erp=None, roe=None, terminal_roe=None,
                payout=None, model=None)
            capture(report)
            results[symbol] = "captured"
        except (HTTPException, ValueError, OSError) as exc:
            logging.getLogger(__name__).warning("Valuation observation unavailable for %s: %s", symbol, exc)
            results[symbol] = "unavailable"
    return results


def breadth(cutoff):
    names = universe()
    start = (datetime.fromisoformat(cutoff) - timedelta(days=7)).isoformat()
    with closing(connect()) as c:
        rows = c.execute("SELECT * FROM observations WHERE observed BETWEEN ? AND ? ORDER BY observed", (start, cutoff)).fetchall()
    latest = {r["symbol"]: r for r in rows if r["symbol"] in names}
    sectors = {}
    for r in latest.values():
        if r["sector"] and r["signal"] is not None:
            sectors.setdefault(r["sector"], []).append(r)
    ranks = {}
    for members in sectors.values():
        for r in members:
            ranks[r["symbol"]] = sum((p["signal"] < r["signal"]) + .5 * (p["signal"] == r["signal"])
                                      for p in members) / len(members)
    eligible = len(ranks)
    return {"universe": names, "eligible": eligible, "coverage": eligible / len(names) if names else 0,
            "sectors": len(sectors), "sector_percentiles": ranks,
            "breadth": mean(mean(r["signal"] > 0 for r in members) for members in sectors.values()) if sectors else None}


def record(db, cutoff, origin, month, recipe, probability):
    """Monthly expanding-window readout. Train only on labels actually known before cutoff."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    features = breadth(cutoff)
    key = digest([VERSION, recipe, features["universe"]])
    with connect_db(db) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS valuation_probes(
            recipe TEXT, month TEXT, origin TEXT, network REAL, breadth REAL, combined REAL, standalone REAL,
            PRIMARY KEY(recipe,month))""")
        mature = c.execute("""SELECT p.network,p.breadth,p.combined,p.standalone,l.payload FROM valuation_probes p
            JOIN labels l ON l.id=p.month||':spx_drawdown_6m:6'
            WHERE p.recipe=? AND julianday(l.known)>julianday(p.origin) AND l.known<=? AND p.origin<? AND p.month<? ORDER BY p.month""",
            (key, cutoff, cutoff, month)).fetchall()
        labels = np.array([json.loads(r[4])["value"] for r in mature])
        enough = len(labels) >= 12 and len(set(labels)) == 2
        combined = standalone = None
        b = features["breadth"]
        if probability is not None and b is not None and features["coverage"] >= .5 and features["sectors"] >= 2:
            if enough:
                def logit(p):
                    p = max(1e-6, min(1 - 1e-6, p))
                    return math.log(p / (1 - p))
                x = [[logit(r[0]), r[1]] for r in mature]
                combined = float(LogisticRegression().fit(x, labels).predict_proba([[logit(probability), b]])[0, 1])
                standalone = float(LogisticRegression().fit([[r[1]] for r in mature], labels).predict_proba([[b]])[0, 1])
            c.execute("INSERT OR IGNORE INTO valuation_probes VALUES(?,?,?,?,?,?,?)",
                      (key, month, origin, probability, b, combined, standalone))
        paired = [(r, float(y)) for r, y in zip(mature, labels) if r[2] is not None and r[3] is not None]
        scores = {name: {"brier": mean((r[idx]-y)**2 for r,y in paired),
                         "calibration_bias": mean(r[idx]-y for r,y in paired)}
                  for name,idx in (("network",0),("network_plus_valuation",2),("valuation_only",3))} if paired else None
        return {**features, "recipe": key, "mature_training_months": len(mature), "paired_months": len(paired),
                "scores": scores, "status": "prospective paired results" if paired else "Insufficient recorded history"}
