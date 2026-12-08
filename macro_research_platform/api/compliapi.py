"""
Extra sanctions lists through CompliAPI (compliapi.com; free plan: 100 requests a month). The platform screens OFAC's
lists and the UK Sanctions List itself (api/sanctions.py); CompliAPI adds the lists we don't hold:

  sanctions  EU consolidated financial sanctions (eu_fsf), UN Security Council, Switzerland (SECO), Canada, Australia
             (DFAT), New Zealand (Russia), France (Trésor asset freezes), Japan (MOF)
  risk       US Consolidated Screening List (BIS Entity List and others) and FinCEN special measures — flagged, never
             "sanctioned"

Only a company NAME is sent (never a person, a fund name or a quantity), and only when the platform's own lists found
nothing. Each answer is kept for 30 days (platform-wide: a company's listing is the same for every fund), so a name is
looked up about once a month however often it's traded. A monthly budget (COMPLIAPI_MONTHLY_BUDGET, default 90 of the
100) is counted here; once spent, or if CompliAPI is down, the screen says these lists weren't checked (a warning)
rather than passing silently.

  decisions  sanctions-list match, score >= 95     BLOCK until compliance clears it as a different company
             sanctions-list match, score 85–94     WARN (a possible match on part of the name — look at it)
             risk-list match                       WARN

The key is read from COMPLIAPI_KEY (the .env file); it is never logged or returned.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import hashlib
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)

URL = "https://api.compliapi.com/api/v1/screen/name"
LISTS = ("eu_fsf", "un_sc", "ch_seco", "ca_sanctions", "au_dfat", "nz_russia_sanctions", "fr_tresor", "jp_mof_sanctions",
         "us_csl", "us_fincen_special_measures")
LABEL = {"eu_fsf": "EU consolidated sanctions list", "un_sc": "UN Security Council list", "ch_seco": "Swiss SECO list",
         "ca_sanctions": "Canadian sanctions list", "au_dfat": "Australian DFAT list", "nz_russia_sanctions": "New Zealand Russia sanctions",
         "fr_tresor": "French Trésor asset-freeze register", "jp_mof_sanctions": "Japanese MOF list",
         "us_csl": "US Consolidated Screening List", "us_fincen_special_measures": "FinCEN special measures"}
CACHE_DAYS = 30
BLOCK_SCORE = 95
THRESHOLD = 85
_ready: set = set()


def _key() -> Optional[str]:
    return (os.environ.get("COMPLIAPI_KEY") or "").strip() or None


def budget() -> int:
    try:
        return max(0, int(os.environ.get("COMPLIAPI_MONTHLY_BUDGET", "90")))
    except ValueError:
        return 90


def enabled() -> bool:
    return bool(_key()) and not os.environ.get("MACRO_TEST_OFFLINE")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api.core.app_db import app_db_path
    path = app_db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("""CREATE TABLE IF NOT EXISTS compliapi_cache (
                name_key TEXT PRIMARY KEY, name TEXT NOT NULL, result TEXT NOT NULL, fetched_at TEXT NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS compliapi_usage (
                month TEXT PRIMARY KEY, used INTEGER NOT NULL DEFAULT 0, exhausted INTEGER NOT NULL DEFAULT 0)""")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _month(now: datetime) -> str:
    return now.strftime("%Y-%m")


def usage(now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    out: Dict[str, Any] = {"configured": bool(_key()), "month": _month(now), "used": 0, "budget": budget(), "exhausted": False,
                           "lists": [LABEL[s] for s in LISTS]}
    try:
        with _conn() as c:
            r = c.execute("SELECT used, exhausted FROM compliapi_usage WHERE month = ?", (_month(now),)).fetchone()
            n = c.execute("SELECT COUNT(*) FROM compliapi_cache").fetchone()[0]
    except sqlite3.Error:
        return out
    if r:
        out.update(used=r["used"], exhausted=bool(r["exhausted"]))
    out["cached_names"] = n
    return out


def _count(now: datetime, exhausted: bool = False) -> None:
    with _conn() as c:
        c.execute("INSERT INTO compliapi_usage (month, used, exhausted) VALUES (?, ?, ?) ON CONFLICT(month) DO UPDATE SET "
                  "used = used + excluded.used, exhausted = MAX(exhausted, excluded.exhausted)",
                  (_month(now), 0 if exhausted else 1, 1 if exhausted else 0))


def _entity(slug: str, m: Dict[str, Any]) -> str:
    """A stable id for a CompliAPI match (it has no id field), short enough for a clearance (40 chars)."""
    h = hashlib.sha1(f"{slug}|{m.get('name') or m.get('value')}".encode()).hexdigest()[:12]
    return f"CAPI:{slug}:{h}"[:40]


def interpret(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """CompliAPI's matches → the platform's match records (one per listed party and list)."""
    out, seen = [], set()
    for m in raw.get("matches") or []:
        slug = m.get("list") or "?"
        eid = _entity(slug, m)
        if eid in seen:
            continue
        seen.add(eid)
        score = float(m.get("score") or 0)
        sanctions = m.get("list_type") == "sanctions"
        label = m.get("list_name") or LABEL.get(slug, slug)
        md = m.get("metadata") or {}
        program = str(md.get("programs") or md.get("list") or md.get("authority") or label)[:120]
        listed = m.get("name") or m.get("value") or "?"
        if sanctions and score >= BLOCK_SCORE:
            dec = "BLOCK"
            why = (f"sanctions: possible match — the company has the same name as {listed} ({label}, score {score:.0f}); "
                   "compliance must clear it before trading")
        elif sanctions:
            dec = "WARN"
            why = f"sanctions: part of the name matches {listed} ({label}, score {score:.0f}) — check it's a different company"
        else:
            dec = "WARN"
            why = f"restricted-party list: the name matches {listed} ({label}, score {score:.0f}) — check what it restricts"
        out.append({"kind": "name", "entity": eid, "name": listed, "program": program, "list": label, "decision": dec,
                    "reason": why, "score": score, "source": "CompliAPI", "url": m.get("source_url")})
    return out


def lookup(name: str, get=None, now: Optional[datetime] = None, fail_closed: bool = False) -> Dict[str, Any]:
    """The extra lists' answer for a company name: {"checked": bool, "matches": [...], "note": str, "cached": bool}.
    When `fail_closed=True` (pre-trade compliance mode), quota exhaustion or API outage returns
    `decision='BLOCK'` instead of failing open. `get` is requests.get (tests pass a fake)."""
    from api.sanctions import norm
    now = now or datetime.now(timezone.utc)

    def _unavailable(note: str) -> Dict[str, Any]:
        out: Dict[str, Any] = {"checked": False, "matches": [], "note": note}
        if fail_closed:
            out["decision"] = "BLOCK"
            out["fail_closed"] = True
        return out

    if not enabled():
        return _unavailable("extra lists (EU, UN …) not configured")
    nk = norm(name)
    if len(nk) < 2:
        return _unavailable("no usable company name for the extra lists")
    with _conn() as c:
        r = c.execute("SELECT result, fetched_at FROM compliapi_cache WHERE name_key = ?", (nk,)).fetchone()
    if r and datetime.fromisoformat(r["fetched_at"]) > now - timedelta(days=CACHE_DAYS):
        return {"checked": True, "matches": interpret(json.loads(r["result"])), "cached": True, "fetched_at": r["fetched_at"],
                "note": f"EU, UN and other lists checked {r['fetched_at'][:10]} (CompliAPI)"}
    u = usage(now)
    if u["exhausted"] or u["used"] >= u["budget"]:
        return _unavailable(f"extra lists (EU, UN …) not checked — this month's {u['budget']} CompliAPI lookups are used")
    if get is None:
        import requests
        get = requests.get
    try:
        resp = get(URL, params={"name": name[:200], "type": "entity", "threshold": THRESHOLD, "limit": 10, "lists": ",".join(LISTS)},
                   headers={"Authorization": f"Bearer {_key()}", "Accept": "application/json"}, timeout=12)
    except Exception as e:                                                     # noqa: BLE001
        logger.warning("[compliapi] lookup failed: %s", type(e).__name__)
        return _unavailable("extra lists (EU, UN …) not checked — CompliAPI didn't answer")
    if resp.status_code == 429:
        _count(now, exhausted=True)
        return _unavailable("extra lists (EU, UN …) not checked — CompliAPI's monthly quota is used")
    if resp.status_code in (401, 403):
        logger.warning("[compliapi] key refused (HTTP %s)", resp.status_code)
        return _unavailable("extra lists (EU, UN …) not checked — CompliAPI refused the key")
    if resp.status_code != 200:
        if resp.status_code < 500:
            _count(now)                                                        # may have been metered
        return _unavailable(f"extra lists (EU, UN …) not checked — CompliAPI returned HTTP {resp.status_code}")
    _count(now)
    try:
        raw = resp.json()
    except ValueError:
        return _unavailable("extra lists (EU, UN …) not checked — CompliAPI's answer wasn't readable")
    keep = {"matches": raw.get("matches") or [], "lists_checked": raw.get("lists_checked")}
    ts = now.isoformat(timespec="seconds")
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO compliapi_cache (name_key, name, result, fetched_at) VALUES (?,?,?,?)",
                  (nk, name[:200], json.dumps(keep), ts))
    return {"checked": True, "matches": interpret(keep), "cached": False, "fetched_at": ts,
            "note": "EU, UN and other lists checked just now (CompliAPI)"}
