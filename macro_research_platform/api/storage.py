"""Disk space and the platform's own stores, with an early warning.

The readiness probe (/api/ready) fails only below 500 MB free — too late to act. On 2 Dec 2026 the volume was 93% used
(66 GB free); the platform's share was ~7 GB, growing slowly (the SEC company-facts cache, ~3.8 MB per company, gained
5 companies in 30 days; the ML and daily backups are pruned to 7 and 14 copies). `status()` reports free space against
WARN_FREE_GB / CRITICAL_FREE_GB and the largest stores; the daily `check()` job logs a warning when space is low, so it
shows on System health → Scheduled jobs as well as on the Storage card.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
WATCHED = (ROOT / "data" / "processed", ROOT / "data" / "backups", ROOT / "backups", ROOT / "logs")
WARN_FREE_GB = 10.0
CRITICAL_FREE_GB = 2.0
SIZE_TTL_S = 3600.0
_sizes: Dict[str, Any] = {"at": 0.0, "rows": None}
_lock = threading.Lock()


def _tree_bytes(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    total = 0
    stack = [p]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def store_sizes(top: int = 12, refresh: bool = False) -> List[Dict[str, Any]]:
    """Largest stores under the watched folders (each folder's direct children), biggest first; cached an hour."""
    with _lock:
        if not refresh and _sizes["rows"] is not None and time.time() - _sizes["at"] < SIZE_TTL_S:
            return _sizes["rows"][:top]
    rows = []
    for base in WATCHED:
        if not base.exists():
            continue
        for child in base.iterdir():
            rows.append({"path": str(child.relative_to(ROOT)), "bytes": _tree_bytes(child)})
    rows.sort(key=lambda r: -r["bytes"])
    with _lock:
        _sizes.update(at=time.time(), rows=rows)
    return rows[:top]


def status(top: int = 12) -> Dict[str, Any]:
    du = shutil.disk_usage(ROOT)
    free_gb = du.free / 2**30
    level = "critical" if free_gb < CRITICAL_FREE_GB else "low" if free_gb < WARN_FREE_GB else "ok"
    stores = store_sizes(top)
    platform = sum(r["bytes"] for r in (_sizes["rows"] or []))
    return {"level": level, "free_gb": round(free_gb, 1), "total_gb": round(du.total / 2**30, 1),
            "used_pct": round(100 * (du.total - du.free) / du.total, 1), "platform_gb": round(platform / 2**30, 2),
            "warn_below_gb": WARN_FREE_GB, "critical_below_gb": CRITICAL_FREE_GB,
            "stores": [{**r, "mb": round(r["bytes"] / 2**20, 1)} for r in stores]}


SEC_FACTS = ROOT / "data" / "processed" / "sec" / "facts"
SEC_FACTS_MAX_AGE_DAYS = 180


def prune_sec_facts(folder: Path = None, max_age_days: int = SEC_FACTS_MAX_AGE_DAYS) -> Dict[str, Any]:
    """Drop SEC company-facts files (~3.8 MB each) not rewritten for `max_age_days`. An entry is rewritten whenever it
    is used after its 3-day TTL, so an old file is a company nobody has looked at since; it is downloaded again if
    asked for. The cache had no eviction (§106); on 2 Dec 2026 every file had been used within two months."""
    folder = folder or SEC_FACTS
    cutoff = time.time() - max_age_days * 86400
    removed, freed = 0, 0
    if folder.exists():
        for f in folder.glob("*.json"):
            try:
                st = f.stat()
                if st.st_mtime < cutoff:
                    f.unlink()
                    removed += 1
                    freed += st.st_size
            except OSError:
                continue
    if removed:
        logger.info("[storage] SEC facts: %d files unused for %d days removed (%.0f MB)", removed, max_age_days, freed / 2**20)
    return {"removed": removed, "freed_mb": round(freed / 2**20, 1)}


def check() -> Dict[str, Any]:
    """Daily job: age out unused SEC facts, then log a warning when free space is low (shows on Scheduled jobs)."""
    prune_sec_facts()
    s = status()
    if s["level"] != "ok":
        logger.warning("[storage] %s: %.1f GB free of %.0f GB (warning below %.0f GB); platform data %.1f GB",
                       s["level"], s["free_gb"], s["total_gb"], WARN_FREE_GB, s["platform_gb"])
    else:
        logger.info("[storage] %.1f GB free; platform data %.1f GB", s["free_gb"], s["platform_gb"])
    return s
