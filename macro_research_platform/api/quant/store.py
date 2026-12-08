"""
Quant Lab persistence (application DB, own tables):
  * quant_strategies  — saved user strategies (spec JSON)
  * quant_runs        — every distinct spec a user has backtested within a strategy's lineage;
                        the count is the number of trials the Deflated Sharpe corrects for
  * quant_deployments — strategies paper-traded by the Quant Trader (frozen spec + start date)
  * code_runs         — the Code Lab trial registry: every run (successful or not) with code / data /
                        config hashes, engine version, record type, holdout use and headline metrics
  * code_results      — stored Code Lab results (compressed JSON) for reopening and side-by-side comparison;
                        the newest RESULTS_KEEP unprotected results per user are kept; pinned results and results a
                        deployment or a governance gate refers to are never pruned (retention_policy())
  * paper_daily       — each deployment's daily paper return, written once when the session is final and never
                        recomputed, bound to the spec hash / engine version / data that produced it and stamped with
                        its decision, information and recording times (api/quant/evidence.py)
  * paper_corrections — append-only log of every later recomputation that differs from a recorded paper day (the
                        recorded value is never overwritten)
  * quant_alerts      — paper-trading alerts (an algo below its expected range, a deployment failing)
  * quant_notebooks   — research notebooks (QuantBook cells), private to their owner
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

_ready = False
_ready_path = None
RESULTS_KEEP = 50
RESULT_MAX_BYTES = 12_000_000


def _conn() -> sqlite3.Connection:
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init() -> None:
    """Create the Quant Lab tables once per process."""
    global _ready,_ready_path
    from api.core.app_db import app_db_path
    path=app_db_path()
    if _ready and _ready_path==path:
        return
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS quant_strategies (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, owner TEXT NOT NULL,
                spec TEXT NOT NULL, template TEXT, created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS quant_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, strategy_id INTEGER,
                spec_hash TEXT NOT NULL, sharpe REAL, ts TEXT);
            CREATE INDEX IF NOT EXISTS ix_quant_runs ON quant_runs(owner, strategy_id, spec_hash);
            CREATE TABLE IF NOT EXISTS quant_deployments (
                id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_id INTEGER, name TEXT NOT NULL,
                owner TEXT NOT NULL, spec TEXT NOT NULL, deployed_at TEXT NOT NULL, capital REAL NOT NULL,
                active INTEGER NOT NULL DEFAULT 1, backtest TEXT, created_at TEXT, stopped_at TEXT);
        """)
        c.executescript("""
            CREATE TABLE IF NOT EXISTS code_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, family TEXT NOT NULL,
                code_hash TEXT, data_hash TEXT, config_hash TEXT, engine_version TEXT, record_type TEXT,
                holdout TEXT, universe TEXT, first_date TEXT, last_date TEXT, sharpe REAL, cagr REAL,
                provenance TEXT, ts TEXT);
            CREATE INDEX IF NOT EXISTS ix_code_runs ON code_runs(owner, family);
            CREATE TABLE IF NOT EXISTS code_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, label TEXT NOT NULL, code_hash TEXT,
                engine_version TEXT, record_type TEXT, summary TEXT, body BLOB NOT NULL, code TEXT, ts TEXT);
            CREATE INDEX IF NOT EXISTS ix_code_results ON code_results(owner, id);
            CREATE TABLE IF NOT EXISTS paper_daily (
                deployment_id INTEGER NOT NULL, date TEXT NOT NULL, ret REAL NOT NULL, ret_usd REAL NOT NULL,
                recorded_at TEXT, PRIMARY KEY (deployment_id, date));
            CREATE TABLE IF NOT EXISTS quant_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, deployment_id INTEGER, kind TEXT NOT NULL, day TEXT NOT NULL,
                severity TEXT NOT NULL, message TEXT NOT NULL, ts TEXT, UNIQUE (deployment_id, kind, day));
        """)
        c.executescript("""
            CREATE TABLE IF NOT EXISTS paper_corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT, deployment_id INTEGER NOT NULL, date TEXT NOT NULL,
                recorded_ret REAL NOT NULL, recomputed_ret REAL NOT NULL, spec_hash TEXT, engine_version TEXT,
                data_last TEXT, detected_at TEXT NOT NULL, note TEXT, UNIQUE (deployment_id, date, recomputed_ret));
        """)
        c.executescript("""
            CREATE TABLE IF NOT EXISTS paper_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, deployment_id INTEGER NOT NULL, inputs_asof TEXT NOT NULL,
                recorded_at TEXT NOT NULL, spec_hash TEXT, engine_version TEXT, weights_hash TEXT, weights TEXT,
                UNIQUE (deployment_id, inputs_asof));
            CREATE TABLE IF NOT EXISTS paper_ledger (
                deployment_id INTEGER NOT NULL, session TEXT NOT NULL, status TEXT NOT NULL, ret REAL, nav REAL,
                payload TEXT NOT NULL, row_hash TEXT, recorded_at TEXT NOT NULL, PRIMARY KEY (deployment_id, session));
            CREATE TABLE IF NOT EXISTS paper_capture (
                deployment_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0, paused INTEGER NOT NULL DEFAULT 0,
                convention TEXT NOT NULL DEFAULT 'next_open', updated_by TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS quant_notebooks (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, name TEXT NOT NULL, cells TEXT NOT NULL,
                created_at TEXT, updated_at TEXT);
            CREATE INDEX IF NOT EXISTS ix_quant_notebooks ON quant_notebooks(owner, updated_at);
            CREATE TABLE IF NOT EXISTS paper_capture_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, deployment_id INTEGER NOT NULL, spec_hash TEXT NOT NULL,
                inputs_asof TEXT NOT NULL, window_open TEXT, cutoff TEXT, state TEXT NOT NULL, worker TEXT,
                lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0, started_at TEXT, finished_at TEXT, error TEXT,
                decision_id INTEGER, UNIQUE (deployment_id, spec_hash, inputs_asof));
        """)
        _add_cols(c, "paper_decisions", {"context": "TEXT"})
        _add_cols(c, "paper_daily", {"spec_hash": "TEXT", "engine_version": "TEXT", "data_last": "TEXT", "decided_at": "TEXT",
                                     "info_asof": "TEXT", "recording_lag_days": "INTEGER", "execution": "TEXT",
                                     "decision_id": "INTEGER", "decision_recorded_at": "TEXT", "decision_timely": "INTEGER",
                                     "evidence": "TEXT", "evidence_reason": "TEXT"})
        _add_cols(c, "quant_deployments", {"spec_hash": "TEXT", "engine_version": "TEXT", "version": "INTEGER",
                                           "supersedes": "INTEGER", "result_id": "INTEGER", "handoff": "TEXT"})
        _add_cols(c, "code_results", {"pinned": "INTEGER NOT NULL DEFAULT 0", "protected_reason": "TEXT",
                                      "content_hash": "TEXT", "evidence": "TEXT"})
        cols = {r[1] for r in c.execute("PRAGMA table_info(quant_deployments)").fetchall()}
        if "book" not in cols:                      # macro vs fundamental trader (added later; old rows classified on read)
            c.execute("ALTER TABLE quant_deployments ADD COLUMN book TEXT")
        for col, typ in (("fund", "TEXT"), ("model_id", "INTEGER")):   # governed shadow trading (api/governance.py)
            if col not in cols:
                try:
                    c.execute(f"ALTER TABLE quant_deployments ADD COLUMN {col} {typ}")
                except sqlite3.OperationalError as e:
                    if "duplicate column" not in str(e):
                        raise
    _ready = True
    _ready_path = path


def _add_cols(c: sqlite3.Connection, table: str, cols: Dict[str, str]) -> None:
    """Additive migration: add missing columns (existing rows keep NULL — never back-filled with invented values)."""
    have = {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
    for col, typ in cols.items():
        if col not in have:
            try:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
                    raise


def spec_hash(spec: Dict[str, Any]) -> str:
    """Identity of a frozen specification (code, parameters, costs, engine choice)."""
    import hashlib
    return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    for k in ("spec", "backtest", "handoff"):
        if d.get(k):
            d[k] = json.loads(d[k])
    return d


# ── Strategies ───────────────────────────────────────────────────────────────
def list_strategies(owner: Optional[str] = None) -> List[Dict[str, Any]]:
    """Saved strategies, a user's or all."""
    init()
    with _conn() as c:
        rows = (c.execute("SELECT * FROM quant_strategies WHERE owner = ? ORDER BY updated_at DESC", (owner,))
                if owner else c.execute("SELECT * FROM quant_strategies ORDER BY updated_at DESC")).fetchall()
    return [_row(r) for r in rows]


def get_strategy(sid: int) -> Optional[Dict[str, Any]]:
    """One saved strategy, or None."""
    init()
    with _conn() as c:
        r = c.execute("SELECT * FROM quant_strategies WHERE id = ?", (sid,)).fetchone()
    return _row(r) if r else None


def save_strategy(owner: str, spec: Dict[str, Any], sid: Optional[int] = None, template: Optional[str] = None) -> Dict[str, Any]:
    """Create or update a saved strategy."""
    init()
    now = _now()
    with _conn() as c:
        if sid is None:
            cur = c.execute("INSERT INTO quant_strategies (name, owner, spec, template, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (spec["name"], owner, json.dumps(spec), template, now, now))
            sid = cur.lastrowid
        else:
            c.execute("UPDATE quant_strategies SET name = ?, spec = ?, updated_at = ? WHERE id = ?",
                      (spec["name"], json.dumps(spec), now, sid))
    return get_strategy(sid)


def delete_strategy(sid: int) -> None:
    """Delete a saved strategy."""
    init()
    with _conn() as c:
        c.execute("DELETE FROM quant_strategies WHERE id = ?", (sid,))


# ── Research notebooks ───────────────────────────────────────────────────────
NOTEBOOKS_PER_USER = 100
NOTEBOOK_MAX_CELLS = 200
NOTEBOOK_MAX_BYTES = 500_000


class NotebookLimit(ValueError):
    """A notebook too large, or a user with too many."""


def _nb(r: sqlite3.Row, with_cells: bool = True) -> Dict[str, Any]:
    d = dict(r)
    cells = json.loads(d.pop("cells"))
    d["n_cells"] = len(cells)
    if with_cells:
        d["cells"] = cells
    return d


def list_notebooks(owner: str) -> List[Dict[str, Any]]:
    """A user's saved notebooks, newest first, without their cells."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT * FROM quant_notebooks WHERE owner = ? ORDER BY updated_at DESC, id DESC", (owner,)).fetchall()
    return [_nb(r, with_cells=False) for r in rows]


def get_notebook(nid: int) -> Optional[Dict[str, Any]]:
    """One notebook with its cells, or None."""
    init()
    with _conn() as c:
        r = c.execute("SELECT * FROM quant_notebooks WHERE id = ?", (nid,)).fetchone()
    return _nb(r) if r else None


def save_notebook(owner: str, name: str, cells: List[str], nid: Optional[int] = None) -> Dict[str, Any]:
    """Create (nid None) or replace a notebook. Raises NotebookLimit past the size or count limits."""
    name = (name or "").strip()[:120] or "Untitled notebook"
    cells = [str(x) for x in cells]
    if not cells or len(cells) > NOTEBOOK_MAX_CELLS:
        raise NotebookLimit(f"A notebook has 1 to {NOTEBOOK_MAX_CELLS} cells.")
    body = json.dumps(cells)
    if len(body.encode()) > NOTEBOOK_MAX_BYTES:
        raise NotebookLimit(f"A notebook is limited to {NOTEBOOK_MAX_BYTES // 1000} KB of code.")
    init()
    now = _now()
    with _conn() as c:
        if nid is None:
            n = c.execute("SELECT COUNT(*) FROM quant_notebooks WHERE owner = ?", (owner,)).fetchone()[0]
            if n >= NOTEBOOKS_PER_USER:
                raise NotebookLimit(f"You have {n} saved notebooks (the limit is {NOTEBOOKS_PER_USER}); delete one first.")
            nid = c.execute("INSERT INTO quant_notebooks (owner, name, cells, created_at, updated_at) VALUES (?,?,?,?,?)",
                            (owner, name, body, now, now)).lastrowid
        else:
            c.execute("UPDATE quant_notebooks SET name = ?, cells = ?, updated_at = ? WHERE id = ?", (name, body, now, nid))
    return get_notebook(nid)


def delete_notebook(nid: int) -> None:
    """Delete a notebook."""
    init()
    with _conn() as c:
        c.execute("DELETE FROM quant_notebooks WHERE id = ?", (nid,))


# ── Trials ───────────────────────────────────────────────────────────────────
def record_run(owner: str, strategy_id: Optional[int], spec_hash: str, sharpe: Optional[float]) -> None:
    """Record a backtest of a specification (once per owner and spec hash) for trial counting."""
    init()
    with _conn() as c:
        q = "SELECT 1 FROM quant_runs WHERE owner = ? AND spec_hash = ? AND " + \
            ("strategy_id = ?" if strategy_id is not None else "strategy_id IS NULL")
        args = (owner, spec_hash, strategy_id) if strategy_id is not None else (owner, spec_hash)
        if not c.execute(q, args).fetchone():
            c.execute("INSERT INTO quant_runs (owner, strategy_id, spec_hash, sharpe, ts) VALUES (?,?,?,?,?)",
                      (owner, strategy_id, spec_hash, sharpe, _now()))


def trials(owner: str, strategy_id: Optional[int], spec_hash: str) -> Tuple[int, List[float]]:
    """Distinct variants tried in this lineage, counting the current one."""
    init()
    with _conn() as c:
        if strategy_id is not None:
            rows = c.execute("SELECT spec_hash, sharpe FROM quant_runs WHERE owner = ? AND strategy_id = ?", (owner, strategy_id)).fetchall()
        else:
            rows = c.execute("SELECT spec_hash, sharpe FROM quant_runs WHERE owner = ? AND strategy_id IS NULL", (owner,)).fetchall()
    seen = {r["spec_hash"]: r["sharpe"] for r in rows}
    n = len(seen) + (0 if spec_hash in seen else 1)
    return n, [s for s in seen.values() if s is not None]


# ── Deployments (Quant Trader) ───────────────────────────────────────────────
def deploy(owner: str, name: str, spec: Dict[str, Any], deployed_at: str, capital: float,
           strategy_id: Optional[int], backtest_summary: Dict[str, Any], book: Optional[str] = None,
           engine_version: Optional[str] = None, result_id: Optional[int] = None,
           handoff: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Record a paper deployment with its frozen specification and backtest summary.

    A deployment's spec is immutable (there is no update path): changing logic or a material parameter means a new
    deployment. It is numbered as the next `version` of the same strategy (saved strategy id, else name) and records
    the active deployment it `supersedes` when the spec differs."""
    init()
    sh = spec_hash(spec)
    with _conn() as c:
        prev = (c.execute("SELECT id, spec_hash, version FROM quant_deployments WHERE owner = ? AND strategy_id = ? ORDER BY id DESC",
                          (owner, strategy_id)) if strategy_id is not None else
                c.execute("SELECT id, spec_hash, version FROM quant_deployments WHERE owner = ? AND strategy_id IS NULL AND name = ? "
                          "ORDER BY id DESC", (owner, name))).fetchall()
        version = 1 + max([p["version"] or 1 for p in prev], default=0)
        supersedes = next((p["id"] for p in prev if p["spec_hash"] != sh), None) if prev else None
        cur = c.execute("INSERT INTO quant_deployments (strategy_id, name, owner, spec, deployed_at, capital, active, backtest, created_at, book,"
                        " spec_hash, engine_version, version, supersedes, result_id, handoff) VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?)",
                        (strategy_id, name, owner, json.dumps(spec), deployed_at, capital, json.dumps(backtest_summary), _now(), book,
                         sh, engine_version, version, supersedes, result_id, json.dumps(handoff, default=str) if handoff else None))
        did = cur.lastrowid
    return get_deployment(did)


def set_handoff(did: int, handoff: Dict[str, Any], result_id: Optional[int] = None) -> bool:
    """Attach the research → paper hand-off record once (it is never rewritten)."""
    init()
    with _conn() as c:
        return c.execute("UPDATE quant_deployments SET handoff = ?, result_id = COALESCE(result_id, ?) WHERE id = ? AND handoff IS NULL",
                         (json.dumps(handoff, default=str), result_id, did)).rowcount > 0


def link_deployment(did: int, fund: Optional[str], model_id: Optional[int]) -> None:
    """Record which fund and governed model a paper deployment belongs to."""
    init()
    with _conn() as c:
        c.execute("UPDATE quant_deployments SET fund = ?, model_id = ? WHERE id = ?", (fund, model_id, did))


def get_deployment(did: int) -> Optional[Dict[str, Any]]:
    """One deployment, or None."""
    init()
    with _conn() as c:
        r = c.execute("SELECT * FROM quant_deployments WHERE id = ?", (did,)).fetchone()
    return _row(r) if r else None


def list_deployments(active_only: bool = True) -> List[Dict[str, Any]]:
    """Deployments, active only by default."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT * FROM quant_deployments" + (" WHERE active = 1" if active_only else "") +
                         " ORDER BY id").fetchall()
    return [_row(r) for r in rows]


def update_backtest(did: int, summary: Dict[str, Any]) -> None:
    """Replace a deployment's backtest summary."""
    init()
    with _conn() as c:
        c.execute("UPDATE quant_deployments SET backtest = ? WHERE id = ?", (json.dumps(summary, default=str), did))


def stop_deployment(did: int) -> None:
    """Mark a deployment stopped (its record is kept)."""
    init()
    with _conn() as c:
        c.execute("UPDATE quant_deployments SET active = 0, stopped_at = ? WHERE id = ?", (_now(), did))


# ── Code Lab trial registry ──────────────────────────────────────────────────
def retention_policy() -> Dict[str, Any]:
    """What is kept and what deleting removes — shown in the Runs tab."""
    return {"keep_latest": RESULTS_KEEP,
            "rule": f"The newest {RESULTS_KEEP} unprotected results per account are kept; older ones are pruned when a new "
                    "result is stored.",
            "never_pruned": ["pinned results", "results a paper deployment was based on",
                             "results a governance gate refers to (G2 evidence)"],
            "delete_removes": "the stored result body and its code copy",
            "delete_keeps": "the trial-registry row (it still counts towards multiple-testing corrections) and any "
                            "deployment's own frozen specification and paper record"}


def _protected_ids(c: sqlite3.Connection, owner: str) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for r in c.execute("SELECT DISTINCT result_id FROM quant_deployments WHERE owner = ? AND result_id IS NOT NULL", (owner,)):
        out[int(r[0])] = "used by a paper deployment"
    try:
        for r in c.execute("SELECT result_ref FROM gov_models WHERE result_ref IS NOT NULL"):
            ref = json.loads(r[0])
            if ref.get("owner") == owner and ref.get("id") is not None:
                out[int(ref["id"])] = "governance evidence"
    except (sqlite3.Error, ValueError, TypeError):
        pass                                                # no governance table in this database
    for r in c.execute("SELECT id, protected_reason FROM code_results WHERE owner = ? AND protected_reason IS NOT NULL", (owner,)):
        out.setdefault(int(r[0]), r[1])
    return out


def save_result(owner: str, label: str, result: Dict[str, Any], analysis: Optional[Dict[str, Any]] = None,
                code: Optional[str] = None) -> Dict[str, Any]:
    """Store a Code Lab result (and its analysis) compressed; prune the account's oldest unprotected results beyond
    RESULTS_KEEP (pinned / deployment / governance results are never pruned). The trial registry is untouched."""
    import hashlib
    import zlib
    from api.quant import evidence
    init()
    raw = json.dumps({"result": result, "analysis": analysis}, default=str).encode()
    body = zlib.compress(raw, 6)
    if len(body) > RESULT_MAX_BYTES:
        raise ValueError("Result too large to store.")
    m = result.get("metrics") or {}
    prov = result.get("provenance") or {}
    v = result.get("validation") or {}
    summary = {k: m.get(k) for k in ("cagr", "vol", "sharpe", "max_drawdown", "calmar")}
    summary.update(period=[(result.get("dates") or [None])[0], (result.get("dates") or [None])[-1]],
                   trading_costs=(result.get("costs") or {}).get("total_trading"),
                   causality=(v.get("causality") or {}).get("passed"), pbo=(v.get("pbo") or {}).get("pbo"),
                   capacity=(result.get("capacity") or {}).get("capacity"), account=result.get("account_currency"),
                   tickers=len(prov.get("universe") or []), observations=len(result.get("dates") or []),
                   engine=(result.get("engine") or {}).get("id") if isinstance(result.get("engine"), dict) else None)
    cat = evidence.of_backtest(prov)
    with _conn() as c:
        cur = c.execute("INSERT INTO code_results (owner, label, code_hash, engine_version, record_type, summary, body, code, ts, "
                        "content_hash, evidence) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (owner, label[:120], prov.get("code_hash"), prov.get("engine_version"), prov.get("record_type"),
                         json.dumps(summary, default=str), body, (code or "")[:200_000], _now(),
                         hashlib.sha256(raw).hexdigest()[:16], cat))
        rid = cur.lastrowid
        keep = [r[0] for r in c.execute("SELECT id FROM code_results WHERE owner = ? AND pinned = 0 ORDER BY id DESC LIMIT ?",
                                        (owner, RESULTS_KEEP)).fetchall()]
        protected = set(_protected_ids(c, owner))
        stale = [r[0] for r in c.execute("SELECT id FROM code_results WHERE owner = ? AND pinned = 0", (owner,)).fetchall()
                 if r[0] not in keep and r[0] not in protected]
        if stale:
            c.execute(f"DELETE FROM code_results WHERE owner = ? AND id IN ({','.join('?' * len(stale))})", (owner, *stale))
    return {"id": rid, "label": label[:120], "summary": summary, "pruned": len(stale), "evidence": cat}


def list_results(owner: str) -> List[Dict[str, Any]]:
    """A user's saved Code Lab results (without bodies), with pin / protection state."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT id, label, code_hash, engine_version, record_type, summary, ts, pinned, protected_reason, "
                         "content_hash, evidence FROM code_results WHERE owner = ? ORDER BY id DESC", (owner,)).fetchall()
        prot = _protected_ids(c, owner)
    return [{**dict(r), "pinned": bool(r["pinned"]), "protected": prot.get(r["id"]), "summary": json.loads(r["summary"] or "{}")}
            for r in rows]


def get_result(owner: str, rid: int) -> Optional[Dict[str, Any]]:
    """One saved result with its body and code, or None."""
    import zlib
    init()
    with _conn() as c:
        r = c.execute("SELECT id, label, code_hash, engine_version, record_type, summary, body, code, ts, pinned, protected_reason, "
                      "content_hash, evidence FROM code_results WHERE owner = ? AND id = ?", (owner, rid)).fetchone()
        prot = _protected_ids(c, owner).get(rid) if r else None
    if not r:
        return None
    body = json.loads(zlib.decompress(r["body"]).decode())
    return {"id": r["id"], "label": r["label"], "ts": r["ts"], "code": r["code"], "summary": json.loads(r["summary"] or "{}"),
            "pinned": bool(r["pinned"]), "protected": prot, "content_hash": r["content_hash"], "evidence": r["evidence"], **body}


def pin_result(owner: str, rid: int, pinned: bool) -> bool:
    """Pin (never pruned) or unpin one of your results; False when not found."""
    init()
    with _conn() as c:
        return c.execute("UPDATE code_results SET pinned = ? WHERE owner = ? AND id = ?", (1 if pinned else 0, owner, rid)).rowcount > 0


def protect_result(owner: str, rid: int, reason: str) -> bool:
    """Mark a result as evidence something else relies on (an approval, a deployment); it is then never pruned and
    cannot be deleted until released."""
    init()
    with _conn() as c:
        return c.execute("UPDATE code_results SET protected_reason = ? WHERE owner = ? AND id = ?", (reason[:200], owner, rid)).rowcount > 0


def delete_result(owner: str, rid: int) -> bool:
    """Delete a saved result; False when not found.

    Raises:
        PermissionError: the result is pinned (unpin first) or protected (a deployment or approval relies on it)."""
    init()
    with _conn() as c:
        r = c.execute("SELECT pinned FROM code_results WHERE owner = ? AND id = ?", (owner, rid)).fetchone()
        if not r:
            return False
        why = _protected_ids(c, owner).get(rid)
        if why:
            raise PermissionError(f"Result #{rid} is protected ({why}) and cannot be deleted.")
        if r["pinned"]:
            raise PermissionError(f"Result #{rid} is pinned — unpin it before deleting.")
        return c.execute("DELETE FROM code_results WHERE owner = ? AND id = ?", (owner, rid)).rowcount > 0


def live_returns(deployment_id: int) -> Dict[str, Tuple[float, float]]:
    """The frozen live record: {date: (return in the account currency, return in USD)}."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT date, ret, ret_usd FROM paper_daily WHERE deployment_id = ? ORDER BY date",
                         (deployment_id,)).fetchall()
    return {r["date"]: (r["ret"], r["ret_usd"]) for r in rows}


def live_rows(deployment_id: int) -> List[Dict[str, Any]]:
    """The recorded paper days with their binding (spec hash, engine, data, timestamps) — for evidence summaries."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT * FROM paper_daily WHERE deployment_id = ? ORDER BY date", (deployment_id,)).fetchall()
    return [dict(r) for r in rows]


def log_decision(deployment_id: int, inputs_asof: str, weights: Dict[str, float], spec_hash_: Optional[str],
                 engine_version: Optional[str], recorded_at: Optional[str] = None,
                 context: Optional[Dict[str, Any]] = None) -> Optional[int]:
    """Record a deployment's decision (target weights) on inputs available up to `inputs_asof`, at the moment it was
    computed, with its execution context (version, instruments, calendar group, convention, account currency, costs,
    FX convention, data provenance). First record wins: a later recomputation never replaces it."""
    import hashlib
    init()
    w = {k: round(float(v), 10) for k, v in sorted((weights or {}).items())}
    body = json.dumps(w, sort_keys=True)
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO paper_decisions (deployment_id, inputs_asof, recorded_at, spec_hash, engine_version, "
                  "weights_hash, weights, context) VALUES (?,?,?,?,?,?,?,?)",
                  (deployment_id, inputs_asof[:10], recorded_at or _now(), spec_hash_, engine_version,
                   hashlib.sha256(body.encode()).hexdigest()[:16], body, json.dumps(context, default=str) if context else None))
        r = c.execute("SELECT id FROM paper_decisions WHERE deployment_id = ? AND inputs_asof = ?", (deployment_id, inputs_asof[:10])).fetchone()
    return int(r[0]) if r else None


def decisions(deployment_id: int) -> Dict[str, Dict[str, Any]]:
    """{inputs_asof: decision row (weights and context decoded)} — the decisions recorded at the time."""
    init()
    with _conn() as c:
        out = {}
        for r in c.execute("SELECT * FROM paper_decisions WHERE deployment_id = ? ORDER BY inputs_asof", (deployment_id,)):
            d = dict(r)
            d["weights"] = json.loads(d["weights"]) if d.get("weights") else {}
            d["context"] = json.loads(d["context"]) if d.get("context") else None
            out[d["inputs_asof"]] = d
        return out


def ledger_rows(deployment_id: int) -> Dict[str, Dict[str, Any]]:
    """{session: stored final ledger row} (immutable once written)."""
    init()
    with _conn() as c:
        return {r["session"]: dict(r) for r in c.execute("SELECT * FROM paper_ledger WHERE deployment_id = ?", (deployment_id,))}


def ledger_insert(deployment_id: int, session: str, row: Dict[str, Any], row_hash: str, now: Optional[str] = None) -> bool:
    """Store one final ledger row once (INSERT OR IGNORE)."""
    init()
    with _conn() as c:
        return c.execute("INSERT OR IGNORE INTO paper_ledger (deployment_id, session, status, ret, nav, payload, row_hash, recorded_at) "
                         "VALUES (?,?,?,?,?,?,?,?)", (deployment_id, session, row.get("status"), row.get("ret"), row.get("nav"),
                                                      json.dumps(row, default=str), row_hash, now or _now())).rowcount > 0


def append_live(deployment_id: int, rows: List[Tuple[str, float, float]], meta: Optional[Dict[str, Any]] = None,
                decided: Optional[Dict[str, str]] = None, now: Optional[str] = None) -> None:
    """Record final sessions once; a date already recorded is never overwritten.

    `meta`: the binding of the run that produced the rows (spec_hash, engine_version, data_last, execution, created_at
    of the deployment); `decided`: {date: the prior session whose close the position was decided at}. Each row is
    classified when it is recorded, from the decision log (api/quant/evidence.classify_day); the classification is
    stored and never revised."""
    from api.quant import evidence
    if not rows:
        return
    init()
    now = now or _now()
    meta = meta or {}
    decided = decided or {}
    log = decisions(deployment_id)
    from datetime import date as _date
    today = _date.fromisoformat(now[:10])

    def lag(d: str) -> Optional[int]:
        try:
            return (today - _date.fromisoformat(d[:10])).days
        except ValueError:
            return None
    out = []
    for d, r, ru in rows:
        dec = log.get(decided.get(d) or "")
        cls = evidence.classify_day(d, decided.get(d), dec, meta.get("spec_hash"), meta.get("deployed_created_at"),
                                    meta.get("calendar_group"))
        out.append((deployment_id, d, float(r), float(ru), now, meta.get("spec_hash"), meta.get("engine_version"),
                    meta.get("data_last"), decided.get(d), decided.get(d), lag(d), meta.get("execution"),
                    dec["id"] if dec else None, dec["recorded_at"] if dec else None, 1 if cls["decision_timely"] else 0,
                    cls["evidence"], cls["reason"]))
    with _conn() as c:
        c.executemany("INSERT OR IGNORE INTO paper_daily (deployment_id, date, ret, ret_usd, recorded_at, spec_hash, engine_version, "
                      "data_last, decided_at, info_asof, recording_lag_days, execution, decision_id, decision_recorded_at, "
                      "decision_timely, evidence, evidence_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", out)


def record_correction(deployment_id: int, day: str, recorded: float, recomputed: float, meta: Optional[Dict[str, Any]] = None) -> bool:
    """Log that a later recomputation of a recorded paper day differs (the recorded value stays the record).
    One row per distinct recomputed value; True when new."""
    init()
    meta = meta or {}
    with _conn() as c:
        cur = c.execute("INSERT OR IGNORE INTO paper_corrections (deployment_id, date, recorded_ret, recomputed_ret, spec_hash, "
                        "engine_version, data_last, detected_at, note) VALUES (?,?,?,?,?,?,?,?,?)",
                        (deployment_id, day, float(recorded), round(float(recomputed), 10), meta.get("spec_hash"),
                         meta.get("engine_version"), meta.get("data_last"), _now(),
                         "recomputation differs from the recorded value (data revision or engine change); record unchanged"))
        return cur.rowcount > 0


def corrections(deployment_id: int) -> List[Dict[str, Any]]:
    """Every logged difference between a recorded paper day and a later recomputation."""
    init()
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM paper_corrections WHERE deployment_id = ? ORDER BY date, id",
                                           (deployment_id,)).fetchall()]


def raise_alert(deployment_id: Optional[int], kind: str, severity: str, message: str) -> bool:
    """Record an alert once per deployment, kind and day; True if it is new."""
    init()
    day = _now()[:10]
    with _conn() as c:
        cur = c.execute("INSERT OR IGNORE INTO quant_alerts (deployment_id, kind, day, severity, message, ts) VALUES (?,?,?,?,?,?)",
                        (deployment_id, kind, day, severity, message[:500], _now()))
        return cur.rowcount > 0


def recent_alerts(days: int = 7) -> List[Dict[str, Any]]:
    """Quant alerts from the last `days`."""
    init()
    from datetime import timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    with _conn() as c:
        rows = c.execute("SELECT * FROM quant_alerts WHERE day >= ? ORDER BY id DESC LIMIT 50", (since,)).fetchall()
    return [dict(r) for r in rows]


def register_code_run(owner: str, family: str, prov: Dict[str, Any], metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Record a Code Lab run and return the family's trial history: how many distinct specifications have been
    tried (code × config), their Sharpe ratios (for the deflated Sharpe) and how often the holdout was seen."""
    import hashlib
    init()
    # configuration = everything besides the code that changes the result: costs, parameters, universe, data window,
    # account currency, holdout (a different universe or window is a different trial, not a repeat)
    cfg = hashlib.sha256(json.dumps({"costs": prov.get("costs"), "params": prov.get("params"),
                                     "universe": prov.get("universe"), "first": prov.get("data_first"),
                                     "account": prov.get("account_currency"), "holdout": prov.get("holdout")},
                                    sort_keys=True, default=str).encode()).hexdigest()[:16]
    with _conn() as c:
        c.execute("INSERT INTO code_runs (owner, family, code_hash, data_hash, config_hash, engine_version, record_type, "
                  "holdout, universe, first_date, last_date, sharpe, cagr, provenance, ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (owner, family[:120], prov.get("code_hash"), prov.get("data_hash"), cfg, prov.get("engine_version"),
                   prov.get("record_type"), prov.get("holdout"), json.dumps(prov.get("universe") or [])[:4000],
                   prov.get("data_first"), prov.get("data_last"), metrics.get("sharpe"), metrics.get("cagr"),
                   json.dumps(prov, default=str)[:20000], _now()))
        rows = c.execute("SELECT code_hash, config_hash, sharpe, holdout, ts FROM code_runs WHERE owner = ? AND family = ? "
                         "ORDER BY id", (owner, family[:120])).fetchall()
        acct = c.execute("SELECT COUNT(DISTINCT json_array(code_hash, config_hash)) AS specs, COUNT(DISTINCT family) AS families, "
                         "MIN(ts) AS since FROM code_runs WHERE owner = ?", (owner,)).fetchone()
        acct_sharpes = [r[0] for r in c.execute("SELECT MAX(sharpe) FROM code_runs WHERE owner = ? AND sharpe IS NOT NULL "
                                                "GROUP BY code_hash, config_hash", (owner,)).fetchall()]
    distinct: Dict[Tuple[str, str], Optional[float]] = {}
    for r in rows:
        distinct[(r["code_hash"], r["config_hash"])] = r["sharpe"]
    hold = prov.get("holdout")
    views = sum(1 for r in rows if hold and r["holdout"] and r["holdout"] <= (prov.get("data_last") or "9999"))
    return {"family": family, "runs": len(rows), "distinct_trials": len(distinct),
            "trial_sharpes": [s for s in distinct.values() if s is not None],
            "holdout_views": views if hold else 0, "first_run": rows[0]["ts"] if rows else None,
            "account_distinct_trials": int(acct["specs"] or 0), "account_families": int(acct["families"] or 0),
            "account_trial_sharpes": acct_sharpes, "registry_since": acct["since"],
            "family_definition": "runs stored under the same run name; renaming a strategy starts a new family, so the "
                                 "account-wide count is the conservative one",
            "completeness": "registered Code Lab runs on this account since the registry began; runs never analysed, "
                            "other accounts and work outside the platform are not included"}


def experiment_audit(owner: str):
    """Account-scoped registry coverage, including runs without headline metrics."""
    init()
    with _conn() as c:
        rows=c.execute('''SELECT family, COUNT(*) AS runs, COUNT(sharpe) AS scored,
            COUNT(DISTINCT json_array(code_hash,config_hash)) AS distinct_specs,
            SUM(CASE WHEN holdout IS NOT NULL AND last_date IS NOT NULL AND holdout<=last_date THEN 1 ELSE 0 END) AS holdout_evaluations,
            MIN(ts) AS first_run, MAX(ts) AS last_run FROM code_runs WHERE owner=? GROUP BY family ORDER BY last_run DESC LIMIT 101''',(owner,)).fetchall()
        strategy=c.execute('SELECT COUNT(*) FROM quant_runs WHERE owner=?',(owner,)).fetchone()[0]
    families=[]
    for row in rows[:100]:
        views=row['holdout_evaluations']
        families.append({**dict(row),
                         'runs_without_sharpe':row['runs']-row['scored'],'holdout_evaluations':views,'holdout_reused':views>1})
    return {'families':families,'truncated':len(rows)>100,'strategy_spec_records':strategy,'registry_scope':'account-wide existing quant research registry; not a fund-specific portfolio ledger','complete_search_history_verified':False,
            'note':'Existing account-wide Code Lab and strategy registries. Runs without Sharpe may be failed, incomplete or use a different metric; failure is not inferred. Counts cover registered engines only. Repeated holdout evaluation requires review; registry coverage is not proof of independence.'}
