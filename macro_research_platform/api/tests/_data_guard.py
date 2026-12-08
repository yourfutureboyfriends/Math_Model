"""Keep the test suite out of the platform's live data folder.

Tests import modules whose caches, snapshots and stores live under `data/` (about 55 paths). A test that triggers a
cache write there changes what the running platform serves: on 1 Dec 2026 a clock-shifted run left the ML market inputs
empty and dated March 2027, and seven forecasting tasks could not refit. Patching each path in conftest does not scale
and misses new ones, so this guard watches the interpreter itself (PEP 578 audit hooks): every file opened for writing,
every rename/replace/remove and every SQLite connection whose target is under `data/`.

MACRO_TEST_DATA_GUARD:
  block  (default)  refuse the operation with PermissionError — the code under test sees a failed write, the live
                    files are untouched; each attempt is listed at the end of the run
  report            allow it, list it at the end of the run
  off               no hook
"""
from __future__ import annotations

import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Optional, Set, Tuple

DATA = str(Path(__file__).resolve().parents[2] / "data") + os.sep
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
MODE = os.environ.get("MACRO_TEST_DATA_GUARD", "block")
attempts: Dict[Tuple[str, str], Set[str]] = defaultdict(set)     # (operation, path relative to data/) → tests
_installed = False
_paused = 0


def _target(p) -> Optional[str]:
    if isinstance(p, os.PathLike):                    # sqlite3.connect(Path(...)) passes the Path itself
        p = os.fspath(p)
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    if not isinstance(p, str) or not p or p == ":memory:" or p.startswith("file::memory:"):
        return None
    if p.startswith("file:"):
        p = p[5:].split("?", 1)[0]
    full = os.path.abspath(p)
    return full[len(DATA):] if full.startswith(DATA) else None


def _record(op: str, rel: str) -> None:
    test = (os.environ.get("PYTEST_CURRENT_TEST") or "collection / import").split(" (")[0]
    attempts[(op, rel)].add(test)
    if MODE == "block":
        raise PermissionError(f"test suite may not {op} the live data folder: data/{rel} "
                              "(api/tests/_data_guard.py; redirect the path to a tmp dir in the test or conftest)")


def _hook(event: str, args) -> None:
    if _paused:
        return
    if event == "open":
        path, mode, flags = (tuple(args) + (None, None, None))[:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                  (mode is None and isinstance(flags, int) and flags & _WRITE_FLAGS)
        if writing and (rel := _target(path)):
            _record("write", rel)
    elif event in ("os.rename", "os.remove", "os.rmdir", "shutil.rmtree", "shutil.move"):
        for p in args[:2] if event in ("os.rename", "shutil.move") else args[:1]:
            if rel := _target(p):
                _record(event.split(".")[1], rel)
                break
    elif event == "sqlite3.connect":
        db = args[0] if args else None
        if isinstance(db, (str, bytes)) and "mode=ro" in os.fsdecode(db) and os.fsdecode(db).startswith("file:"):
            return                                    # a read-only URI connection cannot change the file
        if db is not None and (rel := _target(db)):
            _record("open a database in", rel)


def install() -> None:
    global _installed
    if _installed or MODE == "off":
        return
    sys.addaudithook(_hook)                 # cannot be removed; MODE/_paused make it inert where needed
    _installed = True


class paused:
    """For a test that deliberately reads/writes real files under data/ (none should)."""
    def __enter__(self):
        global _paused
        _paused += 1

    def __exit__(self, *exc):
        global _paused
        _paused -= 1


def summary_lines(limit: int = 60):
    if not attempts:
        return []
    verb = "blocked" if MODE == "block" else "allowed (report mode)"
    lines = [f"{len(attempts)} operation(s) on the live data folder {verb}:"]
    for (op, rel), tests in sorted(attempts.items(), key=lambda kv: (kv[0][1], kv[0][0]))[:limit]:
        first = sorted(tests)[0]
        more = f" (+{len(tests) - 1} more tests)" if len(tests) > 1 else ""
        lines.append(f"  {op:22s} data/{rel}   ← {first}{more}")
    return lines
