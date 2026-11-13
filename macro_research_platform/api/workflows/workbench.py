"""Connected research workflows. Records are scoped to the verified fund and owner."""
from __future__ import annotations
from datetime import datetime, timezone
from difflib import SequenceMatcher
import math
import re
import uuid
from api.workflows import evidence, store


def record_at_version(fund, owner, rid, version=None):
    with store.connect() as connection:
        if version is None:
            row = connection.execute("SELECT * FROM workflow_versions WHERE fund=? AND owner=? AND id=? ORDER BY version DESC LIMIT 1", (fund, owner, rid)).fetchone()
        else:
            row = connection.execute("SELECT * FROM workflow_versions WHERE fund=? AND owner=? AND id=? AND version=?", (fund, owner, rid, version)).fetchone()
        row = store.unpack(row) if row is not None else None
    if row is None:
        raise ValueError("Record/version not found in this account and fund")
    return row


def cases(fund, owner):
    return [r for r in store.records(fund, owner) if r["kind"] == "thesis" and r["payload"].get("kind") == "investment_case"]


def save_case(fund, owner, rid, body):
    if not rid.startswith("case:") or len(rid) > 100:
        raise ValueError("Case identifiers must start with case: and be at most 100 characters")
    refs = []
    for ref in body.get("evidence", []):
        row = record_at_version(fund, owner, ref["id"], ref["version"])
        if row["payload"].get("kind") == "investment_case":
            raise ValueError("Link source observations, models or reviews rather than another case")
        refs.append({**ref, "sha256": evidence.digest(row["payload"]), "recorded_at": row["recorded_at"]})
    value = {k: v for k, v in body.items() if k != "expected_version"}
    value.update(kind="investment_case", evidence=refs, last_editor=owner)
    if value["status"] in ("reviewed", "closed") and not value.get("decision", "").strip():
        raise ValueError("A reviewed or closed case requires a written decision")
    return store.put(fund, owner, rid, "thesis", value, body.get("expected_version", 0))


def trust_report(row):
    payload = row.get("payload") or {}
    data = payload.get("payload") or {}
    envelope = payload.get("_evidence") or {}
    supplied = envelope.get("provider_metadata") or {}
    def field(key):
        return data.get(key, supplied.get(key))
    flags = list(envelope.get("quality_flags") or [])
    for key in ("source", "units", "as_of"):
        if field(key) is None and f"{key}_not_supplied" not in flags:
            flags.append(f"{key}_not_supplied")
    checksum = envelope.get("raw_sha256")
    intact = checksum == evidence.digest(data) if checksum else None
    if intact is not True:
        flags.append("checksum_mismatch" if intact is False else "no_integrity_envelope")
    return {"id": row["id"], "version": row.get("version"), "symbol": payload.get("symbol"),
            "dataset": payload.get("kind"), **{k: field(k) for k in
            ("source", "source_url", "as_of", "published_at", "currency", "units", "transformation", "accounting_basis", "value_type")},
            "received_at": envelope.get("server_received_at", row.get("recorded_at", row.get("updated_at"))),
            "integrity": intact, "quality_flags": flags,
            "verification": "Capture integrity is distinct from source accuracy and independent verification"}


def briefing(fund, owner, positions=None, exposure_note=None):
    active = [r for r in cases(fund, owner) if r["payload"].get("status") != "closed"]
    weights = {}
    for p in positions or []:
        w = p.get("weight_pct")
        if isinstance(w, (float, int)) and not isinstance(w, bool) and math.isfinite(w):
            symbol = str(p.get("symbol", "")).upper()
            weights[symbol] = weights.get(symbol, 0) + w
    events = []
    for row in store.inbox(fund, owner):
        symbol = str(row["payload"].get("symbol", "")).upper()
        linked = [r["id"] for r in active if r["payload"].get("symbol", "").upper() == symbol]
        weight = weights.get(symbol)
        score = 0; reasons = []
        if row["review_status"] == "unreviewed":
            score += 100; reasons.append("Unreviewed source change")
        if linked:
            score += 30; reasons.append(f"{len(linked)} active investment case(s)")
        if weight is not None:
            score += min(25, abs(weight) * 100); reasons.append("Known direct invested exposure")
        events.append({**row, "priority_score": score, "priority_reasons": reasons,
                       "case_ids": linked, "known_direct_invested_weight": weight})
    events.sort(key=lambda r: (-r["priority_score"], -r["id"]))
    today = datetime.now(timezone.utc).date().isoformat()
    due = [r for r in active if r["payload"].get("review_date") and r["payload"]["review_date"] <= today]
    return {"events": events, "due_cases": due, "active_cases": len(active), "as_of": store.now(),
            "exposure_note": exposure_note or "Direct invested weights supplied by the book; not NAV weights or fund look-through.",
            "ranking_note": "Transparent review-priority rules, not predicted returns or causal investment impact."}


def capture_document(fund, owner, body):
    evidence.valid_source_url(body["source_url"])
    if not body["text"].strip():
        raise ValueError("Document text is empty")
    if body.get("published_at") and evidence.instant(body["published_at"]) > store.now():
        raise ValueError("Publication date cannot be in the future")
    data = {**body, "source": body.get("source") or "Imported document", "units": "document text",
            "as_of": body.get("period_end"), "value_type": "user-supplied text",
            "verification": "Text and URL are user-supplied; not fetched or independently verified"}
    return store.put(fund, owner, "doc:" + str(uuid.uuid4()), "observation",
                     {"symbol": body["symbol"].upper(), "kind": "document", "payload": data})


def blocks(text):
    out = []
    for match in re.finditer(r"[^\n]+", text):
        start, end = match.span()
        for pos in range(start, end, 2000):
            out.append({"text": text[pos:min(pos + 2000, end)], "start": pos, "end": min(pos + 2000, end)})
    if len(out) > 1500:
        raise ValueError("Compare a section at a time; maximum 1,500 paragraphs")
    return out


def compare_documents(fund, owner, left_id, right_id, query=""):
    left = record_at_version(fund, owner, left_id); right = record_at_version(fund, owner, right_id)
    for row in (left, right):
        if row["payload"].get("kind") != "document" or trust_report(row)["integrity"] is not True:
            raise ValueError("Select captured documents with valid checksums")
    a, b = left["payload"], right["payload"]
    if left_id == right_id:
        raise ValueError("Choose two different documents")
    if a.get("symbol") != b.get("symbol") or a["payload"]["document_type"] != b["payload"]["document_type"]:
        raise ValueError("Compare the same instrument and document type")
    old, new = blocks(a["payload"]["text"]), blocks(b["payload"]["text"])
    matcher = SequenceMatcher(None, [r["text"] for r in old], [r["text"] for r in new], autojunk=False)
    changes = []
    for tag, i, j, k, l in matcher.get_opcodes():
        if tag == "equal":
            continue
        before, after = old[i:j], new[k:l]
        if query and query.casefold() not in "\n".join(r["text"] for r in before + after).casefold():
            continue
        changes.append({"change": tag, "before": before[:12], "after": after[:12],
                        "truncated": len(before) > 12 or len(after) > 12})
    def citation(row):
        p = row["payload"]["payload"]
        return {"id": row["id"], "version": row["version"], "title": p["title"], "source_url": p["source_url"],
                "period_end": p.get("period_end"), "published_at": p.get("published_at"),
                "received_at": row["recorded_at"], "text_sha256": evidence.digest(p["text"])}
    return {"left": citation(left), "right": citation(right), "changes": changes[:100],
            "matching_change_count": len(changes), "truncated": len(changes) > 100,
            "note": "Exact imported-text differences; not AI interpretation or accounting reconciliation. Character offsets refer to captured text; extraction formatting may create differences."}


def historical_snapshot(fund, owner, cutoff, symbol=None):
    cutoff = evidence.instant(cutoff)
    if cutoff > store.now():
        raise ValueError("Historical cutoff cannot be in the future")
    observations = store.observations_at(fund, owner, cutoff, symbol)
    with store.connect() as connection:
        rows = connection.execute("""SELECT v.* FROM workflow_versions v JOIN workflow_records r USING(fund,owner,id)
            WHERE v.fund=? AND v.owner=? AND r.kind IN ('thesis','reconciliation') AND v.recorded_at<=?
            ORDER BY v.recorded_at DESC,v.version DESC""", (fund, owner, cutoff)).fetchall()
    selected = {}; seen = set()
    for row in rows:
        if row["id"] not in seen:
            seen.add(row["id"])
            record = store.unpack(row)
            if not symbol or record["payload"].get("symbol", "").upper() == symbol.upper():
                selected[row["id"]] = record
    trust = [trust_report(r) for r in observations]
    return {"cutoff": cutoff, "observations": observations, "research": list(selected.values()), "data_quality": trust,
            "coverage": {"captured_datasets": len(observations), "integrity_verified": sum(r["integrity"] is True for r in trust)},
            "note": "Only server-captured versions received by the cutoff. No current provider calls, later revisions, backfilled consensus or uncaptured documents. Supported saved valuation arithmetic can be replayed separately."}


def execution_review(body):
    rows = []
    for item in body["fills"]:
        sign = 1 if item["side"] == "BUY" else -1
        decision, filled = evidence.instant(item["decision_at"]), evidence.instant(item["fill_at"])
        if decision > filled or filled > store.now():
            raise ValueError("Decision must be at/before fill; fill cannot be in the future")
        evidence.valid_source_url(item["source_url"])
        qty = item["quantity"]; expected = item.get("expected_price"); arrival = item.get("arrival_price")
        timing = sign * (arrival - expected) * qty if arrival is not None and expected is not None else None
        execution = sign * (item["fill_price"] - arrival) * qty if arrival is not None else None
        costs = [item.get(k) for k in ("fees", "financing", "borrow_cost")]
        total = timing + execution + sum(costs) if timing is not None and execution is not None and all(c is not None for c in costs) else None
        fx = item.get("fx_to_base")
        if item["currency"] == body["base_currency"]:
            if fx is not None and not math.isclose(fx, 1):
                raise ValueError("Same-currency conversion must be one")
            fx = 1
        elif fx is not None:
            stamp = evidence.instant(item.get("fx_at") or "")
            if stamp > filled or (datetime.fromisoformat(filled) - datetime.fromisoformat(stamp)).total_seconds() > 4 * 86400:
                raise ValueError("FX must be observed at/before fill and at most four days old")
        rows.append({**item, "timing_cost": timing, "execution_cost": execution, "total_cost_local": total,
                     "total_cost_base": total * fx if total is not None and fx is not None else None,
                     "latency_seconds": (datetime.fromisoformat(filled) - datetime.fromisoformat(decision)).total_seconds()})
    complete = all(r["total_cost_base"] is not None for r in rows)
    return {"fills": rows, "base_currency": body["base_currency"], "record_type": body["record_type"],
            "total_cost_base": sum(r["total_cost_base"] for r in rows) if complete else None,
            "complete_cost_rows": sum(r["total_cost_base"] is not None for r in rows),
            "note": "Positive costs reduce performance. Inputs are user-supplied, not authenticated broker fills. Paper and broker-import reviews stay separate. Missing costs/FX stay unknown; no causal spread/impact split is inferred."}


def coverage(fund, owner):
    trust = [trust_report(r) for r in store.records(fund, owner) if r["kind"] == "observation"]
    datasets = {}
    for item in trust:
        group = datasets.setdefault(item["dataset"] or "unclassified", {"captures": 0, "verified_integrity": 0, "metadata_issues": 0})
        group["captures"] += 1
        group["verified_integrity"] += item["integrity"] is True
        group["metadata_issues"] += bool(item["quality_flags"])
    return {"datasets": datasets, "observations": trust, "captured": len(trust),
            "complete_metadata": sum(not r["quality_flags"] for r in trust), "as_of": store.now(),
            "note": "Coverage describes this account/fund archive, not provider-wide historical completeness. A checksum proves capture integrity, not data correctness."}


def bundle(fund, owner):
    records = store.records(fund, owner)
    content = {"schema": "research-bundle-v1", "fund": fund, "owner": owner, "exported_at": store.now(),
               "records": records, "history": {r["id"]: store.history(fund, owner, r["id"]) for r in records},
               "note": "Research export; no certification of returns or uncaptured provider history."}
    return {**content, "sha256": evidence.digest(content)}
