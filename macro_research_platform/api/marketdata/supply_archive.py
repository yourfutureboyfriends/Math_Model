"""Indexed prospective observations and completed UK publication windows."""
from api.core.app_db import connect as connect_db
import csv
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

DB = Path(__file__).resolve().parents[2] / "data/processed/supply_archive.sqlite"


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = connect_db(DB, timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS observations(
            kind TEXT, id TEXT, observed TEXT, origin TEXT, destination TEXT, data TEXT,
            PRIMARY KEY(kind,id));
        CREATE INDEX IF NOT EXISTS supply_origin ON observations(origin,observed);
        CREATE INDEX IF NOT EXISTS supply_destination ON observations(destination,observed);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS feed_windows(source TEXT, day TEXT, PRIMARY KEY(source,day));
    """)
    return db


def save(db, kind, identity, origin, destination, row):
    db.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)",
               (kind, identity, row["observed"], origin.casefold(), destination.casefold(), json.dumps(row)))


def sync_awards():
    from scripts.import_uk_supply_awards import FEEDS, import_day
    from requests import RequestException
    import logging
    yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
    with closing(connect()) as db:
        with db:
            db.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", ("first_window", yesterday.isoformat()))
        first = db.execute("SELECT value FROM settings WHERE key='first_window'").fetchone()[0]
        for source in FEEDS:
            last = db.execute("SELECT max(day) FROM feed_windows WHERE source=?", (source,)).fetchone()[0]
            day = date.fromisoformat(last) + timedelta(days=1) if last else date.fromisoformat(first)
            for _ in range(3):
                if day > yesterday:
                    break
                try:
                    with TemporaryDirectory() as tmp:
                        folder = Path(tmp)
                        import_day(day, folder, [source])
                        rows = json.loads((folder / f"uk_awards_{day}.json").read_text())["rows"]
                except (RequestException, ValueError) as exc:
                    logging.getLogger(__name__).warning("%s window %s incomplete: %s", source, day, exc)
                    break
                with db:
                    for r in rows:
                        save(db, "award", r["record_id"], r["supplier"], r["buyer"], r)
                    db.execute("INSERT OR IGNORE INTO feed_windows VALUES(?,?)", (source,day.isoformat()))
                day += timedelta(days=1)


def import_ownership(lei):
    """Archive the consolidation relationships reported for a verified GLEIF entity."""
    import re
    from api.pe.registry.providers import Gleif
    if not re.fullmatch(r"[A-Z0-9]{20}", lei):
        raise ValueError("Expected a 20-character LEI")
    profile = Gleif().profile(lei)
    observed = datetime.now(timezone.utc).date().isoformat()
    child = profile["name"]
    parents = profile["ownership"]["parents"]
    payload = {"member":child, "lei":lei, "period":observed, "parents":parents,
               "source":"https://search.gleif.org/#/record/"+lei}
    with closing(connect()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS ownership(lei TEXT, day TEXT, data TEXT, PRIMARY KEY(lei,day))")
        db.execute("INSERT OR IGNORE INTO ownership VALUES(?,?,?)",(lei,observed,json.dumps(payload)))


def ownership_at(company, cutoff):
    with closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ownership'").fetchone():
            return [], None
        records = db.execute("""SELECT data FROM ownership o WHERE day=(
            SELECT max(day) FROM ownership WHERE lei=o.lei AND day<=?)""",(cutoff,))
        result = []
        profile = None
        for (raw,) in records:
            record = json.loads(raw)
            if company.casefold() in {record["lei"].casefold(),record["member"].casefold()}:
                profile = record
            for parent in record["parents"].values():
                if parent and company.casefold() in {str(parent.get(k) or "").casefold() for k in ("name","lei")}:
                    result.append({k:record[k] for k in ("member","source","period")})
                    break
        return result, profile


def import_shipments(path):
    """Import an authorised CSV extract atomically. Never equate consignee with buyer."""
    fields = {"provider","shipment_id","shipper","consignee","departure","origin","destination","goods","source_url"}
    observed = datetime.now(timezone.utc).date().isoformat()
    with open(path, encoding="utf-8-sig", newline="") as f, closing(connect()) as db, db:
        reader = csv.DictReader(f)
        if fields - set(reader.fieldnames or []):
            raise ValueError("Missing CSV columns: "+", ".join(sorted(fields-set(reader.fieldnames or []))))
        for n, row in enumerate(reader, 2):
            r = {k:(row[k] or "").strip() for k in fields}
            link = urlsplit(r["source_url"])
            if not all(r.values()) or link.scheme != "https" or not link.hostname:
                raise ValueError(f"Incomplete shipment or invalid evidence URL on row {n}")
            if date.fromisoformat(r["departure"]) > date.fromisoformat(observed):
                raise ValueError(f"Future departure on row {n}")
            identity = json.dumps([r["provider"],r["shipment_id"]])
            existing = db.execute("SELECT data FROM observations WHERE kind='shipment' AND id=?", (identity,)).fetchone()
            if existing:
                prior = json.loads(existing[0])
                if any(prior[k] != r[k] for k in fields):
                    raise ValueError(f"Conflicting shipment identity on row {n}; supply a versioned source identifier")
                continue
            r["observed"] = observed
            save(db, "shipment", identity, r["shipper"], r["consignee"], r)


def lookup(names, cutoff):
    keys = [n.casefold() for n in names]
    marks = ",".join("?" for _ in keys)
    with closing(connect()) as db:
        records = db.execute(f"SELECT kind,data FROM observations WHERE observed<=? AND (origin IN ({marks}) OR destination IN ({marks}) OR lower(json_extract(data,'$.buyer_id')) IN ({marks}) OR lower(json_extract(data,'$.supplier_id')) IN ({marks}))",
                             [cutoff,*keys,*keys,*keys,*keys]).fetchall()
        total = db.execute("SELECT count(*) FROM observations WHERE kind='award' AND observed<=?",(cutoff,)).fetchone()[0]
        last = dict(db.execute("SELECT source,max(day) FROM feed_windows GROUP BY source"))
        providers = [r[0] for r in db.execute("SELECT DISTINCT json_extract(data,'$.provider') FROM observations WHERE kind='shipment' AND observed<=? ORDER BY 1",(cutoff,))]
    return [(kind,json.loads(raw)) for kind,raw in records],total,last,providers


def sync_shipments():
    """Poll a provider-delivered CSV when one is configured on the host."""
    configured = os.getenv("SUPPLY_SHIPMENT_CSV")
    if not configured:
        return
    path = Path(configured)
    stat = path.stat()
    signature = json.dumps([str(path.resolve()),stat.st_size,stat.st_mtime_ns])
    with closing(connect()) as db:
        previous = db.execute("SELECT value FROM settings WHERE key='shipment_delivery'").fetchone()
        if previous and previous[0] == signature:
            return
        import_shipments(path)
        with db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('shipment_delivery',?)",(signature,))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=import_shipments.__doc__)
    parser.add_argument("--shipments", metavar="CSV")
    parser.add_argument("--lei", help="Archive a legal entity and its direct and ultimate accounting parents")
    args = parser.parse_args()
    if args.shipments:
        import_shipments(args.shipments)
    elif args.lei:
        import_ownership(args.lei.upper())
    else:
        sync_awards()
