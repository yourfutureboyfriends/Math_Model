"""Durable, resumable validation of pinned research archives.

Each bounded batch commits results and the cursor atomically. No provider calls.
Closing the browser or restarting the API leaves a recoverable checkpoint.
"""
import json
import uuid
from api.workflows import evidence, store, workbench


def init(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS workflow_archive_jobs(
        id TEXT, fund TEXT, owner TEXT, specification TEXT, cursor INTEGER,
        results TEXT, status TEXT, updated_at TEXT, PRIMARY KEY(fund,owner,id))""")


def view(row):
    result = dict(row)
    refs = json.loads(result.pop("specification"))
    result["results"] = json.loads(result["results"])
    result["total"] = len(refs)
    result["completed"] = result["cursor"]
    result["note"] = "Checks pinned saved versions and checksums. No provider calls or certification of data accuracy."
    return result


def list_jobs(fund, owner):
    with store.connect() as connection:
        init(connection)
        return [view(r) for r in connection.execute(
            "SELECT * FROM workflow_archive_jobs WHERE fund=? AND owner=? ORDER BY updated_at DESC LIMIT 20", (fund, owner))]


def create(fund, owner):
    refs = [{"id": r["id"], "version": r["version"], "sha256": evidence.digest(r["payload"])}
            for r in store.records(fund, owner)]
    if not refs:
        raise ValueError("Capture research records before validating the archive")
    with store.connect() as connection:
        init(connection)
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute("SELECT * FROM workflow_archive_jobs WHERE fund=? AND owner=? AND specification=? ORDER BY updated_at DESC LIMIT 1",
                                      (fund, owner, evidence.canonical(refs))).fetchone()
        if existing:
            return view(existing)
        if connection.execute("SELECT count(*) FROM workflow_archive_jobs WHERE fund=? AND owner=?", (fund, owner)).fetchone()[0] >= 20:
            raise ValueError("Archive job limit reached; export the archive and review retention before creating more jobs")
        rid = "archive:" + str(uuid.uuid4())
        connection.execute("INSERT INTO workflow_archive_jobs VALUES(?,?,?,?,?,?,?,?)",
                           (rid, fund, owner, evidence.canonical(refs), 0, "[]", "queued", store.now()))
        return view(connection.execute("SELECT * FROM workflow_archive_jobs WHERE fund=? AND owner=? AND id=?", (fund, owner, rid)).fetchone())


def advance(fund, owner, rid, batch=20):
    with store.connect() as connection:
        init(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM workflow_archive_jobs WHERE fund=? AND owner=? AND id=?", (fund, owner, rid)).fetchone()
        if row is None:
            raise ValueError("Archive job not found in this account and fund")
        if row["status"] == "done":
            return view(row)
        refs = json.loads(row["specification"]); results = json.loads(row["results"]); cursor = row["cursor"]
        for ref in refs[cursor:cursor + max(1, min(batch, 100))]:
            saved = connection.execute("SELECT * FROM workflow_versions WHERE fund=? AND owner=? AND id=? AND version=?",
                                       (fund, owner, ref["id"], ref["version"])).fetchone()
            if saved is None:
                results.append({**ref, "status": "missing", "reason": "Pinned version is unavailable"})
            else:
                record = store.unpack(saved)
                matches = evidence.digest(record["payload"]) == ref["sha256"]
                quality = workbench.trust_report(record) if record["payload"].get("_evidence") else None
                results.append({**ref, "status": "intact" if matches else "mismatch", "capture_quality": quality})
            cursor += 1
        state = "done" if cursor == len(refs) else "checkpointed"
        connection.execute("UPDATE workflow_archive_jobs SET cursor=?,results=?,status=?,updated_at=? WHERE fund=? AND owner=? AND id=?",
                           (cursor, evidence.canonical(results), state, store.now(), fund, owner, rid))
        result = view(connection.execute("SELECT * FROM workflow_archive_jobs WHERE fund=? AND owner=? AND id=?", (fund, owner, rid)).fetchone())
        result["result_sha256"] = evidence.digest(results)
        return result
